"""
The calculator, the comparison and the search on reduced tables.

The minimal table carries only ID, gm and gds, and the totals table
carries gmb, vth and the six total capacitances in place of the
intrinsic matrix. Both are built from the same law and on the same grid
as the extended fixture, so wherever a result needs only what a reduced
table carries we expect it to be exactly the extended table's, and
wherever it needs more we expect a refusal that names the array and
the table.
"""

import pickle

import numpy as np
import pytest

from conftest import REAL_LUTS, real_luts_available, reduced_arrays
from moslut import compare, database, search
from moslut.calculator import (
    ConstraintError,
    MissingFact,
    calculate,
    width_exponent,
)
from moslut.design import DesignKit
from moslut.lut import MOSLUT, MissingQuantity


# What every operating point holds besides the table's own quantities.
_NOT_FROM_THE_TABLE = {
    "L", "VGS", "VDS", "VSB", "W", "W_eff", "ID", "area", "W_char",
}

# Everything here needs only ID, gm and gds, so it must come out the
# same on every table.
_CORE = (
    "VGS", "L", "W", "W_eff", "ID", "area", "id", "gm", "gds", "gm_id",
    "gm_gds", "gds_id", "id_w", "gm_w", "gds_w", "ro", "vstar",
)

_TABLE = "synthetic_nfet (typical)"


@pytest.fixture(params=["minimal_lut", "totals_lut"])
def reduced_lut(request):
    return request.getfixturevalue(request.param)


@pytest.fixture(params=["minimal_kit", "totals_kit"])
def reduced_kit(request):
    return request.getfixturevalue(request.param)


def _bias(lut):
    return [("VDS", float(lut.VDS[2])), ("VSB", 0.0)]


def _same_core(op, reference):
    for key in _CORE:
        assert op[key] == reference[key], key


# ----------------------------------------------------------------------
# The calculator gives the same numbers from fewer arrays
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "facts",
    [
        # The gate by gm/ID, which goes through lookup_by_gmid().
        [("gm/ID", 12.0), ("L", 5.4e-7), ("ID", 100e-6)],
        # The gate by V*, the same solve read as a voltage.
        [("V*", 2.0 / 12.0), ("L", 5.4e-7), ("W", 10e-6)],
        # gm and ID together, which is gm/ID again.
        [("gm", 1.2e-3), ("ID", 100e-6), ("L", 5.4e-7)],
        # The gate and length given, which reads the table directly.
        [("VGS", 1.2), ("L", 5.4e-7)],
        # A current density, which root-finds on the gate.
        [("ID", 20e-6), ("W", 5e-6), ("L", 5.4e-7)],
        # The length from the intrinsic gain at a gm/ID.
        [("gm/ID", 12.0), ("gm_gds", 150.0)],
    ],
)
def test_calculator_on_a_reduced_table_matches_the_extended_one(
    reduced_lut, extended_lut, facts
):
    result = calculate(reduced_lut, _bias(reduced_lut) + facts)
    reference = calculate(extended_lut, _bias(extended_lut) + facts)

    _same_core(result["op"], reference["op"])

    assert result["solved"] == reference["solved"]
    assert result["width_given"] == reference["width_given"]
    assert result["notes"] == reference["notes"]


def test_length_from_a_density_matches_the_extended_table(
    reduced_lut, extended_lut
):
    # A density the table certainly reaches, the one at a known point.
    VDS, VGS, W = float(reduced_lut.VDS[2]), 1.2, 4e-6
    density = reduced_lut.lookup("id_w", L=7e-7, VDS=VDS, VGS=VGS)
    facts = [("VGS", VGS), ("ID", density * (W - reduced_lut.dW)),
             ("W", W)]

    result = calculate(reduced_lut, _bias(reduced_lut) + facts)
    reference = calculate(extended_lut, _bias(extended_lut) + facts)

    assert result["op"]["L"] == pytest.approx(7e-7, rel=1e-4)
    assert result["solved"] == reference["solved"] == ["L"]
    _same_core(result["op"], reference["op"])


@pytest.mark.parametrize(
    "facts",
    [
        [("gm/ID", 12.0), ("L", 5.4e-7), ("ID", 100e-6)],
        [("VGS", 1.2), ("L", 5.4e-7), ("ID", 100e-6)],
    ],
)
def test_operating_point_holds_only_what_the_table_gives(reduced_lut, facts):
    op = calculate(reduced_lut, _bias(reduced_lut) + facts)["op"]

    assert set(op) - _NOT_FROM_THE_TABLE == set(
        reduced_lut.available_quantities
    )


def test_totals_table_gives_the_extended_tables_totals(
    totals_lut, extended_lut
):
    facts = [("gm/ID", 12.0), ("L", 5.4e-7), ("ID", 100e-6)]

    op = calculate(totals_lut, _bias(totals_lut) + facts)["op"]
    reference = calculate(extended_lut, _bias(extended_lut) + facts)["op"]

    # gmb and vth are stored alike in both, so they are read alike.
    assert op["gmb"] == reference["gmb"]
    assert op["gmb_gm"] == reference["gmb_gm"]
    assert op["vth"] == reference["vth"]

    # A stored total is interpolated as one array, while the extended
    # table sums its interpolated parts, so the two agree to rounding.
    for total in ("cgg_tot", "cgd_tot", "cgs_tot", "cdb_tot", "csb_tot",
                  "ft"):
        assert op[total] == pytest.approx(reference[total], rel=1e-12)

    # The extended table has no rule for cgb_tot, which the totals
    # table stores.
    assert "cgb_tot" in op
    assert "cgb_tot" not in reference


