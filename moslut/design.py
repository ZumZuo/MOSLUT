"""
Device-level design primitives shared by every circuit block.

This module knows about devices and technology, never about
topologies. It provides:

    DesignKit          the two LUTs, the supply, and the process
                       constants the LUTs do not contain
    scale_to_width     convert a size() primitive to the sized width
    cap                a positive lumped capacitance from the matrix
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

# size() has already scaled these to the sized width.
_ALREADY_SCALED = frozenset(
    {
        "gm",
        "gds",
        "ro",
        "ID",
        "W",
    }
)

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
    voltages, power -- needs the supply rail, and because centralizing
    polarity in rail() is what lets each block support device="p" for
    free.

    Mismatch and noise constants
    ----------------------------
    avt_*, abeta_* and gamma_* are NOT in the LUT and the defaults here
    are order-of-magnitude placeholders for a 3.3 V GF180-class device.
    They are not extracted from the PDK mismatch models. Every sigma_*
    and noise number computed from them is qualitatively useful and
    quantitatively unreliable until they are replaced.

    cgdo_* default to zero, and that matters: the characterized LUT
    contains only intrinsic charge-based capacitances. Measured on the
    GF180 3.3 V data, cgd in saturation is about -1.6e-19 F, i.e.
    numerically zero. Overlap and junction capacitance are absent, so
    Miller multiplication vanishes and every bandwidth number is
    optimistic unless cgdo_* (F/m) are supplied.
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
        avt_n=10e-9,
        avt_p=12e-9,
        abeta_n=0.02e-6,
        abeta_p=0.02e-6,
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

        self.avt_n = float(avt_n)
        self.avt_p = float(avt_p)

        self.abeta_n = float(abeta_n)
        self.abeta_p = float(abeta_p)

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
    def _normalize(which):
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

        if self._normalize(which) == "n":
            return self.nmos

        return self.pmos

    def complement(self, which):
        """The MOSLUT for the opposite device type."""

        if self._normalize(which) == "n":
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

        if self._normalize(which) == "n":
            return self.VSS, 1.0

        return self.VDD, -1.0

    def constants(self, which):
        """Process constants for one device type."""

        if self._normalize(which) == "n":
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
        label = self.name or self.nmos.technology

        return (
            f"DesignKit({label}, VDD={self.VDD:g} V, "
            f"n={self.nmos.model}, p={self.pmos.model})"
        )


# ----------------------------------------------------------------------
# Width scaling
# ----------------------------------------------------------------------

def scale_to_width(device, quantity):
    """
    Rescale a primitive from the characterization width to the sized
    width of a size() result.

    size() scales only ID, gm, gds and ro. Everything else it returns
    -- the capacitance matrix, the terminal charges, gmb, and the
    lower-case "id" -- is still expressed at W_char, so reading those
    directly off a size() dict understates them by W/W_char, routinely
    a factor of 50 or more.

    Parameters
    ----------
    device : dict
        A result from MOSLUT.size(), which carries both "W" and
        "W_char".

    quantity : str
        Primitive key to rescale, e.g. "cgg", "cgs", "gmb", "qg".

    Returns
    -------
    float
        The quantity at the sized width, in its own SI unit.
    """

    if "W_char" not in device or "W" not in device:
        raise ValueError(
            "scale_to_width() needs a MOSLUT.size() result, which "
            "carries 'W' and 'W_char'. A lookup_by_gmid() result is "
            "already at the characterization width and needs no "
            "scaling."
        )

    if quantity in _ALREADY_SCALED:
        raise ValueError(
            f"'{quantity}' is already scaled to W by size(); "
            f"rescaling it would apply the width ratio twice. "
            f"Use device['{quantity}'] directly."
        )

    if quantity not in device:
        raise ValueError(
            f"'{quantity}' is not present in this device result."
        )

    return (
        device[quantity]
        * device["W"]
        / device["W_char"]
    )


def cap(device, terminal_pair):
    """
    Positive lumped capacitance for a sized device.

    The LUT preserves the true signs of the capacitance-matrix
    off-diagonals -- measured cgs is about -4.16e-15 F at the
    characterization width -- while every circuit formula wants the
    positive value. This scales to the sized width and takes the
    magnitude.

    Parameters
    ----------
    device : dict
        A result from MOSLUT.size().

    terminal_pair : str
        A capacitance key such as "cgs", "cgd", "cdb", "cgg".

    Returns
    -------
    float
        Capacitance in F, non-negative.
    """

    return abs(scale_to_width(device, terminal_pair))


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

def sigma_vth(kit, *, device, W, L, m=1):
    """
    Pelgrom threshold mismatch, avt / sqrt(m * W * L), in volts.
    """

    if W <= 0 or L <= 0 or m < 1:
        raise ValueError(
            f"W={W:g} m, L={L:g} m and m={m} must all be positive."
        )

    avt = kit.constants(device)["avt"]

    return avt / np.sqrt(m * W * L)


def sigma_beta_rel(kit, *, device, W, L, m=1):
    """
    Relative current-factor mismatch, abeta / sqrt(m * W * L).
    """

    if W <= 0 or L <= 0 or m < 1:
        raise ValueError(
            f"W={W:g} m, L={L:g} m and m={m} must all be positive."
        )

    abeta = kit.constants(device)["abeta"]

    return abeta / np.sqrt(m * W * L)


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

    Returns
    -------
    dict
        "WL"                 : m^2, required gate area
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

    # sigma_id^2 = (gm_id*avt)^2/WL + abeta^2/WL, both terms ~ 1/WL.
    numerator = (gm_id * avt) ** 2 + abeta ** 2

    area = numerator / sigma_id_rel_target ** 2

    return {
        "WL": float(area),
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
    Shortest characterized length meeting a current-matching target.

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

    best = min(row["sigma_id_rel"] for row in table)

    raise ValueError(
        f"No length reaches sigma(ID)/ID <= "
        f"{sigma_id_rel_target:.4g}. The best available is "
        f"{best:.4g} at L={max(table, key=lambda r: r['L'])['L'] * 1e6:.4f} um. "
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
            f"{name}: VDS = {VDS_actual:.3f} V is below "
            f"V* = {vstar:.3f} V; the device is not in strong "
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

        for name, device in devices.items():
            emit(
                f"  {name:<6} W = {device['W'] * 1e6:8.3f} um  "
                f"L = {device['L'] * 1e6:6.3f} um  "
                f"gm/ID = {device['gm_id']:5.1f}  "
                f"VGS = {device['VGS']:.3f} V  "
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
