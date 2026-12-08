"""
Closed-form analysis of analogue building blocks.

Every function here takes a DesignKit, sizes its devices through
MOSLUT.size(), and returns the result dict described in
moslut.design.new_result().

Gain expressions are written in the LUT-native ratio form (gm_id,
gds_id, gm_gds, gmb_gm, vstar) rather than by multiplying and dividing
absolute currents, as that form is the gm/ID methodology itself and is
better conditioned, since the current cancels analytically instead of
numerically.

Polarity is handled entirely by DesignKit.rail(), as both LUTs store
positive magnitudes, so every block supports device="p" without a
separate code path.

Shared approximations
---------------------
The capacitance of each node comes from
moslut.design.node_capacitance(), which takes the node's own entries
of the charge matrix with the overlap and junction terms to the other
nodes, while a gate that carries the signal is handled by the block
itself (the Miller term of C_in, or a follower's gate, which follows its
output for C_out and carries the input onto it, through
moslut.design.node_coupling(), for the zero of f_3db). On a table
without the matrix a node adds up the terminal
totals that moslut.design.cap() gives instead, which is an upper
estimate, and the block warns. On a table with only the intrinsic
terms the bandwidths are optimistic unless kit.cgdo_* or the
C_*_extra arguments make up the difference, and on a table with
neither a block leaves out only the capacitance and bandwidth metrics
that read the missing terms (C_in needs only the input device, for
example, and C_out only the devices on the output node). The fT that
a block reports as ft_in is gm / (2 pi cgg_tot), overlaps included, on
any table that can give cgg_tot, and ft_est from the intrinsic cgg,
with a warning, on one that can't. In the same way, a table without
gmb leaves the body effect out of the gain and output resistance, and
one without vth leaves out the common-mode limit that needs it. A
diode with its source on a rail (a diode load, or the mirror device in
the 5T OTA) has no body effect to leave out, as its source and bulk
are both at AC ground. Each result records the approximations that
applied in result["assumptions"], and what was left out and why in
result["warnings"].
"""

import numpy as np

from .design import (
    BOLTZMANN,
    assume,
    cap,
    check_saturation,
    diode_bias,
    new_result,
    node_capacitance,
    node_coupling,
    pelgrom_unit_note,
    sigma_id_rel,
    sigma_vth,
    thermal_noise_density,
    warn,
)
from .lut import MissingQuantity, _spoken_list


TWO_PI = 2.0 * np.pi


# ----------------------------------------------------------------------
# Shared helpers
# ----------------------------------------------------------------------

def _table_name(device):
    """The table a sized device came from, as messages name it."""

    table = getattr(device, "table", None)

    if table is None:
        return "this table"

    return f"the {table.label} table"


def _gmb_gm(result, device, whose, consequence):
    """
    The gmb/gm ratio of a sized device.

    On a table without gmb we take it as zero, so that the rest of the
    block still works, and we add a warning which names the table and
    says what leaving the body effect out does to the result, as
    `consequence` describes.
    """

    if "gmb_gm" in device:
        return device["gmb_gm"]

    warn(
        result,
        f"{whose} body effect is left out, as {_table_name(device)} "
        f"carries no gmb, so {consequence}",
    )

    return 0.0


def _gmb(result, device, whose, consequence):
    """Body transconductance of a sized device, in S (see _gmb_gm)."""

    return _gmb_gm(result, device, whose, consequence) * device["gm"]


def _ft_in(result, device):
    """
    The input device's transit frequency, as the metric "ft_in".

    We take ft, which divides gm by the total gate capacitance cgg_tot
    (overlaps included), whenever the table can give it, stored or
    assembled from its parts, so that every table reports the same
    quantity. On a table with only the intrinsic cgg we take ft_est in
    its place and warn that it leaves out the overlaps, which makes it
    optimistic. With neither, the metric is left out with a warning.
    """

    if "ft" in device:
        return {"ft_in": float(device["ft"])}

    if "ft_est" in device:
        warn(
            result,
            f"ft_in divides gm by the intrinsic cgg, as "
            f"{_table_name(device)} can't give cgg_tot, so it leaves out "
            f"the overlaps and is optimistic",
        )

        return {"ft_in": float(device["ft_est"])}

    warn(
        result,
        f"ft_in is left out, as {_table_name(device)} carries neither "
        f"cgg nor cgg_tot",
    )

    return {}


def _capacitance_sources(kit, needs):
    """
    What each table gives of the terminal capacitances a block reads.

    `needs` holds one (device type, terminal pairs, stand-in) entry per
    table, where stand-in says whether the block adds the kit's cgdo
    for that device type through _overlap(). Each source we return
    also lists the pairs that its table can't give at all, as
    lut.capacitance_form() judges them.
    """

    sources = []

    for which, pairs, standin in needs:
        lut = kit.device(which)

        sources.append(
            {
                "which": kit._normalise(which),
                "lut": lut,
                "pairs": tuple(pairs),
                "standin": standin,
                "missing": [
                    pair
                    for pair in pairs
                    if lut.capacitance_form(pair) is None
                ],
            }
        )

    return sources


def _capacitance_complete(sources):
    """True when every table gives every capacitance the block needs."""

    return not any(source["missing"] for source in sources)


def _capacitance_groups(kit, groups):
    """
    What the tables give of the capacitances behind each group of
    metrics in a block.

    `groups` maps a name to (metrics, needs), where `needs` is as for
    _capacitance_sources() and holds only what those metrics read. We
    compute a group when its tables give every capacitance it reads, so
    a table that lacks one of them costs only the metrics that need it.
    """

    return {
        name: {
            "metrics": tuple(metrics),
            "sources": _capacitance_sources(kit, needs),
        }
        for name, (metrics, needs) in groups.items()
    }


def _given(groups, name):
    """True when the tables give every capacitance of group `name`."""

    return _capacitance_complete(groups[name]["sources"])


def _overlap(kit, which, W):
    """
    Gate-drain overlap capacitance that the LUT does not already supply.

    cap() includes the table's own overlap when the table can give
    cgd_tot, either stored or assembled from cgd and cgdo. This stand-in
    exists for tables that can't, so it returns zero for a table that
    can, as otherwise a kit constant set out of habit would count the
    overlap twice and double C_in.
    """

    if kit.device(which).gives_physical_capacitance("cgd"):
        return 0.0

    return kit.constants(which)["cgdo"] * W


# The order in which a warning names the arrays a node lacked, which is
# that of the matrix and then of the overlap and junction terms.
_NODE_ARRAYS = tuple(
    f"c{row}{column}" for row in "gdsb" for column in "gdsb"
) + ("cgdo", "cgso", "cgbo", "capbd", "capbs")


class _Nodes:
    """
    The capacitance that a block's devices put on its nodes, through
    design.node_capacitance() and design.node_coupling(), which keeps
    what each table lacked where a node fell back on the terminal
    totals, so that the block can say so once.
    """

    def __init__(self, kit):
        self.kit = kit
        self.tables = {}
        self.metrics = []

        # Which of the two helpers fell back, as each says why in its
        # own words.
        self.summed = False
        self.coupled = False

    def __call__(self, which, device, node, fallback, metrics, follows=""):
        """
        What `device` of type `which` puts on a node, where `node`,
        `fallback` and `follows` are as for node_capacitance() and
        `metrics` are the block's metrics that rest on the node.
        """

        value, lacking = node_capacitance(
            device,
            node,
            fallback=fallback,
            follows=follows,
            overlap=_overlap(self.kit, which, device["W"]),
        )

        self.summed |= bool(lacking and metrics)

        return self._keep(which, value, lacking, metrics)

    def coupling(self, which, device, node, other, fallback, metrics):
        """
        The capacitance through which the terminals `other` of `device`
        carry a signal onto a node, as for node_coupling(), with
        `metrics` as above.
        """

        value, lacking = node_coupling(
            device,
            node,
            other,
            fallback=fallback,
            overlap=_overlap(self.kit, which, device["W"]),
        )

        self.coupled |= bool(lacking and metrics)

        return self._keep(which, value, lacking, metrics)

    def _keep(self, which, value, lacking, metrics):
        """
        Keep what a node lacked, unless no metric rests on it, as for a
        node whose totals are not an upper estimate, and give its value
        back.
        """

        if lacking and metrics:
            _, arrays = self.tables.setdefault(
                self.kit._normalise(which),
                (self.kit.device(which).label, []),
            )

            arrays.extend(name for name in lacking if name not in arrays)

            self.metrics.extend(
                metric for metric in metrics if metric not in self.metrics
            )

        return value

    def note(self, result, metrics):
        """
        Warn once when a node fell back on the terminal totals, naming
        the metrics of `metrics` that rest on it, in that order.
        """

        names = [
            metric for metric in metrics
            if metric in self.metrics and metric in result
        ]

        if not names:
            return

        # Tables that lack the same arrays are named together.
        clauses = {}

        for label, arrays in self.tables.values():
            arrays = tuple(sorted(arrays, key=_NODE_ARRAYS.index))
            clauses.setdefault(arrays, []).append(label)

        tables = ", and ".join(
            (
                f"the {labels[0]} table lacks"
                if len(labels) == 1
                else f"the {_spoken_list(labels)} tables lack"
            )
            + f" {_spoken_list(arrays)}"
            for arrays, labels in clauses.items()
        )

        reasons = []

        if self.summed:
            reasons.append(
                "the nodes add up terminal totals, which can't separate a "
                "drain's own capacitance from its transcapacitance to the "
                "bulk"
            )

        if self.coupled:
            reasons.append(
                "the gate carries the input onto the output through "
                "cgs_tot, which is the gate row's C_gs rather than the "
                "smaller C_sg of the source row"
            )

        warn(
            result,
            f"{_spoken_list(names)} "
            f"{'rests' if len(names) == 1 else 'rest'} on an upper estimate "
            f"of the capacitance, as {tables}, so "
            + ", and ".join(reasons),
        )


def _node(kit, which, magnitude):
    """Absolute node voltage from a source-referenced magnitude."""

    reference, sign = kit.rail(which)

    return reference + sign * magnitude


def _opposite_rail(kit, which):
    """The rail a load ties to for a given input device type."""

    if kit._normalise(which) == "n":
        return kit.VDD

    return kit.VSS


def _sorted_limits(first, second):
    """
    Order two output-node limits as (minimum, maximum).

    Which of the two is the lower one depends on polarity, as an n-type
    stack is limited from below by its own headroom and from above by
    its load, and a p-type stack the other way round, so sorting by
    value keeps V_out_min genuinely the minimum for both.
    """

    return min(first, second), max(first, second)


