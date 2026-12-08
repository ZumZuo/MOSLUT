"""
Device-level design primitives shared by every circuit block.

This module deals with devices and technology and never with
topologies, and it provides:

    DesignKit          the two LUTs, the supply, and the process
                       constants, from the tables or given
    scale_to_width     convert a size() primitive to the sized width
    cap                a positive lumped capacitance, from a total or
                       from the matrix and its overlap terms
    node_capacitance   what a device puts on one node of a circuit,
                       from the node's own rows of the matrix
    node_coupling      what carries a terminal that moves with a signal
                       onto a node, such as a follower's gate
    diode_bias         self-consistent VGS of a diode-connected device
    sigma_*            Pelgrom mismatch
    thermal_noise_*    input-referred thermal noise
    new_result/warn/   the result convention every block returns
    check_saturation
    print_design
"""

import os
import warnings

import numpy as np
from scipy.optimize import brentq


BOLTZMANN = 1.380649e-23  # J/K

from . import database
from .lut import MOSLUT, MissingQuantity, _spoken_list

# size() has already scaled these to the sized width. The LUT's list is
# the one source of truth, so a key added to it must be refused here
# too, otherwise scale_to_width() would silently apply the width ratio
# twice to it.
_ALREADY_SCALED = MOSLUT.SCALED_BY_SIZE

# cgbo = CGBO * L_eff, so it is proportional to length and not to
# width, so scaling it by a width ratio would be silently wrong.
_LENGTH_SCALED = frozenset({"cgbo"})

_N_ALIASES = frozenset({"n", "nmos", "nfet"})
_P_ALIASES = frozenset({"p", "pmos", "pfet"})

# The range in which each Pelgrom coefficient of a real process falls,
# in the SI unit the kit takes it in, with the same value in the unit a
# PDK manual usually quotes. A value outside it was most likely given in
# that other unit (avt = 5.05 for 5.05 mV*um, say), which would give a
# threshold spread of megavolts without a word.
_PELGROM_RANGE = {
    "avt": (1e-10, 1e-7, "1e-10 to 1e-7 V*m", "V*m", "5 mV*um is 5e-9 V*m"),
    "abeta": (1e-10, 1e-6, "1e-10 to 1e-6 m", "m", "0.5 %*um is 5e-9 m"),
}

# What a kit says when a device has no Pelgrom coefficients, as the
# hint of the MissingQuantity it raises.
_PELGROM_HINT = (
    "Give them as DesignKit(avt_{which}=..., abeta_{which}=...), or build "
    "the table from a profile with avt and abeta, as \"moslut "
    "characterise\" then records them."
)


# ----------------------------------------------------------------------
# Technology container
# ----------------------------------------------------------------------