def test_a_stored_total_sizes_the_device(totals_lut, extended_lut):
    facts = [("gm/ID", 12.0), ("L", 5.4e-7), ("cgg_tot", 50e-15)]

    op = calculate(totals_lut, _bias(totals_lut) + facts)["op"]
    reference = calculate(extended_lut, _bias(extended_lut) + facts)["op"]

    assert op["cgg_tot"] == pytest.approx(50e-15, rel=1e-12)
    assert op["W"] == pytest.approx(reference["W"], rel=1e-12)


def test_gmb_sizes_the_device_on_a_totals_table(totals_lut, extended_lut):
    facts = [("gm/ID", 12.0), ("L", 5.4e-7), ("gmb", 2e-4)]

    op = calculate(totals_lut, _bias(totals_lut) + facts)["op"]
    reference = calculate(extended_lut, _bias(extended_lut) + facts)["op"]

    assert op["gmb"] == pytest.approx(2e-4, rel=1e-12)
    _same_core(op, reference)


def test_expression_on_a_total_pins_the_gate(totals_lut, extended_lut):
    L = 5.4e-7
    reference = calculate(
        extended_lut, _bias(extended_lut) + [("gm/ID", 12.0), ("L", L)]
    )["op"]
    target = reference["gm"] / reference["cgd_tot"]

    op = calculate(
        totals_lut, _bias(totals_lut) + [("=gm/cgd_tot", target), ("L", L)]
    )["op"]

    assert op["VGS"] == pytest.approx(reference["VGS"], rel=1e-6)
    assert op["gm"] / op["cgd_tot"] == pytest.approx(target, rel=1e-6)


def test_effective_width_reads_in_any_case(minimal_lut):
    L = 5.4e-7
    reference = calculate(
        minimal_lut, _bias(minimal_lut) + [("gm/ID", 12.0), ("L", L)]
    )["op"]

    op = calculate(
        minimal_lut,
        _bias(minimal_lut) + [("=gm/w_eff", reference["gm_w"]), ("L", L)],
    )["op"]

    assert op["VGS"] == pytest.approx(reference["VGS"], rel=1e-6)
    assert op["gm_w"] == pytest.approx(reference["gm_w"], rel=1e-9)


def test_use_valid_works_without_a_saturation_voltage(
    minimal_lut, totals_lut, extended_lut
):
    L = 5.4e-7
    facts = [("gm/ID", 12.0), ("L", L), ("ID", 100e-6)]

    minimal = calculate(minimal_lut, _bias(minimal_lut) + facts,
                        use_valid=True)["op"]
    totals = calculate(totals_lut, _bias(totals_lut) + facts,
                       use_valid=True)["op"]
    extended = calculate(extended_lut, _bias(extended_lut) + facts,
                         use_valid=True)["op"]

    # Neither reduced table has vdsat or vov, so both fall back on V*,
    # and as they carry the same ID and gm their masks are the same.
    assert minimal_lut.valid_criteria["saturation_from"] == "vstar"
    assert totals_lut.valid_criteria["saturation_from"] == "vstar"
    assert np.array_equal(minimal_lut.valid, totals_lut.valid)

    _same_core(minimal, totals)

    # This point is well inside both masks, so the extended table's
    # vdsat gives the same answer.
    assert extended_lut.valid_criteria["saturation_from"] == "vdsat"
    _same_core(minimal, extended)

    # Deep in weak inversion the mask does apply, as gm/ID = 29 is
    # reached on the whole grid but not on its valid points.
    deep = _bias(minimal_lut) + [("gm/ID", 29.0), ("L", L)]

    assert calculate(minimal_lut, deep)["op"]["gm_id"] == pytest.approx(29.0)

    with pytest.raises(ValueError, match="over valid points only"):
        calculate(minimal_lut, deep, use_valid=True)


