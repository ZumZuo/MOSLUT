"""
A synthetic device that follows a closed-form law, for the tests and
for `moslut ui --demo`.

The law is EKV-style, so its gm/ID is known analytically, falls
strictly with VGS and is bounded above by 1/(n*phi_t), which is the
same qualitative behaviour the characterised devices show. As it is
closed form, the tests can assert exact values rather than plausible
ones. It is not a real process, and the tables it writes say so.
"""

from pathlib import Path

import numpy as np


__all__ = ["build_arrays", "write_demo"]


# ----------------------------------------------------------------------
# Model constants
# ----------------------------------------------------------------------

PHI_T = 0.02585  # V, thermal voltage at 300 K
N_SLOPE = 1.3  # subthreshold slope factor
VTH0 = 0.65  # V
GAMMA_BODY = 0.45  # V^0.5
PHI_F2 = 0.8  # V, 2*phi_f
MU_COX = 200e-6  # A/V^2
LAMBDA = 0.08  # V^-1 at L_NORM
L_NORM = 1e-6  # m
COX_AREA = 4.5e-3  # F/m^2

W_CHAR = 2.0e-6  # deliberately not the real 2.8 um

# Drawn-to-effective width offset per side. The real PDK gives the
# NFET +10 nm and the PFET -10 nm, so the fixture uses opposite signs
# too and tests cannot accidentally assume they match.
WINT_NFET = 1.0e-8
WINT_PFET = -1.0e-8

CGBO_PER_L = 1e-13  # F/m, cgbo = CGBO * L_eff

# Overlap and junction capacitance per unit width, in F/m. Chosen near
# the measured GF180 values (cgdo about 0.19 fF/um, capbd about
# 0.6 fF/um) so tests exercise realistic ratios.
CGDO_PER_W = 1.9e-10
CGSO_PER_W = 2.0e-10
CJ_PER_W = 6.0e-10

# gm/ID ceiling implied by the law, ~29.75 1/V.
GMID_CEILING = 1.0 / (N_SLOPE * PHI_T)


def vth_of(VSB):
    """Threshold with body effect."""

    return VTH0 + GAMMA_BODY * (
        np.sqrt(VSB + PHI_F2) - np.sqrt(PHI_F2)
    )


def _inversion(VGS, VSB):
    """
    The EKV interpolation variable and its logistic derivative.

    q = ln(1 + exp(x)) with x = (VGS - VTH) / (2 n phi_t).
    """

    x = (VGS - vth_of(VSB)) / (2.0 * N_SLOPE * PHI_T)

    # log1p(exp(x)) without overflow for large x.
    q = np.logaddexp(0.0, x)

    dq = 1.0 / (1.0 + np.exp(-x))

    return q, dq


def analytic_id(*, W, L, VGS, VDS, VSB):
    """Drain current in A."""

    q, _ = _inversion(VGS, VSB)

    i0 = (
        2.0
        * N_SLOPE
        * MU_COX
        * PHI_T ** 2
        * (W / L)
    )

    return i0 * q ** 2 * (1.0 + LAMBDA * VDS * L_NORM / L)


def analytic_gm(*, W, L, VGS, VDS, VSB):
    """Transconductance in S, differentiated analytically."""

    q, dq = _inversion(VGS, VSB)

    current = analytic_id(
        W=W,
        L=L,
        VGS=VGS,
        VDS=VDS,
        VSB=VSB,
    )

    return current * dq / (q * N_SLOPE * PHI_T)


def analytic_gm_id(*, VGS, VSB):
    """
    gm/ID in 1/V.

    Independent of L and VDS by construction, which makes the
    cross-corner interpolation contract easy to assert.
    """

    q, dq = _inversion(VGS, VSB)

    return dq / (q * N_SLOPE * PHI_T)


def analytic_gds(*, W, L, VGS, VDS, VSB):
    """Output conductance in S."""

    current = analytic_id(
        W=W,
        L=L,
        VGS=VGS,
        VDS=VDS,
        VSB=VSB,
    )

    slope = LAMBDA * L_NORM / L

    return current * slope / (1.0 + slope * VDS)