def _compliance_limits(kit, which, magnitude):
    """
    Output range for a stack needing `magnitude` volts of headroom
    above its own rail, with the opposite rail unconstrained.
    """

    reference, sign = kit.rail(which)

    return _sorted_limits(
        reference + sign * magnitude,
        _opposite_rail(kit, which),
    )


def _roles(result, mapping):
    """
    Say what each sized device is, and how many of it there are.

    A result that lists M1, M3 and M5 for a five-transistor OTA leaves
    the reader to work out where M2 and M4 went, which are the matched
    partners of M1 and M3 and are identical by construction, so only
    one of each is sized, and the reported area already counts both.
    """

    result["device_roles"] = {
        instance: {
            "instances": instances,
            "role": role,
            "count": count,
        }
        for instance, (instances, role, count) in mapping.items()
    }

    return result


def _pair_body_bias(result, lut, V_tail, VSB_in, name):
    """
    Resolve a differential pair's body bias.

    None means "bulk at the rail", which is the common case and gives
    VSB = V_tail, while a value means the caller knows better (typically
    0 for a pair in its own well). Either way the result is clipped to
    the characterised VSB range with a warning.
    """

    if VSB_in is None:
        VSB_in = V_tail

        assume(
            result,
            f"{name} bulk is at the rail, so its body bias equals "
            f"V_tail = {V_tail:.3f} V (pass VSB_in=0 for a pair in "
            f"its own well)",
        )

    ceiling = lut.VSB[-1]

    if VSB_in > ceiling:
        warn(
            result,
            f"{name} body bias {VSB_in:.3f} V exceeds the characterised "
            f"ceiling of {ceiling:.3f} V, so it is clipped and the body "
            f"effect is understated",
        )

        VSB_in = ceiling

    return VSB_in


# The term a table adds to each intrinsic capacitance to make it whole.
_PARTNER_TERM = {
    "cgg": "overlap",
    "cgd": "overlap",
    "cgs": "overlap",
    "cdb": "junction",
    "csb": "junction",
}


def _partner_terms(pairs):
    """
    Name the terms that `pairs` lack, as in "the overlap term of cgd and
    the junction terms of cdb and csb".
    """

    phrases = []

    for term in ("overlap", "junction"):
        named = [pair for pair in pairs if _PARTNER_TERM.get(pair) == term]

        if named:
            phrases.append(
                f"the {term} term{'s' if len(named) > 1 else ''} of "
                f"{_spoken_list(named)}"
            )

    return " and ".join(phrases)


def _lacking(groups):
    """
    The capacitances that the tables behind `groups` can't give, as
    (table label, missing pairs) per table, in the order they are read.
    """

    tables = {}

    for group in groups:
        for source in group["sources"]:
            label, missing = tables.setdefault(
                source["which"], (source["lut"].label, []),
            )

            missing.extend(
                pair for pair in source["missing"] if pair not in missing
            )

    return tuple(
        (label, tuple(missing))
        for label, missing in tables.values()
        if missing
    )


def _note_capacitance_source(result, kit, groups, metrics, either=()):
    """
    Say where the capacitance in this result came from.

    `groups` is what _capacitance_groups() gave, and `metrics` lists the
    block's capacitance metrics in the order the notes name them. For
    each group of metrics there are three cases. When every table gives
    the terminal capacitances the group reads with their overlap and
    junction terms, the Miller multiplication and the junction loading
    are modelled. When a table gives only the intrinsic charge-model
    terms, whose gate-drain part falls to about zero in saturation, the
    group's capacitances come out low and its bandwidths high, and we
    call those metrics optimistic, unless the gate-drain overlap is all
    the table lacks and the kit's cgdo stands in for it, as the kit has
    nothing to stand in for the other overlaps or the junctions, which
    are most of a drain whose gate is held. A metric in `either`, such
    as a phase margin, which depends on the ratio of two of them, can
    move either way, and we say that instead. When a table gives
    neither, the block has left the group out, and we say which arrays
    were missing from which table.
    """

    def ordered(names):
        names = set(names)

        return [metric for metric in metrics if metric in names]

    def verb(names):
        return "is" if len(names) == 1 else "are"

    left_out = [
        group
        for group in groups.values()
        if not _capacitance_complete(group["sources"])
    ]

    computed = [
        group
        for group in groups.values()
        if _capacitance_complete(group["sources"])
    ]

    # When nothing could be given we say so in one warning, and
    # otherwise one per set of missing arrays, so that each warning
    # names only the metrics that need what it names.
    if left_out and not computed:
        batches = [left_out]
    else:
        batches = {}

        for group in left_out:
            batches.setdefault(_lacking([group]), []).append(group)

        batches = list(batches.values())

    for batch in batches:
        names = ordered(
            metric for group in batch for metric in group["metrics"]
        )

        tables = ", and ".join(
            f"the {label} table lacks "
            + _spoken_list([f"{pair}_tot" for pair in missing])
            for label, missing in _lacking(batch)
        )

        warn(
            result,
            f"{_spoken_list(names)} {verb(names)} left out, as {tables}, "
            f"with no intrinsic terms to stand in for them",
        )

    if not computed:
        return

    def physical(source):
        return source["lut"].gives_physical_capacitance(*source["pairs"])

    def overlap_given(source):
        return source["lut"].gives_physical_capacitance("cgd")

    def stood_in(source):
        # The kit's cgdo stands in for a table's gate-drain overlap only
        # where _overlap() adds it, which is for a table that can't give
        # cgd_tot.
        return (
            source["standin"]
            and kit.constants(source["which"])["cgdo"] != 0.0
            and not overlap_given(source)
        )

    def unsupplied(source):
        # The kit's cgdo stands in for the gate-drain overlap and for
        # nothing else, so a table that lacks any other overlap or
        # junction term is still optimistic with it set, as the drain
        # junction alone is most of a drain whose gate is held, where
        # C_dd is about zero in saturation.
        return not physical(source) and (
            not stood_in(source)
            or any(
                pair != "cgd"
                and source["lut"].capacitance_form(pair) == "intrinsic"
                for pair in source["pairs"]
            )
        )

    intrinsic = [
        source
        for group in computed
        for source in group["sources"]
        if not physical(source)
    ]

    if not intrinsic:
        assume(
            result,
            "terminal capacitance includes the LUT's overlap and "
            "junction terms, so the Miller effect is modelled",
        )

    else:
        optimistic = [
            group
            for group in computed
            if any(unsupplied(source) for source in group["sources"])
        ]

        if optimistic:
            # What each table lacks, over the groups it makes optimistic.
            tables = {}

            for group in optimistic:
                for source in group["sources"]:
                    if not unsupplied(source):
                        continue

                    entry = tables.setdefault(
                        source["which"],
                        {"source": source, "pairs": [], "standin": False},
                    )

                    # The kit's cgdo is named when it could stand in for
                    # any of the groups, which may not be the first.
                    entry["standin"] |= source["standin"]

                    # A gate-drain overlap that the kit's cgdo stands in
                    # for is not missing, so only the other terms are
                    # named then.
                    entry["pairs"].extend(
                        pair
                        for pair in source["pairs"]
                        if source["lut"].capacitance_form(pair)
                        == "intrinsic"
                        and not (pair == "cgd" and stood_in(source))
                        and pair not in entry["pairs"]
                    )

            # Tables that lack the same terms are named together.
            clauses = {}

            for entry in tables.values():
                clauses.setdefault(tuple(entry["pairs"]), []).append(
                    entry["source"]["lut"].label
                )

            texts = []

            for pairs, labels in clauses.items():
                tables_text = (
                    f"the {labels[0]} table" if len(labels) == 1
                    else f"the {_spoken_list(labels)} tables"
                )

                if texts:
                    texts.append(f"{_partner_terms(pairs)} from {tables_text}")
                else:
                    texts.append(
                        f"{_partner_terms(pairs)} "
                        f"{'is' if len(pairs) == 1 else 'are'} missing "
                        f"from {tables_text}"
                    )

            text = " and ".join(texts)

            zero = [
                f"kit.cgdo_{entry['source']['which']}"
                for entry in tables.values()
                if entry["standin"]
                and not overlap_given(entry["source"])
                and kit.constants(entry["source"]["which"])["cgdo"] == 0.0
            ]

            if zero:
                text += (
                    f"{',' if len(texts) > 1 else ''} and "
                    f"{_spoken_list(zero)} {verb(zero)} zero"
                )

            moved = [
                metric for group in optimistic for metric in group["metrics"]
            ]

            names = ordered(metric for metric in moved if metric not in either)
            both = ordered(metric for metric in moved if metric in either)

            text += f", so {_spoken_list(names)} {verb(names)} optimistic"

            if both:
                text += (
                    f", and {_spoken_list(both)} can come out either way"
                )

            warn(result, text)

        if any(source["standin"] for source in intrinsic):
            supplied = "C_*_extra, or kit.cgdo_* for the gate-drain overlap"
        else:
            supplied = "C_*_extra"

        assume(
            result,
            "intrinsic LUT capacitance only: no junction or overlap "
            f"capacitance unless supplied via {supplied}",
        )

    ignored = {}

    for group in computed:
        for source in group["sources"]:
            if (
                source["standin"]
                and kit.constants(source["which"])["cgdo"] != 0.0
                and overlap_given(source)
            ):
                ignored.setdefault(source["which"], source)

    ignored = list(ignored.values())

    if ignored:
        names = _spoken_list([f"kit.cgdo_{s['which']}" for s in ignored])
        labels = _spoken_list([s["lut"].label for s in ignored])

        if len(ignored) == 1:
            text = (
                f"{names} is set but the {labels} table already "
                f"includes the overlap capacitance, so the kit value is"
            )
        else:
            text = (
                f"{names} are set but the {labels} tables already "
                f"include the overlap capacitance, so the kit values are"
            )

        warn(result, f"{text} ignored rather than counted twice")


def _hertz(value):
    """A frequency as the messages give it, in MHz or GHz."""

    if value >= 1e9:
        return f"{value / 1e9:.4g} GHz"

    return f"{value / 1e6:.4g} MHz"


def _single_pole_note(result):
    assume(
        result,
        "single dominant pole:  f_3dB = 1 / (2\u03c0 \u00b7 R_out \u00b7 C_out)  and  GBW = G_m / (2\u03c0 \u00b7 C_out)",
    )


