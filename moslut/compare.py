"""
NFET versus PFET comparison.

Complementary devices are almost never interchangeable: at the same
current and the same inversion level they have the same gm by
construction, and differ in width, capacitance, speed and intrinsic
gain. These helpers put both devices on one axis so the trade is
visible rather than inferred.
"""

import numpy as np

from .lut import _spoken_list


DEFAULT_QUANTITIES = (
    "id_w",
    "gm_gds",
    "VGS",
    "vstar",
    "cgg_w",
    "ft_est",
    "gmb_gm",
    "gds_id",
)

# An operating point carries the bias as well as the table's quantities,
# and every table gives these.
_BIAS_KEYS = frozenset({"L", "VSB", "VDS", "VGS"})


def _defaults(kit):
    """
    The default quantities that both tables can give, so that a reduced
    table gives a shorter comparison rather than failing on cgg_w, and
    the warnings that say which were left out and which array of which
    table they needed.
    """

    luts = [kit.device(name) for name in ("nfet", "pfet")]

    chosen = []
    reasons = {}

    for quantity in DEFAULT_QUANTITIES:
        lacking = [
            lut for lut in luts
            if quantity not in _BIAS_KEYS and not lut.has(quantity)
        ]

        if not lacking:
            chosen.append(quantity)
            continue

        missing = []

        for lut in lacking:
            missing += [
                array for array in lut.missing_for(quantity)
                if array not in missing
            ]

        key = (tuple(lut.label for lut in lacking), tuple(missing))
        reasons.setdefault(key, []).append(quantity)

    warnings = []

    for (labels, missing), names in reasons.items():
        tables = (
            f"the {labels[0]} table does not"
            if len(labels) == 1
            else f"the {_spoken_list(labels)} tables do not"
        )

        warnings.append(
            f"{_spoken_list(names)} {'is' if len(names) == 1 else 'are'} "
            f"left out, as {tables} carry {_spoken_list(missing)}."
        )

    return tuple(chosen), warnings


def _require(kit, quantities):
    """
    Raise MissingQuantity for a quantity that was asked for by name and
    that either table can't give, before anything is solved, and
    ValueError for a name that is no quantity at all. A name in the
    wrong case is refused with its right spelling, as in the interface,
    because the operating points are read by their exact names.
    """

    for name in ("nfet", "pfet"):
        lut = kit.device(name)
        available = list(lut.available_quantities) + sorted(_BIAS_KEYS)
        lowered = {}

        for known in available:
            lowered.setdefault(known.lower(), known)

        for quantity in quantities:
            if quantity in available:
                continue

            if lut.knows(quantity):
                lut.require(quantity)

            if str(quantity).lower() in lowered:
                raise ValueError(
                    f"'{quantity}' is not a quantity. Did you mean "
                    f"'{lowered[str(quantity).lower()]}'?"
                )

            raise ValueError(f"'{quantity}' is not a quantity.")


def _gate_ratios(kit, n, p):
    """
    cgg_ratio and ft_ratio of two sized devices, with a warning in place
    of them when the tables can't give them alike.

    We keep the intrinsic cgg and ft_est when both tables carry cgg, as
    the package always has, and otherwise we take the total gate
    capacitance and ft, which is what a table of totals gives.
    """

    luts = [kit.device(name) for name in ("nfet", "pfet")]

    if all(lut.has("cgg") for lut in luts):
        return {
            "cgg_ratio": float(
                p["cgg_w"] * p["W_eff"] / (n["cgg_w"] * n["W_eff"])
            ),
            "ft_ratio": float(p["ft_est"] / n["ft_est"]),
        }, []

    if all(lut.has("cgg_tot") for lut in luts):
        # size() leaves the capacitances at the characterisation width,
        # so each one is taken per unit width and then to its own sized
        # width, which is what cgg_w * W_eff does above.
        return {
            "cgg_ratio": float(
                p["cgg_tot"] / p["W_char_eff"] * p["W_eff"]
                / (n["cgg_tot"] / n["W_char_eff"] * n["W_eff"])
            ),
            "ft_ratio": float(p["ft"] / n["ft"]),
        }, []

    lacking = [
        lut.label for lut in luts
        if not (lut.has("cgg") or lut.has("cgg_tot"))
    ]

    if len(lacking) == 2:
        reason = (
            f"the {lacking[0]} and {lacking[1]} tables carry neither cgg "
            f"nor cgg_tot"
        )
    elif lacking:
        reason = f"the {lacking[0]} table carries neither cgg nor cgg_tot"
    else:
        reason = (
            "one table carries only the intrinsic cgg and the other only "
            "the total cgg_tot, which are not the same capacitance"
        )

    return {}, [f"cgg_ratio and ft_ratio are left out, as {reason}."]