class DesignKit:
    """
    A technology corner: both device LUTs, the supply rails, and the
    process constants that the LUTs do not carry.

    nmos and pmos are the two tables, either as MOSLUT objects or as the
    paths of their .npz files, which the kit then loads.

    Every block takes a kit as its first positional argument, because
    almost every block-level metric (output swing, ICMR, DC node
    voltages, power) needs the supply rail, and because centralising
    polarity in rail() is what lets each block support device="p" for
    free.

    Mismatch and noise constants
    ----------------------------
    avt_*, abeta_*, mismatch_dl and mismatch_dw are the Pelgrom
    coefficients of each device and the offsets of its mismatch area,
    (L - mismatch_dl) * (W - mismatch_dw). Left as None, we take each
    device's own from its table (lut.constants), which is where "moslut
    characterise" records them from the PDK profile, and a value given
    here wins over the table's. They are in SI units, avt in V*m and
    abeta in m, and the kit warns when one is so far outside the range
    of a real process that it was most likely given in mV*um or %*um,
    and refuses a negative one with a ValueError. mismatch_dl and
    mismatch_dw apply to both devices when given. A device with no avt
    or abeta from either place can still be sized and analysed, but
    every sigma_* raises MissingQuantity for it and the blocks leave
    their mismatch metrics out. With no offsets from either place we
    take them as zero, which is the drawn area that Pelgrom's law is
    usually quoted against.

    VDD may be left out when both tables record the same supply, and is
    required otherwise.

    gamma_* is still a constant-valued approximation, as the LUT carries
    no noise data, so thermal noise assumes a bias- and
    length-independent excess factor and models no flicker noise.

    cgdo_* (F/m) default to zero. They stand in for the gate-drain
    overlap capacitance, and the blocks use them only for a table that
    can't give cgd_tot, either stored or assembled from cgd and cgdo.
    On a table with only the intrinsic matrix, the gate-drain term
    falls to about zero in saturation (about -1.6e-19 F on the GF180
    3.3 V data), so without them the Miller multiplication vanishes and
    every bandwidth is optimistic. They stand in for nothing else, so a
    block on such a table still calls its bandwidths optimistic while
    the table lacks the junctions, which are most of a drain whose gate
    is held. On a table that gives cgd_tot, the kit value is ignored so
    that the overlap is not counted twice.
    """

    def __init__(
        self,
        *,
        nmos,
        pmos,
        VDD=None,
        VSS=0.0,
        T=300.0,
        name=None,
        corner=None,
        avt_n=None,
        avt_p=None,
        abeta_n=None,
        abeta_p=None,
        mismatch_dl=None,
        mismatch_dw=None,
        gamma_n=2.0 / 3.0,
        gamma_p=2.0 / 3.0,
        cgdo_n=0.0,
        cgdo_p=0.0,
    ):
        # A path is loaded here, as the blocks need the tables themselves.
        if isinstance(nmos, (str, os.PathLike)):
            nmos = MOSLUT(nmos)

        if isinstance(pmos, (str, os.PathLike)):
            pmos = MOSLUT(pmos)

        self.nmos = nmos
        self.pmos = pmos

        if VDD is None:
            VDD = self._recorded_supply()

        self.VDD = float(VDD)
        self.VSS = float(VSS)

        if self.VDD <= self.VSS:
            raise ValueError(
                f"VDD={self.VDD:g} V must be above "
                f"VSS={self.VSS:g} V."
            )

        self.T = float(T)
        self.name = name
        self.corner = corner

        self.avt_n = _constant(avt_n, nmos, "avt")
        self.avt_p = _constant(avt_p, pmos, "avt")

        self.abeta_n = _constant(abeta_n, nmos, "abeta")
        self.abeta_p = _constant(abeta_p, pmos, "abeta")

        self.mismatch_dl_n = _constant(mismatch_dl, nmos, "mismatch_dl", 0.0)
        self.mismatch_dl_p = _constant(mismatch_dl, pmos, "mismatch_dl", 0.0)

        self.mismatch_dw_n = _constant(mismatch_dw, nmos, "mismatch_dw", 0.0)
        self.mismatch_dw_p = _constant(mismatch_dw, pmos, "mismatch_dw", 0.0)

        for name, given in (
            ("avt_n", avt_n), ("avt_p", avt_p),
            ("abeta_n", abeta_n), ("abeta_p", abeta_p),
        ):
            lut = nmos if name.endswith("_n") else pmos

            note = pelgrom_unit_note(
                name,
                getattr(self, name),
                (
                    "given" if given is not None
                    else f"from the {lut.label} table"
                ),
            )

            # A spread can't be negative, so neither can its coefficient,
            # and we refuse one rather than give a negative sigma.
            if note and getattr(self, name) < 0.0:
                raise ValueError(f"{note}.")

            if note:
                warnings.warn(note, stacklevel=2)

        self.gamma_n = float(gamma_n)
        self.gamma_p = float(gamma_p)

        self.cgdo_n = float(cgdo_n)
        self.cgdo_p = float(cgdo_p)

    def _recorded_supply(self):
        """The supply both tables record, for a kit given no VDD."""

        supplies = [
            (lut.label, getattr(lut, "vdd", None))
            for lut in (self.nmos, self.pmos)
        ]

        values = {vdd for _, vdd in supplies}

        if None in values:
            lacking = [label for label, vdd in supplies if vdd is None]

            raise ValueError(
                f"VDD is required, as the {_spoken_list(lacking)} "
                f"{'table does' if len(lacking) == 1 else 'tables do'} "
                f"not record a supply."
            )

        if len(values) > 1:
            recorded = _spoken_list(
                [f"{vdd:g} V ({label})" for label, vdd in supplies]
            )

            raise ValueError(
                f"VDD is required, as the tables record different "
                f"supplies, {recorded}."
            )

        return values.pop()

    @property
    def supply(self):
        return self.VDD - self.VSS

    @property
    def mismatch_dl(self):
        """The length offset of the mismatch area, when both devices share it."""

        return _shared(self.mismatch_dl_n, self.mismatch_dl_p)

    @property
    def mismatch_dw(self):
        """The width offset of the mismatch area, when both devices share it."""

        return _shared(self.mismatch_dw_n, self.mismatch_dw_p)

    # ------------------------------------------------------------------
    # Device selection and polarity
    # ------------------------------------------------------------------

    @staticmethod
    def _normalise(which):
        key = str(which).strip().lower()

        if key in _N_ALIASES:
            return "n"

        if key in _P_ALIASES:
            return "p"

        raise ValueError(
            f"Unknown device '{which}'. Use one of "
            f"{sorted(_N_ALIASES | _P_ALIASES)}."
        )

    def device(self, which):
        """The MOSLUT for the requested device type."""

        if self._normalise(which) == "n":
            return self.nmos

        return self.pmos

    def complement(self, which):
        """The MOSLUT for the opposite device type."""

        if self._normalise(which) == "n":
            return self.pmos

        return self.nmos

    def rail(self, which):
        """
        Reference rail and polarity sign for a device type.

        Returns (V_ref, sign) such that a node whose source-referenced
        magnitude is v sits at V_ref + sign * v. Both LUTs store
        positive magnitudes, so this is the only place in the library
        where device polarity appears.
        """

        if self._normalise(which) == "n":
            return self.VSS, 1.0

        return self.VDD, -1.0

    def constants(self, which):
        """
        Process constants for one device type. avt and abeta are None
        for a device that has none, and pelgrom() is the way to read
        them for a calculation.
        """

        key = self._normalise(which)

        return {
            name: getattr(self, f"{name}_{key}")
            for name in (
                "avt",
                "abeta",
                "mismatch_dl",
                "mismatch_dw",
                "gamma",
                "cgdo",
            )
        }

    def pelgrom(self, which, *names, purpose=None):
        """
        The named Pelgrom coefficients ("avt", "abeta") of one device,
        in the order asked for.

        Raises MissingQuantity, naming every one the device lacks and
        its table, when the kit has none of them from either the table
        or its own arguments.
        """

        constants = self.constants(which)

        missing = [name for name in names if constants[name] is None]

        if missing:
            raise MissingQuantity(
                missing[0],
                missing=missing,
                table=self.device(which).label,
                purpose=purpose,
                hint=_PELGROM_HINT.format(which=self._normalise(which)),
            )

        return tuple(constants[name] for name in names)

    def __repr__(self):
        # A table in the newer format may name neither its technology
        # nor its model, and then we fall back on its label.
        label = self.name or self.nmos.technology or self.nmos.label

        corner = f", corner={self.corner}" if self.corner else ""

        return (
            f"DesignKit({label}{corner}, VDD={self.VDD:g} V, "
            f"n={self.nmos.model or self.nmos.label}, "
            f"p={self.pmos.model or self.pmos.label})"
        )


