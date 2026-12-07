"""
A tiny analytic LUT, so the library can be tested without the real
databases.

The real data/*.npz files are about 550 MB each and are not tracked, so
no test may depend on them. Instead this builds a ~40 kB .npz on the same
axes and with the same 26 quantities, filled from a closed-form
EKV-style law whose gm/ID is analytically known, strictly monotonically
decreasing in VGS, and bounded above by 1/(n*phi_t) -- the same
qualitative behaviour the characterised GF180 devices show.

Because the law is closed form, tests can assert exact values rather
than plausible ones.
"""

from pathlib import Path

import numpy as np
import pytest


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
    # INTRINSIC gate-drain capacitance collapses towards zero -- BSIM
    # reports about 1e-19 F for the real device. Reproducing that
    # matters: it is exactly why the overlap term dominates Cgd in
    # saturation, and why omitting the overlap kills the Miller
    # effect. Without this factor the fixture would understate the
    # error the real data shows.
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
        # separately from the intrinsic charge matrix. Overlap is
        # width-proportional and weakly bias dependent; junction
        # capacitance falls with reverse bias.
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


def write_lut(
    path,
    *,
    device_type="nfet",
    model="synthetic_nfet",
    technology="synthetic",
    W=W_CHAR,
    n_l=4,
    n_vsb=3,
    n_vds=5,
    n_vgs=41,
    extended=False,
    dtype="float64",
    corner="typical",
):
    """Write a synthetic LUT .npz and return its path."""

    L = 0.3e-6 * 1.8 ** np.arange(n_l)
    VSB = np.linspace(0.0, 1.0, n_vsb)
    VDS = np.linspace(0.2, 3.0, n_vds)
    VGS = np.linspace(0.0, 3.3, n_vgs)

    arrays = build_arrays(
        L=L,
        VSB=VSB,
        VDS=VDS,
        VGS=VGS,
        W=W,
        extended=extended,
    )

    arrays = {
        name: values.astype(dtype)
        for name, values in arrays.items()
    }

    wint = WINT_PFET if device_type == "pfet" else WINT_NFET

    np.savez_compressed(
        path,
        device_type=device_type,
        technology=technology,
        model=model,
        corner=corner,
        W_EFF=W - 2.0 * wint,
        NF=1.0,
        L_EFF=L.copy(),
        CGBO=CGBO_PER_L * L,
        L=L,
        VSB=VSB,
        VDS=VDS,
        VGS=VGS,
        W=W,
        **arrays,
    )

    return path


# ----------------------------------------------------------------------
# Fixtures
# ----------------------------------------------------------------------

@pytest.fixture(scope="session")
def synthetic_nfet_path(tmp_path_factory):
    directory = tmp_path_factory.mktemp("moslut")

    return write_lut(directory / "synthetic_nfet.npz")


@pytest.fixture(scope="session")
def synthetic_pfet_path(tmp_path_factory):
    directory = tmp_path_factory.mktemp("moslut")

    return write_lut(
        directory / "synthetic_pfet.npz",
        device_type="pfet",
        model="synthetic_pfet",
    )


@pytest.fixture
def lut(synthetic_nfet_path):
    from moslut import MOSLUT

    return MOSLUT.load(synthetic_nfet_path)


@pytest.fixture(scope="session")
def extended_nfet_path(tmp_path_factory):
    """A synthetic LUT that also carries overlap and junction terms."""

    directory = tmp_path_factory.mktemp("moslut_ext")

    return write_lut(
        directory / "synthetic_nfet_extended.npz",
        extended=True,
    )


@pytest.fixture(scope="session")
def extended_pfet_path(tmp_path_factory):
    directory = tmp_path_factory.mktemp("moslut_ext")

    return write_lut(
        directory / "synthetic_pfet_extended.npz",
        device_type="pfet",
        model="synthetic_pfet",
        extended=True,
    )


@pytest.fixture
def extended_lut(extended_nfet_path):
    from moslut import MOSLUT

    return MOSLUT.load(extended_nfet_path)


@pytest.fixture
def extended_kit(extended_nfet_path, extended_pfet_path):
    from moslut import MOSLUT
    from moslut.design import DesignKit

    return DesignKit(
        nmos=MOSLUT.load(extended_nfet_path),
        pmos=MOSLUT.load(extended_pfet_path),
        VDD=3.3,
        name="synthetic extended",
    )


@pytest.fixture
def kit(synthetic_nfet_path, synthetic_pfet_path):
    from moslut import MOSLUT
    from moslut.design import DesignKit

    return DesignKit(
        nmos=MOSLUT.load(synthetic_nfet_path),
        pmos=MOSLUT.load(synthetic_pfet_path),
        VDD=3.3,
        name="synthetic",
    )


# ----------------------------------------------------------------------
# Reduced tables, written in the schema-2 format
# ----------------------------------------------------------------------

# A table has to carry only ID, GM and GDS, and a table imported from
# another tool often has positive total capacitances in place of the
# intrinsic matrix. These two kinds are what the tests use to check
# that each feature either works without the arrays it doesn't need or
# says which one it is missing.

MINIMAL_ARRAYS = ("ID", "GM", "GDS")