def _mismatch(result, metrics):
    """
    The mismatch metrics a kit can give, as a dict to merge into the
    result.

    metrics maps each name to a function that computes it. A metric
    whose device has no Pelgrom coefficient is left out, so that the
    rest of the block still works, and one warning names every metric
    left out and what is missing for which table.
    """

    values = {}
    lost = []
    missing = {}

    for name, compute in metrics.items():
        try:
            values[name] = float(compute())

        except MissingQuantity as error:
            lost.append(name)

            for quantity in error.missing:
                missing.setdefault(error.table, [])

                if quantity not in missing[error.table]:
                    missing[error.table].append(quantity)

    if lost:
        absent = _spoken_list(
            [
                f"{' or '.join(quantities)} for the {table} table"
                for table, quantities in missing.items()
            ]
        )

        warn(
            result,
            f"{_spoken_list(lost)} {'is' if len(lost) == 1 else 'are'} "
            f"left out, as the kit has no {absent} (give them to "
            f"DesignKit, or build the table from a profile with avt and "
            f"abeta)",
        )

    return values


def _length(value):
    """A mismatch offset in nm, as it enters the area: "L - 150 nm"."""

    sign = "\u2212" if value > 0 else "+"

    return f" {sign} {abs(value) * 1e9:g} nm"


def _mismatch_note(result, kit, *devices):
    """
    What the mismatch metrics rest on: each device's own Pelgrom
    coefficients and its mismatch area, with the kit's numbers.
    """

    parts = []

    for which in dict.fromkeys(kit._normalise(device) for device in devices):
        constants = kit.constants(which)

        # A coefficient in the wrong unit gives a spread that is off by
        # orders of magnitude, so the result says so too.
        for name in ("avt", "abeta"):
            note = pelgrom_unit_note(f"{name}_{which}", constants[name])

            if note:
                warn(result, note)

        if constants["avt"] is None:
            continue

        coefficients = f"A_VT = {constants['avt'] * 1e9:.3g} mV\u00b7\u00b5m"

        if constants["abeta"] is not None:
            coefficients += (
                f" and A_\u03b2 = {constants['abeta'] * 1e8:.3g} "
                f"%\u00b7\u00b5m"
            )

        dl = constants["mismatch_dl"]
        dw = constants["mismatch_dw"]

        if dl == 0.0 and dw == 0.0:
            area = "the drawn area  A_mis = W\u00b7L"
        else:
            length = f"(L{_length(dl)})" if dl else "L"
            width = f"(W{_length(dw)})" if dw else "W"
            area = f"A_mis = {length}{width}"

        parts.append(
            f"{coefficients} for the {kit.device(which).label} table "
            f"over {area}"
        )

    if not parts:
        return

    assume(
        result,
        f"mismatch uses Pelgrom's law with {_spoken_list(parts)}, and "
        f"covers random device-to-device spread only, not global "
        f"process corners",
    )


# ----------------------------------------------------------------------
# Current mirror
# ----------------------------------------------------------------------

def current_mirror(
    kit,
    *,
    device="n",
    ID_in,
    gm_id,
    L,
    ratio=1.0,
    VDS_out=None,
    VSB=0.0,
    unit_devices=True,
    use_valid=False,
):
    """
    Size a current mirror and report its systematic ratio error.

    The input device is diode-connected, so its VDS is not free and is
    solved with design.diode_bias(). The output device is deliberately
    not re-sized, as it shares the input's VGS by construction, so its
    current is read from the LUT at the actual output bias. This is the
    point of this block, as it shows the systematic error caused by
    VDS_out differing from the diode drop, which no single size() call
    can show.

    Parameters
    ----------
    ID_in : float
        Input branch current in A.

    ratio : float
        Desired output-to-input current ratio, W_out/W_in.

    VDS_out : float, optional
        Output-device drain-source magnitude. Defaults to the diode
        drop, the perfectly matched case with zero systematic error.
    """

    lut = kit.device(device)

    result = new_result("current_mirror")

    if ID_in <= 0:
        raise ValueError(
            f"ID_in={ID_in:g} A must be positive."
        )

    if ratio <= 0:
        raise ValueError(
            f"ratio={ratio:g} must be positive."
        )

    v_diode = diode_bias(
        lut,
        gm_id=gm_id,
        L=L,
        VSB=VSB,
        use_valid=use_valid,
    )

    m_in = lut.size(
        ID=ID_in,
        gm_id=gm_id,
        L=L,
        VDS=v_diode,
        VSB=VSB,
        use_valid=use_valid,
    )

    if VDS_out is None:
        VDS_out = v_diode

    if VDS_out < lut.VDS[0] or VDS_out > lut.VDS[-1]:
        raise ValueError(
            f"VDS_out={VDS_out:g} V is outside the characterised "
            f"range [{lut.VDS[0]:g}, {lut.VDS[-1]:g}] V."
        )

    # The current scales with the effective width, so the ratio must
    # be applied there, as scaling the drawn width instead misses the
    # process offset and the copy is off by dW/W (which is also why
    # real mirrors are built from identical unit devices in parallel
    # rather than from one wider device).
    W_out_eff = ratio * m_in["W_eff"]
    W_out = W_out_eff + lut.dW

    bias = dict(
        L=L,
        VDS=VDS_out,
        VGS=m_in["VGS"],
        VSB=VSB,
    )

    ID_out = lut.lookup("id_w", **bias) * W_out_eff
    gm_out = lut.lookup("gm_w", **bias) * W_out_eff
    gds_out = lut.lookup("gds_w", **bias) * W_out_eff

    # Everything that depends on the bias must be re-derived at the
    # output bias, as inheriting the input device's ratios would report
    # its gm/gds for a device sitting at a quite different VDS.
    m_out = {
        **m_in,
        "W": W_out,
        "W_eff": W_out_eff,
        "VDS": VDS_out,
        "ID": ID_out,
        "id": ID_out * m_in["W_char_eff"] / W_out_eff,
        "gm": gm_out,
        "gds": gds_out,
        "ro": 1.0 / gds_out,
        "gm_id": gm_out / ID_out,
        "gds_id": gds_out / ID_out,
        "gm_gds": gm_out / gds_out,
        "vstar": 2.0 * ID_out / gm_out,
        "id_w": ID_out / W_out_eff,
        "gm_w": gm_out / W_out_eff,
        "gds_w": gds_out / W_out_eff,
    }

    result["devices"] = {"M1": m_in, "M2": m_out}

    _roles(
        result,
        {
            "M1": ("M1", "input, diode-connected", 1),
            "M2": ("M2", "output", 1),
        },
    )

    ID_out_ideal = ratio * ID_in

    m_multiplier = None

    if unit_devices:
        nearest = round(ratio)

        if abs(ratio - nearest) < 1e-9:
            m_multiplier = int(nearest)
        else:
            warn(
                result,
                f"ratio {ratio:g} is not an integer, so the mirror "
                f"cannot be built from identical unit devices and its "
                f"matching will be worse than sigma_id_rel suggests",
            )

    mirror_limits = _compliance_limits(
        kit,
        device,
        m_in["vstar"],
    )

    # The copy's error comes from two independent devices, so their
    # relative current spreads add in power. The output is ratio times
    # wider than the input, so it matches better than the input when the
    # ratio is above one and worse below it, and only at a ratio of one
    # is the pair sqrt(2) worse than one device. Built from m unit
    # devices, the output has the same area as one device of W_out up
    # to the width offset of the mismatch area.
    def copy_spread():
        return np.hypot(
            sigma_id_rel(kit, device=device, gm_id=gm_id, W=m_in["W"], L=L),
            sigma_id_rel(kit, device=device, gm_id=gm_id, W=W_out, L=L),
        )

    mismatch = _mismatch(
        result,
        {
            "sigma_vth_in": lambda: sigma_vth(
                kit, device=device, W=m_in["W"], L=L
            ),
            "sigma_vth_out": lambda: sigma_vth(
                kit, device=device, W=W_out, L=L
            ),
            "sigma_id_rel": copy_spread,
        },
    )

    result.update(
        {
            "ratio": float(ratio),
            "m_out": m_multiplier,
            "W_unit": float(m_in["W"]),
            "W_in": float(m_in["W"]),
            "W_out": float(W_out),
            "W_in_eff": float(m_in["W_eff"]),
            "W_out_eff": float(W_out_eff),
            "L": float(L),
            "ID_in": float(ID_in),
            "ID_out_ideal": float(ID_out_ideal),
            "ID_out": float(ID_out),
            "mirror_error": float(ID_out / ID_out_ideal - 1.0),
            "V_in": float(_node(kit, device, m_in["VGS"])),
            "V_headroom_in": float(m_in["VGS"]),
            "V_diode": float(v_diode),
            "VDS_out": float(VDS_out),
            "V_out_min": float(mirror_limits[0]),
            "V_out_max": float(mirror_limits[1]),
            "output_compliance": float(
                kit.supply - m_in["vstar"]
            ),
            "vstar": float(m_in["vstar"]),
            # The model's own overdrive is reported for comparison with
            # V*, and only by a table that carries it.
            **({"vov": float(m_in["vov"])} if "vov" in m_in else {}),
            "gm_out": float(gm_out),
            "gds_out": float(gds_out),
            "ro_out": float(1.0 / gds_out),
            "gm_gds_out": float(gm_out / gds_out),
            **mismatch,
            "area": float((m_in["W"] + W_out) * L),
            "power": float(kit.supply * (ID_in + ID_out)),
            "bias_residual": float(m_in["VGS"] - v_diode),
        }
    )

    if "vov" not in m_in:
        warn(result, f"vov is left out, as {_table_name(m_in)} carries no vov")

    if abs(result["bias_residual"]) > 1e-4:
        warn(
            result,
            f"diode bias did not converge: VGS-VDS = "
            f"{result['bias_residual']:.3g} V",
        )

    check_saturation(result, m_out, VDS_out, "M2")

    assume(
        result,
        "mirror_error is the systematic error from VDS_out differing "
        "from the diode drop, while random mismatch is reported "
        "separately as sigma_id_rel",
    )

    if mismatch:
        _mismatch_note(result, kit, device)

    return result


# ----------------------------------------------------------------------
# Diode-connected load
# ----------------------------------------------------------------------