def _constant(given, lut, name, default=None):
    """
    One process constant of one device, from the kit's argument when
    given, else from the device's table, else the default.
    """

    if given is None:
        given = (getattr(lut, "constants", None) or {}).get(name)

    if given is None:
        return default

    return float(given)


def pelgrom_unit_note(name, value, source=None):
    """
    What to say about a Pelgrom coefficient, such as "avt_n", that is
    negative or so far outside the range of a real process that it was
    most likely given in the wrong unit, or None when it is in range or
    not given. A coefficient of zero is in no unit, as it is how one
    leaves a term of the mismatch out, so it gives None as well.
    `source` says where it came from, as in "given". DesignKit refuses a
    negative coefficient with this note, and warns about the others.
    """

    if value is None or value == 0.0:
        return None

    where = f" ({source})" if source else ""

    if value < 0.0:
        return (
            f"{name} = {value:g}{where} is negative, and a Pelgrom "
            f"coefficient can't be"
        )

    low, high, span, unit, example = _PELGROM_RANGE[name.split("_")[0]]

    if low <= value <= high:
        return None

    return (
        f"{name} = {value:g}{where} is outside the {span} of a real "
        f"process, so it may be in the wrong unit, as the kit takes "
        f"{name.split('_')[0]} in {unit} ({example})"
    )


def _shared(first, second):
    """The value two devices share, or None when they differ."""

    return first if first == second else None


# ----------------------------------------------------------------------
# Width scaling
# ----------------------------------------------------------------------

def scale_to_width(device, quantity):
    """
    Rescale a primitive from the characterisation width to the sized
    width of a size() result.

    size() scales only ID, gm, gds and ro. Everything else it returns
    (the capacitance matrix, the total capacitances such as cgd_tot,
    the terminal charges, gmb, the noise densities sth and sfl, and the
    lower-case "id") is still expressed at W_char, so reading those
    directly off a size() dict understates them by W/W_char, which is
    routinely a factor of 50 or more. All of them are proportional to
    the width at a fixed bias, the noise densities included, as a
    wider device behaves as narrower ones in parallel whose noise
    currents are uncorrelated and so add in power.

    Parameters
    ----------
    device : dict
        A result from MOSLUT.size(), which carries both "W" and
        "W_char".

    quantity : str
        Primitive key to rescale, e.g. "cgg", "cgs", "cgd_tot", "gmb",
        "qg", "sth".

    Returns
    -------
    float
        The quantity at the sized width, in its own SI unit.

    Raises
    ------
    MissingQuantity
        When the quantity is one a table can carry but this device's
        table doesn't, which is a ValueError naming the array and the
        table.
    """

    if "W_char" not in device or "W" not in device:
        raise ValueError(
            "scale_to_width() needs a MOSLUT.size() result, which "
            "carries 'W' and 'W_char'. A lookup_by_gmid() result is "
            "already at the characterisation width and needs no "
            "scaling."
        )

    if quantity in _LENGTH_SCALED:
        raise ValueError(
            f"'{quantity}' scales with the device LENGTH, not its "
            f"width, as cgbo is CGBO * L_eff, so scaling it with the "
            f"width would be wrong. Read it from the LUT at the length "
            f"you want."
        )

    if quantity in _ALREADY_SCALED:
        raise ValueError(
            f"'{quantity}' is already scaled to W by size(), so "
            f"rescaling it would apply the width ratio twice. "
            f"Use device['{quantity}'] directly."
        )

    if quantity not in device:
        # A quantity that a table can carry is missing because this
        # table doesn't carry it, so we say which array and which
        # table, as the operating point itself would.
        table = getattr(device, "table", None)

        if table is not None and table.knows(quantity):
            table.require(quantity)

        elif table is None and _known_quantity(quantity):
            raise MissingQuantity(quantity)

        raise ValueError(
            f"'{quantity}' is not present in this device result."
        )

    # We scale by the effective widths, as the drawn width differs from
    # the effective one by a fixed process offset, and it is the
    # effective width that the device physics (and therefore every
    # stored per-width quantity) is proportional to.
    reference = device.get("W_char_eff", device["W_char"])
    actual = device.get("W_eff", device["W"])

    return device[quantity] * actual / reference


# Intrinsic term -> the overlap or junction term that completes it.
_CAPACITANCE_PARTNER = {
    "cgd": "cgdo",
    "cgs": "cgso",
    "cdb": "capbd",
    "csb": "capbs",
}

