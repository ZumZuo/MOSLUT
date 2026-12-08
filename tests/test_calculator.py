"""
The calculator, which gives an operating point from whatever is known
about it.
"""

import pickle

import numpy as np
import pytest

from moslut.calculator import (
    ConstraintError, Unreached, calculate, plan, role,
)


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


def test_an_unreachable_target_carries_its_fact_and_span(extended_lut):
    # The interface says it again in the scale the value was typed in,
    # from these, so they have to be what the message says.
    lut = extended_lut

    with pytest.raises(Unreached) as caught:
        calculate(lut, _bias(lut) + [("gm/ID", 12.0), ("gm_gds", 1e9)])

    error = caught.value
    low, high = error.span

    assert (error.label, error.target) == ("gm_gds", 1e9)
    assert error.where == "with gm/ID = 12 at any characterised length"
    assert str(error) == (
        f"gm_gds = 1e+09 is not reached {error.where}, as the table spans "
        f"{low:.4g} to {high:.4g} there."
    )
    assert 0 < low < high < 1e9

    # It survives a trip to another process, as a pool's worker sends it.
    again = pickle.loads(pickle.dumps(error))

    assert isinstance(again, Unreached)
    assert (str(again), again.span) == (str(error), error.span)


# ----------------------------------------------------------------------
# The plan, which reads the facts as calculate() does but solves nothing
# ----------------------------------------------------------------------

def _pool(lut):
    return [
        ("VGS", 1.0),
        ("L", float(lut.L[1])),
        ("gm/ID", 12.0),
        ("V*", 0.2),
        ("gm_gds", 30.0),
        ("ft", 1e9),
        ("ID", 20e-6),
        ("W", 5e-6),
        ("gm", 2e-4),
        ("=gm/cgg", 1e10),
    ]


def _agrees(lut, given):
    """
    Whether plan() says what calculate() does with the same facts, which
    is that the facts are right when it solves them or finds a value out
    of reach, and its message when it refuses them.
    """

    planned = plan(lut, given)

    try:
        calculate(lut, given)

    except ConstraintError as error:
        if planned["problems"]:
            return str(error) == planned["problems"][0][1]

        return planned["status"] != "ok" and str(error) == planned["message"]

    except ValueError:
        pass

    return planned["status"] == "ok" and not planned["problems"]


def test_the_plan_says_what_the_solver_does_with_any_facts(extended_lut):
    import itertools

    lut = extended_lut
    pool = _pool(lut)
    disagree = []
    statuses = set()

    # Every set of up to four facts, which is right, one or two too
    # many, or too few, with and without a width.
    for size in range(5):
        for facts in itertools.combinations(pool, size):
            given = _bias(lut) + list(facts)

            if not _agrees(lut, given):
                disagree.append([name for name, _ in facts])

            statuses.add(plan(lut, given)["status"])

    assert disagree == []
    assert statuses == {"ok", "too many", "too few"}


def test_the_plan_reads_a_missing_quantity_as_the_solver_does(minimal_lut):
    import itertools

    lut = minimal_lut
    pool = [
        ("L", float(lut.L[1])), ("gm/ID", 12.0), ("ID", 20e-6),
        ("gmb", 1e-5), ("cgg", 1e-14), ("=gm/cgg", 1e10),
    ]

    for size in range(1, 4):
        for facts in itertools.combinations(pool, size):
            assert _agrees(lut, _bias(lut) + list(facts)), facts

    planned = plan(lut, _bias(lut) + [("gm/ID", 12.0), ("L", 1e-6),
                                      ("gmb", 1e-5)])

    # The table can't give gmb, which is said, and the facts it can give
    # are still read.
    assert [name for name, _ in planned["problems"]] == ["gmb"]
    assert "does not carry gmb" in planned["problems"][0][1]
    assert planned["status"] == "ok"
    assert planned["gate"] == ["gm/ID"] and planned["length"] == ["L"]
    assert planned["width"] is None


@pytest.mark.parametrize(
    "facts, roles",
    [
        # The rows the page opens with.
        ([("gm/ID", 15.0), ("L", 1e-6), ("ID", 1e-4)],
         {"gate": ["gm/ID"], "length": ["L"], "width": "ID"}),
        ([("V*", 0.15), ("L", 1e-6), ("ID", 1e-4)],
         {"gate": ["V*"], "length": ["L"], "width": "ID"}),
        ([("gm/ID", 15.0), ("gm_gds", 30.0), ("ID", 1e-4)],
         {"gate": ["gm/ID"], "length": ["gm_gds"], "width": "ID"}),
        # Without gm/ID or V*, the gate is solved from the first and the
        # length from the second, so they set both together.
        ([("gm_gds", 30.0), ("ft", 1e9)],
         {"together": ["gm_gds", "ft"], "width": None}),
        # At a given VGS, gm/ID sets the length.
        ([("VGS", 1.0), ("gm/ID", 12.0)],
         {"gate": ["VGS"], "length": ["gm/ID"]}),
        # The first size fact sets the width, and the second joins the
        # others as its ratio to the first.
        ([("ID", 2e-5), ("W", 5e-6), ("L", 1e-6)],
         {"gate": ["W with ID"], "length": ["L"], "width": "ID"}),
    ],
)
def test_the_plan_says_what_each_fact_sets(extended_lut, facts, roles):
    planned = plan(extended_lut, _bias(extended_lut) + facts)

    assert planned["status"] == "ok"
    assert planned["problems"] == []

    for key, value in roles.items():
        assert planned[key] == value, key