def compare_by_gmid(
    kit,
    quantity,
    *,
    L,
    VDS,
    VSB=0.0,
    gm_id_min=5.0,
    gm_id_max=25.0,
    points=200,
    use_valid=False,
):
    """
    Sweep one quantity against gm/ID for both devices.

    A quantity that either table can't give raises MissingQuantity
    before the sweep starts.

    Returns
    -------
    dict
        "gm_id"        : the sweep axis, 1/V
        "nfet", "pfet" : the quantity, np.nan where unreachable
        "ratio"        : nfet / pfet
        plus the bias the sweep was taken at
    """

    _require(kit, [quantity])

    gm_id_values = np.linspace(
        gm_id_min,
        gm_id_max,
        points,
    )

    curves = {}

    for name in ("nfet", "pfet"):
        lut = kit.device(name)

        values = []

        for gm_id in gm_id_values:
            # _require() has checked the quantity on both tables, and
            # lookup_by_gmid() reads only what the table carries, so a
            # ValueError here is a gm/ID this length can't reach.
            try:
                op = lut.lookup_by_gmid(
                    gm_id,
                    L=L,
                    VDS=VDS,
                    VSB=VSB,
                    use_valid=use_valid,
                )

            except ValueError:
                values.append(np.nan)
                continue

            values.append(float(op[quantity]))

        curves[name] = np.array(values, dtype=float)

    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = curves["nfet"] / curves["pfet"]

    return {
        "quantity": quantity,
        "gm_id": gm_id_values,
        "nfet": curves["nfet"],
        "pfet": curves["pfet"],
        "ratio": ratio,
        "L": float(L),
        "VDS": float(VDS),
        "VSB": float(VSB),
    }


def compare_at(
    kit,
    *,
    gm_id,
    L,
    VDS,
    VSB=0.0,
    quantities=None,
    use_valid=False,
):
    """
    Both devices at one design point, quantity by quantity.

    By default these are the DEFAULT_QUANTITIES that both tables can
    give, and "warnings" says which of them were left out and which
    array of which table they needed. A quantity named in `quantities`
    that either table can't give raises MissingQuantity.

    Returns
    -------
    dict
        quantity -> {"nfet", "pfet", "ratio"}, plus "_op_nfet" and
        "_op_pfet" holding the full operating points, and "warnings",
        a list of what was left out and why.
    """

    if quantities is None:
        quantities, warnings = _defaults(kit)
    else:
        quantities = tuple(quantities)
        warnings = []
        _require(kit, quantities)

    operating_points = {
        name: kit.device(name).lookup_by_gmid(
            gm_id,
            L=L,
            VDS=VDS,
            VSB=VSB,
            use_valid=use_valid,
        )
        for name in ("nfet", "pfet")
    }

    comparison = {}

    for quantity in quantities:
        n_value = float(operating_points["nfet"][quantity])
        p_value = float(operating_points["pfet"][quantity])

        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = (
                n_value / p_value
                if p_value != 0.0
                else np.nan
            )

        comparison[quantity] = {
            "nfet": n_value,
            "pfet": p_value,
            "ratio": float(ratio),
        }

    comparison["_op_nfet"] = operating_points["nfet"]
    comparison["_op_pfet"] = operating_points["pfet"]
    comparison["warnings"] = warnings

    return comparison