def diode_load(
    kit,
    *,
    device="p",
    ID,
    gm_id,
    L,
    VSB=0.0,
    use_valid=False,
):
    """
    A diode-connected device used as a load or a bias drop.

    Its small-signal conductance is gm + gds, which is dominated by gm,
    so a diode load trades gain for a well-defined, bias-stable
    resistance. The source sits on the rail, so the source and the bulk
    are both at AC ground and gmb carries no current, which is why it
    doesn't enter, whatever the DC body bias.
    """

    lut = kit.device(device)

    result = new_result("diode_load")

    v_drop = diode_bias(
        lut,
        gm_id=gm_id,
        L=L,
        VSB=VSB,
        use_valid=use_valid,
    )

    m = lut.size(
        ID=ID,
        gm_id=gm_id,
        L=L,
        VDS=v_drop,
        VSB=VSB,
        use_valid=use_valid,
    )

    result["devices"] = {"M": m}

    _roles(result, {"M": ("M", "diode-connected load", 1)})

    g_out = m["gm"] + m["gds"]

    result.update(
        {
            "V_drop": float(v_drop),
            "V_node": float(_node(kit, device, v_drop)),
            "g_out": float(g_out),
            "r_out": float(1.0 / g_out),
            "gm": float(m["gm"]),
            "gds": float(m["gds"]),
            "W": float(m["W"]),
            "L": float(L),
            "ID": float(abs(ID)),
            "vstar": float(m["vstar"]),
            "area": float(m["W"] * L),
        }
    )

    return result


# ----------------------------------------------------------------------
# Common source
# ----------------------------------------------------------------------

def common_source(
    kit,
    *,
    device="n",
    load,
    ID,
    gm_id,
    L,
    CL,
    VSB=0.0,
    V_out_dc=None,
    R=None,
    gm_id_load=None,
    L_load=None,
    VSB_load=0.0,
    C_out_extra=0.0,
    C_in_extra=0.0,
    use_valid=False,
):
    """
    A common-source stage with a resistive, current-source or
    diode-connected load.

    Parameters
    ----------
    load : {"resistive", "current_source", "diode"}
        Load topology, where "resistive" needs exactly one of R or
        V_out_dc and the active loads need gm_id_load and L_load.

    CL : float
        Load capacitance in F.
    """

    lut = kit.device(device)
    load_lut = kit.complement(device)

    result = new_result("common_source")
    result["load"] = load

    if ID <= 0:
        raise ValueError(f"ID={ID:g} A must be positive.")

    rail_out = _opposite_rail(kit, device)
    reference, sign = kit.rail(device)

    m_load = None

    # ------------------------------------------------------------------
    # Resolve the DC output node and size the load
    # ------------------------------------------------------------------

    if load == "resistive":
        if (R is None) == (V_out_dc is None):
            raise ValueError(
                "A resistive load needs exactly one of R or "
                "V_out_dc, as the other follows from V = I*R."
            )

        if V_out_dc is None:
            V_out_dc = rail_out - sign * ID * R
        else:
            R = abs(rail_out - V_out_dc) / ID

        if R <= 0:
            raise ValueError(
                f"The requested V_out_dc={V_out_dc:g} V implies a "
                f"non-positive load resistance."
            )

    elif load in ("current_source", "diode"):
        if gm_id_load is None or L_load is None:
            raise ValueError(
                f"A '{load}' load needs gm_id_load and L_load."
            )

        if load == "diode":
            v_drop = diode_bias(
                load_lut,
                gm_id=gm_id_load,
                L=L_load,
                VSB=VSB_load,
                use_valid=use_valid,
            )

            V_out_dc = rail_out - sign * v_drop

        else:
            if V_out_dc is None:
                V_out_dc = 0.5 * (kit.VDD + kit.VSS)

            v_drop = abs(rail_out - V_out_dc)

        m_load = load_lut.size(
            ID=ID,
            gm_id=gm_id_load,
            L=L_load,
            VDS=v_drop,
            VSB=VSB_load,
            use_valid=use_valid,
        )

    else:
        raise ValueError(
            f"Unknown load '{load}'. Use 'resistive', "
            f"'current_source' or 'diode'."
        )

    VDS_in = sign * (V_out_dc - reference)

    if VDS_in <= 0:
        raise ValueError(
            f"V_out_dc={V_out_dc:g} V puts the input device at "
            f"VDS={VDS_in:g} V, which is not a usable bias."
        )

    m1 = lut.size(
        ID=ID,
        gm_id=gm_id,
        L=L,
        VDS=VDS_in,
        VSB=VSB,
        use_valid=use_valid,
    )

    result["devices"] = {"M1": m1}

    roles = {"M1": ("M1", "driver", 1)}

    if m_load is not None:
        result["devices"]["MLOAD"] = m_load
        roles["MLOAD"] = ("MLOAD", f"{load.replace('_', ' ')} load", 1)

    _roles(result, roles)

    which_load = "p" if kit._normalise(device) == "n" else "n"

    # C_in reads only the driver, while C_out, and the bandwidths that
    # follow from it, read the driver's drain and the load, each as
    # design.node_capacitance() gives it. For the output node the
    # driver's gate is held by the input and a current source's gate by
    # its bias, so each of them puts its own drain there, which is its
    # C_dd with the gate-drain overlap and the drain junction. A diode
    # has its gate on the output as well, so its gate row joins in, and
    # its gate-drain overlap joins two points of the same node and
    # carries no current (so no overlap stand-in is added for it). The
    # pairs here are the terminal totals that a table without the
    # matrix gives in its place.
    output_needs = [(device, ("cgd", "cdb"), True)]

    load_pairs = {
        "current_source": ("cdb", "cgd"),
        "diode": ("cdb", "cgs", "cgb"),
    }

    if m_load is not None:
        output_needs.append(
            (which_load, load_pairs[load], load == "current_source")
        )

    capacitance = _capacitance_groups(
        kit,
        {
            "output": (("C_out", "f_3db", "GBW"), output_needs),
            "input": (("C_in",), [(device, ("cgd", "cgs", "cgb"), True)]),
        },
    )

    # ------------------------------------------------------------------
    # Gain, in LUT-native ratio form
    # ------------------------------------------------------------------

    gds_id_in = m1["gds_id"]

    if load == "resistive":
        # 1/(ID*R) is the load's own conductance-per-current.
        gain_magnitude = gm_id / (gds_id_in + 1.0 / (ID * R))

        G_out = m1["gds"] + 1.0 / R

    elif load == "current_source":
        gain_magnitude = gm_id / (gds_id_in + m_load["gds_id"])

        G_out = m1["gds"] + m_load["gds"]

    else:
        # The diode's source and bulk are both at AC ground on the rail,
        # so its gmb carries no current and only gm and gds load the
        # output, as in diode_load().
        gain_magnitude = gm_id / (
            gm_id_load
            + gds_id_in
            + m_load["gds_id"]
        )

        G_out = (
            m_load["gm"]
            + m1["gds"]
            + m_load["gds"]
        )

    Av = -gain_magnitude
    Rout = 1.0 / G_out

    # ------------------------------------------------------------------
    # Capacitance
    # ------------------------------------------------------------------

    # A table without the capacitances these need leaves them out, and
    # _note_capacitance_source() says which arrays were missing.
    bandwidth = {}
    nodes = _Nodes(kit)

    if _given(capacitance, "output"):
        output = ("C_out", "f_3db", "GBW")

        C_out = (
            CL
            + nodes(device, m1, "d", ("cdb", "cgd"), output)
            + C_out_extra
        )

        if load == "current_source":
            C_out += nodes(which_load, m_load, "d", ("cdb", "cgd"), output)

        elif load == "diode":
            C_out += nodes(
                which_load, m_load, "gd", ("cdb", "cgs", "cgb"), output,
            )

        bandwidth["C_out"] = float(C_out)

    if _given(capacitance, "input"):
        cgd_in = cap(m1, "cgd") + _overlap(kit, device, m1["W"])

        C_in = (
            cap(m1, "cgs")
            + cap(m1, "cgb")
            + cgd_in * (1.0 + gain_magnitude)
            + C_in_extra
        )

        bandwidth["C_in"] = float(C_in)

    if "C_out" in bandwidth:
        bandwidth["f_3db"] = float(1.0 / (TWO_PI * Rout * C_out))
        bandwidth["GBW"] = float(m1["gm"] / (TWO_PI * C_out))

    if m_load is None and load == "resistive":
        assume(
            result,
            "the load resistor is ideal: no parasitic capacitance or "
            "self-resonance",
        )

    # ------------------------------------------------------------------
    # Headroom and noise
    # ------------------------------------------------------------------

    if load == "resistive":
        # A resistor imposes no saturation limit of its own.
        V_out_min, V_out_max = _compliance_limits(
            kit,
            device,
            m1["vstar"],
        )
    else:
        V_out_min, V_out_max = _sorted_limits(
            _node(kit, device, m1["vstar"]),
            rail_out - sign * m_load["vstar"],
        )

    noise_in = thermal_noise_density(
        kit,
        device=device,
        gm=m1["gm"],
    )

    # Whatever loads the output injects a noise current there, and a
    # current at the output is referred to the input by dividing by
    # the driver's gm squared. A resistor injects 4kT/R, and an active
    # load injects its own channel noise, 4kT*gamma*gm_load. Dividing
    # the latter by the load's gm instead (which is what
    # thermal_noise_density() does, since it refers a device to its
    # own gate) is wrong by (gm_load/gm1)^2.
    kT4 = 4.0 * BOLTZMANN * kit.T

    if load == "resistive":
        noise_in += kT4 / R / m1["gm"] ** 2
    else:
        gamma_load = kit.constants(which_load)["gamma"]

        noise_in += kT4 * gamma_load * m_load["gm"] / m1["gm"] ** 2

    vn_in = float(np.sqrt(noise_in))

    result.update(
        {
            "Av": float(Av),
            "Av_db": float(20.0 * np.log10(gain_magnitude)),
            "Gm": float(m1["gm"]),
            "G_out": float(G_out),
            "Rout": float(Rout),
            "R": float(R) if R is not None else None,
            **bandwidth,
            "V_out_dc": float(V_out_dc),
            "V_out_min": float(V_out_min),
            "V_out_max": float(V_out_max),
            "swing": float(abs(V_out_max - V_out_min)),
            "VGS": float(m1["VGS"]),
            "VDS": float(VDS_in),
            "ID": float(ID),
            "power": float(kit.supply * ID),
            "W": float(m1["W"]),
            "L": float(L),
            "area": float(
                m1["W"] * L
                + (m_load["W"] * L_load if m_load else 0.0)
            ),
            "vn_in": vn_in,
            "vn_out": float(vn_in * gain_magnitude),
            **_ft_in(result, m1),
        }
    )

    check_saturation(result, m1, VDS_in, "M1")

    if m_load is not None:
        check_saturation(
            result,
            m_load,
            abs(rail_out - V_out_dc),
            "MLOAD",
        )

    _note_capacitance_source(
        result, kit, capacitance, ("C_out", "C_in", "f_3db", "GBW"),
    )

    nodes.note(result, ("C_out", "f_3db", "GBW"))

    if "C_out" in bandwidth:
        _single_pole_note(result)

    return result