# The terminal capacitances cap() knows a physical total for, with the
# name its messages give each one.
_TERMINAL_NAMES = {
    "cgg": "the gate capacitance",
    "cgd": "the gate-drain capacitance",
    "cgs": "the gate-source capacitance",
    "cgb": "the gate-bulk capacitance",
    "cdb": "the drain-bulk capacitance",
    "csb": "the source-bulk capacitance",
}


def _known_quantity(quantity):
    """True when some table could carry or derive `quantity`."""

    quantity = str(quantity).lower()

    return (
        quantity in database.BY_KEY
        or quantity in MOSLUT.DERIVED
        or quantity in MOSLUT.TOTALS
        or quantity == "ft"
    )


def _stored(device, quantity):
    """True when the device's table stores `quantity` as an array."""

    table = getattr(device, "table", None)

    return table is not None and quantity in table.primitives


def _missing_capacitance(device, terminal_pair):
    """
    The MissingQuantity for a terminal capacitance that the device's
    table gives neither as a total nor as an intrinsic term.
    """

    total = f"{terminal_pair}_tot"
    parts = database.TOTALS_FROM_PARTS.get(total)

    if parts:
        missing = tuple(part for part in parts if part not in device)
        hint = (
            f"A table can store {total.upper()} itself, or the parts "
            f"{_spoken_list(parts)} that make it up."
        )

    else:
        missing = (total,)
        hint = (
            f"A table can store {total.upper()} itself, or the "
            f"intrinsic {terminal_pair}."
        )

    table = getattr(device, "table", None)

    return MissingQuantity(
        total,
        missing=missing or (total,),
        table=table.label if table is not None else None,
        purpose=_TERMINAL_NAMES[terminal_pair],
        hint=hint,
    )


def cap(device, terminal_pair, *, intrinsic_only=False):
    """
    Physical lumped capacitance for a sized device, in F.

    A table can give a terminal capacitance in two ways, and we take
    whichever it has.

    The first is a total such as cgd_tot, which is positive and already
    includes the overlap and junction terms. A table may carry only
    these (one exported from a simulator as a CSV, for example), and we
    take a stored total as it is, even when the table also has the
    parts.

    The second is the intrinsic term from the charge-model matrix plus
    its overlap or junction partner (cgd plus cgdo, cgs plus cgso, cdb
    plus capbd, csb plus capbs), which is how BSIM reports them. The
    matrix keeps the true signs of its off-diagonal terms (measured cgs
    is about -4.16e-15 F at the characterisation width), so we add the
    magnitudes. The intrinsic gate-drain term falls to about zero in
    saturation, so using it alone makes the Miller multiplication
    disappear, and on a gain-300 stage that understates the input
    capacitance by more than twenty times. A table without the partner
    gives the intrinsic term alone, as it always has, and the blocks
    then warn that their bandwidths are optimistic.

    "cgg" is the physical gate capacitance, which is cgg_tot when the
    table can give it and the intrinsic cgg otherwise. "cgb" is cgb_tot
    when the table stores it and the intrinsic cgb otherwise, as there
    is no separate gate-bulk overlap in the table (cgbo scales with the
    length and is about five orders of magnitude below the others).

    Parameters
    ----------
    device : dict
        A result from MOSLUT.size().

    terminal_pair : str
        A capacitance key such as "cgs", "cgd", "cdb", "cgg".

    intrinsic_only : bool
        Return the bare charge-model term, without its overlap or
        junction partner, which is for comparing against the intrinsic
        matrix and not for circuit analysis.

    Returns
    -------
    float
        Capacitance in F, non-negative.

    Raises
    ------
    MissingQuantity
        When the table gives neither the total nor the intrinsic term,
        or, with intrinsic_only=True, when it doesn't carry the
        intrinsic term.
    """

    if intrinsic_only:
        return abs(scale_to_width(device, terminal_pair))

    total = f"{terminal_pair}_tot"
    partner = _CAPACITANCE_PARTNER.get(terminal_pair)

    # On a table with the parts and no stored total, we add the parts
    # here rather than scale the total that lookup_by_gmid() assembled
    # from them, which is the same capacitance but rounds differently,
    # so that such a table gives exactly the numbers it always gave.
    assembled = (
        partner is not None
        and terminal_pair in device
        and partner in device
        and not _stored(device, total)
    )

    if total in device and not assembled:
        return abs(scale_to_width(device, total))

    if terminal_pair in device or terminal_pair not in _TERMINAL_NAMES:
        value = abs(scale_to_width(device, terminal_pair))

        if partner is not None and partner in device:
            value += abs(scale_to_width(device, partner))

        return value

    raise _missing_capacitance(device, terminal_pair)


# The overlap and junction capacitances, each with the two terminals it
# joins, which the charge matrix leaves out.
_EXTRINSIC = (
    ("g", "d", "cgdo"),
    ("g", "s", "cgso"),
    ("g", "b", "cgbo"),
    ("d", "b", "capbd"),
    ("s", "b", "capbs"),
)


def _node_terms(node, follows=""):
    """
    The matrix entries and the overlap and junction terms that make up
    a node, as (entries, terms), for the terminals `node` on it and the
    terminals `follows` that move with it.
    """

    moving = node + follows

    entries = tuple(
        f"c{row}{column}"
        for row in "gdsb" if row in node
        for column in "gdsb" if column in moving
    )

    # A term counts when one of its terminals is on the node and the
    # other is held, so not one that joins two terminals of the node or
    # one that moves with it.
    terms = tuple(
        name
        for first, second, name in _EXTRINSIC
        if (first in node and second not in moving)
        or (second in node and first not in moving)
    )

    return entries, terms


