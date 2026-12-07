"""
The calculator, which gives an operating point from whatever is known
about it.
"""

import numpy as np
import pytest

from moslut.calculator import ConstraintError, calculate


def _bias(lut):
    return [("VDS", float(lut.VDS[2])), ("VSB", 0.0)]


def test_gmid_length_and_current_match_size(extended_lut):
    lut = extended_lut
    L = float(lut.L[1])

    result = calculate(
        lut, _bias(lut) + [("gm/ID", 12.0), ("L", L), ("ID", 100e-6)]
    )

    sized = lut.size(ID=100e-6, gm_id=12.0, L=L, VDS=float(lut.VDS[2]))
    op = result["op"]

    assert op["W"] == pytest.approx(sized["W"], rel=1e-9)
    assert op["gm"] == pytest.approx(sized["gm"], rel=1e-9)
    assert op["ID"] == pytest.approx(100e-6, rel=1e-12)
    assert result["solved"] == ["VGS", "W"]
    assert result["width_given"]


def test_given_width_is_not_listed_as_solved(extended_lut):
    lut = extended_lut
    L = float(lut.L[1])

    result = calculate(
        lut, _bias(lut) + [("gm/ID", 12.0), ("L", L), ("W", 10e-6)]
    )

    assert result["solved"] == ["VGS"]
    assert result["width_given"]
    assert result["op"]["W"] == pytest.approx(10e-6, rel=1e-12)

    # Nothing sizes it, as the device is the characterised one, and its
    # width is neither given nor solved.
    unsized = calculate(lut, _bias(lut) + [("gm/ID", 12.0), ("L", L)])

    assert unsized["solved"] == ["VGS"]
    assert not unsized["width_given"]
    assert unsized["op"]["W"] == pytest.approx(lut.W)


def test_vstar_is_gmid_read_as_a_voltage(extended_lut):
    lut = extended_lut
    L = float(lut.L[1])

    by_gmid = calculate(lut, _bias(lut) + [("gm/ID", 12.0), ("L", L)])
    by_vstar = calculate(lut, _bias(lut) + [("V*", 2.0 / 12.0), ("L", L)])

    assert by_vstar["op"]["VGS"] == pytest.approx(by_gmid["op"]["VGS"])


def test_capacitance_sizes_the_device(extended_lut):
    lut = extended_lut
    L = float(lut.L[1])

    unsized = calculate(lut, _bias(lut) + [("gm/ID", 12.0), ("L", L)])
    sized = calculate(
        lut, _bias(lut) + [("gm/ID", 12.0), ("L", L), ("cgg", 50e-15)]
    )

    assert sized["op"]["cgg"] == pytest.approx(50e-15, rel=1e-9)

    # The bias is the same device's and only the width moved, and every
    # extensive quantity moved with it by the same factor.
    ratio = sized["op"]["W_eff"] / unsized["op"]["W_eff"]

    assert sized["op"]["VGS"] == pytest.approx(unsized["op"]["VGS"])
    assert sized["op"]["gm"] == pytest.approx(unsized["op"]["gm"] * ratio)
    assert sized["op"]["ro"] == pytest.approx(unsized["op"]["ro"] / ratio)
    assert sized["op"]["gm_gds"] == pytest.approx(unsized["op"]["gm_gds"])


def test_current_and_width_fix_the_gate(extended_lut):
    lut = extended_lut
    L = float(lut.L[1])
    ID, W = 20e-6, 5e-6

    op = calculate(
        lut, _bias(lut) + [("ID", ID), ("W", W), ("L", L)]
    )["op"]

    assert op["id_w"] == pytest.approx(ID / (W - lut.dW), rel=1e-6)
    assert op["W"] == pytest.approx(W, rel=1e-9)
    assert op["ID"] == pytest.approx(ID, rel=1e-6)