# ----------------------------------------------------------------------
# Source follower
# ----------------------------------------------------------------------

def source_follower(
    kit,
    *,
    device="n",
    ID,
    gm_id,
    L,
    VDS,
    CL,
    VSB=0.0,
    bulk_to_source=False,
    R_load=None,
    gm_id_tail=None,
    L_tail=None,
    VDS_tail=None,
    C_out_extra=0.0,
    use_valid=False,
):
    """
    A source follower (common-drain buffer).

    The body effect costs real gain here, as measured on the GF180 NFET
    at VSB = 0 and gm/ID = 15, gmb/gm is 0.38, so a bulk tied to the
    rail rather than to the source loses about 28 % of the ideal unity
    gain. For a device in its own well we set bulk_to_source=True.
    """

    lut = kit.device(device)

    result = new_result("source_follower")

    m1 = lut.size(
        ID=ID,
        gm_id=gm_id,
        L=L,
        VDS=VDS,
        VSB=VSB,
        use_valid=use_valid,
    )

    result["devices"] = {"M1": m1}

    _roles(result, {"M1": ("M1", "follower", 1)})

    has_gmb = "gmb_gm" in m1

    # A MOS tail is sized on the same table, so one look covers both.
    mos_tail = R_load is None and gm_id_tail is not None and L_tail is not None

    # The follower puts its source on the output, or with the bulk tied
    # to the source its drain junction, and the tail, whose gate is held
    # by its bias, puts its own drain there. The gate carries the input
    # onto the output through its gate-source capacitance (and its
    # gate-bulk capacitance when the bulk is tied), which f_3db needs as
    # well, as it gives the response a zero. The pairs are the terminal
    # totals that a table without the matrix gives in their place, with
    # the kit's overlap stand-in for the tail's cgd.
    pairs = ("cdb",) if bulk_to_source else ("csb",)

    if mos_tail:
        pairs += tuple(pair for pair in ("cdb", "cgd") if pair not in pairs)

    gate = ("cgs", "cgb") if bulk_to_source else ("cgs",)

    capacitance = _capacitance_groups(
        kit,
        {
            "output": (("C_out",), [(device, pairs, mos_tail)]),
            "pole": (("f_3db",), [(device, pairs + gate, mos_tail)]),
        },
    )

    if bulk_to_source:
        gmb = 0.0
    else:
        gmb = _gmb(
            result,
            m1,
            "the follower's",
            (
                "Av and Rout come out high and f_3db low"
                if _given(capacitance, "pole")
                else "Av and Rout come out high"
            )
            + ", and gmb, gmb_gm and body_effect_loss are not given",
        )

    # The level of the source above the rail, which a tied bulk keeps
    # even though it takes away the body bias.
    level = VSB

    if bulk_to_source:
        assume(
            result,
            "bulk tied to source: the body effect is removed, which "
            "requires the device to sit in its own well, whose own "
            "capacitance to the substrate loads the output and is not "
            "modelled",
        )

        if VSB != 0.0:
            warn(
                result,
                f"VSB={VSB:.3f} V was given with bulk_to_source=True, and "
                f"a bulk tied to its source has no body bias, so the "
                f"device was re-sized at VSB=0 while its source stays "
                f"{VSB:.3f} V from its rail",
            )

            VSB = 0.0

            m1 = lut.size(
                ID=ID,
                gm_id=gm_id,
                L=L,
                VDS=VDS,
                VSB=0.0,
                use_valid=use_valid,
            )

            result["devices"]["M1"] = m1

    # ------------------------------------------------------------------
    # Load conductance
    # ------------------------------------------------------------------

    m_tail = None
    G_load = 0.0

    if R_load is not None:
        G_load = 1.0 / R_load

    elif gm_id_tail is not None and L_tail is not None:
        m_tail = lut.size(
            ID=ID,
            gm_id=gm_id_tail,
            L=L_tail,
            VDS=VDS_tail if VDS_tail is not None else VDS,
            use_valid=use_valid,
        )

        result["devices"]["MTAIL"] = m_tail

        G_load = m_tail["gds"]

        result["device_roles"]["MTAIL"] = {
            "instances": "MTAIL",
            "role": "tail current source",
            "count": 1,
        }

    else:
        assume(
            result,
            "ideal tail current source: infinite output impedance",
        )

    G_out = m1["gm"] + gmb + m1["gds"] + G_load

    Av = m1["gm"] / G_out

    Rout = 1.0 / G_out

    bandwidth = {}
    nodes = _Nodes(kit)

    # The follower's own node is its source, with the bulk when that is
    # tied to it.
    node = "sb" if bulk_to_source else "s"

    if _given(capacitance, "output"):
        output = ("C_out", "f_3db")

        # C_out takes the gate as following the output, so the follower
        # puts there what its node gives with the gate moving too. With
        # the bulk at the rail that is C_ss + C_sg = -(C_sd + C_sb) with
        # the source junction, which is about csb_tot, as C_sd vanishes
        # in saturation, so on a table of totals csb_tot is not an upper
        # estimate and no metric is said to rest on it. With the bulk
        # tied to the source there is no voltage across csb, and the
        # bulk joins the node, so what reaches the held drain is the
        # drain junction (with the bulk row's C_bd, which is about zero
        # in saturation), which a table of totals gives only within
        # cdb_tot.
        own = nodes(
            device,
            m1,
            node,
            ("cdb",) if bulk_to_source else ("csb",),
            output if bulk_to_source else (),
            follows="g",
        )

        C_out = (
            CL
            + own
            + C_out_extra
            + (
                nodes(device, m_tail, "d", ("cdb", "cgd"), output)
                if m_tail is not None else 0.0
            )
        )

        bandwidth = {"C_out": float(C_out)}

    if _given(capacitance, "pole"):
        # The gate does not follow the output exactly, as it carries the
        # input, which it puts onto the output through C_gs, its
        # coupling to the node (-C_sg + cgso, with -C_bg + cgbo when the
        # bulk is tied). KCL at the output then gives
        #
        #     v_out / v_in = (gm + s C_gs) / (G_out + s (C_out + C_gs))
        #
        # where C_out + C_gs is the output with the gate held, so the
        # pole is lower than G_out / (2 pi C_out), and the zero is not
        # far above it for a wide device (C_gs is 263 fF on the 158 um
        # PFET at the interface's defaults, with a C_out of 1211 fF).
        # f_3db is where the magnitude falls 3 dB below its DC value,
        # which it never does when the gain at high frequency,
        # C_gs / (C_out + C_gs), is above Av / sqrt(2).
        C_gs = nodes.coupling(device, m1, node, "g", gate, ("f_3db",))

        radicand = (m1["gm"] * (C_out + C_gs)) ** 2 - 2.0 * (G_out * C_gs) ** 2

        # With little load, the gain at high frequency is only just below
        # Av / sqrt(2), so the crossing falls far out on the flat part of
        # the response, where a few per cent of error in gm or in a
        # capacitance moves it a long way, and it can lie above the
        # device's ft (7.06 GHz on the NFET at the interface's defaults
        # with no C_L, where ft is 0.94 GHz, and ngspice gives 7.06 GHz
        # as well for copies of the characterised device, but 8.83 GHz for
        # the device drawn as one transistor, whose gm is about 3 % above
        # the table's).
        # The table's quasi-static capacitances are no longer a model of
        # the device there, so we leave such an f_3db out. The ft is that
        # of cgg_tot when the table can give it, else of the intrinsic
        # cgg.
        ft = m1.get("ft", m1.get("ft_est"))

        f_3db = (
            m1["gm"] * G_out / (TWO_PI * np.sqrt(radicand))
            if radicand > 0.0 else None
        )

        if f_3db is not None and ft is not None and f_3db > ft:
            warn(
                result,
                f"f_3db is left out, as it would lie at {_hertz(f_3db)}, "
                f"above the follower's f_T of {_hertz(ft)}, where the "
                f"quasi-static model of its capacitances does not hold",
            )

        elif f_3db is not None:
            bandwidth["f_3db"] = float(f_3db)

        else:
            warn(
                result,
                "f_3db is left out, as the gate-source capacitance "
                "carries so much of the input onto the output that the "
                "gain never falls 3 dB below its DC value",
            )

    # With the bulk tied to the source there is no body effect to leave
    # out, so only the device's own gmb/gm is missing then.
    body = has_gmb or bulk_to_source

    if bulk_to_source and not has_gmb:
        warn(
            result,
            f"gmb_gm is left out, as {_table_name(m1)} carries no gmb",
        )

    result.update(
        {
            "Av": float(Av),
            "Av_db": float(20.0 * np.log10(Av)),
            "Rout": float(Rout),
            "G_out": float(G_out),
            "gm": float(m1["gm"]),
            **({"gmb": float(gmb)} if body else {}),
            "gds": float(m1["gds"]),
            **({"gmb_gm": float(m1["gmb_gm"])} if has_gmb else {}),
            **(
                {
                    "body_effect_loss": float(
                        gmb / (m1["gm"] + gmb) if gmb else 0.0
                    ),
                }
                if body else {}
            ),
            **bandwidth,
            "V_shift": float(m1["VGS"]),
            # The source is the output node, and it sits VSB above the
            # rail (also with a tied bulk, which only takes the body bias
            # away), with the input one VGS higher.
            "V_out_dc": float(_node(kit, device, level)),
            "V_in_dc": float(_node(kit, device, level + m1["VGS"])),
            "V_drain": float(_node(kit, device, level + VDS)),
            "VGS": float(m1["VGS"]),
            "VDS": float(VDS),
            "ID": float(ID),
            "power": float(kit.supply * ID),
            "W": float(m1["W"]),
            "L": float(L),
            "area": float(m1["W"] * L),
            "vn_in": float(
                np.sqrt(
                    thermal_noise_density(
                        kit,
                        device=device,
                        gm=m1["gm"],
                    )
                )
            ),
        }
    )

    check_saturation(result, m1, VDS, "M1")

    # An f_3db that the zero left out is not named in the notes.
    _note_capacitance_source(
        result,
        kit,
        capacitance,
        ("C_out", "f_3db")
        if "f_3db" in bandwidth or not _given(capacitance, "pole")
        else ("C_out",),
    )

    nodes.note(result, ("C_out", "f_3db"))

    if "f_3db" in bandwidth:
        assume(
            result,
            "output pole and gate-source zero:  V_out / V_in = "
            "(g_m + s\u00b7C_gs) / (1/R_out + s\u00b7(C_out + C_gs)),  "
            "where C_out takes the gate as following the output and "
            "C_gs carries the input onto it",
        )

    return result