def _coupling_terms(node, other):
    """
    The matrix entries and the overlap and junction terms through which
    the terminals `other` carry their voltage onto the terminals `node`,
    as (entries, terms).
    """

    entries = tuple(
        f"c{row}{column}"
        for row in "gdsb" if row in node
        for column in "gdsb" if column in other
    )

    terms = tuple(
        name
        for first, second, name in _EXTRINSIC
        if (first in node and second in other)
        or (second in node and first in other)
    )

    return entries, terms


def _gate_bulk_overlap(device):
    """
    cgbo of a sized device, in F, which is CGBO * L_eff and so is read
    at the device's length rather than scaled with its width, or zero
    when the table doesn't carry it.
    """

    table = getattr(device, "table", None)
    per_length = getattr(table, "CGBO_L", None)

    if per_length is None:
        return 0.0

    return float(np.interp(device["L"], table.L, per_length))


def _physical(device, pair):
    """True when the device gives the terminal total of `pair`."""

    return f"{pair}_tot" in device or (pair == "cgb" and "cgb" in device)


def node_capacitance(device, node, *, fallback, follows="", overlap=0.0):
    """
    The capacitance that a sized device puts on one node of a circuit,
    in F, with what its table lacked for it.

    A node's capacitance is the derivative of the charge on the
    terminals tied to it with respect to the node's own voltage, with
    every other node at AC ground. The table stores the intrinsic
    matrix as C_tu = dQ_t/dV_u with the model's signs, so that each row
    sums to zero, and the node is then the sum of the entries C_tu over
    the terminals t and u on it, plus the overlap and junction
    capacitances (cgdo, cgso, cgbo, capbd and capbs) between a terminal
    on the node and one off it. This gives

        a drain whose gate is held   C_dd + cgdo + capbd
        a diode, gate and drain      C_gg + C_gd + C_dg + C_dd
                                     + cgso + cgbo + capbd
        a source whose gate is held  C_ss + cgso + capbs
        a gate whose drain is held   C_gg + cgso + cgdo + cgbo

    In saturation the drain's own C_dd is about zero, while its
    transcapacitances to the gate, the source and the bulk are not, and
    these carry no current into the drain while the other terminals are
    held. The terminal totals can't separate the two, so a sum of them
    overstates the node, as cdb_tot holds |C_db| (on a 218 um GF180MCU
    PFET at 50 uA, the totals put 384 fF on a drain whose gate is held,
    where the matrix and ngspice give 169 fF and 167 fF).

    `node` names the terminals on the node, as in "d", "gd" or "sb",
    and `follows` names those that move with it, such as the gate of a
    source follower, which add their columns of the matrix and carry no
    overlap to the node. We read cgbo from the table's per-length array
    when it has one and leave it out otherwise, as it is about five
    orders of magnitude below the others.

    A table that carries the matrix entries of the node but not all of
    its overlap and junction terms gives the entries and the terms it
    has, with `overlap` in place of a missing cgdo (the kit's stand-in,
    which the blocks pass), and the blocks then warn that the result is
    optimistic. When instead the table lacks the entries, or lacks the
    terms but gives the terminal totals, we add up the terminal
    capacitances of `fallback` through cap(), with `overlap` when "cgd"
    is among them, which is an upper estimate in saturation.

    Returns
    -------
    (float, tuple)
        The capacitance in F, and the arrays the table lacked for the
        matrix form when we took the terminal totals instead, which is
        empty otherwise.
    """

    entries, terms = _node_terms(str(node).lower(), str(follows).lower())

    return _matrix_or_totals(device, entries, terms, fallback, overlap, 1.0)


def node_coupling(device, node, other, *, fallback, overlap=0.0):
    """
    The capacitance through which the terminals of a sized device that
    move with a signal carry it onto a node, in F, with what its table
    lacked for it.

    When the terminals `other` move by v while the node is held, the
    charge on the terminals of `node` changes by the sum of the entries
    C_tu over the terminals t on the node and u in `other`, less the
    overlap and junction capacitances between the two, so the signal
    drives a current into the node as a capacitance C to it would, with
    C minus that sum, which is the same as

        node_capacitance(device, node)
            - node_capacitance(device, node, follows=other)

    For the source of a follower, whose gate carries the input, this is
    -C_sg + cgso, which sets the zero of the follower, and with its bulk
    tied to its source it is -(C_sg + C_bg) + cgso + cgbo. The matrix is
    not symmetric, so this is not the gate row's C_gs (on the 158 um
    GF180MCU PFET of a follower at 50 uA, -C_sg + cgso is 263 fF, while
    cgs_tot is 420 fF).

    A table that can't give the matrix form adds up the terminal
    capacitances of `fallback` instead, as node_capacitance() does, such
    as cgs_tot for the follower, which is an upper estimate.

    Returns
    -------
    (float, tuple)
        As for node_capacitance().
    """

    entries, terms = _coupling_terms(str(node).lower(), str(other).lower())

    return _matrix_or_totals(device, entries, terms, fallback, overlap, -1.0)


