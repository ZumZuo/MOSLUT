"""
Device-layer tests against the synthetic analytic LUT.
"""

import pickle

import numpy as np
import pytest

import moslut
from moslut import MOSLUT, MissingQuantity, OperatingPoint, database
from moslut.design import cap, scale_to_width

from conftest import (
    W_CHAR,
    GMID_CEILING,
    MINIMAL_ARRAYS,
    TOTALS_ARRAYS,
    WINT_NFET,
    analytic_gm,
    analytic_gm_id,
    analytic_id,
    reduced_arrays,
    vth_of,
    write_reduced_lut,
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
    assert "moslut characterise" in message
    assert "docs/ngspice.md" in message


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
        # test_corner_solve_converges_as_the_vgs_grid_refines, as on a
        # coarse grid the solve is exact on the piecewise-linear
        # interpolant and not on the underlying law.
        assert lut.VGS[0] <= corner["VGS"] <= lut.VGS[-1]

        solved.append(corner["VGS"])

    assert solved == sorted(solved, reverse=True)


def test_corner_solve_converges_as_the_vgs_grid_refines(tmp_path):
    """
    The residual against the analytic law is discretisation error, so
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

    # Just inside the range solves, while comfortably outside does not.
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
    # sizing solves for, and the drawn width carries the process offset.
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


def test_size_reports_the_characterisation_width(lut):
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

    # The unscaled entry really is at the characterisation width.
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
    assert set(lut.DERIVED) <= available


def test_load_classmethod_matches_constructor(synthetic_nfet_path):
    assert isinstance(MOSLUT.load(synthetic_nfet_path), MOSLUT)


# ----------------------------------------------------------------------
# Tables that carry less: what they hold
# ----------------------------------------------------------------------

def _grid():
    """The axes of the fixtures in conftest.py."""

    return {
        "L": 0.3e-6 * 1.8 ** np.arange(4),
        "VSB": np.linspace(0.0, 1.0, 3),
        "VDS": np.linspace(0.2, 3.0, 5),
        "VGS": np.linspace(0.0, 3.3, 41),
    }


def _rewrite(source, target, **changes):
    """
    Copy the members of the .npz at `source` into `target` with
    `changes` put in, or taken out where the value is None, and return
    `target`.
    """

    with np.load(source) as data:
        members = {name: data[name] for name in data.files}

    for name, value in changes.items():
        if value is None:
            members.pop(name, None)
        else:
            members[name] = value

    np.savez_compressed(target, **members)

    return target


def test_minimal_and_totals_tables_load(minimal_lut, totals_lut):
    assert minimal_lut.primitives == {"id": "ID", "gm": "GM", "gds": "GDS"}

    assert totals_lut.primitives == {
        name.lower(): name for name in TOTALS_ARRAYS
    }

    for table in (minimal_lut, totals_lut):
        assert table.schema == 2
        assert table.device_type == "nfet"
        assert table.technology == "synthetic"
        assert table.model == "synthetic_nfet"
        assert table.device == "synthetic_nfet"
        assert table.corner == "typical"
        assert table.vdd == 3.3
        assert table.temperature is None
        assert table.constants == {}
        assert table.present_optional == {}
        assert table.W == W_CHAR
        assert table.W_eff == W_CHAR - 2.0 * WINT_NFET
        assert table.dtype == np.float64

    assert repr(minimal_lut) == (
        "MOSLUT(nfet synthetic_nfet (typical), 3 quantities, "
        "minimal_nfet.npz)"
    )


def test_table_that_carries_every_array_can_give_everything(tmp_path):
    axes = _grid()
    arrays = reduced_arrays(**axes)
    arrays["STH"] = 1e-24 * arrays["GM"]
    arrays["SFL"] = 1e-12 * arrays["ID"] ** 2

    path = database.write(
        tmp_path / "everything.npz",
        axes=axes,
        arrays=arrays,
        meta={"device_type": "nfet", "W": W_CHAR},
    )

    table = MOSLUT.load(path)

    for quantity in KNOWN:
        assert table.has(quantity), quantity

    # Every total is stored, so none is assembled.
    assert table.available_totals == {name: None for name in MOSLUT.TOTALS}


def test_first_generation_table_without_technology_or_model_loads(
    tmp_path, lut, synthetic_nfet_path
):
    path = _rewrite(
        synthetic_nfet_path,
        tmp_path / "anonymous.npz",
        technology=None,
        model=None,
    )

    table = MOSLUT.load(path)

    assert table.schema == 1
    assert table.technology is None
    assert table.model is None
    assert table.device is None
    assert table.label == "anonymous (typical)"

    np.testing.assert_array_equal(table.get("gm_id"), lut.get("gm_id"))


def test_text_stored_as_bytes_is_read_as_text(tmp_path, synthetic_nfet_path):
    path = _rewrite(
        synthetic_nfet_path,
        tmp_path / "bytes.npz",
        device_type=np.bytes_(b"NFET"),
        corner=np.bytes_(b"tt"),
    )

    table = MOSLUT.load(path)

    assert table.device_type == "nfet"
    assert table.corner == "tt"


@pytest.mark.parametrize(
    "changes, defect",
    [
        ({"schema": 3},
         "it is schema 3, which is newer than the schema 2 that this "
         "version of moslut reads."),
        ({"device_type": "nmos"},
         "device_type must be 'nfet' or 'pfet', not 'nmos'."),
        ({"GM": np.zeros((4, 3, 5, 40))},
         "GM has shape (4, 3, 5, 40), but the axes make the grid "
         "(4, 3, 5, 41)."),
        ({"W_EFF": np.array([1.98e-6, 1.98e-6])},
         "W_EFF is not a single number."),
        ({"GDS": np.zeros((4, 3, 5, 41), dtype=complex)},
         "GDS holds complex128, not real numbers."),
    ],
    ids=["newer schema", "device_type", "wrong shape", "W_EFF", "complex"],
)
def test_table_with_a_defect_is_refused_with_what_describe_found(
    tmp_path, synthetic_nfet_path, changes, defect
):
    path = _rewrite(synthetic_nfet_path, tmp_path / "defective.npz",
                    **changes)

    assert database.describe(path)["defects"] == [defect]

    with pytest.raises(ValueError) as caught:
        MOSLUT.load(path)

    assert str(caught.value) == f"defective.npz cannot be loaded: {defect}"


def test_file_without_a_required_array_is_not_a_table(
    tmp_path, synthetic_nfet_path
):
    path = _rewrite(synthetic_nfet_path, tmp_path / "no_gds.npz", GDS=None)

    with pytest.raises(ValueError) as caught:
        MOSLUT.load(path)

    assert str(caught.value) == f"{path} is not a moslut table: it has no 'GDS'."


def test_label_names_the_table_and_its_corner(tmp_path, minimal_lut):
    assert minimal_lut.label == "synthetic_nfet (typical)"

    for corner in (None, "unspecified"):
        table = MOSLUT.load(
            write_reduced_lut(
                tmp_path / "no_corner.npz",
                keep=MINIMAL_ARRAYS,
                meta={"corner": corner},
            )
        )

        assert table.corner == "unspecified"
        assert table.label == "synthetic_nfet"

    named = MOSLUT.load(
        write_reduced_lut(
            tmp_path / "named.npz",
            keep=MINIMAL_ARRAYS,
            meta={"device": "nfet_03v3"},
        )
    )

    assert named.device == "nfet_03v3"
    assert named.model == "synthetic_nfet"
    assert named.label == "nfet_03v3 (typical)"


def test_constants_supply_and_temperature_come_from_the_table(tmp_path, lut):
    path = write_reduced_lut(
        tmp_path / "recorded.npz",
        keep=MINIMAL_ARRAYS,
        meta={
            "vdd": 5.0,
            "temperature": 27.0,
            "avt": 5e-9,
            "abeta": 7e-9,
            "mismatch_dl": 1.5e-7,
            "mismatch_dw": -1e-7,
            "simulator": "ngspice-45",
        },
    )

    table = MOSLUT.load(path)

    assert table.vdd == 5.0
    assert table.temperature == 27.0

    assert table.constants == {
        "avt": 5e-9,
        "abeta": 7e-9,
        "mismatch_dl": 1.5e-7,
        "mismatch_dw": -1e-7,
    }

    assert table.provenance["simulator"] == "ngspice-45"
    assert table.provenance["generator"] == f"moslut {moslut.__version__}"
    assert "created" in table.provenance

    # Only what is recorded is given.
    partial = MOSLUT.load(
        write_reduced_lut(
            tmp_path / "avt_only.npz",
            keep=MINIMAL_ARRAYS,
            meta={"avt": 5e-9},
        )
    )

    assert partial.constants == {"avt": 5e-9}

    # A first-generation table records none of them.
    assert lut.schema == 1
    assert lut.constants == {}
    assert lut.provenance == {}
    assert lut.vdd is None
    assert lut.temperature is None


# ----------------------------------------------------------------------
# What a table can give
# ----------------------------------------------------------------------

# Every name a table could give, whether or not a given one does.
KNOWN = sorted(
    set(database.BY_KEY) | set(MOSLUT.DERIVED) | set(MOSLUT.TOTALS) | {"ft"}
)

def test_every_derived_quantity_says_what_it_is():
    # The interface shows these beside each quantity and in its glossary,
    # so a quantity derived without one would be offered unexplained.
    assert set(MOSLUT.DERIVED_MEANINGS) == set(MOSLUT.DERIVED) | {"ft"}

    for name, (unit, meaning, formula) in MOSLUT.DERIVED_MEANINGS.items():
        assert meaning and formula, name
        assert isinstance(unit, str), name


# These two we computed with the code at 68983a4, before the table
# format changed, and a table that carries everything it carried then
# must offer exactly the same, in the same order.
BASE_AVAILABLE = (
    "id", "gm", "gds", "gmb", "vth", "vov",
    "cgg", "cgd", "cgs", "cgb", "cdg", "cdd", "cds", "cdb",
    "csg", "csd", "css", "csb", "cbg", "cbd", "cbs", "cbb",
    "qg", "qd", "qs", "qb",
    "cgg_w", "ft_est", "gds_id", "gds_w", "gm_gds", "gm_id", "gm_w",
    "gmb_gm", "id_w", "ro", "vstar",
)

EXTENDED_AVAILABLE = (
    "id", "gm", "gds", "gmb", "vth", "vov",
    "cgg", "cgd", "cgs", "cgb", "cdg", "cdd", "cds", "cdb",
    "csg", "csd", "css", "csb", "cbg", "cbd", "cbs", "cbb",
    "qg", "qd", "qs", "qb",
    "cgdo", "cgso", "capbd", "capbs", "qinv", "isub", "vdsat", "vdseff",
    "cgg_w", "ft_est", "gds_id", "gds_w", "gm_gds", "gm_id", "gm_w",
    "gmb_gm", "id_w", "ro", "vstar",
    "cdb_tot", "cgd_tot", "cgg_tot", "cgs_tot", "csb_tot", "ft",
)

MINIMAL_AVAILABLE = (
    "id", "gm", "gds",
    "gds_id", "gds_w", "gm_gds", "gm_id", "gm_w", "id_w", "ro", "vstar",
)

TOTALS_AVAILABLE = (
    "id", "gm", "gds", "gmb", "vth",
    "cgg_tot", "cgd_tot", "cgs_tot", "cgb_tot", "cdb_tot", "csb_tot",
    "gds_id", "gds_w", "gm_gds", "gm_id", "gm_w", "gmb_gm", "id_w",
    "ro", "vstar",
    "ft",
)

# What each table lacks for a quantity, in the order base, extended,
# minimal and totals, where () means that it can give it.
WHAT_IS_MISSING = {
    "id": ((), (), (), ()),
    "gmb": ((), (), ("gmb",), ()),
    "vov": ((), (), ("vov",), ("vov",)),
    "cgg": ((), (), ("cgg",), ("cgg",)),
    "cgdo": (("cgdo",), (), ("cgdo",), ("cgdo",)),
    "sth": (("sth",), ("sth",), ("sth",), ("sth",)),
    "gm_id": ((), (), (), ()),
    "gmb_gm": ((), (), ("gmb",), ()),
    "cgg_w": ((), (), ("cgg",), ("cgg",)),
    "ft_est": ((), (), ("cgg",), ("cgg",)),
    "cgd_tot": (("cgdo",), (), ("cgd", "cgdo"), ()),
    "cgg_tot": (("cgso", "cgdo"), (), ("cgg", "cgso", "cgdo"), ()),
    "cgb_tot": (("cgb_tot",), ("cgb_tot",), ("cgb_tot",), ()),
    "ft": (("cgso", "cgdo"), (), ("cgg", "cgso", "cgdo"), ()),
}


def test_available_quantities_are_exact_on_every_table(
    lut, extended_lut, minimal_lut, totals_lut
):
    assert lut.available_quantities == BASE_AVAILABLE
    assert extended_lut.available_quantities == EXTENDED_AVAILABLE
    assert minimal_lut.available_quantities == MINIMAL_AVAILABLE
    assert totals_lut.available_quantities == TOTALS_AVAILABLE

    # A table offers what it has() and nothing else, each once.
    for table in (lut, extended_lut, minimal_lut, totals_lut):
        offered = table.available_quantities

        assert len(set(offered)) == len(offered)
        assert sorted(offered) == [q for q in KNOWN if table.has(q)]


def test_available_totals_say_which_are_stored_and_which_assembled(
    lut, extended_lut, minimal_lut, totals_lut
):
    assert lut.available_totals == {}
    assert minimal_lut.available_totals == {}

    assert extended_lut.available_totals == {
        "cgg_tot": ("cgg", "cgso", "cgdo"),
        "cgd_tot": ("cgd", "cgdo"),
        "cgs_tot": ("cgs", "cgso"),
        "cdb_tot": ("cdb", "capbd"),
        "csb_tot": ("csb", "capbs"),
    }

    assert totals_lut.available_totals == {
        name: None for name in MOSLUT.TOTALS
    }


@pytest.mark.parametrize("quantity", sorted(WHAT_IS_MISSING))
def test_has_and_missing_for_agree_on_every_table(
    lut, extended_lut, minimal_lut, totals_lut, quantity
):
    tables = (lut, extended_lut, minimal_lut, totals_lut)

    for table, missing in zip(tables, WHAT_IS_MISSING[quantity]):
        name = table.path.name

        assert table.knows(quantity), name
        assert table.missing_for(quantity) == missing, name
        assert table.has(quantity) == (missing == ()), name

        # Names are matched without regard to case.
        assert table.has(quantity.upper()) == table.has(quantity), name


def test_knows_every_name_a_table_could_give(minimal_lut):
    for quantity in KNOWN:
        assert minimal_lut.knows(quantity), quantity
        assert minimal_lut.knows(quantity.upper()), quantity

    for name in ("nonsense", "vgs", "W", ""):
        assert not minimal_lut.knows(name), name


def test_unknown_name_is_a_mistake_in_the_request(minimal_lut):
    """
    A name that no table could give is a slip in what was asked, so it
    is a plain ValueError that lists what this table can give, rather
    than a MissingQuantity that would tell the user to find another
    table.
    """

    assert not minimal_lut.has("nonsense")
    assert minimal_lut.missing_for("nonsense") == ("nonsense",)

    point = dict(L=minimal_lut.L[1], VDS=minimal_lut.VDS[2], VGS=1.0)

    for ask in (
        lambda: minimal_lut.require("nonsense"),
        lambda: minimal_lut.get("nonsense"),
        lambda: minimal_lut.lookup("nonsense", **point),
    ):
        with pytest.raises(ValueError) as caught:
            ask()

        assert not isinstance(caught.value, MissingQuantity)
        assert str(caught.value) == (
            "Unknown quantity 'nonsense'. Available: "
            + ", ".join(MINIMAL_AVAILABLE)
        )


def test_require_passes_what_the_table_can_give(minimal_lut, totals_lut):
    minimal_lut.require("id", "GM", "gds", "gm_id", "vstar", "ro")
    totals_lut.require("gmb_gm", "vth", "cgd_tot", "cgb_tot", "ft")


def test_require_stops_at_the_first_quantity_the_table_lacks(minimal_lut):
    with pytest.raises(MissingQuantity) as caught:
        minimal_lut.require("gm", "vth", "gmb")

    error = caught.value

    assert error.quantity == "vth"
    assert error.missing == ("vth",)
    assert error.table == "synthetic_nfet (typical)"
    assert error.purpose is None
    assert error.hint is None


TABLE = "the synthetic_nfet (typical) table"

MESSAGES = [
    ("gmb", None, "The synthetic_nfet (typical) table does not carry gmb."),
    ("GMB", None, "The synthetic_nfet (typical) table does not carry gmb."),
    ("gmb_gm", None, f"gmb_gm needs gmb, which {TABLE} does not carry."),
    ("ft_est", None, f"ft_est needs cgg, which {TABLE} does not carry."),
    (
        "gmb",
        "the body effect",
        f"The body effect needs gmb, which {TABLE} does not carry.",
    ),
    (
        "cgd_tot",
        None,
        f"cgd_tot needs cgd and cgdo, which {TABLE} does not carry. A "
        f"table can store CGD_TOT itself, or the parts cgd and cgdo that "
        f"make it up.",
    ),
    (
        "cgd_tot",
        "the Miller capacitance",
        f"The Miller capacitance needs cgd and cgdo, which {TABLE} does "
        f"not carry. A table can store CGD_TOT itself, or the parts cgd "
        f"and cgdo that make it up.",
    ),
    (
        "cgb_tot",
        None,
        "The synthetic_nfet (typical) table does not carry cgb_tot. A "
        "table can store CGB_TOT itself.",
    ),
    (
        "ft",
        None,
        f"ft needs cgg, cgso and cgdo, which {TABLE} does not carry. A "
        f"table can store CGG_TOT itself, or the parts cgg, cgso and cgdo "
        f"that make it up.",
    ),
]


@pytest.mark.parametrize("quantity, purpose, message", MESSAGES)
def test_missing_quantity_names_the_arrays_and_the_table(
    minimal_lut, quantity, purpose, message
):
    with pytest.raises(MissingQuantity) as caught:
        minimal_lut.require(quantity, purpose=purpose)

    error = caught.value

    assert str(error) == message
    assert error.quantity == quantity.lower()
    assert error.missing == minimal_lut.missing_for(quantity)
    assert error.purpose == purpose

    # It is caught by code that expects either kind of error.
    assert isinstance(error, ValueError)
    assert isinstance(error, KeyError)


def test_missing_quantity_survives_pickling(minimal_lut):
    with pytest.raises(MissingQuantity) as caught:
        minimal_lut.require("cgd_tot", purpose="the Miller capacitance")

    error = caught.value
    restored = pickle.loads(pickle.dumps(error))

    assert type(restored) is MissingQuantity
    assert str(restored) == str(error)

    assert (
        restored.quantity,
        restored.missing,
        restored.table,
        restored.purpose,
        restored.hint,
    ) == (error.quantity, error.missing, error.table, error.purpose,
          error.hint)


def test_get_and_lookup_of_an_absent_quantity_name_the_table(minimal_lut):
    point = dict(L=0.7e-6, VSB=0.3, VDS=1.5, VGS=1.1)

    with pytest.raises(MissingQuantity) as caught:
        minimal_lut.lookup("cgg", **point)

    assert str(caught.value) == (
        "The synthetic_nfet (typical) table does not carry cgg."
    )

    # Code that catches KeyError or ValueError still catches it.
    with pytest.raises(KeyError):
        minimal_lut.lookup("gmb_gm", **point)

    with pytest.raises(ValueError, match="ft needs cgg, cgso and cgdo"):
        minimal_lut.get("ft")

    with pytest.raises(MissingQuantity, match="does not carry vth"):
        minimal_lut.get("vth")


# ----------------------------------------------------------------------
# The same numbers from every table that carries the inputs
# ----------------------------------------------------------------------

# Between grid points on every axis, so that nothing is read straight
# off the grid.
POINT = dict(L=0.7e-6, VSB=0.3, VDS=1.5, VGS=1.1)
DESIGN = dict(L=0.7e-6, VSB=0.3, VDS=1.5)
ON_GRID = dict(L=0.54e-6, VSB=0.5, VDS=1.6)


def test_minimal_table_gives_the_extended_table_numbers(
    minimal_lut, extended_lut
):
    """
    The minimal table carries the extended table's ID, gm and gds and
    nothing else, so everything it can give is computed from the same
    numbers in the same way and has to agree to the last bit.
    """

    for quantity in MINIMAL_AVAILABLE:
        np.testing.assert_array_equal(
            minimal_lut.get(quantity),
            extended_lut.get(quantity),
        )

        assert (
            minimal_lut.lookup(quantity, **POINT)
            == extended_lut.lookup(quantity, **POINT)
        ), quantity

    for design in (DESIGN, ON_GRID):
        minimal_op = minimal_lut.lookup_by_gmid(12.0, **design)
        extended_op = extended_lut.lookup_by_gmid(12.0, **design)

        for key, value in minimal_op.items():
            assert value == extended_op[key], key

        minimal_size = minimal_lut.size(ID=50e-6, gm_id=12.0, **design)
        extended_size = extended_lut.size(ID=50e-6, gm_id=12.0, **design)

        for key, value in minimal_size.items():
            assert value == extended_size[key], key


def test_totals_table_gives_the_extended_table_numbers(
    totals_lut, extended_lut
):
    """
    The totals table stores the totals that the extended table
    assembles from its parts, so on the grid the two are the same to
    the last bit. Between grid points the totals table interpolates the
    total while the extended one adds up interpolated parts, so there
    they agree to round-off.
    """

    for quantity in TOTALS_AVAILABLE:
        expected = (
            np.abs(extended_lut.get("cgb"))
            if quantity == "cgb_tot"
            else extended_lut.get(quantity)
        )

        np.testing.assert_array_equal(totals_lut.get(quantity), expected)

    for quantity in TOTALS_AVAILABLE:
        value = totals_lut.lookup(quantity, **POINT)

        if quantity == "cgb_tot":
            expected = abs(extended_lut.lookup("cgb", **POINT))
        else:
            expected = extended_lut.lookup(quantity, **POINT)

        if quantity in MOSLUT.TOTALS or quantity == "ft":
            assert value == pytest.approx(expected, rel=1e-12), quantity
        else:
            assert value == expected, quantity

    for design in (DESIGN, ON_GRID):
        totals_op = totals_lut.lookup_by_gmid(12.0, **design)
        extended_op = extended_lut.lookup_by_gmid(12.0, **design)

        for key, value in totals_op.items():
            if key == "cgb_tot":
                assert value == pytest.approx(abs(extended_op["cgb"]),
                                              rel=1e-12)
            elif key in MOSLUT.TOTALS or key == "ft":
                assert value == pytest.approx(extended_op[key],
                                              rel=1e-12), key
            else:
                assert value == extended_op[key], key


def test_a_stored_total_is_used_rather_than_its_parts(tmp_path, extended_lut):
    """
    We store a gate-drain total twice what the parts add up to, which
    no real table would, so that it is clear which of the two is used.
    """

    axes = _grid()
    arrays = reduced_arrays(**axes)

    # Every array the extended fixture carries, which are all the
    # parts, and the one total.
    keep = list(extended_lut.primitives.values())
    stored = 2.0 * arrays["CGD_TOT"]

    path = database.write(
        tmp_path / "both.npz",
        axes=axes,
        arrays={**{name: arrays[name] for name in keep}, "CGD_TOT": stored},
        meta={"device_type": "nfet", "W": W_CHAR,
              "W_eff": W_CHAR - 2.0 * WINT_NFET},
        dtype="float64",
    )

    table = MOSLUT.load(path)

    assert table.available_totals["cgd_tot"] is None
    assert table.available_totals["cgs_tot"] == ("cgs", "cgso")
    assert table.available_quantities.count("cgd_tot") == 1

    np.testing.assert_array_equal(table.get("cgd_tot"), stored)

    assert table.lookup("cgd_tot", **POINT) == pytest.approx(
        2.0 * extended_lut.lookup("cgd_tot", **POINT),
        rel=1e-12,
    )

    op = table.lookup_by_gmid(12.0, **DESIGN)

    assert op["cgd_tot"] == pytest.approx(
        2.0 * extended_lut.lookup_by_gmid(12.0, **DESIGN)["cgd_tot"],
        rel=1e-12,
    )

    # The other totals and fT are still assembled from the parts.
    for quantity in ("cgg_tot", "cgs_tot", "ft"):
        np.testing.assert_array_equal(
            table.get(quantity),
            extended_lut.get(quantity),
        )


# ----------------------------------------------------------------------
# Operating points
# ----------------------------------------------------------------------

def test_operating_point_holds_only_what_the_table_can_give(
    minimal_lut, totals_lut
):
    minimal_op = minimal_lut.lookup_by_gmid(12.0, **DESIGN)
    totals_op = totals_lut.lookup_by_gmid(12.0, **DESIGN)

    assert list(minimal_op) == [
        "L", "VSB", "VDS", "VGS",
        "gm_id", "id_w", "gm_gds", "gds_id", "ro", "vstar", "gm_w", "gds_w",
        "id", "gm", "gds",
    ]

    assert list(totals_op) == [
        "L", "VSB", "VDS", "VGS",
        "gm_id", "id_w", "gm_gds", "gds_id", "ro", "vstar", "gm_w", "gds_w",
        "gmb_gm",
        "id", "gm", "gds", "gmb", "vth",
        "cgg_tot", "cgd_tot", "cgs_tot", "cgb_tot", "cdb_tot", "csb_tot",
        "ft",
    ]

    # Everything a table offers can be read from its operating point.
    for table, op in ((minimal_lut, minimal_op), (totals_lut, totals_op)):
        assert set(table.available_quantities) <= set(op)

        for quantity in table.available_quantities:
            assert np.isfinite(op[quantity]), quantity


def test_operating_point_names_the_table_for_what_it_lacks(minimal_lut):
    op = minimal_lut.lookup_by_gmid(12.0, **DESIGN)

    assert isinstance(op, OperatingPoint)
    assert op.table is minimal_lut

    with pytest.raises(MissingQuantity) as caught:
        op["gmb"]

    assert str(caught.value) == (
        "The synthetic_nfet (typical) table does not carry gmb."
    )

    with pytest.raises(MissingQuantity, match="CGD_TOT itself"):
        op["cgd_tot"]

    # A KeyError still catches it, as before.
    with pytest.raises(KeyError):
        op["ft"]

    # A name that is not a quantity at all is an ordinary KeyError.
    for key in ("nonsense", "Gm_Id", 3):
        with pytest.raises(KeyError) as caught:
            op[key]

        assert not isinstance(caught.value, MissingQuantity)


def test_operating_point_answers_in_and_get_like_a_dict(minimal_lut):
    op = minimal_lut.lookup_by_gmid(12.0, **DESIGN)

    assert "gm" in op
    assert "gmb" not in op
    assert op.get("gmb") is None
    assert op.get("gmb", 0.0) == 0.0
    assert op.get("gm") == op["gm"]


def test_operating_point_copy_keeps_the_table(minimal_lut):
    op = minimal_lut.lookup_by_gmid(12.0, **DESIGN)
    copy = op.copy()

    assert type(copy) is OperatingPoint
    assert copy.table is minimal_lut
    assert copy == op

    copy["gm"] = 0.0

    assert op["gm"] != 0.0

    with pytest.raises(MissingQuantity):
        copy["gmb"]

    # A spread is a plain dict, as the contract says.
    assert type({**op}) is dict

    restored = pickle.loads(pickle.dumps(op))

    assert type(restored) is OperatingPoint
    assert restored == op


def test_size_returns_an_operating_point(minimal_lut, totals_lut):
    for table in (minimal_lut, totals_lut):
        sized = table.size(ID=50e-6, gm_id=12.0, **DESIGN)

        assert isinstance(sized, OperatingPoint)
        assert sized.table is table

        with pytest.raises(MissingQuantity, match="does not carry"):
            sized["cgg"]


# ----------------------------------------------------------------------
# Validity without the model's saturation voltage
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "fixture, boundary",
    [
        ("extended_lut", "vdsat"),
        ("lut", "vov"),
        ("minimal_lut", "vstar"),
        ("totals_lut", "vstar"),
    ],
)
def test_validity_boundary_follows_what_the_table_carries(
    request, fixture, boundary
):
    """
    We use the model's vdsat when the table has it, the overdrive vov
    when it hasn't, and V* = 2 ID/gm when it has neither, and the mask
    is the same formula whichever it is.
    """

    table = request.getfixturevalue(fixture)

    mask, criteria = table.compute_valid()

    assert criteria["saturation_from"] == boundary

    with np.errstate(divide="ignore", invalid="ignore"):
        saturation = {
            "vdsat": lambda: table.VDSAT,
            "vov": lambda: table.VOV,
            "vstar": lambda: 2.0 * np.abs(table.ID) / table.GM,
        }[boundary]()

        expected = (
            (np.abs(table.ID) / table.W_eff > 1e-3)
            & (table.VDS[None, None, :, None] > np.maximum(saturation, 0.05))
            & np.isfinite(table.GM)
            & (table.GM > 0)
        )

    np.testing.assert_array_equal(mask, expected)

    assert table.valid.shape == table.ID.shape
    assert table.valid_criteria["saturation_from"] == boundary


def test_validity_mask_works_on_a_minimal_table(minimal_lut):
    wide = minimal_lut.gmid_range(L=minimal_lut.L[1], VDS=minimal_lut.VDS[2])
    narrow = minimal_lut.gmid_range(
        L=minimal_lut.L[1],
        VDS=minimal_lut.VDS[2],
        use_valid=True,
    )

    assert wide[0] <= narrow[0] < narrow[1] <= wide[1]

    op = minimal_lut.lookup_by_gmid(
        0.5 * (narrow[0] + narrow[1]),
        L=minimal_lut.L[1],
        VDS=minimal_lut.VDS[2],
        use_valid=True,
    )

    assert op["gm_id"] == pytest.approx(0.5 * (narrow[0] + narrow[1]),
                                        rel=1e-9)


# ----------------------------------------------------------------------
# The totals add their parts as the package always did
# ----------------------------------------------------------------------

def test_an_assembled_total_adds_its_parts_as_plain_floats(extended_lut):
    # From Python 3.12, sum() rounds a run of plain floats more carefully
    # than NumPy scalars, so the parts are added as floats to keep the
    # last digit where it was before the table format changed.
    parts = database.TOTALS_FROM_PARTS
    rng = np.random.default_rng(7)

    for _ in range(50):
        point = {
            "L": float(rng.uniform(extended_lut.L[0], extended_lut.L[-1])),
            "VSB": float(rng.uniform(extended_lut.VSB[0], extended_lut.VSB[-1])),
            "VDS": float(rng.uniform(extended_lut.VDS[0], extended_lut.VDS[-1])),
            "VGS": float(rng.uniform(1.0, extended_lut.VGS[-1])),
        }

        for total in ("cgg_tot", "cgd_tot", "cdb_tot"):
            assert extended_lut.lookup(total, **point) == sum(
                abs(extended_lut.lookup(part, **point)) for part in parts[total]
            )

    # The plain-float sum is the reference only where L, VSB and VDS lie
    # on the grid, as the weights there are 1.0 and the parts stay
    # plain floats, while off the grid they are NumPy scalars and both
    # ways of adding agree anyway. Only cgg_tot has three parts, so it
    # and the fT made from it are what can move in the last digit.
    lut = extended_lut

    for gm_id, L, VDS, VSB in (
        (8.0, lut.L[0], lut.VDS[1], lut.VSB[2]),
        (12.0, lut.L[2], lut.VDS[2], lut.VSB[1]),
        (16.0, lut.L[1], lut.VDS[3], lut.VSB[0]),
    ):
        op = lut.lookup_by_gmid(gm_id, L=L, VDS=VDS, VSB=VSB)
        cgg_tot = sum(abs(op[part]) for part in parts["cgg_tot"])

        assert op["cgg_tot"] == cgg_tot
        assert op["ft"] == op["gm"] / (2 * np.pi * cgg_tot)


def test_get_can_leave_a_derived_array_out_of_the_cache(extended_lut):
    once = extended_lut.get("ft", keep=False)

    assert "ft" not in extended_lut._derived_cache

    np.testing.assert_array_equal(once, extended_lut.get("ft"))

    assert "ft" in extended_lut._derived_cache


def test_a_use_valid_refusal_says_which_saturation_voltage_the_mask_used(
    minimal_lut, extended_lut
):
    # Without vdsat or vov the mask takes saturation from V*, which is
    # stricter than vdsat in strong inversion, so the refusal says so.
    point = {"L": minimal_lut.L[0], "VDS": minimal_lut.VDS[0], "VSB": 0.0}

    with pytest.raises(ValueError) as caught:
        minimal_lut.lookup_by_gmid(5.0, use_valid=True, **point)

    assert "over valid points only" in str(caught.value)
    assert str(caught.value).endswith(
        " 1/V, with saturation taken from V* = 2 ID/gm as the table has "
        "neither vdsat nor vov, which is stricter than vdsat in strong "
        "inversion."
    )

    # The model's own vdsat needs no word.
    with pytest.raises(ValueError) as caught:
        extended_lut.lookup_by_gmid(5.0, use_valid=True, **point)

    assert str(caught.value).endswith(" 1/V.")