# ----------------------------------------------------------------------
# What a reduced table can't give is refused before any solve
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "table, name, message",
    [
        ("minimal_lut", "gmb",
         f"The {_TABLE} table does not carry gmb."),
        ("minimal_lut", "GMB_GM",
         f"gmb_gm needs gmb, which the {_TABLE} table does not carry."),
        ("minimal_lut", "vth",
         f"The {_TABLE} table does not carry vth."),
        ("minimal_lut", "cgg",
         f"The {_TABLE} table does not carry cgg."),
        ("minimal_lut", "ft",
         f"ft needs cgg, cgso and cgdo, which the {_TABLE} table does not "
         f"carry. A table can store CGG_TOT itself, or the parts cgg, cgso "
         f"and cgdo that make it up."),
        ("minimal_lut", "cgd_tot",
         f"cgd_tot needs cgd and cgdo, which the {_TABLE} table does not "
         f"carry. A table can store CGD_TOT itself, or the parts cgd and "
         f"cgdo that make it up."),
        ("totals_lut", "ft_est",
         f"ft_est needs cgg, which the {_TABLE} table does not carry."),
        ("totals_lut", "cgg_w",
         f"cgg_w needs cgg, which the {_TABLE} table does not carry."),
        ("totals_lut", "vdsat",
         f"The {_TABLE} table does not carry vdsat."),
        ("totals_lut", "cgdo",
         f"The {_TABLE} table does not carry cgdo."),
    ],
)
def test_a_fact_the_table_cant_give_is_refused(
    request, table, name, message
):
    lut = request.getfixturevalue(table)

    with pytest.raises(MissingFact) as excinfo:
        calculate(lut, _bias(lut) + [("gm/ID", 12.0), ("L", 5.4e-7),
                                     (name, 1.0)])

    error = excinfo.value

    assert str(error) == message
    assert error.table == lut.label == _TABLE

    # The page passes a ConstraintError through as it is, and a handler
    # that lets a MissingQuantity through lets this one through too.
    assert isinstance(error, ConstraintError)
    assert isinstance(error, MissingQuantity)


def test_refusal_comes_before_any_solve(minimal_lut, monkeypatch):
    def solve(*args, **kwargs):
        raise AssertionError("the table was read")

    monkeypatch.setattr(minimal_lut, "lookup_by_gmid", solve)
    monkeypatch.setattr(minimal_lut, "lookup", solve)

    # Too few facts as well, and still the missing array is what is
    # said, as no further fact would make the table carry it.
    with pytest.raises(MissingFact, match="does not carry gmb"):
        calculate(minimal_lut, _bias(minimal_lut) + [("gmb", 1e-4)])

    with pytest.raises(MissingFact, match="needs cgg"):
        calculate(minimal_lut,
                  _bias(minimal_lut) + [("=gm/cgg", 1e9), ("L", 5.4e-7)])


@pytest.mark.parametrize(
    "table, expression, message",
    [
        ("minimal_lut", "=gm/cgg",
         f"The expression gm/cgg needs cgg, which the {_TABLE} table does "
         f"not carry."),
        ("minimal_lut", "=gmb/cgg",
         f"The expression gmb/cgg needs cgg and gmb, which the {_TABLE} "
         f"table does not carry."),
        ("minimal_lut", "=gm/CGD_TOT",
         f"The expression gm/CGD_TOT needs cgd and cgdo, which the "
         f"{_TABLE} table does not carry. A table can store CGD_TOT "
         f"itself, or the parts cgd and cgdo that make it up."),
        ("totals_lut", "=gm/cgg",
         f"The expression gm/cgg needs cgg, which the {_TABLE} table does "
         f"not carry. It does carry cgg_tot, which includes the overlap or "
         f"the junction."),
        # Width-dependent as well, but the missing array is said first.
        ("totals_lut", "=gm*cgg",
         f"The expression gm*cgg needs cgg, which the {_TABLE} table does "
         f"not carry. It does carry cgg_tot, which includes the overlap or "
         f"the junction."),
    ],
)
def test_an_expression_the_table_cant_read_is_refused(
    request, table, expression, message
):
    lut = request.getfixturevalue(table)

    with pytest.raises(MissingFact) as excinfo:
        calculate(lut, _bias(lut) + [(expression, 1e9), ("L", 5.4e-7)])

    assert str(excinfo.value) == message


@pytest.mark.parametrize("table", ["minimal_lut", "extended_lut"])
def test_an_unknown_name_in_an_expression_is_refused(request, table):
    lut = request.getfixturevalue(table)

    with pytest.raises(ConstraintError) as excinfo:
        calculate(lut, _bias(lut) + [("=gm/foo", 1.0), ("L", 5.4e-7)])

    assert str(excinfo.value) == (
        "'foo' in 'gm/foo' is not a quantity."
    )
    assert not isinstance(excinfo.value, MissingQuantity)


def test_an_unknown_fact_keeps_its_message(minimal_lut):
    with pytest.raises(ConstraintError) as excinfo:
        calculate(minimal_lut, _bias(minimal_lut) + [("foo", 1.0),
                                                     ("L", 5.4e-7)])

    assert str(excinfo.value) == "'foo' is not a quantity."
    assert not isinstance(excinfo.value, MissingQuantity)


def test_the_drawn_width_in_an_expression_is_refused(extended_lut):
    with pytest.raises(ConstraintError, match="Write W_eff"):
        calculate(extended_lut,
                  _bias(extended_lut) + [("=ID/W", 10.0), ("L", 5.4e-7)])


def test_a_missing_array_found_during_the_solve_is_still_refused(
    minimal_lut, monkeypatch
):
    # The facts are checked first, so this can only happen if a check
    # is missed. Then it must not turn into "not reached", nor into a
    # point skipped by the length solve.
    def solve(*args, **kwargs):
        raise MissingQuantity("gmb", table=minimal_lut.label)

    monkeypatch.setattr(minimal_lut, "lookup_by_gmid", solve)

    for facts in ([("gm/ID", 12.0), ("L", 5.4e-7)],
                  [("gm/ID", 12.0), ("gm_gds", 150.0)]):
        with pytest.raises(MissingFact) as excinfo:
            calculate(minimal_lut, _bias(minimal_lut) + facts)

        assert str(excinfo.value) == f"The {_TABLE} table does not carry gmb."