def _matrix_or_totals(device, entries, terms, fallback, overlap, sign):
    """
    `sign` times the sum of the matrix entries `entries` of a sized
    device, plus its overlap and junction terms `terms`, or the sum of
    its terminal capacitances `fallback` where the table can't give
    those, as (value, lacking), as node_capacitance() describes.
    """

    missing_entries = [entry for entry in entries if entry not in device]
    missing_terms = [
        term for term in terms if term != "cgbo" and term not in device
    ]

    totals = all(_physical(device, pair) for pair in fallback)

    if not missing_entries and (not missing_terms or not totals):
        value = sign * sum(scale_to_width(device, entry) for entry in entries)

        for term in terms:
            if term == "cgbo":
                value += _gate_bulk_overlap(device)

            elif term in device:
                value += scale_to_width(device, term)

            elif term == "cgdo":
                value += overlap

        return float(value), ()

    value = sum(cap(device, pair) for pair in fallback)

    if "cgd" in fallback:
        value += overlap

    # A sum of intrinsic terms alone is not an upper estimate, and the
    # blocks already call it optimistic, so we say what was lacking only
    # when the totals stood in.
    lacking = tuple(missing_entries + missing_terms) if totals else ()

    return float(value), lacking


# ----------------------------------------------------------------------
# Diode-connected bias
# ----------------------------------------------------------------------

def diode_bias(
    lut,
    *,
    gm_id,
    L,
    VSB=0.0,
    use_valid=False,
    xtol=1e-6,
):
    """
    Gate voltage of a diode-connected device at a target gm/ID.

    A diode connection ties drain to gate, so VDS is not a free input,
    as it must equal the VGS that the LUT itself reports at that bias,
    and this solves for that fixed point,

        lookup_by_gmid(gm_id, L=L, VDS=v)["VGS"] == v

    which is what current mirrors, diode loads and the 5T OTA all need
    before any device can be sized.

    Returns
    -------
    float
        The self-consistent VGS (VSG for a PFET LUT) in volts.
    """

    lo = max(lut.VDS[0], lut.VGS[0])
    hi = min(lut.VDS[-1], lut.VGS[-1])

    if not lo < hi:
        raise ValueError(
            f"The VDS range [{lut.VDS[0]:g}, {lut.VDS[-1]:g}] V and "
            f"the VGS range [{lut.VGS[0]:g}, {lut.VGS[-1]:g}] V do "
            f"not overlap, so no diode connection can be represented."
        )

    def residual(v):
        op = lut.lookup_by_gmid(
            gm_id,
            L=L,
            VDS=v,
            VSB=VSB,
            use_valid=use_valid,
        )

        return op["VGS"] - v

    try:
        residual_lo = residual(lo)
        residual_hi = residual(hi)

    except MissingQuantity:
        # A missing array is not a bias that can't be reached.
        raise

    except ValueError as error:
        raise ValueError(
            f"No diode-connected bias exists for gm/ID={gm_id:.4g} "
            f"1/V at L={L * 1e6:.4f} um, VSB={VSB:.3f} V: the target "
            f"cannot be solved across the VDS range "
            f"[{lo:.3f}, {hi:.3f}] V. Underlying cause: {error}"
        ) from error

    if residual_lo * residual_hi > 0:
        low, high = lut.gmid_range(
            L=L,
            VDS=0.5 * (lo + hi),
            VSB=VSB,
            use_valid=use_valid,
        )

        raise ValueError(
            f"No diode-connected bias exists for gm/ID={gm_id:.4g} "
            f"1/V at L={L * 1e6:.4f} um, VSB={VSB:.3f} V: the "
            f"residual VGS-VDS is {residual_lo:+.4g} V at "
            f"VDS={lo:.3f} V and {residual_hi:+.4g} V at "
            f"VDS={hi:.3f} V, so it never crosses zero. gm/ID "
            f"reachable near mid-range is {low:.4g} to {high:.4g} 1/V."
        )

    return float(
        brentq(
            residual,
            lo,
            hi,
            xtol=xtol,
        )
    )


# ----------------------------------------------------------------------
# Mismatch (Pelgrom coefficients from the kit, see DesignKit)
# ----------------------------------------------------------------------

def _offsets(kit, device):
    """The mismatch offsets (dl, dw) of one device, or of both when shared."""

    if device is not None:
        constants = kit.constants(device)

        return constants["mismatch_dl"], constants["mismatch_dw"]

    if kit.mismatch_dl is None or kit.mismatch_dw is None:
        raise ValueError(
            "The two devices have different mismatch offsets, so the "
            "device must be given."
        )

    return kit.mismatch_dl, kit.mismatch_dw


