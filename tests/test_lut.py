"""
Device-layer tests against the synthetic analytic LUT.
"""

import numpy as np
import pytest

from moslut import MOSLUT
from moslut.design import cap, scale_to_width

from conftest import (
    W_CHAR,
    GMID_CEILING,
    analytic_gm,
    analytic_gm_id,
    analytic_id,
    vth_of,
)


# ----------------------------------------------------------------------
# Loading and validation
# ----------------------------------------------------------------------

def test_missing_database_says_how_to_build_one(tmp_path):
    """
    A clone has no databases, and running an example is the first thing
    it is used for.
    """

    absent = tmp_path / "gf180_nfet_3v3_typical.npz"

    with pytest.raises(FileNotFoundError) as caught:
        MOSLUT.load(absent)

    message = str(caught.value)

    assert f"No database at {absent}" in message
    assert "scripts/run_corners.sh" in message


def test_metadata_and_axes(lut):
    assert lut.device_type == "nfet"
    assert lut.technology == "synthetic"
    assert lut.W == pytest.approx(W_CHAR)

    expected_shape = (
        len(lut.L),
        len(lut.VSB),
        len(lut.VDS),
        len(lut.VGS),
    )

    for name in lut.BASE_QUANTITIES.values():
        assert getattr(lut, name).shape == expected_shape


def test_capacitance_rows_sum_to_zero(lut):
    for row in ("g", "d", "s", "b"):
        total = sum(
            lut.get(f"c{row}{column}")
            for column in ("g", "d", "s", "b")
        )

        assert np.allclose(total, 0.0, atol=1e-24)


def test_charges_sum_to_zero(lut):
    total = (
        lut.get("qg")
        + lut.get("qd")
        + lut.get("qs")
        + lut.get("qb")
    )

    assert np.allclose(total, 0.0, atol=1e-24)


# ----------------------------------------------------------------------
# lookup()
# ----------------------------------------------------------------------

def test_lookup_on_grid_matches_the_analytic_law(lut):
    L = lut.L[1]
    VSB = lut.VSB[1]
    VDS = lut.VDS[2]
    VGS = lut.VGS[20]

    kwargs = dict(L=L, VSB=VSB, VDS=VDS, VGS=VGS)

    assert lut.lookup("id", **kwargs) == pytest.approx(
        analytic_id(W=W_CHAR, **kwargs),
        rel=1e-12,
    )

    assert lut.lookup("gm", **kwargs) == pytest.approx(
        analytic_gm(W=W_CHAR, **kwargs),
        rel=1e-12,
    )

    assert lut.lookup("vth", **kwargs) == pytest.approx(
        vth_of(VSB),
        rel=1e-12,
    )


def test_derived_lookups_are_algebraically_consistent(lut):
    kwargs = dict(
        L=0.7e-6,
        VSB=0.3,
        VDS=1.5,
        VGS=1.1,
    )

    ID = lut.lookup("id", **kwargs)
    GM = lut.lookup("gm", **kwargs)
    GDS = lut.lookup("gds", **kwargs)

    assert lut.lookup("gm_id", **kwargs) == pytest.approx(GM / ID)
    assert lut.lookup("gm_gds", **kwargs) == pytest.approx(GM / GDS)
    assert lut.lookup("ro", **kwargs) == pytest.approx(1.0 / GDS)
    assert lut.lookup("vstar", **kwargs) == pytest.approx(2.0 * ID / GM)
    assert lut.lookup("id_w", **kwargs) == pytest.approx(ID / lut.W_eff)


def test_lookup_rejects_out_of_range_axes(lut):
    with pytest.raises(ValueError, match="outside LUT range"):
        lut.lookup("gm", L=10e-6, VDS=1.2, VGS=1.0)

    with pytest.raises(ValueError, match="outside LUT range"):
        lut.lookup("gm", L=lut.L[0], VDS=99.0, VGS=1.0)


def test_lookup_rejects_unknown_quantity(lut):
    with pytest.raises(ValueError, match="Unknown quantity"):
        lut.lookup("nonsense", L=lut.L[0], VDS=1.0, VGS=1.0)


# ----------------------------------------------------------------------
# gm/ID inversion
# ----------------------------------------------------------------------

def test_gmid_is_monotonically_decreasing_and_bounded(lut):
    curve = lut.get("gm_id")[1, 0, 2, :]

    finite = curve[np.isfinite(curve)]

    assert np.all(np.diff(finite) < 0)
    assert finite.max() < GMID_CEILING