# ----------------------------------------------------------------------
# Differential pair
# ----------------------------------------------------------------------

def differential_pair(
    kit,
    *,
    device="n",
    ID_tail,
    gm_id,
    L,
    VDS,
    VSB=0.0,
    use_valid=False,
):
    """
    A source-coupled pair, reported per branch.

    Gm is the differential transconductance into a
    differential-to-single-ended load, which equals one device's gm.
    The load is not included here, so ota_5t() should be used for a
    complete stage.
    """

    lut = kit.device(device)

    result = new_result("differential_pair")

    ID_branch = 0.5 * ID_tail

    m1 = lut.size(
        ID=ID_branch,
        gm_id=gm_id,
        L=L,
        VDS=VDS,
        VSB=VSB,
        use_valid=use_valid,
    )

    result["devices"] = {"M1": m1}

    # Both halves are identical by construction, so one sizing covers
    # the pair, and the reported area counts both.
    _roles(result, {"M1": ("M1, M2", "matched pair", 2)})

    mismatch = _mismatch(
        result,
        {
            "sigma_offset": lambda: np.sqrt(2.0) * sigma_vth(
                kit, device=device, W=m1["W"], L=L
            ),
        },
    )

    result.update(
        {
            "ID_tail": float(ID_tail),
            "ID_branch": float(ID_branch),
            "Gm": float(m1["gm"]),
            "gm": float(m1["gm"]),
            "gds": float(m1["gds"]),
            "gm_gds": float(m1["gm_gds"]),
            "W": float(m1["W"]),
            "L": float(L),
            "vstar": float(m1["vstar"]),
            "V_gs": float(m1["VGS"]),
            "V_diff_linear": float(np.sqrt(2.0) * m1["vstar"]),
            **mismatch,
            "vn_in": float(
                np.sqrt(
                    2.0
                    * thermal_noise_density(
                        kit,
                        device=device,
                        gm=m1["gm"],
                    )
                )
            ),
            "power": float(kit.supply * ID_tail),
            "area": float(2.0 * m1["W"] * L),
        }
    )

    check_saturation(result, m1, VDS, "M1")

    assume(
        result,
        "ideal tail current source and no load: Gm is the pair's "
        "differential transconductance only",
    )

    assume(
        result,
        "V_diff,lin = \u221a2 \u00b7 V* is the square-law linear-range "
        "estimate, optimistic in weak inversion",
    )

    if mismatch:
        _mismatch_note(result, kit, device)

    return result


# ----------------------------------------------------------------------
# Cascode
# ----------------------------------------------------------------------

def cascode_stage(
    kit,
    *,
    device="n",
    ID,
    gm_id_in,
    L_in,
    gm_id_cas,
    L_cas,
    VDS_in,
    VDS_cas,
    VSB_in=0.0,
    VSB_cas=None,
    CL=0.0,
    C_x_extra=0.0,
    use_valid=False,
):
    """
    A cascoded transconductor.

    The cascode device's source is the input device's drain, so with
    the bulk tied to the rail the cascode is body-biased by exactly
    VDS_in, which is computed automatically here, as it is the detail
    that hand calculations most often drop.
    """

    lut = kit.device(device)

    result = new_result("cascode_stage")

    if VSB_cas is None:
        VSB_cas = VDS_in

    if VSB_cas > lut.VSB[-1]:
        warn(
            result,
            f"the cascode source sits at {VSB_cas:.3f} V, above the "
            f"characterised VSB ceiling of {lut.VSB[-1]:.3f} V, so "
            f"its body effect is held constant above the ceiling",
        )

        assume(
            result,
            "cascode body effect extrapolated: VSB clipped to the "
            "LUT ceiling",
        )

        VSB_cas = lut.VSB[-1]

    m_in = lut.size(
        ID=ID,
        gm_id=gm_id_in,
        L=L_in,
        VDS=VDS_in,
        VSB=VSB_in,
        use_valid=use_valid,
    )

    m_cas = lut.size(
        ID=ID,
        gm_id=gm_id_cas,
        L=L_cas,
        VDS=VDS_cas,
        VSB=VSB_cas,
        use_valid=use_valid,
    )

    result["devices"] = {"M1": m_in, "M2": m_cas}

    _roles(
        result,
        {
            "M1": ("M1", "input transconductor", 1),
            "M2": ("M2", "cascode", 1),
        },
    )

    ro_in = m_in["ro"]
    ro_cas = m_cas["ro"]

    has_gmb = "gmb_gm" in m_cas

    # The middle node carries the input device's drain, whose gate is
    # held by the input, and the cascode's source, whose gate is held by
    # its bias, and the output carries the cascode's drain, with C_L.
    # The pairs are the terminal totals that a table without the matrix
    # gives in their place. The output node is there only with a load.
    # The kit's cgdo stands in for the input device's overlap at the
    # middle node, but not for the cascode's cgso or the two junctions,
    # which are most of that node, so an intrinsic table still calls C_x
    # and f_p2 optimistic with the kit's cgdo set.
    groups = {
        "node": (
            ("C_x", "f_p2"), [(device, ("cgs", "cdb", "csb", "cgd"), True)],
        ),
    }

    if CL > 0:
        groups["output"] = (
            ("C_out", "f_3db"), [(device, ("cdb", "cgd"), True)],
        )

    capacitance = _capacitance_groups(kit, groups)

    complete = _given(capacitance, "node")
    loaded = CL > 0 and _given(capacitance, "output")

    # The body effect raises the cascode's effective transconductance,
    # so leaving it out makes the cascode look worse than it is.
    # Av_ideal_load is negative, so it is its magnitude that falls.
    low = ["gain_boost", "Rout", "|Av_ideal_load|"] + (
        ["f_p2"] if complete else []
    )

    gmb_cas = _gmb(
        result,
        m_cas,
        "the cascode's",
        f"{_spoken_list(low)} come out low"
        + (" and f_3db high" if loaded else "")
        + ", and gmb_cas is not given",
    )

    gain_boost = (m_cas["gm"] + gmb_cas) * ro_cas

    Rout = ro_in * (1.0 + gain_boost) + ro_cas

    node = {}
    nodes = _Nodes(kit)

    if complete:
        C_x = (
            nodes(device, m_in, "d", ("cdb", "cgd"), ("C_x", "f_p2"))
            + nodes(device, m_cas, "s", ("cgs", "csb"), ("C_x", "f_p2"))
            + C_x_extra
        )

        node = {
            "C_x": float(C_x),
            "f_p2": float(
                (m_cas["gm"] + gmb_cas) / (TWO_PI * C_x)
            ),
        }

    v_stack = m_in["vstar"] + m_cas["vstar"]

    cascode_limits = _compliance_limits(kit, device, v_stack)

    result.update(
        {
            "Gm": float(m_in["gm"]),
            "Rout": float(Rout),
            "gain_boost": float(gain_boost),
            "Av_ideal_load": float(-m_in["gm"] * Rout),
            "Av_db": float(
                20.0 * np.log10(m_in["gm"] * Rout)
            ),
            "ro_in": float(ro_in),
            "ro_cas": float(ro_cas),
            "gm_in": float(m_in["gm"]),
            "gm_cas": float(m_cas["gm"]),
            **({"gmb_cas": float(gmb_cas)} if has_gmb else {}),
            "V_stack": float(v_stack),
            "V_out_min": float(cascode_limits[0]),
            "V_out_max": float(cascode_limits[1]),
            "V_bias_cas": float(
                _node(kit, device, VDS_in + m_cas["VGS"])
            ),
            "VSB_cas": float(VSB_cas),
            **node,
            "ID": float(ID),
            "power": float(kit.supply * ID),
            "W_in": float(m_in["W"]),
            "W_cas": float(m_cas["W"]),
            "L_in": float(L_in),
            "L_cas": float(L_cas),
            "area": float(
                m_in["W"] * L_in + m_cas["W"] * L_cas
            ),
        }
    )

    if CL > 0:
        result["CL"] = float(CL)

    if loaded:
        C_out = CL + nodes(
            device, m_cas, "d", ("cdb", "cgd"), ("C_out", "f_3db"),
        )

        result["C_out"] = float(C_out)
        result["f_3db"] = float(
            1.0 / (TWO_PI * Rout * C_out)
        )

    check_saturation(result, m_in, VDS_in, "M1")
    check_saturation(result, m_cas, VDS_cas, "M2")

    assume(
        result,
        "Av_ideal_load assumes an infinite-impedance load, so include "
        "the real load's gds separately",
    )

    _note_capacitance_source(
        result, kit, capacitance, ("C_x", "f_p2", "C_out", "f_3db"),
    )

    nodes.note(result, ("C_x", "f_p2", "C_out", "f_3db"))

    return result


# ----------------------------------------------------------------------
# Five-transistor OTA
# ----------------------------------------------------------------------