def mismatch_area(kit, *, W, L, m=1, device=None):
    """
    Effective gate area for mismatch, in m^2.

    A PDK may not use the drawn area, as some subtract mismatch_dl from
    the length and mismatch_dw from the width (a negative mismatch_dw
    makes the width grow):

        L_eff = L - mismatch_dl
        W_eff = m * (W - mismatch_dw)

    With mismatch_dl = 150 nm, a device at a 280 nm minimum length
    keeps only 130 nm of mismatch length, so it matches about
    sqrt(280/130) = 1.5x worse than the drawn area would suggest, which
    is why ignoring the offsets is optimistic exactly where matching is
    hardest. The offsets are each device's own, so device should be
    given unless both devices share them.
    """

    if W <= 0 or L <= 0 or m < 1:
        raise ValueError(
            f"W={W:g} m, L={L:g} m and m={m} must all be positive."
        )

    dl, dw = _offsets(kit, device)

    length = L - dl

    if length <= 0:
        raise ValueError(
            f"L={L * 1e6:.4f} um is at or below the mismatch length "
            f"offset of {dl * 1e6:.4f} um, so the PDK's "
            f"mismatch area is not defined here."
        )

    # A positive width offset at or above W would give a negative area,
    # and with it a NaN spread, so we refuse it as we do the length.
    if W - dw <= 0:
        raise ValueError(
            f"W={W * 1e6:.4f} um is at or below the mismatch width "
            f"offset of {dw * 1e6:.4f} um, so the PDK's mismatch area is "
            f"not defined here."
        )

    width = m * (W - dw)

    return length * width


def sigma_vth(kit, *, device, W, L, m=1):
    """
    Threshold mismatch of one device, in volts.

        sigma_VT = A_VT / sqrt(mismatch_area)

    A_VT is the kit's single-device coefficient for that device, from
    its table or as given to DesignKit, and MissingQuantity is raised
    when it has none. A matched pair is sqrt(2) worse, and the blocks
    that compare two devices apply that factor themselves.
    """

    (avt,) = kit.pelgrom(device, "avt", purpose="the threshold mismatch")

    return avt / np.sqrt(
        mismatch_area(kit, W=W, L=L, m=m, device=device)
    )


def sigma_beta_rel(kit, *, device, W, L, m=1):
    """
    Relative current-factor mismatch of one device, dimensionless.

        sigma_beta/beta = A_beta / sqrt(mismatch_area)
    """

    (abeta,) = kit.pelgrom(
        device, "abeta", purpose="the current-factor mismatch"
    )

    return abeta / np.sqrt(
        mismatch_area(kit, W=W, L=L, m=m, device=device)
    )


def sigma_id_rel(kit, *, device, gm_id, W, L, m=1):
    """
    Relative drain-current mismatch in the gm/ID form,

        sigma(ID)/ID = sqrt((gm/ID * sigma_VT)^2 + sigma_beta_rel^2)

    The gm/ID factor on the threshold term is why weak inversion is
    poor for current mirrors, as the same threshold spread converts into
    proportionally more current error the higher gm/ID goes.
    """

    kit.pelgrom(device, "avt", "abeta", purpose="the current mismatch")

    s_vth = sigma_vth(
        kit,
        device=device,
        W=W,
        L=L,
        m=m,
    )

    s_beta = sigma_beta_rel(
        kit,
        device=device,
        W=W,
        L=L,
        m=m,
    )

    return float(
        np.sqrt((gm_id * s_vth) ** 2 + s_beta ** 2)
    )


def min_area_for_matching(
    kit,
    *,
    device,
    gm_id,
    sigma_id_rel_target,
):
    """
    Smallest gate area meeting a relative current-mismatch target.

    The area returned is the device's mismatch area, (L - mismatch_dl)
    * (W - mismatch_dw), and not the drawn area. Converting it into a
    device means picking one dimension and solving the other through
    mismatch_area(), where "drawn_WL_square" does that for the square
    case as a convenience.

    Returns
    -------
    dict
        "mismatch_area"      : m^2, required effective area
        "drawn_WL_square"    : m^2, drawn area of the square device
                               that achieves it
        "sigma_vth_allowed"  : V, threshold spread that area permits
        "sigma_beta_floor"   : the beta term at that area
    """

    if sigma_id_rel_target <= 0:
        raise ValueError(
            "sigma_id_rel_target must be positive."
        )

    avt, abeta = kit.pelgrom(
        device, "avt", "abeta", purpose="the area for matching"
    )

    # sigma_id^2 = ((gm_id*avt)^2 + abeta^2) / area, where both terms ~ 1/area.
    numerator = (gm_id * avt) ** 2 + abeta ** 2

    area = numerator / sigma_id_rel_target ** 2

    # Square device: (x - dl)(x - dw) = area, solved for the drawn x.
    dl, dw = _offsets(kit, device)

    half_sum = 0.5 * (dl + dw)

    side = half_sum + np.sqrt(
        half_sum ** 2 - dl * dw + area
    )

    return {
        "mismatch_area": float(area),
        "drawn_WL_square": float(side ** 2),
        "sigma_vth_allowed": float(avt / np.sqrt(area)),
        "sigma_beta_floor": float(abeta / np.sqrt(area)),
    }