def test_corner_solve_hits_the_requested_gmid(lut):
    solved = []

    for target in (5.0, 12.0, 20.0):
        corner = lut._corner_op_by_gmid(target, 1, 1, 2)

        assert corner["gm"] / corner["id"] == pytest.approx(
            target,
            abs=1e-9,
        )

        # The solved VGS must lie on the grid's span, and gm/ID is
        # monotone, so a higher target must sit at a lower VGS. The
        # comparison against the continuous analytic law belongs in
        # test_corner_solve_converges_as_the_vgs_grid_refines: on a
        # coarse grid the solve is exact on the piecewise-linear
        # interpolant, not on the underlying law.
        assert lut.VGS[0] <= corner["VGS"] <= lut.VGS[-1]

        solved.append(corner["VGS"])

    assert solved == sorted(solved, reverse=True)


def test_corner_solve_converges_as_the_vgs_grid_refines(tmp_path):
    """
    The residual against the analytic law is discretization error, so
    refining VGS must shrink it roughly quadratically.
    """

    from conftest import write_lut

    errors = []

    for n_vgs in (41, 161):
        path = write_lut(
            tmp_path / f"refine_{n_vgs}.npz",
            n_vgs=n_vgs,
        )

        refined = MOSLUT.load(path)

        corner = refined._corner_op_by_gmid(12.0, 1, 1, 2)

        errors.append(
            abs(
                analytic_gm_id(
                    VGS=corner["VGS"],
                    VSB=refined.VSB[1],
                )
                - 12.0
            )
        )

    assert errors[1] < errors[0] / 8.0


def test_lookup_by_gmid_on_grid_equals_the_corner_solve(lut):
    corner = lut._corner_op_by_gmid(15.0, 2, 1, 3)

    op = lut.lookup_by_gmid(
        15.0,
        L=lut.L[2],
        VSB=lut.VSB[1],
        VDS=lut.VDS[3],
    )

    assert op["VGS"] == corner["VGS"]

    for quantity in lut.BASE_QUANTITIES:
        assert op[quantity] == corner[quantity]


def test_lookup_by_gmid_midpoint_is_the_corner_mean(lut):
    """
    The documented contract of _axis_weights plus the weighted sum:
    halfway between two L grid points, every accumulated quantity is
    the arithmetic mean of the two corner solves.
    """

    low = lut._corner_op_by_gmid(12.0, 0, 0, 1)
    high = lut._corner_op_by_gmid(12.0, 1, 0, 1)

    op = lut.lookup_by_gmid(
        12.0,
        L=0.5 * (lut.L[0] + lut.L[1]),
        VSB=lut.VSB[0],
        VDS=lut.VDS[1],
    )

    assert op["VGS"] == pytest.approx(
        0.5 * (low["VGS"] + high["VGS"]),
        rel=1e-12,
    )

    for quantity in lut.BASE_QUANTITIES:
        assert op[quantity] == pytest.approx(
            0.5 * (low[quantity] + high[quantity]),
            rel=1e-12,
        )


def test_lookup_by_gmid_rejects_non_positive_target(lut):
    with pytest.raises(ValueError, match="must be positive"):
        lut.lookup_by_gmid(0.0, L=lut.L[0], VDS=1.0)

    with pytest.raises(ValueError, match="must be positive"):
        lut.lookup_by_gmid(-3.0, L=lut.L[0], VDS=1.0)


def test_unreachable_gmid_error_names_the_corner_and_the_range(lut):
    with pytest.raises(ValueError) as excinfo:
        lut.lookup_by_gmid(
            GMID_CEILING + 5.0,
            L=0.5e-6,
            VDS=1.0,
        )

    message = str(excinfo.value)

    assert "corner" in message
    assert "reachable at every bracketing corner" in message
    assert "um" in message


def test_gmid_range_brackets_what_can_be_solved(lut):
    low, high = lut.gmid_range(L=0.5e-6, VDS=1.0)

    assert 0.0 < low < high < GMID_CEILING

    # Just inside the range solves; comfortably outside does not.
    lut.lookup_by_gmid(0.5 * (low + high), L=0.5e-6, VDS=1.0)

    with pytest.raises(ValueError):
        lut.lookup_by_gmid(high * 1.5, L=0.5e-6, VDS=1.0)


def test_corner_cache_returns_equal_but_independent_dicts(lut):
    first = lut._corner_op_by_gmid(10.0, 1, 0, 1)
    first["gm"] = 0.0

    second = lut._corner_op_by_gmid(10.0, 1, 0, 1)

    assert second["gm"] != 0.0


# ----------------------------------------------------------------------
# Validity mask
# ----------------------------------------------------------------------

