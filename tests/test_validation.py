"""
A reduced run of examples/validate_against_spice.py, one nfet at one
point, which needs the GF180MCU tables in data/, ngspice on the PATH
and the PDK under PDK_ROOT, and is skipped otherwise.
"""

import importlib.util
import os
import shutil
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples" / "validate_against_spice.py"
TABLES = [
    ROOT / "data" / f"gf180mcu_{kind}_03v3_typical.npz"
    for kind in ("nfet", "pfet")
]


def _pdk_present():
    root = os.environ.get("PDK_ROOT")

    return bool(root) and (Path(root) / "gf180mcuD" / "libs.tech" / "ngspice").is_dir()


pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not all(path.exists() for path in TABLES)
        or shutil.which("ngspice") is None
        or not _pdk_present(),
        reason="needs the GF180MCU tables, ngspice and the PDK under PDK_ROOT",
    ),
]


def _script():
    spec = importlib.util.spec_from_file_location("validate_against_spice", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


def test_one_nfet_point_matches_ngspice(tmp_path):
    validate = _script()
    lut = validate.load_tables()["nfet"]

    # At the characterisation width only the interpolation is left, which
    # the full run puts below about 1 %.
    rows, skipped = validate.compare_devices(
        lut, tmp_path, gm_ids=(10.0,), lengths=(1.0e-6,), at_char_width=True
    )

    assert not skipped and len(rows) == 1

    for quantity in ("ID", "gm", "gds", "cgg"):
        assert abs(rows[0]["error"][quantity]) < 2.0, rows[0]["error"]