def _body_factor(VSB):
    return GAMMA_BODY / (2.0 * np.sqrt(VSB + PHI_F2))


# ----------------------------------------------------------------------
# LUT construction
# ----------------------------------------------------------------------

def build_arrays(*, L, VSB, VDS, VGS, W=W_CHAR, extended=False):
    """
    Every quantity MOSLUT expects, on the (L, VSB, VDS, VGS) grid.
    """

    grid_l = L[:, None, None, None]
    grid_vsb = VSB[None, :, None, None]
    grid_vds = VDS[None, None, :, None]
    grid_vgs = VGS[None, None, None, :]

    shape = (
        len(L),
        len(VSB),
        len(VDS),
        len(VGS),
    )

    grid_l = np.broadcast_to(grid_l, shape)
    grid_vsb = np.broadcast_to(grid_vsb, shape)
    grid_vds = np.broadcast_to(grid_vds, shape)
    grid_vgs = np.broadcast_to(grid_vgs, shape)

    current = analytic_id(
        W=W,
        L=grid_l,
        VGS=grid_vgs,
        VDS=grid_vds,
        VSB=grid_vsb,
    )

    gm = analytic_gm(
        W=W,
        L=grid_l,
        VGS=grid_vgs,
        VDS=grid_vds,
        VSB=grid_vsb,
    )

    gds = analytic_gds(
        W=W,
        L=grid_l,
        VGS=grid_vgs,
        VDS=grid_vds,
        VSB=grid_vsb,
    )

    gmb = gm * _body_factor(grid_vsb)

    q, _ = _inversion(grid_vgs, grid_vsb)

    # vgsteff: the EKV effective overdrive, always positive.
    vov = 2.0 * N_SLOPE * PHI_T * q

    arrays = {
        "ID": current,
        "GM": gm,
        "GDS": gds,
        "GMB": gmb,
        "VTH": np.broadcast_to(
            vth_of(grid_vsb),
            shape,
        ),
        "VOV": vov,
    }

    # ------------------------------------------------------------------
    # Capacitance matrix, built so every row sums to zero exactly.
    # ------------------------------------------------------------------

    area = W * grid_l
    c_total = COX_AREA * area

    # Smooth inversion-dependent weights in (0, 1).
    inv = q / (1.0 + q)
    dep = 1.0 - inv

    # In saturation the channel pinches off from the drain and the
    # intrinsic gate-drain capacitance falls to almost zero (BSIM
    # reports about 1e-19 F for the GF180MCU nfet_03v3 we measured). We
    # reproduce this as it is why the overlap term dominates Cgd in
    # saturation, and why leaving the overlap out removes the Miller
    # effect, so without this factor the fixture would understate the
    # error that the real data shows.
    triode = np.clip(
        1.0 - grid_vds / np.maximum(vov, 1e-9),
        0.0,
        1.0,
    )

    off_diagonal = {
        "g": {
            "d": 0.05 * c_total * inv * triode,
            "s": 0.60 * c_total * inv,
            "b": 0.30 * c_total * dep,
        },
        "d": {
            "g": 0.20 * c_total * inv * triode,
            "s": 0.15 * c_total * inv,
            "b": 0.08 * c_total * dep,
        },
        "s": {
            "g": 0.55 * c_total * inv,
            "d": 0.12 * c_total * inv,
            "b": 0.10 * c_total * dep,
        },
        "b": {
            "g": 0.25 * c_total * dep,
            "d": 0.06 * c_total * dep,
            "s": 0.09 * c_total * dep,
        },
    }

    for row, entries in off_diagonal.items():
        diagonal = np.zeros(shape)

        for column, value in entries.items():
            # Off-diagonals keep their true negative sign, as the
            # characterised data does.
            arrays[f"C{row}{column}".upper()] = -value

            diagonal = diagonal + value

        arrays[f"C{row}{row}".upper()] = diagonal

    # ------------------------------------------------------------------
    # Terminal charges, summing to zero.
    # ------------------------------------------------------------------

    qg = c_total * vov

    qd = -0.20 * qg
    qs = -0.45 * qg
    qb = -(qg + qd + qs)

    arrays["QG"] = qg
    arrays["QD"] = qd
    arrays["QS"] = qs
    arrays["QB"] = qb

    if extended:
        # Overlap and junction capacitance, the terms BSIM reports
        # separately from the intrinsic charge matrix. The overlap is
        # proportional to the width and depends weakly on the bias,
        # while the junction capacitance falls with reverse bias.
        arrays["CGDO"] = CGDO_PER_W * W * (0.7 + 0.3 * inv)
        arrays["CGSO"] = CGSO_PER_W * W * (0.7 + 0.3 * inv)

        arrays["CAPBD"] = (
            CJ_PER_W * W / np.sqrt(1.0 + (grid_vds + grid_vsb) / 0.8)
        )
        arrays["CAPBS"] = (
            CJ_PER_W * W / np.sqrt(1.0 + grid_vsb / 0.8)
        )

        arrays["QINV"] = c_total * vov
        arrays["VDSAT"] = vov + 2.0 * PHI_T
        arrays["VDSEFF"] = np.minimum(grid_vds, arrays["VDSAT"])

        # Impact ionisation: negligible until VDS is well past vdsat.
        arrays["ISUB"] = current * 1e-4 * np.exp(
            -8.0 / np.maximum(grid_vds - arrays["VDSAT"], 1e-3)
        )

    return arrays