@pytest.mark.parametrize(
    "facts, competing, slot, extra",
    [
        ([("gm/ID", 15.0), ("L", 1e-6), ("ID", 1e-4), ("VGS", 0.8)],
         ["gm/ID", "VGS"], "gate", 1),
        ([("gm/ID", 15.0), ("L", 1e-6), ("gm_gds", 30.0)],
         ["L", "gm_gds"], "length", 1),
        ([("L", 1e-6), ("gm_gds", 30.0), ("ft", 1e9)],
         ["gm_gds", "ft"], "gate", 1),
        ([("gm_gds", 30.0), ("ft", 1e9), ("=gm/cgg", 1e10)],
         ["gm_gds", "ft", "gm/cgg"], "gate and length", 1),
        # gm/ID and V* say the same thing twice, so they can't fix the
        # length between them, even though they are two facts.
        ([("gm/ID", 12.0), ("V*", 0.2)], ["gm/ID", "V*"], "gate", 1),
        ([("gm/ID", 12.0), ("V*", 0.2), ("L", 1e-6)],
         ["gm/ID", "V*"], "gate", 1),
        ([("gm/ID", 12.0), ("V*", 0.2), ("gm_gds", 30.0)],
         ["gm/ID", "V*"], "gate", 1),
        # A VGS sets the gate with them, and is named with them.
        ([("gm/ID", 15.0), ("V*", 0.133), ("VGS", 0.7), ("ID", 1e-4)],
         ["gm/ID", "V*", "VGS"], "gate", 1),
        ([("gm/ID", 15.0), ("V*", 0.133), ("VGS", 0.7), ("L", 1e-6)],
         ["gm/ID", "V*", "VGS", "L"], "gate and length", 2),
        ([("gm/ID", 12.0), ("V*", 0.2), ("gm", 1e-4), ("ID", 1e-5)],
         ["gm/ID", "V*", "ID with gm"], "gate", 2),
        ([("VGS", 0.8), ("gm/ID", 15.0), ("L", 1e-6), ("gm_gds", 30.0)],
         ["VGS", "gm/ID", "L", "gm_gds"], "gate and length", 2),
    ],
)
def test_the_plan_names_the_facts_that_compete(
    extended_lut, facts, competing, slot, extra,
):
    lut = extended_lut
    planned = plan(lut, _bias(lut) + facts)

    assert planned["status"] == "too many"
    assert planned["competing"] == competing
    assert planned["slot"] == slot
    assert planned["extra"] == extra

    with pytest.raises(ConstraintError) as caught:
        calculate(lut, _bias(lut) + facts)

    assert str(caught.value) == planned["message"]
    assert "too many" in planned["message"]


@pytest.mark.parametrize(
    "facts, message",
    [
        ([("gm/ID", 15.0), ("V*", 0.133), ("VGS", 0.7), ("ID", 1e-4)],
         "gm/ID, V* and VGS all set the gate, which is one too many, so "
         "give only one of gm/ID and V*."),
        ([("VGS", 0.7), ("V*", 0.133), ("gm/ID", 15.0)],
         "VGS, V* and gm/ID all set the gate, which is one too many, so "
         "give only one of V* and gm/ID."),
        ([("gm/ID", 15.0), ("V*", 0.133), ("VGS", 0.7), ("L", 1e-6)],
         "gm/ID, V*, VGS and L are four facts, but only the gate and the "
         "length are free to satisfy them, which is two too many."),
        ([("gm/ID", 15.0), ("V*", 0.133), ("L", 1e-6)],
         "gm/ID and V* both set the gate, which is one too many, so give "
         "only one of them."),
        ([("gm/ID", 12.0), ("V*", 0.2), ("gm", 1e-4), ("ID", 1e-5)],
         "gm/ID, V* and ID with gm all set the gate, which is two too many, "
         "so give only one of them."),
    ],
)
def test_two_facts_that_fix_gm_id_are_named_with_what_competes(
    extended_lut, facts, message,
):
    lut = extended_lut

    with pytest.raises(ConstraintError) as caught:
        calculate(lut, _bias(lut) + facts)

    assert str(caught.value).startswith(message)


