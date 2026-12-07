"""
Device-level design primitives shared by every circuit block.

This module knows about devices and technology, never about
topologies. It provides:

    DesignKit          the two LUTs, the supply, and the process
                       constants the LUTs do not contain
    scale_to_width     convert a size() primitive to the sized width
    cap                a positive lumped capacitance, from a total or
                       from the matrix and its overlap terms
    diode_bias         self-consistent VGS of a diode-connected device
    sigma_*            Pelgrom mismatch
    thermal_noise_*    input-referred thermal noise
    new_result/warn/   the result convention every block returns
    check_saturation
    print_design
"""

import numpy as np
from scipy.optimize import brentq


BOLTZMANN = 1.380649e-23  # J/K


# ----------------------------------------------------------------------
# Mismatch constants, extracted from the GF180MCU PDK
# ----------------------------------------------------------------------
#
# Read directly out of the "fets_mm" section of
# libs.tech/ngspice/sm141064.spice, which models mismatch as
#
#     delvto = mis_vth,   mulu0 = 1 - mis_k
#     mis_vth ~ agauss(0, var_vth, 1)
#     var_vth = 0.7071 * par_vth * 1e-6 / sqrt(par_leff * par_weff)
#     par_leff = L - par_l,  par_weff = par * (W - par_w)
#
# so sigma_VT = A_VT / sqrt(L_eff * W_eff) with
# A_VT = 0.7071 * par_vth * 1e-6 [V*m], and likewise for beta.
#
# The 0.7071 is 1/sqrt(2): par_vth is quoted as the PAIR coefficient,
# so a single device gets that divided by sqrt(2). Blocks that compare
# two devices (current_mirror, differential_pair) multiply by sqrt(2)
# again and therefore land back on the PDK's pair number.
#
#   device       par_vth     par_k      A_VT [mV*um]   A_beta [%*um]
#   nfet_03v3    0.007148    0.007008        5.055          0.496
#   pfet_03v3    0.006660    0.002833        4.709          0.200

_PAR_VTH_NFET_03V3 = 0.007148
_PAR_VTH_PFET_03V3 = 0.006660
_PAR_K_NFET_03V3 = 0.007008
_PAR_K_PFET_03V3 = 0.002833

_PAIR_TO_SINGLE = 0.7071

AVT_NFET_03V3 = _PAIR_TO_SINGLE * _PAR_VTH_NFET_03V3 * 1e-6  # V*m
AVT_PFET_03V3 = _PAIR_TO_SINGLE * _PAR_VTH_PFET_03V3 * 1e-6

ABETA_NFET_03V3 = _PAIR_TO_SINGLE * _PAR_K_NFET_03V3 * 1e-6  # m
ABETA_PFET_03V3 = _PAIR_TO_SINGLE * _PAR_K_PFET_03V3 * 1e-6

# The mismatch area is NOT the drawn area. The PDK subtracts 150 nm
# from the length and ADDS 100 nm to the width (par_w is negative and
# enters as w - par_w). At the 280 nm minimum length this leaves only
# 130 nm of mismatch length, so short devices match roughly 1.5x worse
# than a naive A/sqrt(W*L) would predict.
MISMATCH_DL = 1.5e-7   # m, subtracted from L
MISMATCH_DW = -1.0e-7  # m, subtracted from W (so effectively added)

from . import database
from .lut import MOSLUT, MissingQuantity, _spoken_list

# size() has already scaled these to the sized width. One source of
# truth: a key added to the LUT's list must be refused here too, or
# scale_to_width() would silently apply the width ratio twice to it.
_ALREADY_SCALED = MOSLUT.SCALED_BY_SIZE

# cgbo = CGBO * L_eff, so it is proportional to length and not to
# width. Scaling it by a width ratio would be silently wrong.
_LENGTH_SCALED = frozenset({"cgbo"})

_N_ALIASES = frozenset({"n", "nmos", "nfet"})
_P_ALIASES = frozenset({"p", "pmos", "pfet"})