# ----------------------------------------------------------------------
# The demonstration pair
# ----------------------------------------------------------------------

DEMO_VDD = 3.3  # V

# Pelgrom constants of about the size a 3.3 V process has, in V*m and m,
# so the matching tab shows sensible numbers. They are made up like the
# rest of the device.
DEMO_CONSTANTS = {
    "nfet": {"avt": 5.0e-9, "abeta": 1.0e-8},
    "pfet": {"avt": 6.0e-9, "abeta": 1.2e-8},
}

DEMO_NOTE = (
    "A synthetic demonstration device from moslut.synthetic, which follows "
    "a closed-form EKV-style law. It is not a real process."
)


def demo_axes():
    """The demonstration grid, which is coarser than a real one so the
    pair is small (about 4 MB) and quick to write."""

    return {
        "L": 0.3e-6 * 1.35 ** np.arange(11),
        "VSB": np.linspace(0.0, 1.2, 4),
        "VDS": np.linspace(0.1, DEMO_VDD, 33),
        "VGS": np.linspace(0.0, DEMO_VDD, 133),
    }


def write_demo(directory):
    """
    Write a synthetic nfet and pfet pair of schema-2 tables to
    `directory` and return their paths as {"nfet": ..., "pfet": ...}.

    The tables carry the extended set of arrays, the supply and the
    Pelgrom constants, and their technology is "synthetic".
    """

    from . import database

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)

    axes = demo_axes()
    arrays = build_arrays(**axes, extended=True)
    L = axes["L"]

    paths = {}

    for device, wint in (("nfet", WINT_NFET), ("pfet", WINT_PFET)):
        paths[device] = database.write(
            directory / f"synthetic_{device}_demo_typical.npz",
            axes=axes,
            arrays={**arrays, "L_EFF": L.copy(), "CGBO": CGBO_PER_L * L},
            meta={
                "device_type": device,
                "technology": "synthetic",
                "device": f"demo_{device}",
                "model": f"synthetic_{device}",
                "corner": "typical",
                "W": W_CHAR,
                "W_eff": W_CHAR - 2.0 * wint,
                "nf": 1.0,
                "vdd": DEMO_VDD,
                "temperature": 27.0,
                "source": "moslut.synthetic",
                "notes": DEMO_NOTE,
                **DEMO_CONSTANTS[device],
            },
        )

    return paths