def test_the_facts_too_many_are_counted_as_they_are_named(extended_lut):
    import itertools

    lut = extended_lut

    # No two size facts, so that each label is one row and leaving a
    # fact out is leaving its row out.
    pool = [
        fact for fact in _pool(lut) if fact[0] not in ("W", "gm")
    ]

    def left(facts):
        return plan(lut, _bias(lut) + list(facts))["status"] != "too many"

    for size in range(2, 6):
        for facts in itertools.combinations(pool, size):
            planned = plan(lut, _bias(lut) + list(facts))

            if planned["status"] != "too many":
                continue

            named = {name.lstrip("="): (name, value) for name, value in facts}
            competing, extra = planned["competing"], planned["extra"]

            if planned["slot"] == "gate and length":
                # Every fact is named, and all but two are too many.
                assert competing == planned["entries"], facts
                assert extra == len(competing) - 2, facts
                among = competing
            else:
                # All but one of those to keep one of are too many.
                assert set(planned["keep_one"]) <= set(competing), facts
                assert extra == len(planned["keep_one"]) - 1, facts
                among = planned["keep_one"]

            # Leaving `extra` of them empty can be enough, and no fewer
            # facts left empty are.
            assert any(
                left(fact for fact in facts if fact not in dropped)
                for dropped in itertools.combinations(
                    [named[label] for label in among], extra
                )
            ), facts
            assert not any(
                left(kept)
                for kept in itertools.combinations(facts, size - extra + 1)
            ), facts


@pytest.mark.parametrize(
    "facts, needs",
    [
        ([("gm/ID", 15.0), ("ID", 1e-4)], "length"),
        ([("VGS", 0.8)], "length"),
        ([("L", 1e-6), ("ID", 1e-4)], "gate"),
        ([("ID", 1e-4)], "gate and length"),
        ([], "gate and length"),
    ],
)
def test_the_plan_says_what_is_missing(extended_lut, facts, needs):
    planned = plan(extended_lut, _bias(extended_lut) + facts)

    assert planned["status"] == "too few"
    assert planned["needs"] == needs


def test_the_plan_notes_a_missing_bias_and_a_wrong_value(extended_lut):
    planned = plan(
        extended_lut,
        [("VDS", 1.0), ("gm/ID", 15.0), ("L", 1e-6), ("ID", 0.0)],
    )

    # A current of zero is wrong, but it still sets the width.
    assert planned["problems"] == [
        ("ID", "ID must be non-zero."), ("VSB", "VSB needs a value."),
    ]
    assert planned["status"] == "ok"
    assert planned["width"] == "ID"


# ----------------------------------------------------------------------
# The role of each quantity, which the interface groups the rows by
# ----------------------------------------------------------------------

def _offered(lut):
    """What a row of the Operating point tab may name on this table."""

    return [
        name for name in lut.available_quantities if name != "id"
    ] + ["gm/ID", "V*", "VGS", "L", "ID", "W", "W_eff"]


def test_every_role_is_what_the_plan_does_with_the_quantity(extended_lut):
    # The interface groups and describes each quantity by role(), so a
    # quantity has to do what its role says whenever it is given.
    bias = _bias(extended_lut)
    L = float(extended_lut.L[1])
    VGS = 0.8

    for name in _offered(extended_lut):
        kind = role(name)

        if kind == "gate":
            value = VGS if name == "VGS" else 15.0
            assert plan(extended_lut, bias + [("L", L), (name, value)])[
                "gate"
            ] == [name], name

            if name == "VGS":
                continue

            # Beside L, it competes with VGS for the gate, ahead of any
            # quantity that could set the length.
            planned = plan(
                extended_lut,
                bias + [("L", L), ("VGS", VGS), (name, value)],
            )

            assert planned["status"] == "too many", name
            assert planned["slot"] == "gate", name
            assert name in planned["competing"], name

        elif kind == "length":
            assert plan(extended_lut, bias + [("gm/ID", 15.0), (name, L)])[
                "length"
            ] == [name], name

        elif kind == "width":
            planned = plan(
                extended_lut,
                bias + [("gm/ID", 15.0), ("L", L), (name, 1e-6)],
            )

            assert planned["status"] == "ok", name
            assert planned["width"] == name, name

        else:
            assert kind == "gate or length", name
            assert plan(extended_lut, bias + [("L", L), (name, 1.0)])[
                "gate"
            ] == [name], name
            assert plan(extended_lut, bias + [("VGS", VGS), (name, 1.0)])[
                "length"
            ] == [name], name


@pytest.mark.parametrize(
    "name, kind",
    [
        ("VDS", "bias"), ("VSB", "bias"), ("VGS", "gate"), ("gm/ID", "gate"),
        ("V*", "gate"), ("L", "length"), ("ID", "width"), ("W", "width"),
        ("ro", "width"), ("cgg_tot", "width"), ("gm_gds", "gate or length"),
        ("ft", "gate or length"), ("=gm/cgd_tot", "gate or length"),
        ("=gm*2", None),
    ],
)
def test_the_role_of_a_quantity(name, kind):
    assert role(name) == kind