def test_valid_mask_shape_and_opt_in(lut):
    assert lut.valid.shape == lut.ID.shape
    assert lut.valid.dtype == bool

    # Masking can only narrow the reachable range.
    wide = lut.gmid_range(L=lut.L[1], VDS=lut.VDS[2])
    narrow = lut.gmid_range(
        L=lut.L[1],
        VDS=lut.VDS[2],
        use_valid=True,
    )

    assert narrow[0] >= wide[0]
    assert narrow[1] <= wide[1]


def test_valid_setter_checks_shape(lut):
    with pytest.raises(ValueError, match="Validity mask has shape"):
        lut.valid = np.ones((3, 3), dtype=bool)


def test_set_valid_criteria_clears_the_corner_cache(lut):
    lut._corner_op_by_gmid(10.0, 1, 0, 1)
    assert lut._corner_cache

    lut.set_valid_criteria(id_w_floor=1e-2)

    assert not lut._corner_cache
    assert lut.valid_criteria["id_w_floor"] == 1e-2


# ----------------------------------------------------------------------
# size()
# ----------------------------------------------------------------------

def test_size_is_internally_consistent(lut):
    ID = 50e-6

    sized = lut.size(
        ID=ID,
        gm_id=14.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    # Current density is per effective width, so that is what the
    # sizing solves for; the drawn width carries the process offset.
    assert sized["W_eff"] * sized["id_w"] == pytest.approx(ID, rel=1e-12)
    assert sized["W"] == pytest.approx(sized["W_eff"] + lut.dW, rel=1e-12)
    assert sized["gm"] == pytest.approx(sized["gm_id"] * ID, rel=1e-12)
    assert sized["gds"] == pytest.approx(
        sized["gm"] / sized["gm_gds"],
        rel=1e-12,
    )
    assert sized["ro"] == pytest.approx(1.0 / sized["gds"], rel=1e-12)


def test_size_rejects_zero_current(lut):
    with pytest.raises(ValueError, match="non-zero"):
        lut.size(ID=0.0, gm_id=10.0, L=lut.L[0], VDS=1.0)


def test_size_reports_the_characterization_width(lut):
    sized = lut.size(
        ID=50e-6,
        gm_id=14.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    assert sized["W_char"] == pytest.approx(lut.W)
    assert sized["W"] != pytest.approx(sized["W_char"])


def test_scale_to_width_fixes_the_mixed_width_dict(lut):
    """
    Regression: size() scales only ID/gm/gds/ro, so the capacitances
    and the lower-case "id" stay at W_char. scale_to_width() must
    reconcile them.
    """

    sized = lut.size(
        ID=50e-6,
        gm_id=14.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    assert scale_to_width(sized, "cgg") == pytest.approx(
        sized["cgg_w"] * sized["W"],
        rel=1e-12,
    )

    assert scale_to_width(sized, "id") == pytest.approx(
        sized["ID"],
        rel=1e-12,
    )

    # The unscaled entry really is at the characterization width.
    assert sized["cgg"] == pytest.approx(
        sized["cgg_w"] * sized["W_char"],
        rel=1e-12,
    )


def test_cap_is_positive_despite_negative_matrix_entries(lut):
    sized = lut.size(
        ID=50e-6,
        gm_id=14.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    assert sized["cgs"] < 0.0
    assert cap(sized, "cgs") > 0.0
    assert cap(sized, "cgs") == pytest.approx(-scale_to_width(sized, "cgs"))


def test_scale_to_width_refuses_already_scaled_and_wrong_dicts(lut):
    sized = lut.size(
        ID=50e-6,
        gm_id=14.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    for quantity in ("gm", "gds", "ro", "ID", "W"):
        with pytest.raises(ValueError, match="already scaled"):
            scale_to_width(sized, quantity)

    op = lut.lookup_by_gmid(14.0, L=lut.L[1], VDS=lut.VDS[2])

    with pytest.raises(ValueError, match="size\\(\\) result"):
        scale_to_width(op, "cgg")


# ----------------------------------------------------------------------
# Interpolation plumbing
# ----------------------------------------------------------------------

def test_axis_weights_exact_hit_and_bracket(lut):
    assert lut._axis_weights(lut.VDS, lut.VDS[2], "VDS") == [(2, 1.0)]

    weights = lut._axis_weights(
        lut.VDS,
        0.5 * (lut.VDS[1] + lut.VDS[2]),
        "VDS",
    )

    assert [index for index, _ in weights] == [1, 2]
    assert sum(weight for _, weight in weights) == pytest.approx(1.0)


def test_available_quantities_covers_base_and_derived(lut):
    available = set(lut.available_quantities)

    assert set(lut.BASE_QUANTITIES) <= available
    assert lut.DERIVED_QUANTITIES <= available


def test_load_classmethod_matches_constructor(synthetic_nfet_path):
    assert isinstance(MOSLUT.load(synthetic_nfet_path), MOSLUT)