def test_a_missing_array_found_in_a_gate_solve_is_still_refused(
    extended_lut, monkeypatch
):
    # gm_gds with the gate free is solved by root-finding on the gate,
    # where each step reads the table. A missing array found there must
    # not become a step that is "not reached".
    original = extended_lut.lookup

    def lookup(name, **kwargs):
        if name == "gm_gds":
            raise MissingQuantity("gmb", table=extended_lut.label)

        return original(name, **kwargs)

    monkeypatch.setattr(extended_lut, "lookup", lookup)

    with pytest.raises(MissingFact) as excinfo:
        calculate(extended_lut,
                  _bias(extended_lut) + [("gm_gds", 150.0), ("L", 5.4e-7)])

    assert str(excinfo.value) == f"The {_TABLE} table does not carry gmb."


def test_scale_to_width_of_a_spread_point_names_the_array(minimal_lut):
    # A spread {**op} is a plain dict and has no table, which is what a
    # block holds for a mirror's second device.
    from moslut.design import scale_to_width

    sized = dict(minimal_lut.size(ID=50e-6, gm_id=12.0, L=5.4e-7,
                                  VDS=1.2))

    with pytest.raises(MissingQuantity) as excinfo:
        scale_to_width(sized, "gmb")

    assert str(excinfo.value) == "This table does not carry gmb."


def test_missing_fact_survives_pickling(minimal_lut):
    with pytest.raises(MissingFact) as excinfo:
        calculate(minimal_lut, _bias(minimal_lut) + [("gm/ID", 12.0),
                                                     ("L", 5.4e-7),
                                                     ("ft", 1e9)])

    copy = pickle.loads(pickle.dumps(excinfo.value))

    assert type(copy) is MissingFact
    assert str(copy) == str(excinfo.value)
    assert copy.missing == ("cgg", "cgso", "cgdo")


def test_reading_what_the_table_lacks_from_the_result_names_it(totals_lut):
    op = calculate(
        totals_lut, _bias(totals_lut) + [("gm/ID", 12.0), ("L", 5.4e-7)]
    )["op"]

    assert "cgg" not in op
    assert op.get("cgg") is None

    with pytest.raises(MissingQuantity, match="does not carry cgg"):
        op["cgg"]


# ----------------------------------------------------------------------
# Noise densities scale with width
# ----------------------------------------------------------------------

def test_noise_densities_scale_with_width():
    assert width_exponent("sth") == 1
    assert width_exponent("sfl") == 1


def test_calculator_scales_a_stored_noise_density(tmp_path):
    L = 0.3e-6 * 1.8 ** np.arange(4)
    VSB = np.linspace(0.0, 1.0, 3)
    VDS = np.linspace(0.2, 3.0, 5)
    VGS = np.linspace(0.0, 3.3, 41)

    arrays = reduced_arrays(L=L, VSB=VSB, VDS=VDS, VGS=VGS)

    # 4kT (2/3) gm, which is a current noise density and goes as gm.
    sth = 4.0 * 1.380649e-23 * 300.0 * (2.0 / 3.0) * arrays["GM"]

    path = database.write(
        tmp_path / "noise.npz",
        axes={"L": L, "VSB": VSB, "VDS": VDS, "VGS": VGS},
        arrays={"ID": arrays["ID"], "GM": arrays["GM"],
                "GDS": arrays["GDS"], "STH": sth},
        meta={"device_type": "nfet", "W": 2e-6, "W_eff": 1.98e-6},
        dtype="float64",
    )
    lut = MOSLUT.load(path)

    facts = _bias(lut) + [("gm/ID", 12.0), ("L", 5.4e-7)]

    unsized = calculate(lut, facts)["op"]
    sized = calculate(lut, facts + [("ID", 3.0 * unsized["ID"])])["op"]

    assert sized["sth"] == pytest.approx(3.0 * unsized["sth"], rel=1e-12)
    assert sized["sth"] / sized["gm"] == pytest.approx(
        unsized["sth"] / unsized["gm"], rel=1e-12
    )


# ----------------------------------------------------------------------
# The comparison
# ----------------------------------------------------------------------

def _quantities(comparison):
    return [key for key in comparison
            if not key.startswith("_") and key != "warnings"]


