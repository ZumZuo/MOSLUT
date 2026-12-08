"""
A tiny analytic LUT, so the library can be tested without the real
databases. The law it follows is in moslut.synthetic.

The real data/*.npz files are about 550 MB each and are not tracked, so
no test may depend on them. Instead this builds a ~40 kB .npz on the same
axes and with the same 26 quantities, filled from a closed-form
EKV-style law whose gm/ID is analytically known, strictly monotonically
decreasing in VGS, and bounded above by 1/(n*phi_t), which is the same
qualitative behaviour the characterised GF180 devices show.

As the law is closed form, the tests can assert exact values rather
than plausible ones.
"""

from pathlib import Path

import numpy as np
import pytest


# The law itself lives in moslut.synthetic, which `moslut ui --demo`
# also uses, and we take it from there so the numbers are the same.
from moslut.synthetic import (  # noqa: F401
    PHI_T,
    N_SLOPE,
    VTH0,
    GAMMA_BODY,
    PHI_F2,
    MU_COX,
    LAMBDA,
    L_NORM,
    COX_AREA,
    W_CHAR,
    WINT_NFET,
    WINT_PFET,
    CGBO_PER_L,
    CGDO_PER_W,
    CGSO_PER_W,
    CJ_PER_W,
    GMID_CEILING,
    vth_of,
    _inversion,
    analytic_id,
    analytic_gm,
    analytic_gm_id,
    analytic_gds,
    _body_factor,
)
from moslut import synthetic


def build_arrays(**grid):
    """
    synthetic.build_arrays() with the threshold set here, as a test may
    shift it by setting conftest.VTH0 (the corners in test_extended do).
    """

    saved = synthetic.VTH0
    synthetic.VTH0 = VTH0

    try:
        return synthetic.build_arrays(**grid)

    finally:
        synthetic.VTH0 = saved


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
    constants=None,
):
    """
    Write a synthetic LUT .npz and return its path. `constants` is a
    dict of the Pelgrom constants (avt, abeta, mismatch_dl, mismatch_dw)
    for the table to record, as a table built from a profile does.
    """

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
        **(constants or {}),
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


# The GF180MCU 3.3 V Pelgrom constants of the gf180mcu profile, single
# device, for the tests whose kits need mismatch data from their tables.
PELGROM = {
    "nfet": {
        "avt": 0.7071 * 0.007148e-6,
        "abeta": 0.7071 * 0.007008e-6,
        "mismatch_dl": 1.5e-7,
        "mismatch_dw": -1.0e-7,
    },
    "pfet": {
        "avt": 0.7071 * 0.006660e-6,
        "abeta": 0.7071 * 0.002833e-6,
        "mismatch_dl": 1.5e-7,
        "mismatch_dw": -1.0e-7,
    },
}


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

# The tables under the names `moslut characterise gf180mcu --out data`
# gives them, else the first-generation ones that were built before the
# profiles, so the slow tests run on whichever of the two we have. The
# numbers they pin hold for both, within what the two generations
# differ by.
REAL_LUT_NAMES = (
    {
        "nfet": "gf180mcu_nfet_03v3_typical.npz",
        "pfet": "gf180mcu_pfet_03v3_typical.npz",
    },
    {
        "nfet": "gf180_nfet_3v3_typical.npz",
        "pfet": "gf180_pfet_3v3_typical.npz",
    },
)


def _real_luts():
    for names in REAL_LUT_NAMES:
        paths = {device: DATA_DIR / name for device, name in names.items()}

        if all(path.exists() for path in paths.values()):
            return paths

    return {
        device: DATA_DIR / name
        for device, name in REAL_LUT_NAMES[0].items()
    }


REAL_LUTS = _real_luts()


def real_luts_available():
    return all(
        path.exists()
        for path in REAL_LUTS.values()
    )