def test_current_width_and_gate_solve_the_length(extended_lut):
    lut = extended_lut
    VDS = float(lut.VDS[2])

    # A density the table certainly reaches, which is the one at a known
    # point.
    L_true, VGS = float(lut.L[1]) * 1.3, 1.2
    density = lut.lookup("id_w", L=L_true, VDS=VDS, VGS=VGS, VSB=0.0)
    W = 4e-6

    result = calculate(
        lut,
        _bias(lut) + [("ID", density * (W - lut.dW)), ("W", W), ("VGS", VGS)],
    )

    assert result["op"]["L"] == pytest.approx(L_true, rel=1e-4)

    # The width was typed, so only the length was worked out.
    assert result["solved"] == ["L"]
    assert result["op"]["W"] == pytest.approx(W, rel=1e-9)
    assert result["width_given"]


def test_gmid_and_intrinsic_gain_solve_the_length(extended_lut):
    lut = extended_lut
    VDS = float(lut.VDS[2])

    L_true = float(np.sqrt(lut.L[1] * lut.L[2]))
    gain = lut.lookup_by_gmid(12.0, L=L_true, VDS=VDS)["gm_gds"]

    result = calculate(
        lut, _bias(lut) + [("gm/ID", 12.0), ("gm_gds", gain)]
    )

    assert result["op"]["L"] == pytest.approx(L_true, rel=1e-3)
    assert result["op"]["gm_gds"] == pytest.approx(gain, rel=1e-6)
    assert result["solved"] == ["VGS", "L"]


def test_gm_with_id_is_gmid(extended_lut):
    lut = extended_lut
    L = float(lut.L[1])

    op = calculate(
        lut, _bias(lut) + [("gm", 1.2e-3), ("ID", 100e-6), ("L", L)]
    )["op"]

    assert op["gm_id"] == pytest.approx(12.0, rel=1e-6)
    assert op["gm"] == pytest.approx(1.2e-3, rel=1e-6)


def test_width_free_expression_pins_the_gate(extended_lut):
    lut = extended_lut
    L = float(lut.L[1])

    reference = calculate(lut, _bias(lut) + [("gm/ID", 12.0), ("L", L)])
    target = reference["op"]["gm"] / reference["op"]["cgg"]

    op = calculate(lut, _bias(lut) + [("=gm/cgg", target), ("L", L)])["op"]

    assert op["gm"] / op["cgg"] == pytest.approx(target, rel=1e-6)


def test_width_dependent_expression_is_refused(extended_lut):
    lut = extended_lut

    with pytest.raises(ConstraintError, match="changes with the device"):
        calculate(lut, _bias(lut) + [("=gm*cgg", 1e-15),
                                     ("L", float(lut.L[1]))])


def test_no_size_means_the_characterised_device(extended_lut):
    lut = extended_lut

    result = calculate(
        lut, _bias(lut) + [("gm/ID", 12.0), ("L", float(lut.L[1]))]
    )

    assert not result["width_given"]
    assert result["op"]["W"] == pytest.approx(lut.W)


@pytest.mark.parametrize(
    "facts, message",
    [
        ([("L", 1e-6)], "gate is not set"),
        ([("gm/ID", 12.0)], "L is not set"),
        ([("ID", 1e-5)], "Neither"),
        ([("gm/ID", 12.0), ("VGS", 1.0), ("L", 1e-6)], "one too many"),
        ([("ID", 1e-5), ("W", 2e-6), ("gm/ID", 12.0), ("L", 1e-6)],
         "one too many"),
    ],
)
def test_wrong_number_of_facts_says_what_to_do(extended_lut, facts, message):
    lut = extended_lut

    with pytest.raises(ConstraintError, match=message):
        calculate(lut, _bias(lut) + facts)


def test_drain_bias_is_required(extended_lut):
    with pytest.raises(ConstraintError, match="VDS needs a value"):
        calculate(extended_lut, [("VSB", 0.0), ("gm/ID", 12.0),
                                 ("L", 1e-6)])


def test_unreachable_target_reports_the_reachable_span(extended_lut):
    lut = extended_lut

    with pytest.raises(ValueError, match="the table spans"):
        calculate(lut, _bias(lut) + [("gm/ID", 12.0), ("gm_gds", 1e9)])