def test_compare_at_leaves_out_the_defaults_a_table_cant_give(
    minimal_kit, totals_kit, extended_kit
):
    point = dict(gm_id=12.0, L=5.4e-7, VDS=1.2)

    reference = compare.compare_at(extended_kit, **point)
    minimal = compare.compare_at(minimal_kit, **point)
    totals = compare.compare_at(totals_kit, **point)

    assert _quantities(reference) == list(compare.DEFAULT_QUANTITIES)
    assert _quantities(minimal) == ["id_w", "gm_gds", "VGS", "vstar",
                                    "gds_id"]

    # A table of totals gives the total gate capacitance and ft, which
    # are the defaults, so it leaves nothing out.
    assert _quantities(totals) == list(compare.DEFAULT_QUANTITIES)

    # What was left out is said, with the array and the tables.
    tables = f"the {_TABLE} and synthetic_pfet (typical) tables"

    assert reference["warnings"] == []
    assert totals["warnings"] == []
    assert minimal["warnings"] == [
        f"cgg_tot_w and ft are left out, as {tables} carry neither cgg "
        f"nor cgg_tot.",
        f"gmb_gm is left out, as {tables} do not carry gmb.",
    ]

    for comparison in (minimal, totals):
        for quantity in _quantities(comparison):
            # The stored totals and the assembled ones are interpolated
            # apart, so they agree to rounding.
            for key in ("nfet", "pfet", "ratio"):
                assert comparison[quantity][key] == pytest.approx(
                    reference[quantity][key], rel=1e-12
                ), quantity


def test_compare_at_gives_the_total_gate_capacitance_and_ft(extended_kit):
    point = dict(gm_id=12.0, L=5.4e-7, VDS=1.2)

    comparison = compare.compare_at(extended_kit, **point)

    for name, lut in (("nfet", extended_kit.nmos),
                      ("pfet", extended_kit.pmos)):
        op = comparison[f"_op_{name}"]

        assert comparison["cgg_tot_w"][name] == op["cgg_tot"] / lut.W_eff
        assert comparison["ft"][name] == op["ft"]

    # cgg_w and ft_est can still be asked for by name.
    intrinsic = compare.compare_at(extended_kit, quantities=["cgg_w",
                                                             "ft_est"],
                                   **point)

    assert intrinsic["ft_est"]["nfet"] > comparison["ft"]["nfet"]
    assert intrinsic["warnings"] == []


def test_compare_at_on_intrinsic_tables_says_ft_est_is_optimistic(kit):
    """
    The plain fixture carries the intrinsic cgg but no overlaps, so the
    comparison gives cgg_w and ft_est in place of the totals and says
    so.
    """

    comparison = compare.compare_at(kit, gm_id=12.0, L=kit.nmos.L[1],
                                    VDS=1.2)

    assert _quantities(comparison) == [
        "id_w", "gm_gds", "VGS", "vstar", "cgg_w", "ft_est", "gmb_gm",
        "gds_id",
    ]

    missing = kit.nmos.missing_for("cgg_tot")
    assert missing

    assert comparison["warnings"] == [
        f"cgg_w and ft_est are given in place of cgg_tot_w and ft, as the "
        f"{kit.nmos.label} and {kit.pmos.label} tables do not carry "
        f"{' and '.join(missing)}. They leave out the overlap "
        f"capacitances, so ft_est is optimistic."
    ]

    matched = compare.matched_current(kit, ID=50e-6, gm_id=12.0,
                                      L=kit.nmos.L[1], VDS=1.2)
    n, p = matched["nfet"], matched["pfet"]

    assert matched["ft_ratio"] == pytest.approx(p["ft_est"] / n["ft_est"],
                                                rel=1e-12)
    assert matched["warnings"] == [
        f"cgg_ratio and ft_ratio are taken from the intrinsic cgg, as the "
        f"{kit.nmos.label} and {kit.pmos.label} tables do not carry "
        f"{' and '.join(missing)}, so they leave out the overlap "
        f"capacitances."
    ]


def test_compare_refuses_the_total_per_width_on_a_minimal_kit(minimal_kit):
    with pytest.raises(MissingQuantity) as excinfo:
        compare.compare_at(minimal_kit, gm_id=12.0, L=5.4e-7, VDS=1.2,
                           quantities=["cgg_tot_w"])

    assert str(excinfo.value) == (
        f"cgg_tot_w needs cgg, cgso and cgdo, which the {_TABLE} table "
        f"does not carry."
    )


@pytest.mark.parametrize(
    "name, message",
    [
        ("GM_GDS", "'GM_GDS' is not a quantity. Did you mean 'gm_gds'?"),
        ("Gmb", "'Gmb' is not a quantity. Did you mean 'gmb'?"),
        ("vgs", "'vgs' is not a quantity. Did you mean 'VGS'?"),
        ("cgdd", "'cgdd' is not a quantity."),
    ],
)
def test_compare_refuses_a_name_in_the_wrong_case(extended_kit, name,
                                                  message):
    # The pre-check matched the name in any case, and the read of the
    # operating point after it then raised a bare KeyError.
    point = dict(L=5.4e-7, VDS=1.2)

    for call in (
        lambda: compare.compare_at(extended_kit, gm_id=12.0,
                                   quantities=[name], **point),
        lambda: compare.compare_by_gmid(extended_kit, name, points=5,
                                        **point),
        lambda: compare.compare_table(extended_kit, gm_id_values=[12.0],
                                      quantities=[name], **point),
    ):
        with pytest.raises(ValueError) as excinfo:
            call()

        assert str(excinfo.value) == message
        assert not isinstance(excinfo.value, KeyError)


def test_compare_at_refuses_a_named_quantity_a_table_lacks(totals_kit):
    with pytest.raises(MissingQuantity) as excinfo:
        compare.compare_at(totals_kit, gm_id=12.0, L=5.4e-7, VDS=1.2,
                           quantities=["id_w", "cgg_w"])

    assert str(excinfo.value) == (
        f"cgg_w needs cgg, which the {_TABLE} table does not carry."
    )