def choose_length_for_matching(
    kit,
    *,
    device,
    ID,
    gm_id,
    VDS,
    sigma_id_rel_target,
    VSB=0.0,
    L_values=None,
    m=1,
    use_valid=False,
):
    """
    Shortest characterised length meeting a current-matching target.

    Sizing at a fixed ID and gm/ID makes W fall out of the LUT, so gate
    area is a function of L alone. Longer devices match better and cost
    more area, so this reports the whole trade and not only the length
    that is chosen.

    Returns
    -------
    dict
        "L", "W"           : m, the chosen device
        "sigma_id_rel"     : achieved relative current mismatch
        "area"             : m^2, m * W * L
        "table"            : list of per-length dicts with the same
                             keys plus "gm_gds"
    """

    lut = kit.device(device)

    # We ask before the sweep, as no length would do without them.
    kit.pelgrom(
        device, "avt", "abeta", purpose="the length for matching"
    )

    if L_values is None:
        L_values = lut.L

    table = []

    for L in L_values:
        try:
            sized = lut.size(
                ID=ID,
                gm_id=gm_id,
                L=L,
                VDS=VDS,
                VSB=VSB,
                use_valid=use_valid,
            )

        except MissingQuantity:
            # No other length would do any better without the array.
            raise

        except ValueError:
            continue

        sigma = sigma_id_rel(
            kit,
            device=device,
            gm_id=gm_id,
            W=sized["W"],
            L=L,
            m=m,
        )

        table.append(
            {
                "L": float(L),
                "W": float(sized["W"]),
                "sigma_id_rel": sigma,
                "area": float(m * sized["W"] * L),
                "gm_gds": float(sized["gm_gds"]),
            }
        )

    if not table:
        raise ValueError(
            f"gm/ID={gm_id:.4g} 1/V could not be solved at any of the "
            f"{len(L_values)} requested lengths for VDS={VDS:.3f} V, "
            f"VSB={VSB:.3f} V."
        )

    for row in table:
        if row["sigma_id_rel"] <= sigma_id_rel_target:
            return {**row, "table": table}

    best = min(table, key=lambda row: row["sigma_id_rel"])

    raise ValueError(
        f"No length reaches  \u03c3(I_D)/I_D \u2264 "
        f"{sigma_id_rel_target:.4g}. The best available is "
        f"{best['sigma_id_rel']:.4g} at L={best['L'] * 1e6:.4f} um. "
        f"Increase the target, raise ID, or lower gm/ID."
    )


# ----------------------------------------------------------------------
# Noise
# ----------------------------------------------------------------------

def thermal_noise_density(kit, *, device, gm):
    """
    Input-referred thermal noise of one device, 4kT*gamma/gm, in
    V^2/Hz. Flicker noise is not modelled, as the LUT does not carry
    KF/AF.
    """

    if gm <= 0:
        raise ValueError(
            f"gm={gm:g} S must be positive."
        )

    gamma = kit.constants(device)["gamma"]

    return 4.0 * BOLTZMANN * kit.T * gamma / gm


# ----------------------------------------------------------------------
# Block result convention
# ----------------------------------------------------------------------

def new_result(topology):
    """
    Start a block result.

    Every block returns a plain dict holding:

        "topology"    : str
        "devices"     : instance name -> the full size() dict. Device
                        dicts are never flattened into the top level,
                        so result["gm"] is never ambiguous.
        "warnings"    : list of str, soft violations
        "assumptions" : list of str, approximations that applied here

    All other keys are scalar performance metrics in SI units.
    """

    return {
        "topology": topology,
        "devices": {},
        "warnings": [],
        "assumptions": [],
    }


def warn(result, message):
    """Record a soft violation on a block result."""

    result["warnings"].append(message)

    return result


def assume(result, message):
    """Record an approximation that applied to a block result."""

    result["assumptions"].append(message)

    return result


def check_saturation(result, device, VDS_actual, name):
    """
    Warn when a device lacks the headroom for its gds to be trusted.

    V* = 2/(gm/ID) is used as the headroom metric rather than vov, as
    V* is the gm/ID-native estimate and stays meaningful into weak
    inversion, where the model's vgsteff collapses (measured, vov is
    0.027 V at gm/ID = 20 while V* is 0.100 V).
    """

    vstar = device["vstar"]

    if VDS_actual < vstar:
        warn(
            result,
            f"{name}:  V_DS = {VDS_actual:.3f} V  is below  "
            f"V* = {vstar:.3f} V,  so the device is not in strong "
            f"saturation and its gds is unreliable",
        )

    return result


def print_design(result, *, file=None):
    """
    Print a block result: bias, devices, metrics, then warnings and
    assumptions.
    """

    def emit(text=""):
        print(text, file=file)

    emit(f"{result['topology']}")
    emit("-" * 55)

    devices = result.get("devices", {})

    if devices:
        emit("Devices")

        roles = result.get("device_roles", {})

        for name, device in devices.items():
            role = roles.get(name, {})

            # A block that sizes one half of a matched pair has to say
            # so, or the reader wonders where M2 went.
            emit(
                f"  {role.get('instances', name)}"
                + (f"   {role['role']}" if role.get("role") else "")
            )

            emit(
                f"    W = {device['W'] * 1e6:8.3f} um   "
                f"L = {device['L'] * 1e6:6.3f} um   "
                f"gm/ID = {device['gm_id']:5.1f}   "
                f"VGS = {device['VGS']:.3f} V   "
                f"V* = {device['vstar']:.3f} V"
            )

        emit()

    skip = {
        "topology",
        "devices",
        "warnings",
        "assumptions",
    }

    metrics = [
        (key, value)
        for key, value in result.items()
        if key not in skip
        and isinstance(value, (int, float))
    ]

    if metrics:
        emit("Metrics [SI units]")

        for key, value in metrics:
            emit(f"  {key:<18} = {value:.6g}")

        emit()

    for heading, key in (
        ("Warnings", "warnings"),
        ("Assumptions", "assumptions"),
    ):
        entries = result.get(key, [])

        if entries:
            emit(heading)

            for entry in entries:
                emit(f"  - {entry}")

            emit()
