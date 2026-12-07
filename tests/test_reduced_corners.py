"""
Corners whose tables carry different arrays.

A corner's table may carry less than another's, as an imported table
may. The blocks then leave out at that corner what its table can't give
and say so, and the corner envelope has to say the same: which corners
a metric is missing at, and the warnings each corner gave. A table that
lacks an array the evaluation reads is not a corner that could not be
biased, so the MissingQuantity goes through.
"""

import io

import pytest

from conftest import MINIMAL_ARRAYS, TOTALS_ARRAYS, write_lut, write_reduced_lut

from moslut.blocks import common_source
from moslut.corners import CornerSet, print_worst_case, worst_case
from moslut.lut import MissingQuantity


def _corner_set(directory, kinds, nominal="typical"):
    """
    One corner per entry of `kinds`, corner -> "extended", "minimal" or
    "totals", all on the same analytic law, so any spread between them
    comes only from what their tables carry.
    """

    directory.mkdir(parents=True, exist_ok=True)

    for corner, kind in kinds.items():
        for device in ("nfet", "pfet"):
            path = directory / f"gf180_{device}_3v3_{corner}.npz"

            if kind == "extended":
                write_lut(
                    path,
                    device_type=device,
                    model=f"synthetic_{device}",
                    extended=True,
                    corner=corner,
                )
            else:
                write_reduced_lut(
                    path,
                    keep=MINIMAL_ARRAYS if kind == "minimal" else TOTALS_ARRAYS,
                    device_type=device,
                    corner=corner,
                )

    return CornerSet.load(
        directory, VDD=3.3, corners=list(kinds), nominal=nominal
    )


def _common_source(kit):
    return common_source(
        kit,
        device="n",
        load="current_source",
        ID=50e-6,
        gm_id=12.0,
        L=kit.nmos.L[1],
        CL=1e-12,
        gm_id_load=10.0,
        L_load=kit.pmos.L[1],
        V_out_dc=1.65,
    )


def _reads_gmb(kit):
    op = kit.nmos.size(gm_id=12.0, L=kit.nmos.L[1], VDS=1.2, ID=50e-6)

    return {"topology": "probe", "gm": op["gm"], "gmb_gm": op["gmb_gm"]}


@pytest.mark.parametrize("nominal", ["typical", "ss"])
def test_a_missing_array_is_not_a_corner_that_failed(tmp_path, nominal):
    corners = _corner_set(
        tmp_path, {"typical": "extended", "ss": "minimal"}, nominal=nominal
    )

    with pytest.raises(MissingQuantity) as caught:
        worst_case(_reads_gmb, corners)

    assert caught.value.missing == ("gmb",)
    assert "synthetic_nfet (ss)" in str(caught.value)


def test_the_envelope_says_which_corners_a_metric_is_missing_at(tmp_path):
    corners = _corner_set(
        tmp_path,
        {"typical": "minimal", "ff": "extended", "ss": "totals"},
    )

    summary = worst_case(_common_source, corners)
    envelope = summary["envelope"]

    # The nominal table has no capacitance, but the other two do, so
    # their bandwidth is still summarised and says it is not at typical.
    assert "GBW" not in summary["nominal"]
    assert envelope["GBW"]["missing_corners"] == ["typical"]
    assert {envelope["GBW"]["min_corner"], envelope["GBW"]["max_corner"]} \
        <= {"ff", "ss"}

    # What every corner gives is missing nowhere.
    assert envelope["Av"]["missing_corners"] == []

    # The warnings of each corner come along, with the corner in front
    # of a warning that does not hold at every corner.
    nominal_warnings = summary["corners"]["typical"]["warnings"]

    assert nominal_warnings
    assert all(
        f"typical: {text}" in summary["warnings"]
        for text in nominal_warnings
    )


def test_the_keys_of_a_full_set_are_the_nominal_ones(tmp_path):
    corners = _corner_set(
        tmp_path, {"typical": "extended", "ff": "extended", "ss": "extended"}
    )

    summary = worst_case(_common_source, corners)

    assert list(summary["envelope"]) == [
        key for key, value in summary["nominal"].items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        and key in summary["envelope"]
    ]
    assert all(
        entry["missing_corners"] == []
        for entry in summary["envelope"].values()
    )
    assert summary["warnings"] == summary["nominal"].get("warnings", [])


def test_print_worst_case_shows_the_missing_corners_and_warnings(tmp_path):
    corners = _corner_set(
        tmp_path,
        {"typical": "minimal", "ff": "extended"},
    )

    summary = worst_case(_common_source, corners)

    out = io.StringIO()
    print_worst_case(summary, keys=["Av", "GBW", "nothing"], file=out)
    text = out.getvalue()

    gbw = next(line for line in text.splitlines() if line.startswith("GBW"))

    assert "not at typical" in gbw
    assert "nothing" in text and "not reported at any corner" in text
    assert "Warnings" in text
    assert summary["warnings"][0] in text