def ota_5t(
    kit,
    *,
    input_device="n",
    ID_tail,
    CL,
    gm_id_in,
    L_in,
    gm_id_load,
    L_load,
    gm_id_tail,
    L_tail,
    V_tail=None,
    VSB_in=None,
    C_out_extra=0.0,
    use_valid=False,
):
    """
    A five-transistor OTA: differential pair, mirror load, tail source.

    Bias resolution order, which is the design content of this block:

      1. the diode-connected load's drop is solved with diode_bias()
      2. V_out_dc follows from that drop below the load rail
      3. the tail device is sized at the chosen V_tail
      4. the input pair's VDS is V_out_dc - V_tail
      5. the load pair is sized at the diode drop

    There is no circular dependency, as V_tail is a free design choice
    and the input common mode V_icm is reported rather than required.
    """

    result = new_result("ota_5t")

    in_lut = kit.device(input_device)
    load_lut = kit.complement(input_device)

    load_device = "p" if kit._normalise(input_device) == "n" else "n"

    reference, sign = kit.rail(input_device)
    rail_load = _opposite_rail(kit, input_device)

    ID_branch = 0.5 * ID_tail

    # 1. diode-connected load drop
    v_drop_load = diode_bias(
        load_lut,
        gm_id=gm_id_load,
        L=L_load,
        use_valid=use_valid,
    )

    # 2. output DC node
    V_out_dc = rail_load - sign * v_drop_load

    # 3. tail
    if V_tail is None:
        V_tail = 2.0 / gm_id_tail + 0.05

    if V_tail < in_lut.VDS[0] or V_tail > in_lut.VDS[-1]:
        raise ValueError(
            f"V_tail={V_tail:g} V is outside the characterised VDS "
            f"range [{in_lut.VDS[0]:g}, {in_lut.VDS[-1]:g}] V, so the "
            f"tail device cannot be sized. The tail only needs about "
            f"V* = {2.0 / gm_id_tail:.3f} V of headroom."
        )

    m5 = in_lut.size(
        ID=ID_tail,
        gm_id=gm_id_tail,
        L=L_tail,
        VDS=V_tail,
        use_valid=use_valid,
    )

    # 4. input pair
    VDS_in = sign * (V_out_dc - reference) - V_tail

    if VDS_in <= 0:
        raise ValueError(
            f"V_tail={V_tail:g} V leaves the input pair at "
            f"VDS={VDS_in:g} V. Lower V_tail or reduce the load's "
            f"diode drop by lowering gm_id_load."
        )

    # The pair's source is the tail node, V_tail above the rail, and
    # its bulk is at the rail, which is a body bias of V_tail, and
    # ignoring it moves VGS by over a tenth of a volt on this device.
    # For a pair in its own well we pass VSB_in=0 explicitly.
    VSB_in = _pair_body_bias(result, in_lut, V_tail, VSB_in, "input pair")

    m1 = in_lut.size(
        ID=ID_branch,
        gm_id=gm_id_in,
        L=L_in,
        VDS=VDS_in,
        VSB=VSB_in,
        use_valid=use_valid,
    )

    # 5. load pair
    m3 = load_lut.size(
        ID=ID_branch,
        gm_id=gm_id_load,
        L=L_load,
        VDS=v_drop_load,
        use_valid=use_valid,
    )

    result["devices"] = {"M1": m1, "M3": m3, "M5": m5}

    # M2 and M4 are the matched partners of M1 and M3, and only one of
    # each pair is sized as they are identical by construction, with
    # the reported area counting both.
    _roles(
        result,
        {
            "M1": ("M1, M2", "input pair, matched", 2),
            "M3": ("M3, M4", "mirror load, matched", 2),
            "M5": ("M5", "tail current source", 1),
        },
    )

    # ------------------------------------------------------------------
    # Small signal
    # ------------------------------------------------------------------

    Gm = m1["gm"]

    G_out = m1["gds"] + m3["gds"]
    Rout = 1.0 / G_out

    # The ratio form, which equals Gm*Rout as both devices carry
    # ID_branch.
    Av = gm_id_in / (m1["gds_id"] + m3["gds_id"])

    # The output node reads the drains of the pair and the load, and
    # the mirror node the load's gate as well, so a table without the
    # load's cgs costs only the mirror pole and the phase margin. The
    # kit's cgdo stands in for both tables' overlap wherever it applies,
    # so every group carries the stand-in flag. The pairs are the
    # terminal totals that a table without the matrix gives in place of
    # the nodes that design.node_capacitance() gives.
    output_needs = [
        (input_device, ("cgd", "cdb"), True),
        (load_device, ("cgd", "cdb"), True),
    ]

    mirror_needs = [
        (input_device, ("cdb", "cgd"), True),
        (load_device, ("cdb", "cgs", "cgd", "cgb"), True),
    ]

    capacitance = _capacitance_groups(
        kit,
        {
            "output": (("C_out", "GBW", "f_3db", "SR"), output_needs),
            "mirror": (("C_mirror", "f_p_mirror"), mirror_needs),
            "margin": (
                ("PM_est",),
                [
                    (input_device, ("cgd", "cdb"), True),
                    (load_device, ("cgd", "cdb", "cgs", "cgb"), True),
                ],
            ),
        },
    )

    bandwidth = {}
    nodes = _Nodes(kit)

    if _given(capacitance, "output"):
        output = ("C_out", "GBW", "f_3db", "SR", "PM_est")

        # The output carries the drains of M2 and M4, whose gates are
        # held for this node, by the input and by the mirror node, as
        # M2 and M4 are M1 and M3 at the same bias.
        C_out = (
            CL
            + nodes(input_device, m1, "d", ("cdb", "cgd"), output)
            + nodes(load_device, m3, "d", ("cdb", "cgd"), output)
            + C_out_extra
        )

        GBW = Gm / (TWO_PI * C_out)

        bandwidth.update(
            {
                "C_out": float(C_out),
                "GBW": float(GBW),
                "f_3db": float(GBW / Av),
            }
        )

    if _given(capacitance, "mirror"):
        mirror = ("C_mirror", "f_p_mirror", "PM_est")

        # Mirror pole at the diode-connected node, which carries the
        # diode M3, the gate of M4 and the drain of M1. Near the mirror
        # pole C_L holds the output down, so M4's drain is taken as held
        # and its gate-drain capacitance is not Miller-multiplied. On a
        # table of totals, M4's gate is then cgg_tot, which is its whole
        # gate row, and the diode and M1's drain take the same totals as
        # in common_source(), each of which bounds its node from above.
        C_mirror = (
            nodes(load_device, m3, "gd", ("cgs", "cdb", "cgb"), mirror)
            + nodes(load_device, m3, "g", ("cgs", "cgd", "cgb"), mirror)
            + nodes(input_device, m1, "d", ("cdb", "cgd"), mirror)
        )

        # M3 is a diode with its source and bulk on the rail, so its gmb
        # carries no current and the node sees gm3 alone.
        f_p_mirror = m3["gm"] / (TWO_PI * C_mirror)

        bandwidth.update(
            {
                "C_mirror": float(C_mirror),
                "f_p_mirror": float(f_p_mirror),
            }
        )

    if _given(capacitance, "margin"):
        PM_est = 90.0 - np.degrees(
            np.arctan(GBW / f_p_mirror)
        )

        bandwidth["PM_est"] = float(PM_est)

    if "C_out" in bandwidth:
        bandwidth["SR"] = float(ID_tail / C_out)

    # ------------------------------------------------------------------
    # Headroom and ranges, as source-referenced magnitudes
    # ------------------------------------------------------------------

    V_out_min, V_out_max = _sorted_limits(
        _node(kit, input_device, V_tail + m1["vstar"]),
        rail_load - sign * m3["vstar"],
    )

    # The pair leaves saturation when its drain falls below VG - VTH.
    tail_limit = _node(kit, input_device, m5["vstar"] + m1["VGS"])

    if "vth" in m1:
        ICMR_min, ICMR_max = _sorted_limits(
            tail_limit,
            V_out_dc + sign * m1["vth"],
        )

        icmr = {
            "ICMR_min": float(ICMR_min),
            "ICMR_max": float(ICMR_max),
            "ICMR": float(abs(ICMR_max - ICMR_min)),
        }

    else:
        # Without the threshold we keep only the limit the tail sets,
        # which is the lower one for an n-type pair and the upper one
        # for a p-type pair.
        kept, lost = (
            ("ICMR_min", "ICMR_max") if sign > 0
            else ("ICMR_max", "ICMR_min")
        )

        icmr = {kept: float(tail_limit)}

        warn(
            result,
            f"{lost} and ICMR are left out, as {_table_name(m1)} "
            f"carries no vth",
        )

    def sigma_offset():
        s_vth_in = sigma_vth(kit, device=input_device, W=m1["W"], L=L_in)
        s_vth_load = sigma_vth(kit, device=load_device, W=m3["W"], L=L_load)

        return np.sqrt(
            2.0 * s_vth_in ** 2
            + 2.0 * (m3["gm"] / m1["gm"]) ** 2 * s_vth_load ** 2
        )

    mismatch = _mismatch(result, {"sigma_offset": sigma_offset})

    gamma_in = kit.constants(input_device)["gamma"]
    gamma_load = kit.constants(load_device)["gamma"]

    vn_in = np.sqrt(
        2.0
        * thermal_noise_density(
            kit,
            device=input_device,
            gm=m1["gm"],
        )
        * (1.0 + (gamma_load * m3["gm"]) / (gamma_in * m1["gm"]))
    )

    result.update(
        {
            "Gm": float(Gm),
            "gds_in": float(m1["gds"]),
            "gds_load": float(m3["gds"]),
            "G_out": float(G_out),
            "Rout": float(Rout),
            "Av": float(Av),
            "Av_db": float(20.0 * np.log10(Av)),
            **bandwidth,
            "V_out_dc": float(V_out_dc),
            "V_out_min": float(V_out_min),
            "V_out_max": float(V_out_max),
            "output_swing": float(abs(V_out_max - V_out_min)),
            "V_tail": float(V_tail),
            "V_icm": float(_node(kit, input_device, V_tail + m1["VGS"])),
            **icmr,
            "V_bias_tail": float(_node(kit, input_device, m5["VGS"])),
            "V_drop_load": float(v_drop_load),
            "VDS_in": float(VDS_in),
            "ID_tail": float(ID_tail),
            "ID_branch": float(ID_branch),
            "power": float(kit.supply * ID_tail),
            "W_in": float(m1["W"]),
            "W_load": float(m3["W"]),
            "W_tail": float(m5["W"]),
            "L_in": float(L_in),
            "L_load": float(L_load),
            "L_tail": float(L_tail),
            "area": float(
                2.0 * m1["W"] * L_in
                + 2.0 * m3["W"] * L_load
                + m5["W"] * L_tail
            ),
            "vn_in": float(vn_in),
            **mismatch,
            **_ft_in(result, m1),
        }
    )

    check_saturation(result, m1, VDS_in, "M1")
    check_saturation(result, m5, V_tail, "M5")

    if "PM_est" in bandwidth and PM_est < 45.0:
        warn(
            result,
            f"estimated phase margin is {PM_est:.1f} deg, so increase "
            f"CL, lower GBW, or shrink the load devices",
        )

    assume(
        result,
        "both load devices are evaluated at the diode drop, exact "
        "only at the balanced zero-input operating point",
    )

    if "PM_est" in bandwidth:
        assume(
            result,
            "PM_est includes the mirror pole only: no RHP zero, no "
            "tail-node pole, no load-network zero",
        )

    if "vth" in m1:
        assume(
            result,
            "ICMR_max uses the square-law saturation boundary  "
            "V_D \u2265 V_G \u2212 V_TH,  with the LUT's bias-dependent V_TH",
        )

    _note_capacitance_source(
        result,
        kit,
        capacitance,
        ("C_out", "GBW", "f_3db", "SR", "C_mirror", "f_p_mirror", "PM_est"),
        either=("PM_est",),
    )

    nodes.note(
        result,
        ("C_out", "GBW", "f_3db", "SR", "C_mirror", "f_p_mirror", "PM_est"),
    )

    if "C_out" in bandwidth:
        _single_pole_note(result)

    if mismatch:
        _mismatch_note(result, kit, input_device, load_device)

    return result


# ----------------------------------------------------------------------
# Telescopic OTA
# ----------------------------------------------------------------------