def test_compare_table_on_a_reduced_kit(reduced_kit, extended_kit):
    point = dict(gm_id_values=[5.0, 10.0, 15.0], L=5.4e-7, VDS=1.2)

    rows = compare.compare_table(reduced_kit, **point)
    reference = compare.compare_table(extended_kit, **point)

    assert len(rows) == len(reference) == 3

    for row, expected in zip(rows, reference):
        assert set(row) <= set(expected)
        assert expected["warnings"] == []

        # Each row says what was left out, as compare_at() does.
        assert row["warnings"] == compare.compare_at(
            reduced_kit, gm_id=row["gm_id"], L=5.4e-7, VDS=1.2,
        )["warnings"]

        for key, value in row.items():
            if key != "warnings":
                assert value == pytest.approx(expected[key], rel=1e-12), key


def test_compare_table_refuses_rather_than_skipping_every_row(minimal_kit):
    # Each row would fail alike, so without the check up front this was
    # "None of the 3 requested gm/ID values could be solved".
    with pytest.raises(MissingQuantity, match="does not carry gmb"):
        compare.compare_table(minimal_kit, gm_id_values=[5.0, 10.0, 15.0],
                              L=5.4e-7, VDS=1.2, quantities=["gmb"])


def test_compare_by_gmid_on_a_reduced_kit(reduced_kit, extended_kit):
    point = dict(L=5.4e-7, VDS=1.2, points=11)

    data = compare.compare_by_gmid(reduced_kit, "gm_gds", **point)
    reference = compare.compare_by_gmid(extended_kit, "gm_gds", **point)

    for key in ("gm_id", "nfet", "pfet", "ratio"):
        np.testing.assert_array_equal(data[key], reference[key])


def test_compare_by_gmid_refuses_before_the_sweep(totals_kit, monkeypatch):
    calls = []

    for lut in (totals_kit.nmos, totals_kit.pmos):
        original = lut.lookup_by_gmid
        monkeypatch.setattr(
            lut, "lookup_by_gmid",
            lambda *args, _original=original, **kwargs: (
                calls.append(1) or _original(*args, **kwargs)
            ),
        )

    with pytest.raises(MissingQuantity) as excinfo:
        compare.compare_by_gmid(totals_kit, "ft_est", L=5.4e-7, VDS=1.2,
                                points=11)

    assert str(excinfo.value) == (
        f"ft_est needs cgg, which the {_TABLE} table does not carry."
    )
    assert calls == []


def test_matched_current_on_a_totals_kit_uses_the_totals(
    totals_kit, extended_kit
):
    point = dict(ID=50e-6, gm_id=10.0, L=5.4e-7, VDS=1.2)

    matched = compare.matched_current(totals_kit, **point)
    reference = compare.matched_current(extended_kit, **point)

    assert matched["warnings"] == []
    assert reference["warnings"] == []

    for key in ("gm", "gm_mismatch_rel", "W_ratio", "W_ratio_eff",
                "gain_ratio", "area_ratio"):
        assert matched[key] == reference[key], key

    # Both kits take the total gate capacitance at each sized width,
    # which the totals kit stores and the extended kit assembles from
    # the same parts, and ft.
    for result in (matched, reference):
        n, p = result["nfet"], result["pfet"]

        assert result["cgg_ratio"] == pytest.approx(
            p["cgg_tot"] * p["W_eff"] / p["W_char_eff"]
            / (n["cgg_tot"] * n["W_eff"] / n["W_char_eff"]),
            rel=1e-12,
        )
        assert result["ft_ratio"] == pytest.approx(p["ft"] / n["ft"],
                                                   rel=1e-12)

    assert matched["cgg_ratio"] == pytest.approx(reference["cgg_ratio"],
                                                 rel=1e-12)
    assert matched["ft_ratio"] == pytest.approx(reference["ft_ratio"],
                                                rel=1e-12)


@pytest.mark.slow
@pytest.mark.skipif(not real_luts_available(),
                    reason="data/*.npz not present")
def test_the_comparison_of_the_gf180_tables_takes_the_totals():
    """
    The synthetic NFET and PFET share one law, so their ratios are the
    same whichever capacitance is taken. On GF180 at the bias of
    examples/compare_devices.py they are not.
    """

    kit = DesignKit(nmos=MOSLUT.load(REAL_LUTS["nfet"]),
                    pmos=MOSLUT.load(REAL_LUTS["pfet"]), VDD=3.3)
    point = dict(gm_id=10.0, L=1.0e-6, VDS=1.2)

    comparison = compare.compare_at(kit, **point)

    assert comparison["warnings"] == []
    assert comparison["ft"]["ratio"] == pytest.approx(4.93646, rel=1e-5)
    assert comparison["cgg_tot_w"]["ratio"] == pytest.approx(0.870943,
                                                             rel=1e-5)

    matched = compare.matched_current(kit, ID=50e-6, **point)

    assert matched["warnings"] == []
    assert matched["cgg_ratio"] == pytest.approx(4.93646, rel=1e-5)
    assert matched["ft_ratio"] == pytest.approx(0.202575, rel=1e-5)