def matched_current(
    kit,
    *,
    ID,
    gm_id,
    L,
    VDS,
    VSB=0.0,
    use_valid=False,
):
    """
    Size both devices for the same current and the same gm/ID.

    Note that gm is then the SAME for the two devices, because
    gm = (gm/ID) * ID and both inputs are fixed. That is the whole
    insight: at matched current and matched inversion level the
    complementary devices differ only in width, capacitance, speed and
    intrinsic gain -- never in transconductance.

    The equality holds to the accuracy of the gm/ID root-find rather
    than bit-for-bit; the measured relative difference is around
    1e-13, and it is reported as "gm_mismatch_rel".

    Returns
    -------
    dict
        "nfet", "pfet"   : the full size() results
        "gm"             : the shared transconductance, S
        "gm_mismatch_rel": solver residual between the two, ~1e-13
        "W_ratio"        : drawn W_pfet / W_nfet
        "W_ratio_eff"    : effective ratio, equals the id_w ratio
        "cgg_ratio", "ft_ratio", "gain_ratio", "area_ratio"
        "warnings"       : what was left out and why

        cgg_ratio and ft_ratio come from the intrinsic cgg when both
        tables carry it, otherwise from cgg_tot and ft, and they are
        left out with a warning when the tables can give neither.
    """

    sized = {
        name: kit.device(name).size(
            ID=ID,
            gm_id=gm_id,
            L=L,
            VDS=VDS,
            VSB=VSB,
            use_valid=use_valid,
        )
        for name in ("nfet", "pfet")
    }

    n = sized["nfet"]
    p = sized["pfet"]

    gate, warnings = _gate_ratios(kit, n, p)

    return {
        "nfet": n,
        "pfet": p,
        "ID": float(abs(ID)),
        "gm_id": float(gm_id),
        "L": float(L),
        # The same for both by construction; see the docstring.
        "gm": float(n["gm"]),
        "gm_mismatch_rel": float(
            abs(n["gm"] - p["gm"]) / n["gm"]
        ),
        "W_ratio": float(p["W"] / n["W"]),
        # Current scales with effective width, and the two devices
        # have opposite width offsets, so the effective ratio is the
        # one that equals the current-density ratio.
        "W_ratio_eff": float(p["W_eff"] / n["W_eff"]),
        **gate,
        "gain_ratio": float(p["gm_gds"] / n["gm_gds"]),
        "area_ratio": float(p["W"] / n["W"]),
        "warnings": warnings,
    }


def complementary_width_ratio(
    kit,
    *,
    gm_id,
    L,
    VDS,
    VSB=0.0,
    use_valid=False,
):
    """
    How much wider the PFET must be for the same current and gm/ID.

    Equals id_w(nfet) / id_w(pfet), which is the number reached for
    constantly when balancing a complementary stage.
    """

    densities = {
        name: kit.device(name).lookup_by_gmid(
            gm_id,
            L=L,
            VDS=VDS,
            VSB=VSB,
            use_valid=use_valid,
        )["id_w"]
        for name in ("nfet", "pfet")
    }

    return float(densities["nfet"] / densities["pfet"])


def compare_table(
    kit,
    *,
    gm_id_values,
    L,
    VDS,
    VSB=0.0,
    quantities=None,
    use_valid=False,
):
    """
    A printable row per gm/ID, each holding both devices and the ratio.

    The quantities are chosen as in compare_at(), and one that was named
    but that either table can't give raises MissingQuantity rather than
    leaving every row out. Each row carries the "warnings" of
    compare_at(), which say which default quantities were left out and
    why.
    """

    if quantities is None:
        quantities, warnings = _defaults(kit)
    else:
        quantities = tuple(quantities)
        warnings = []
        _require(kit, quantities)

    rows = []

    for gm_id in gm_id_values:
        try:
            comparison = compare_at(
                kit,
                gm_id=gm_id,
                L=L,
                VDS=VDS,
                VSB=VSB,
                quantities=quantities,
                use_valid=use_valid,
            )

        # The quantities were checked above, so a ValueError here is a
        # gm/ID that one of the devices can't reach at this bias.
        except ValueError:
            continue

        row = {"gm_id": float(gm_id)}

        for quantity in quantities:
            row[f"{quantity}_n"] = comparison[quantity]["nfet"]
            row[f"{quantity}_p"] = comparison[quantity]["pfet"]
            row[f"{quantity}_ratio"] = comparison[quantity]["ratio"]

        row["warnings"] = list(warnings)

        rows.append(row)

    if not rows:
        raise ValueError(
            f"None of the {len(gm_id_values)} requested gm/ID values "
            f"could be solved for both devices at "
            f"L={L * 1e6:.4f} um, VDS={VDS:.3f} V."
        )

    return rows