# ----------------------------------------------------------------------
# Technology container
# ----------------------------------------------------------------------

class DesignKit:
    """
    A technology corner: both device LUTs, the supply rails, and the
    process constants that the LUTs do not carry.

    Every block takes a kit as its first positional argument, because
    almost every block-level metric -- output swing, ICMR, DC node
    voltages, power -- needs the supply rail, and because centralising
    polarity in rail() is what lets each block support device="p" for
    free.

    Mismatch and noise constants
    ----------------------------
    avt_* and abeta_* default to the values extracted from the
    GF180MCU PDK's own mismatch section (see AVT_NFET_03V3 above), so
    every sigma_* is a real number rather than an estimate. They apply
    to the 3.3 V devices; override them for any other flavour.

    gamma_* is still a constant-valued approximation: the LUT carries
    no noise data, so thermal noise assumes a bias- and
    length-independent excess factor and models no flicker noise.

    cgdo_* (F/m) default to zero. They stand in for the gate-drain
    overlap capacitance, and the blocks use them only for a table that
    can't give cgd_tot, either stored or assembled from cgd and cgdo.
    On a table with only the intrinsic matrix, the gate-drain term
    falls to about zero in saturation (about -1.6e-19 F on the GF180
    3.3 V data), so without them the Miller multiplication vanishes and
    every bandwidth is optimistic. On a table that gives cgd_tot, the
    kit value is ignored so that the overlap is not counted twice.
    """

    def __init__(
        self,
        *,
        nmos,
        pmos,
        VDD,
        VSS=0.0,
        T=300.0,
        name=None,
        corner=None,
        avt_n=AVT_NFET_03V3,
        avt_p=AVT_PFET_03V3,
        abeta_n=ABETA_NFET_03V3,
        abeta_p=ABETA_PFET_03V3,
        mismatch_dl=MISMATCH_DL,
        mismatch_dw=MISMATCH_DW,
        gamma_n=2.0 / 3.0,
        gamma_p=2.0 / 3.0,
        cgdo_n=0.0,
        cgdo_p=0.0,
    ):
        self.nmos = nmos
        self.pmos = pmos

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

        self.avt_n = float(avt_n)
        self.avt_p = float(avt_p)

        self.abeta_n = float(abeta_n)
        self.abeta_p = float(abeta_p)

        self.mismatch_dl = float(mismatch_dl)
        self.mismatch_dw = float(mismatch_dw)

        self.gamma_n = float(gamma_n)
        self.gamma_p = float(gamma_p)

        self.cgdo_n = float(cgdo_n)
        self.cgdo_p = float(cgdo_p)

    @property
    def supply(self):
        return self.VDD - self.VSS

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
        """Process constants for one device type."""

        if self._normalise(which) == "n":
            return {
                "avt": self.avt_n,
                "abeta": self.abeta_n,
                "gamma": self.gamma_n,
                "cgdo": self.cgdo_n,
            }

        return {
            "avt": self.avt_p,
            "abeta": self.abeta_p,
            "gamma": self.gamma_p,
            "cgdo": self.cgdo_p,
        }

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
            f"width -- cgbo is CGBO * L_eff. Width-scaling it would "
            f"be wrong. Read it from the LUT at the length you want."
        )

    if quantity in _ALREADY_SCALED:
        raise ValueError(
            f"'{quantity}' is already scaled to W by size(); "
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

    # Scale by the EFFECTIVE widths. The drawn width differs from the
    # effective one by a fixed process offset, and it is the effective
    # width that the device physics -- and therefore every stored
    # per-width quantity -- is proportional to.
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
        junction partner. For comparing against the intrinsic matrix,
        not for circuit analysis.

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

    A diode connection ties drain to gate, so VDS is not a free input:
    it must equal the VGS that the LUT itself reports at that bias.
    This solves for that fixed point,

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
# Mismatch (placeholder constants -- see DesignKit)
# ----------------------------------------------------------------------

def mismatch_area(kit, *, W, L, m=1):
    """
    Effective gate area for mismatch, in m^2.

    The PDK does not use the drawn area. It subtracts mismatch_dl from
    the length and mismatch_dw from the width (the latter is negative,
    so the width grows):

        L_eff = L - mismatch_dl
        W_eff = m * (W - mismatch_dw)

    At the 280 nm minimum length that leaves 130 nm of mismatch length,
    so a minimum-length device matches about sqrt(280/130) = 1.5x worse
    than the drawn area would suggest. Ignoring the offsets is
    optimistic exactly where matching is hardest.
    """

    if W <= 0 or L <= 0 or m < 1:
        raise ValueError(
            f"W={W:g} m, L={L:g} m and m={m} must all be positive."
        )

    length = L - kit.mismatch_dl

    if length <= 0:
        raise ValueError(
            f"L={L * 1e6:.4f} um is at or below the mismatch length "
            f"offset of {kit.mismatch_dl * 1e6:.4f} um, so the PDK's "
            f"mismatch area is not defined here."
        )

    width = m * (W - kit.mismatch_dw)

    return length * width


def sigma_vth(kit, *, device, W, L, m=1):
    """
    Threshold mismatch of one device, in volts.

        sigma_VT = A_VT / sqrt(mismatch_area)

    A_VT comes from the PDK (5.06 mV*um for the 3.3 V NFET, 4.71 for
    the PFET) and is the SINGLE-device coefficient. A matched pair is
    sqrt(2) worse; the blocks that compare two devices apply that
    factor themselves.
    """

    avt = kit.constants(device)["avt"]

    return avt / np.sqrt(
        mismatch_area(kit, W=W, L=L, m=m)
    )


def sigma_beta_rel(kit, *, device, W, L, m=1):
    """
    Relative current-factor mismatch of one device, dimensionless.

        sigma_beta/beta = A_beta / sqrt(mismatch_area)
    """

    abeta = kit.constants(device)["abeta"]

    return abeta / np.sqrt(
        mismatch_area(kit, W=W, L=L, m=m)
    )


def sigma_id_rel(kit, *, device, gm_id, W, L, m=1):
    """
    Relative drain-current mismatch in the gm/ID form,

        sigma(ID)/ID = sqrt((gm/ID * sigma_VT)^2 + sigma_beta_rel^2)

    The gm/ID factor on the threshold term is why weak inversion is
    poor for current mirrors: the same threshold spread converts into
    proportionally more current error the higher gm/ID goes.
    """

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

    The area returned is the PDK's MISMATCH area, (L - mismatch_dl) *
    (W - mismatch_dw), not the drawn area. Converting it into a device
    means picking one dimension and solving the other through
    mismatch_area(); "drawn_WL_square" does that for the square case as
    a convenience.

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

    constants = kit.constants(device)

    avt = constants["avt"]
    abeta = constants["abeta"]

    # sigma_id^2 = ((gm_id*avt)^2 + abeta^2) / area; both terms ~ 1/area.
    numerator = (gm_id * avt) ** 2 + abeta ** 2

    area = numerator / sigma_id_rel_target ** 2

    # Square device: (x - dl)(x - dw) = area, solved for the drawn x.
    dl = kit.mismatch_dl
    dw = kit.mismatch_dw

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
    area; this reports the whole trade, not just the winner.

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
    V^2/Hz. Flicker noise is not modelled: the LUT does not carry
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

    V* = 2/(gm/ID) is used as the headroom metric rather than vov.
    V* is the gm/ID-native estimate and stays meaningful into weak
    inversion, where the model's vgsteff collapses -- measured, vov is
    0.027 V at gm/ID = 20 while V* is 0.100 V.
    """

    vstar = device["vstar"]

    if VDS_actual < vstar:
        warn(
            result,
            f"{name}:  V_DS = {VDS_actual:.3f} V  is below  "
            f"V* = {vstar:.3f} V;  the device is not in strong "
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