def test_matched_current_on_a_minimal_kit_says_what_it_left_out(
    minimal_kit, extended_kit
):
    point = dict(ID=50e-6, gm_id=10.0, L=5.4e-7, VDS=1.2)

    matched = compare.matched_current(minimal_kit, **point)
    reference = compare.matched_current(extended_kit, **point)

    assert "cgg_ratio" not in matched
    assert "ft_ratio" not in matched

    assert matched["warnings"] == [
        "cgg_ratio and ft_ratio are left out, as the synthetic_nfet "
        "(typical) and synthetic_pfet (typical) tables carry neither cgg "
        "nor cgg_tot."
    ]

    for key in ("gm", "W_ratio", "W_ratio_eff", "gain_ratio", "area_ratio"):
        assert matched[key] == reference[key], key


def test_matched_current_on_a_mixed_kit_names_the_table(
    minimal_nfet_path, extended_pfet_path, synthetic_nfet_path,
    totals_pfet_path,
):
    point = dict(ID=50e-6, gm_id=10.0, L=5.4e-7, VDS=1.2)

    one_short = DesignKit(nmos=MOSLUT.load(minimal_nfet_path),
                          pmos=MOSLUT.load(extended_pfet_path), VDD=3.3)

    assert compare.matched_current(one_short, **point)["warnings"] == [
        f"cgg_ratio and ft_ratio are left out, as the {_TABLE} table "
        f"carries neither cgg nor cgg_tot."
    ]

    # One table has only the intrinsic cgg and the other only the total,
    # and a ratio of the two would mean nothing.
    unlike = DesignKit(nmos=MOSLUT.load(synthetic_nfet_path),
                       pmos=MOSLUT.load(totals_pfet_path), VDD=3.3)
    matched = compare.matched_current(unlike, **point)

    assert "cgg_ratio" not in matched
    assert matched["warnings"] == [
        "cgg_ratio and ft_ratio are left out, as one table carries only "
        "the intrinsic cgg and the other only the total cgg_tot, which are "
        "not the same capacitance."
    ]


def test_complementary_width_ratio_on_a_reduced_kit(reduced_kit,
                                                    extended_kit):
    point = dict(gm_id=12.0, L=5.4e-7, VDS=1.2)

    assert compare.complementary_width_ratio(reduced_kit, **point) == (
        compare.complementary_width_ratio(extended_kit, **point)
    )


# ----------------------------------------------------------------------
# The search
# ----------------------------------------------------------------------

def _matched(kit):
    def evaluate(gm_id):
        return compare.matched_current(kit, ID=50e-6, gm_id=gm_id,
                                       L=5.4e-7, VDS=1.2)

    return evaluate


_GM_ID = {"gm_id": np.linspace(6.0, 20.0, 8)}

# What matched_current() says on the minimal kit, which a search that
# finds no row reporting cgg_ratio or ft_ratio passes on.
_LEFT_OUT = (
    "cgg_ratio and ft_ratio are left out, as the synthetic_nfet (typical) "
    "and synthetic_pfet (typical) tables carry neither cgg nor cgg_tot."
)


def test_missing_quantity_is_not_a_row_failure():
    def evaluate(x):
        if x > 1.5:
            raise MissingQuantity("gmb", table=_TABLE)

        if x > 0.5:
            raise ValueError("not reached")

        return {"y": x}

    for on_error in ("record", "skip"):
        with pytest.raises(MissingQuantity, match="does not carry gmb"):
            search.sweep_design(evaluate, variables={"x": [0.0, 1.0, 2.0]},
                                on_error=on_error)

    # A ValueError is still one row's failure.
    table = search.sweep_design(evaluate, variables={"x": [0.0, 1.0]})

    assert table.n_evaluated == 1


def test_a_sweep_over_a_reduced_kit_raises_what_it_lacks(minimal_kit):
    def evaluate(gm_id):
        op = minimal_kit.nmos.lookup_by_gmid(gm_id, L=5.4e-7, VDS=1.2)

        return {"cgg": op["cgg"]}

    with pytest.raises(MissingQuantity, match="does not carry cgg"):
        search.sweep_design(evaluate, variables=_GM_ID)


def test_a_constraint_no_row_reports_says_so(minimal_kit, totals_kit):
    constraints = {"cgg_ratio": (None, 10.0), "gain_ratio": (0.0, None)}

    with pytest.raises(ValueError) as excinfo:
        search.optimise(_matched(minimal_kit), variables=_GM_ID,
                        objective="W_ratio", constraints=constraints)

    assert str(excinfo.value) == (
        "No feasible design in 8 points (8 evaluated successfully): no row "
        "reports cgg_ratio, gain_ratio>=0 passes 8/8, all together 0. "
        + _LEFT_OUT
    )

    # The totals kit reports it, so the same search finds a design.
    outcome = search.optimise(_matched(totals_kit), variables=_GM_ID,
                              objective="W_ratio", constraints=constraints)

    assert outcome["n_feasible"] == 8