# This is a table that stores the six totals, such as one exported to
# CSV by a tool that adds the parts up itself, which has the body
# effect, the threshold and the positive totals, with no intrinsic
# matrix, charges, overlaps or saturation voltages.
TOTALS_ARRAYS = (
    "ID", "GM", "GDS", "GMB", "VTH",
    "CGG_TOT", "CGD_TOT", "CGS_TOT", "CGB_TOT", "CDB_TOT", "CSB_TOT",
)


def reduced_arrays(*, L, VSB, VDS, VGS, W=W_CHAR):
    """
    The extended fixture's arrays plus the six totals assembled from
    its parts, so that a totals-only table gives the same numbers as
    the full one.
    """

    arrays = build_arrays(L=L, VSB=VSB, VDS=VDS, VGS=VGS, W=W, extended=True)

    arrays["CGG_TOT"] = arrays["CGG"] + arrays["CGSO"] + arrays["CGDO"]
    arrays["CGD_TOT"] = np.abs(arrays["CGD"]) + arrays["CGDO"]
    arrays["CGS_TOT"] = np.abs(arrays["CGS"]) + arrays["CGSO"]
    arrays["CGB_TOT"] = np.abs(arrays["CGB"])
    arrays["CDB_TOT"] = np.abs(arrays["CDB"]) + arrays["CAPBD"]
    arrays["CSB_TOT"] = np.abs(arrays["CSB"]) + arrays["CAPBS"]

    return arrays


def write_reduced_lut(
    path,
    *,
    keep,
    device_type="nfet",
    W=W_CHAR,
    n_l=4,
    n_vsb=3,
    n_vds=5,
    n_vgs=41,
    corner="typical",
    meta=None,
):
    """
    Write a schema-2 table through database.write() that carries only
    the arrays named in `keep`, on the same grid as write_lut(), and
    return its path.
    """

    from moslut import database

    L = 0.3e-6 * 1.8 ** np.arange(n_l)
    VSB = np.linspace(0.0, 1.0, n_vsb)
    VDS = np.linspace(0.2, 3.0, n_vds)
    VGS = np.linspace(0.0, 3.3, n_vgs)

    arrays = reduced_arrays(L=L, VSB=VSB, VDS=VDS, VGS=VGS, W=W)

    wint = WINT_PFET if device_type == "pfet" else WINT_NFET

    return database.write(
        path,
        axes={"L": L, "VSB": VSB, "VDS": VDS, "VGS": VGS},
        arrays={name: arrays[name] for name in keep},
        meta={
            "device_type": device_type,
            "technology": "synthetic",
            "model": f"synthetic_{device_type}",
            "corner": corner,
            "W": W,
            "W_eff": W - 2.0 * wint,
            "nf": 1.0,
            "vdd": 3.3,
            **(meta or {}),
        },
        dtype="float64",
    )


@pytest.fixture(scope="session")
def minimal_nfet_path(tmp_path_factory):
    """A schema-2 NFET table with only ID, GM and GDS."""

    directory = tmp_path_factory.mktemp("minimal")

    return write_reduced_lut(
        directory / "minimal_nfet.npz",
        keep=MINIMAL_ARRAYS,
    )


@pytest.fixture(scope="session")
def minimal_pfet_path(tmp_path_factory):
    directory = tmp_path_factory.mktemp("minimal")

    return write_reduced_lut(
        directory / "minimal_pfet.npz",
        keep=MINIMAL_ARRAYS,
        device_type="pfet",
    )


@pytest.fixture
def minimal_lut(minimal_nfet_path):
    from moslut.lut import MOSLUT

    return MOSLUT.load(minimal_nfet_path)


@pytest.fixture
def minimal_kit(minimal_nfet_path, minimal_pfet_path):
    from moslut.design import DesignKit
    from moslut.lut import MOSLUT

    return DesignKit(
        nmos=MOSLUT.load(minimal_nfet_path),
        pmos=MOSLUT.load(minimal_pfet_path),
        VDD=3.3,
        name="synthetic minimal",
    )


@pytest.fixture(scope="session")
def totals_nfet_path(tmp_path_factory):
    """A schema-2 NFET table with gmb, vth and the six totals."""

    directory = tmp_path_factory.mktemp("totals")

    return write_reduced_lut(
        directory / "totals_nfet.npz",
        keep=TOTALS_ARRAYS,
    )


@pytest.fixture(scope="session")
def totals_pfet_path(tmp_path_factory):
    directory = tmp_path_factory.mktemp("totals")

    return write_reduced_lut(
        directory / "totals_pfet.npz",
        keep=TOTALS_ARRAYS,
        device_type="pfet",
    )


@pytest.fixture
def totals_lut(totals_nfet_path):
    from moslut.lut import MOSLUT

    return MOSLUT.load(totals_nfet_path)


@pytest.fixture
def totals_kit(totals_nfet_path, totals_pfet_path):
    from moslut.design import DesignKit
    from moslut.lut import MOSLUT

    return DesignKit(
        nmos=MOSLUT.load(totals_nfet_path),
        pmos=MOSLUT.load(totals_pfet_path),
        VDD=3.3,
        name="synthetic totals",
    )


# ----------------------------------------------------------------------
# Real-LUT access, for tests marked slow
# ----------------------------------------------------------------------

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

REAL_LUTS = {
    "nfet": DATA_DIR / "gf180_nfet_3v3_typical.npz",
    "pfet": DATA_DIR / "gf180_pfet_3v3_typical.npz",
}


def real_luts_available():
    return all(
        path.exists()
        for path in REAL_LUTS.values()
    )