def telescopic_ota(
    kit,
    *,
    input_device="n",
    ID_tail,
    CL,
    gm_id_in,
    L_in,
    gm_id_cas,
    L_cas,
    gm_id_load,
    L_load,
    gm_id_load_cas,
    L_load_cas,
    gm_id_tail,
    L_tail,
    V_tail=None,
    VSB_in=None,
    C_out_extra=0.0,
    use_valid=False,
):
    """
    A telescopic-cascode OTA.

    Both the input branch and the load branch are cascoded, so the
    output resistance is the parallel combination of two boosted
    stacks, which gives more gain at the cost of output swing, as five
    V* terms stack between the rails.

    The DC bias here is laid out by allocating each device its own V*
    of headroom plus a small margin, rather than by solving a diode
    connection, because a telescopic stack has no diode-connected node
    in the signal path.
    """

    result = new_result("telescopic_ota")

    in_lut = kit.device(input_device)
    load_lut = kit.complement(input_device)

    load_device = "p" if kit._normalise(input_device) == "n" else "n"

    reference, sign = kit.rail(input_device)

    ID_branch = 0.5 * ID_tail

    if V_tail is None:
        V_tail = 2.0 / gm_id_tail + 0.05

    margin = 0.05

    def allocate(gm_id_target, lut, name):
        """
        Give a device V* plus a margin, but never less VDS than the
        LUT actually characterises.

        At high gm/ID the V* allocation can fall below the deck's
        lowest simulated VDS, and sizing there would extrapolate off
        the end of the table rather than interpolate within it.
        """

        allocated = 2.0 / gm_id_target + margin

        floor = lut.VDS[0]

        if allocated < floor:
            warn(
                result,
                f"{name} was allocated {allocated:.3f} V of headroom "
                f"but the LUT starts at VDS = {floor:.3f} V, so the "
                f"floor is used and its gds is taken at more headroom "
                f"than the stack budget assumes",
            )

            return floor

        return allocated

    # Headroom allocation, as source-referenced magnitudes from the
    # input-device rail upward.
    VDS_in = allocate(gm_id_in, in_lut, "input device")
    VDS_cas = allocate(gm_id_cas, in_lut, "input cascode")
    VDS_load_cas = allocate(gm_id_load_cas, load_lut, "load cascode")
    VDS_load = allocate(gm_id_load, load_lut, "load device")

    stack = (
        V_tail
        + VDS_in
        + VDS_cas
        + VDS_load_cas
        + VDS_load
    )

    if stack > kit.supply:
        raise ValueError(
            f"The requested stack needs {stack:.3f} V of headroom but "
            f"the supply is only {kit.supply:.3f} V. Lower the gm/ID "
            f"targets, or use ota_5t()."
        )

    m_tail = in_lut.size(
        ID=ID_tail,
        gm_id=gm_id_tail,
        L=L_tail,
        VDS=V_tail,
        use_valid=use_valid,
    )

    VSB_in = _pair_body_bias(result, in_lut, V_tail, VSB_in, "input pair")

    m_in = in_lut.size(
        ID=ID_branch,
        gm_id=gm_id_in,
        L=L_in,
        VDS=VDS_in,
        VSB=VSB_in,
        use_valid=use_valid,
    )

    # The cascode's source is the input device's drain.
    VSB_cas = min(V_tail + VDS_in, in_lut.VSB[-1])

    if V_tail + VDS_in > in_lut.VSB[-1]:
        warn(
            result,
            f"the input cascode source sits at "
            f"{V_tail + VDS_in:.3f} V, above the characterised VSB "
            f"ceiling of {in_lut.VSB[-1]:.3f} V, so its body effect is "
            f"held constant above the ceiling",
        )

    m_cas = in_lut.size(
        ID=ID_branch,
        gm_id=gm_id_cas,
        L=L_cas,
        VDS=VDS_cas,
        VSB=VSB_cas,
        use_valid=use_valid,
    )

    m_load = load_lut.size(
        ID=ID_branch,
        gm_id=gm_id_load,
        L=L_load,
        VDS=VDS_load,
        use_valid=use_valid,
    )

    # The load cascode's source is the load device's drain.
    VSB_load_cas = min(VDS_load, load_lut.VSB[-1])

    if VDS_load > load_lut.VSB[-1]:
        warn(
            result,
            f"the load cascode source sits {VDS_load:.3f} V from its "
            f"rail, above the characterised VSB ceiling of "
            f"{load_lut.VSB[-1]:.3f} V, so its body effect is held "
            f"constant above the ceiling",
        )

    m_load_cas = load_lut.size(
        ID=ID_branch,
        gm_id=gm_id_load_cas,
        L=L_load_cas,
        VDS=VDS_load_cas,
        VSB=VSB_load_cas,
        use_valid=use_valid,
    )

    result["devices"] = {
        "M1": m_in,
        "M2": m_cas,
        "M3": m_load_cas,
        "M4": m_load,
        "M5": m_tail,
    }

    # Every branch device is half of a matched pair and only the tail
    # is single, with the reported area counting both halves of each.
    _roles(
        result,
        {
            "M1": ("M1, M1'", "input pair, matched", 2),
            "M2": ("M2, M2'", "input cascodes, matched", 2),
            "M3": ("M3, M3'", "load cascodes, matched", 2),
            "M4": ("M4, M4'", "load pair, matched", 2),
            "M5": ("M5", "tail current source", 1),
        },
    )

    # ------------------------------------------------------------------
    # Two boosted stacks in parallel
    # ------------------------------------------------------------------

    capacitance = _capacitance_groups(
        kit,
        {
            "output": (
                ("C_out", "GBW", "f_3db", "SR"),
                [
                    (input_device, ("cdb", "cgd"), True),
                    (load_device, ("cdb", "cgd"), True),
                ],
            ),
        },
    )

    complete = _given(capacitance, "output")

    # The body effect raises each cascode's effective transconductance,
    # so leaving it out makes the stacks look worse than they are.
    high = " and f_3db high" if complete else ""

    gmb_cas = _gmb(
        result,
        m_cas,
        "the input cascode's",
        f"R_down, Rout and Av come out low{high}",
    )

    gmb_load_cas = _gmb(
        result,
        m_load_cas,
        "the load cascode's",
        f"R_up, Rout and Av come out low{high}",
    )

    R_down = (
        m_in["ro"]
        * (1.0 + (m_cas["gm"] + gmb_cas) * m_cas["ro"])
        + m_cas["ro"]
    )

    R_up = (
        m_load["ro"]
        * (
            1.0
            + (m_load_cas["gm"] + gmb_load_cas)
            * m_load_cas["ro"]
        )
        + m_load_cas["ro"]
    )

    Rout = 1.0 / (1.0 / R_down + 1.0 / R_up)

    Gm = m_in["gm"]
    Av = Gm * Rout

    bandwidth = {}
    nodes = _Nodes(kit)

    if complete:
        output = ("C_out", "GBW", "f_3db", "SR")

        # The output carries the drains of the two cascodes, whose gates
        # are held by their bias.
        C_out = (
            CL
            + nodes(input_device, m_cas, "d", ("cdb", "cgd"), output)
            + nodes(load_device, m_load_cas, "d", ("cdb", "cgd"), output)
            + C_out_extra
        )

        GBW = Gm / (TWO_PI * C_out)

        bandwidth = {
            "C_out": float(C_out),
            "GBW": float(GBW),
            "f_3db": float(GBW / Av),
            "SR": float(ID_tail / C_out),
        }

    V_out_min, V_out_max = _sorted_limits(
        _node(
            kit,
            input_device,
            V_tail + m_in["vstar"] + m_cas["vstar"],
        ),
        _node(
            kit,
            input_device,
            kit.supply - m_load["vstar"] - m_load_cas["vstar"],
        ),
    )

    gamma_in = kit.constants(input_device)["gamma"]
    gamma_load = kit.constants(load_device)["gamma"]

    # The load pair's channel noise, 4kT gamma gm_load at each output,
    # refers to the input as gamma_load gm_load / (gamma_in gm_in) of the
    # input pair's own noise, as the mirror's does in ota_5t(). The
    # cascodes' noise hardly reaches the output, as each is degenerated
    # by the output resistance of the device below it, and the tail's is
    # common mode.
    vn_in = np.sqrt(
        2.0
        * thermal_noise_density(
            kit,
            device=input_device,
            gm=m_in["gm"],
        )
        * (1.0 + (gamma_load * m_load["gm"]) / (gamma_in * m_in["gm"]))
    )

    result.update(
        {
            "Gm": float(Gm),
            "R_down": float(R_down),
            "R_up": float(R_up),
            "Rout": float(Rout),
            "Av": float(Av),
            "Av_db": float(20.0 * np.log10(Av)),
            **bandwidth,
            "V_tail": float(V_tail),
            "V_stack_required": float(stack),
            "V_headroom_spare": float(kit.supply - stack),
            "V_out_min": float(V_out_min),
            "V_out_max": float(V_out_max),
            "output_swing": float(abs(V_out_max - V_out_min)),
            "V_icm": float(
                _node(kit, input_device, V_tail + m_in["VGS"])
            ),
            "V_bias_cas": float(
                _node(
                    kit,
                    input_device,
                    V_tail + VDS_in + m_cas["VGS"],
                )
            ),
            "ID_tail": float(ID_tail),
            "ID_branch": float(ID_branch),
            "power": float(kit.supply * ID_tail),
            "W_in": float(m_in["W"]),
            "W_cas": float(m_cas["W"]),
            "W_load": float(m_load["W"]),
            "W_load_cas": float(m_load_cas["W"]),
            "W_tail": float(m_tail["W"]),
            "area": float(
                2.0 * m_in["W"] * L_in
                + 2.0 * m_cas["W"] * L_cas
                + 2.0 * m_load["W"] * L_load
                + 2.0 * m_load_cas["W"] * L_load_cas
                + m_tail["W"] * L_tail
            ),
            "vn_in": float(vn_in),
            **_ft_in(result, m_in),
        }
    )

    assume(
        result,
        "headroom is allocated as V* plus 50 mV per device rather "
        "than solved from a diode connection",
    )

    assume(
        result,
        "vn_in counts the input pair and the load pair, and leaves out "
        "the cascodes, whose noise their degeneration keeps from the "
        "output, and the tail, whose noise is common mode",
    )

    _note_capacitance_source(
        result, kit, capacitance, ("C_out", "GBW", "f_3db", "SR"),
    )

    nodes.note(result, ("C_out", "GBW", "f_3db", "SR"))

    if bandwidth:
        _single_pole_note(result)

    return result