def test_an_objective_no_row_reports_says_so(minimal_kit):
    with pytest.raises(ValueError) as excinfo:
        search.optimise(_matched(minimal_kit), variables=_GM_ID,
                        objective="ft_ratio", sense="max")

    assert str(excinfo.value) == "No row reports ft_ratio. " + _LEFT_OUT

    table = search.sweep_design(_matched(minimal_kit), variables=_GM_ID)

    with pytest.raises(ValueError) as excinfo:
        table.best("ft_ratio")

    assert str(excinfo.value) == "No row reports ft_ratio. " + _LEFT_OUT

    # A key the rows do report, but never as a finite number, keeps the
    # old message.
    nan_table = search.DesignTable(
        {"x": np.array([0.0])}, [{"x": 0.0}], [{"y": np.nan}]
    )

    with pytest.raises(ValueError, match="finite objective"):
        nan_table.best("y")


def test_a_callable_objective_lets_a_missing_quantity_through(minimal_kit):
    table = search.sweep_design(
        lambda gm_id: minimal_kit.nmos.lookup_by_gmid(gm_id, L=5.4e-7,
                                                      VDS=1.2),
        variables=_GM_ID,
    )

    with pytest.raises(MissingQuantity, match="does not carry gmb"):
        table.best(lambda op: op["gmb"])


def test_a_pareto_front_on_a_key_no_row_reports_says_so(minimal_kit,
                                                        totals_kit):
    table = search.sweep_design(_matched(minimal_kit), variables=_GM_ID)

    with pytest.raises(ValueError) as excinfo:
        search.pareto_front(table, {"W_ratio": "min", "ft_ratio": "max"})

    assert str(excinfo.value) == (
        "No row reports ft_ratio, so there is no front on it. " + _LEFT_OUT
    )

    full = search.sweep_design(_matched(totals_kit), variables=_GM_ID)

    assert len(search.pareto_front(full, {"W_ratio": "min",
                                          "ft_ratio": "max"})) > 0


def test_a_callable_objective_that_reads_a_left_out_key_says_so(
    minimal_kit
):
    # A block result is a plain dict, so a callable that reads a metric
    # the block left out raises KeyError on every row.
    table = search.sweep_design(_matched(minimal_kit), variables=_GM_ID)

    with pytest.raises(ValueError) as excinfo:
        table.best(lambda result: result["ft_ratio"])

    assert str(excinfo.value) == (
        "No row has a finite objective value, as the objective raised "
        "KeyError 'ft_ratio' on every row. " + _LEFT_OUT
    )


def test_the_reason_is_matched_on_the_whole_name():
    # Av is in Av_ideal_load, which must not count as a warning about Av.
    rows = [{"x": 1.0, "warnings": [
        "Av_ideal_load is left out, as the X table does not carry gmb.",
    ]}]
    table = search.DesignTable({"x": np.array([1.0])}, [{"x": 1.0}], rows)

    with pytest.raises(ValueError) as excinfo:
        table.best("Av")

    assert str(excinfo.value) == "No row reports Av."

    with pytest.raises(ValueError) as excinfo:
        table.best("Av_ideal_load")

    assert str(excinfo.value) == (
        "No row reports Av_ideal_load. Av_ideal_load is left out, as the "
        "X table does not carry gmb."
    )


def test_a_pareto_front_on_a_swept_variable_is_allowed():
    # A swept variable is not in the results, but the table reads it all
    # the same, so it is not a key that no row reports.
    table = search.sweep_design(lambda x: {"y": (x - 1.0) ** 2},
                                variables={"x": np.arange(0.0, 4.0)})

    front = search.pareto_front(table, {"x": "max", "y": "min"})

    # x = 0 is beaten by x = 2 on both, and the rest trade x against y.
    assert list(front.column("x")) == [1.0, 2.0, 3.0]


def test_refining_on_a_key_the_best_design_lacks_says_so(minimal_kit):
    with pytest.raises(ValueError) as excinfo:
        search.optimise(
            _matched(minimal_kit), variables=_GM_ID, objective="W_ratio",
            refine={"variable": "gm_id", "key": "ft_ratio", "target": 1.0},
        )

    assert str(excinfo.value) == (
        "The best design does not report ft_ratio, so it can't be refined "
        "to ft_ratio = 1. " + _LEFT_OUT
    )


def test_solve_for_on_a_key_the_result_lacks_says_so(minimal_kit):
    with pytest.raises(ValueError) as excinfo:
        search.solve_for(_matched(minimal_kit), variable="gm_id",
                         key="ft_ratio", target=1.0, bracket=(8.0, 16.0))

    assert str(excinfo.value) == (
        "The result at gm_id = 8 does not report ft_ratio. " + _LEFT_OUT
    )


def test_refine_lets_a_missing_quantity_through():
    # On the grid the result is fine, and off it the table is found to
    # lack an array, which must not pass for a refinement that failed.
    def evaluate(x):
        if x != round(x):
            raise MissingQuantity("gmb", table=_TABLE)

        return {"y": x}

    with pytest.raises(MissingQuantity, match="does not carry gmb"):
        search.optimise(
            evaluate, variables={"x": np.arange(0.0, 5.0)}, objective="y",
            refine={"variable": "x", "key": "y", "target": 2.5,
                    "bracket": (2.0, 3.0)},
        )
