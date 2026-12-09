"""
The rows of the Operating point and Matching tabs, with the bias in
fields of its own, the line under the rows that says what each fact
sets, and Also report, through the JSON API and the page's own source.

These run against the synthetic databases, so they need no simulation
data.
"""

import itertools
import re

import pytest

from conftest import MINIMAL_ARRAYS, PELGROM, write_lut, write_reduced_lut

from moslut import ui
from moslut.calculator import ConstraintError
from moslut.lut import MissingQuantity
from moslut.ui import Api, Session, format_value
from moslut.ui_page import PAGE


def _api(directory, nfet="extended", pfet="extended"):
    """
    A session over one corner, where "extended" is a table that carries
    everything and "minimal" one that carries only ID, gm and gds.
    """

    directory.mkdir(parents=True, exist_ok=True)

    for device, kind in (("nfet", nfet), ("pfet", pfet)):
        path = directory / f"gf180_{device}_3v3_typical.npz"

        if kind == "extended":
            write_lut(
                path,
                device_type=device,
                model=f"synthetic_{device}",
                extended=True,
                constants=PELGROM[device],
            )
        else:
            write_reduced_lut(
                path, keep=MINIMAL_ARRAYS, device_type=device,
                meta=PELGROM[device],
            )

    return Api(Session(directory, VDD=3.3))


@pytest.fixture
def api(tmp_path):
    return _api(tmp_path / "tables")


@pytest.fixture
def mixed_api(tmp_path):
    # The PFET table can't give gmb or any capacitance.
    return _api(tmp_path / "mixed", "extended", "minimal")


def _rows(lut, *facts, VDS=None, VSB="0"):
    """The rows the page sends: the bias fields first, then the facts."""

    bias = [
        {"var": "VDS", "value": f"{lut.VDS[2]:.6g}" if VDS is None else VDS},
        {"var": "VSB", "value": VSB},
    ]

    return bias + [{"var": var, "value": value} for var, value in facts]


def _default(lut):
    """The facts the Operating point tab opens with, and its spare row."""

    return [
        ("gm/ID", "15"), ("L", f"{lut.L[1]:.6g}"), ("ID", "100u"), ("", ""),
    ]


# ----------------------------------------------------------------------
# The plan against the solver
# ----------------------------------------------------------------------

def _said(planned):
    """The line under the rows and what is said at the rows, as one text."""

    return " ".join(
        [planned["text"]]
        + [problem["message"] for problem in planned["problems"]]
    )


def _plan_agrees(api, payload):
    """
    Whether the line, with what is said at the rows, says what Calculate
    does: the line is "ok" when Calculate gives a result or finds a
    value out of reach, and when it isn't, what Calculate refuses with
    is in the line or at a row.
    """

    planned = api.plan(payload)

    try:
        api.calculate(payload)

    except (ConstraintError, MissingQuantity) as error:
        return not planned["ok"] and str(error) in _said(planned)

    except ValueError as error:
        if not planned["ok"]:
            return str(error) in _said(planned)

        # A value out of reach is the solve's to find, while anything
        # wrong with a row is the line's to say.
        kit = api.session.kit()

        for _, lut in ui._devices_for(kit, payload.get("device") or "nfet"):
            ui._given_from_rows(payload["rows"], lut)

        return True

    return planned["ok"]


def test_the_line_says_what_calculate_does_with_any_rows(api):
    lut = api.session.lut("nfet")
    L = f"{lut.L[1]:.6g}"

    pool = [
        ("gm/ID", "12"), ("V*", "200m"), ("VGS", "1"), ("L", L),
        ("gm_gds", "30"), ("ID", "20u"), ("W", "5u"),
    ]

    disagree = []
    texts = set()

    for size in range(1, 5):
        for facts in itertools.combinations(pool, size):
            payload = {"rows": _rows(lut, *facts)}

            if not _plan_agrees(api, payload):
                disagree.append([name for name, _ in facts])

            texts.add(api.plan(payload)["text"].split(",")[0])

    assert disagree == []
    assert len(texts) > 10


@pytest.mark.parametrize(
    "facts",
    [
        # A comma list in one row, or in VDS or VSB, is one column per
        # value, and the line reads its first.
        [("gm/ID", "12"), ("L", "{L1}, {L2}"), ("ID", "20u")],
        [("gm/ID", "10, 12, 14"), ("L", "{L1}"), ("ID", "20u")],
        [("gm/ID", "12"), ("L", "{L1}"), ("ID", "10u, 20u")],
        [("ID", "10u, 20u"), ("W", "5u"), ("L", "{L1}")],
        [("gm/ID", "12"), ("ID", "10u, 20u")],
        # Two lists are refused, as are a fact too many with a list.
        [("gm/ID", "12"), ("L", "{L1}, {L2}"), ("ID", "10u, 20u")],
        [("gm/ID", "12"), ("VGS", "1, 1.2"), ("L", "{L1}")],
    ],
)
def test_the_line_reads_a_comma_list_as_calculate_does(api, facts):
    lut = api.session.lut("nfet")
    L1, L2 = (f"{value:.6g}" for value in lut.L[1:3])

    facts = [
        (name, value.format(L1=L1, L2=L2)) for name, value in facts
    ]

    assert _plan_agrees(api, {"rows": _rows(lut, *facts)})

    # A list in the VDS field is one too.
    payload = {"rows": _rows(lut, *facts, VDS="1, 1.5")}

    assert _plan_agrees(api, payload)


def test_the_line_names_a_quantity_the_table_lacks(mixed_api):
    lut = mixed_api.session.lut("nfet")
    pfet = mixed_api.session.lut("pfet")

    payload = {
        "device": "both",
        "rows": _rows(lut, ("gm/ID", "12"), ("L", f"{lut.L[1]:.6g}"),
                      ("gmb", "10u")),
    }

    planned = mixed_api.plan(payload)

    # The PFET table can't give gmb, which is said at the row of gmb,
    # while the line says what the facts set, as the NFET table can
    # give it.
    assert not planned["ok"]
    assert [problem["row"] for problem in planned["problems"]] == [4]
    assert planned["problems"][0]["message"].startswith(
        f"The {pfet.label} table does not carry gmb."
    )
    assert "gm/ID sets the gate, L the length and gmb the width." in (
        planned["text"]
    )
    assert "does not carry" not in planned["text"]
    assert _plan_agrees(mixed_api, payload)

    # On the NFET alone it is right.
    assert mixed_api.plan({**payload, "device": "nfet"})["ok"]

    for size in range(1, 4):
        for facts in itertools.combinations(
            [("gm/ID", "12"), ("L", f"{lut.L[1]:.6g}"), ("ID", "20u"),
             ("gmb", "10u"), ("cgg", "50f")],
            size,
        ):
            for device in ("nfet", "pfet", "both"):
                assert _plan_agrees(
                    mixed_api,
                    {"device": device, "rows": _rows(lut, *facts)},
                ), (device, facts)


# ----------------------------------------------------------------------
# What the line says
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "change, text",
    [
        # The rows the tab opens with, and the user's case, where the
        # spare row is set to VGS and left empty.
        ({}, "gm/ID sets the gate, L the length and ID the width."),
        ({3: ("VGS", "")},
         "gm/ID sets the gate, L the length and ID the width."),
        # Another quantity in place of one of them.
        ({0: ("V*", "150m")},
         "V* sets the gate, L the length and ID the width."),
        ({1: ("gm_gds", "30")},
         "gm/ID sets the gate, gm_gds the length and ID the width."),
        ({2: ("cgg", "50f")},
         "gm/ID sets the gate, L the length and cgg the width."),
        # A fact too many.
        ({3: ("VGS", "1")},
         "gm/ID and VGS both set the gate, so one of them should be left "
         "empty."),
        ({3: ("gm_gds", "30")},
         "L and gm_gds both set the length, so one of them should be left "
         "empty."),
        ({3: ("V*", "150m")},
         "gm/ID and V* both set the gate, so one of them should be left "
         "empty."),
        # A fact too few.
        ({1: ("L", "")},
         "gm/ID sets the gate and ID the width, while the length needs L "
         "or a second quantity that doesn't depend on the width."),
        ({0: ("", "")},
         "L sets the length and ID the width, while the gate needs gm/ID, "
         "V*, VGS or a quantity that doesn't depend on the width."),
        # Two size facts are a ratio, which sets the gate.
        # The first size fact sets the width, and the ratio is named in
        # the order the two were typed.
        ({0: ("W", "5u")},
         "W with ID (a current density) sets the gate, L the length and "
         "W the width."),
        ({0: ("gm", "1m")},
         "gm with ID (which is gm/ID) sets the gate, L the length and gm "
         "the width."),
    ],
)
def test_the_line_says_what_each_fact_sets(api, change, text):
    lut = api.session.lut("nfet")
    facts = _default(lut)

    for index, fact in change.items():
        facts[index] = fact

    planned = api.plan({"rows": _rows(lut, *facts)})

    assert planned["text"] == text
    assert planned["ok"] == ("both" not in text and "needs" not in text)


@pytest.mark.parametrize(
    "facts, text",
    [
        ([("gm/ID", "15"), ("V*", "133m"), ("VGS", "0.7"), ("ID", "100u")],
         "gm/ID, V* and VGS all set the gate, so one of gm/ID and V* "
         "should be left empty."),
        ([("gm/ID", "15"), ("V*", "133m"), ("VGS", "0.7"), ("L", "1u")],
         "gm/ID, V*, VGS and L are four facts for the gate and the length, "
         "which take two, so two of them should be left empty."),
        ([("gm/ID", "15"), ("V*", "133m"), ("gm", "1m"), ("ID", "100u")],
         "gm/ID, V* and gm with ID (which is gm/ID) all set the gate, so "
         "two of them should be left empty."),
    ],
)
def test_the_line_names_all_that_compete_with_two_that_fix_gm_id(
    api, facts, text,
):
    lut = api.session.lut("nfet")
    payload = {"rows": _rows(lut, *facts)}

    planned = api.plan(payload)

    assert not planned["ok"]
    assert planned["text"] == text

    with pytest.raises(ConstraintError) as caught:
        api.calculate(payload)

    assert str(caught.value) == text


def test_the_line_says_the_width_is_the_characterised_one(api):
    lut = api.session.lut("nfet")
    facts = _default(lut)[:2]

    planned = api.plan({"rows": _rows(lut, *facts)})
    width = format_value("W", lut.W)

    assert planned["ok"]
    assert planned["text"] == (
        f"gm/ID sets the gate and L the length. Nothing sets the width, so "
        f"the currents and capacitances will be those of the characterised "
        f"width, {width}."
    )


def test_an_empty_vsb_field_is_said_at_the_field_and_refused(api):
    lut = api.session.lut("nfet")
    payload = {"rows": _rows(lut, *_default(lut), VSB="")}

    planned = api.plan(payload)

    # It is said at the VSB field, which is the second row sent, and
    # the line still says what the facts set.
    assert not planned["ok"]
    assert planned["facts_ok"]
    assert planned["problems"] == [
        {"name": "VSB", "row": 1, "message": "VSB needs a value."},
    ]
    assert planned["text"].startswith("gm/ID sets")

    with pytest.raises(ConstraintError, match="^VSB needs a value.$"):
        api.calculate(payload)


def test_calculate_refuses_a_fact_too_many_as_the_line_says_it(api):
    lut = api.session.lut("nfet")
    facts = _default(lut)
    facts[3] = ("VGS", "1")
    payload = {"rows": _rows(lut, *facts)}

    with pytest.raises(ConstraintError) as caught:
        api.calculate(payload)

    assert str(caught.value) == api.plan(payload)["text"]


def test_the_bias_fields_give_the_numbers_the_bias_rows_did(api):
    # The page sends the bias fields as two rows ahead of the facts,
    # which is what a Python caller sends as well, so the result is the
    # same whichever order they come in.
    lut = api.session.lut("nfet")
    facts = [{"var": v, "value": x} for v, x in _default(lut)]
    bias = _rows(lut)

    first = api.calculate({"rows": bias + facts})
    old = api.calculate({"rows": facts[:2] + bias + facts[2:]})

    assert first == old


# ----------------------------------------------------------------------
# Also report
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "entry, where",
    [
        ("2*ID/gm = 5",
         "A quantity is set by choosing it in a row of What is known, "
         "which for 2*ID/gm is V*."),
        ("gm/gds=200",
         "A quantity is set by choosing it in a row of What is known, "
         "which for gm/gds is gm_gds."),
        ("ID/W_eff >= 1",
         "A quantity is set by choosing it in a row of What is known, "
         "which for ID/W_eff is id_w."),
        ("gm/ID = 15",
         "A quantity is set by choosing it in a row of What is known."),
        ("ft = 1G",
         "A quantity is set by choosing it in a row of What is known."),
        ("gm/cgd_tot = 1e10",
         "A quantity is set by choosing it in a row of What is known."),
        ("VSB = 0.3", "VSB is set in the Bias line."),
    ],
)
def test_also_report_refuses_an_entry_that_sets_a_value(api, entry, where):
    lut = api.session.lut("nfet")
    payload = {
        "rows": _rows(lut, *_default(lut)),
        "expressions": f"gm/cgd_tot, {entry}",
    }

    message = (
        f"Also report only reports values at the result, so it can't take "
        f"'{entry}'. {where}"
    )

    with pytest.raises(ValueError) as caught:
        api.calculate(payload)

    assert str(caught.value) == message

    # The page shows it under the field as it is typed, while the line
    # under the rows is about the rows.
    planned = api.plan(payload)

    assert planned["expressions"] == message
    assert planned["ok"]


def test_also_report_is_refused_before_the_rows_are_solved(api):
    # The user's case before the bias had fields of its own: VSB left
    # without a value, and an equation in Also report, which is the
    # one that was meant to set the point.
    lut = api.session.lut("nfet")
    facts = _default(lut)[:3] + [("VGS", "")]

    with pytest.raises(ValueError, match="which for 2\\*ID/gm is V\\*"):
        api.calculate({
            "rows": _rows(lut, *facts, VSB=""),
            "expressions": "2*ID/gm = 5",
        })


def test_also_report_still_reports_expressions(api):
    lut = api.session.lut("nfet")
    payload = {
        "rows": _rows(lut, *_default(lut)),
        "expressions": "gm/cgd_tot, 2*ID/gm",
    }

    assert api.plan(payload)["expressions"] is None

    result = api.calculate(payload)
    reported = result["sections"][0]

    assert reported["title"] == "Expressions"
    assert [row["label"] for row in reported["rows"]] == [
        "gm/cgd_tot", "2*ID/gm",
    ]


def test_an_expression_that_is_a_quantity_reads_as_that_quantity(api):
    """
    gm/iD is gm/ID written another way, so its row is tagged given as
    gm/ID's is, shows 1/V and has gm/ID's help, while 2*ID/gm is V*.
    """

    lut = api.session.lut("nfet")
    result = api.calculate({
        "rows": _rows(lut, *_default(lut)),
        "expressions": "gm/iD, 2*ID/gm",
    })
    gm_id, vstar = result["sections"][0]["rows"]

    assert gm_id["at"] == "given"
    assert gm_id["values"] == ["15 1/V"]
    assert "<code>gm/iD</code> is g<sub>m</sub>/I<sub>D</sub>." in gm_id["help"]["what"]
    assert gm_id["help"]["how"] == "Given in a row of What is known."

    assert vstar["at"] == ""
    assert vstar["values"][0].endswith(" V")
    assert "Also report" not in vstar["help"]["what"]


def test_an_expression_takes_the_unit_its_quantities_give(api):
    """
    cgg/W is a capacitance per width, so it is in fF/µm as cgg_w is, and
    it is close to cgg_w, which divides by W_eff rather than the drawn
    W. gm/cgd_tot is in 1/s, an angular frequency, which is left without
    a unit rather than shown in Hz, and so is a sum of unlike units.
    """

    lut = api.session.lut("nfet")
    result = api.calculate({
        "rows": _rows(lut, *_default(lut)),
        "expressions": "Cgg/W, gm/cgd_tot, VGS + ID, gm/(6.2832*cgg_tot)",
    })
    per_width, angular, mixed, by_hand = result["sections"][0]["rows"]

    # A 2π in it makes 1/s a frequency in Hz, as the Guide's fT by hand.
    assert by_hand["values"][0].endswith("Hz")

    assert per_width["values"][0].endswith(" fF/µm")
    assert "close to <code>cgg_w</code>" in per_width["help"]["what"]
    assert "Its unit follows from those of its quantities" in per_width["help"]["how"]

    for row in (angular, mixed):
        assert not row["values"][0].endswith(("Hz", "V", "A"))
        assert "shown without a unit" in row["help"]["how"]


def test_the_unit_of_an_expression_is_worked_out_from_its_parts():
    def unit_of(name):
        return {"cgg": "F", "W": "m", "ID": "A", "gm": "S", "vth": "V"}[name]

    powers = ui._expression_powers

    assert powers("cgg/W", unit_of) == (1, -1, -1, 1)
    assert powers("ID/gm", unit_of) == (0, 1, 0, 0)
    assert powers("sqrt(ID*ID)", unit_of) == (1, 0, 0, 0)
    assert powers("W**2", unit_of) == (0, 0, 2, 0)
    assert powers("2*ID/gm - vth", unit_of) == (0, 1, 0, 0)
    assert powers("ID + vth", unit_of) is None
    assert powers("sqrt(W)", unit_of) is None


# ----------------------------------------------------------------------
# Matching
# ----------------------------------------------------------------------

def test_matching_has_the_same_line(api):
    lut = api.session.lut("nfet")
    rows = _rows(lut, ("gm/ID", "10"), ("ID", "20u"), ("", ""))

    planned = api.plan({"tab": "matching", "device": "nfet", "rows": rows})

    assert planned["ok"]
    assert planned["text"] == (
        "gm/ID sets the gate and ID the width at each length."
    )

    result = api.matching({"device": "nfet", "rows": rows, "target": "50"})

    assert len(result["table"]) == len(lut.L)


@pytest.mark.parametrize(
    "facts, text",
    [
        ([("gm/ID", "10"), ("ID", "20u"), ("gm_gds", "30")],
         "gm/ID and gm_gds both set the gate, as the length is swept, so "
         "one of them should be left empty."),
        ([("ID", "20u")],
         "ID sets the width, while the gate needs gm/ID, V*, VGS or a "
         "quantity that doesn't depend on the width."),
    ],
)
def test_matching_refuses_a_miscount_as_its_line_says_it(api, facts, text):
    lut = api.session.lut("nfet")
    rows = _rows(lut, *facts)

    planned = api.plan({"tab": "matching", "device": "nfet", "rows": rows})

    assert not planned["ok"]
    assert planned["text"] == text

    with pytest.raises(ConstraintError) as caught:
        api.matching({"device": "nfet", "rows": rows, "target": "50"})

    assert str(caught.value) == text


def test_matching_says_a_length_or_a_list_is_not_its_to_take(api):
    lut = api.session.lut("nfet")

    for facts, VDS, message in (
        ([("gm/ID", "10"), ("ID", "20u"), ("L", "1u")], None,
         "Matching chooses the length itself"),
        ([("gm/ID", "10, 12"), ("ID", "20u")], None,
         "gm/ID holds a list, but matching takes one value per row."),
        ([("gm/ID", "10"), ("ID", "20u")], "1, 1.5",
         "VDS holds a list, but matching takes one value per field."),
    ):
        rows = _rows(lut, *facts, VDS=VDS)
        planned = api.plan({"tab": "matching", "device": "nfet", "rows": rows})

        assert message in _said(planned)
        assert message not in planned["text"]

        with pytest.raises(ValueError, match=re.escape(message)):
            api.matching({"device": "nfet", "rows": rows, "target": "50"})


# ----------------------------------------------------------------------
# Values that can't be what was meant
# ----------------------------------------------------------------------

def _si(unit, prefixes="u (micro)"):
    """How a scale message says a value without a prefix is read."""

    return (
        f"as a value without a prefix is in {unit}, and a prefix such as "
        f"{prefixes} scales it."
    )


@pytest.mark.parametrize(
    "fact, message",
    [
        # The user's case, where the natural suggestion is the digits
        # typed, in micrometres.
        (("W", "2"), f"W = 2 is 2 m, {_si('m')} Did you mean 2u (2 µm)?"),
        (("ID", "100"),
         f"ID = 100 is 100 A, {_si('A')} Did you mean 100u (100 µA)?"),
        (("L", "500"), f"L = 500 is 500 m, {_si('m', 'n (nano)')} Did you mean 500n (500 nm)?"),
        (("cgg_tot", "100"),
         f"cgg_tot = 100 is 100 F, {_si('F', 'f (femto)')} Did you mean 100f (100 fF)?"),
        # A suffix that is wrong is changed for the one that isn't.
        (("W", "2n"),
         "W = 2n is outside the widths that make sense for the table, 150n "
         "to 1m. Did you mean 2u (2 µm)?"),
        # A length past the table's longest is not a slip of the scale,
        # so the range is named, in the scale that was typed.
        (("L", "20u"),
         "L = 20u is outside the lengths the table holds, 0.3u to 1.74u."),
        (("L", "2000n"),
         "L = 2000n is outside the lengths the table holds, 300n to 1740n."),
        # No scale puts 50 inside the lengths, so the range is named.
        (("L", "50"),
         f"L = 50 is 50 m, {_si('m', 'u (micro), n (nano) or m (milli)')[:-1]}, which puts it outside the lengths the "
         f"table holds, 300n to 1.74u."),
    ],
)
def test_a_value_that_cant_be_meant_is_refused_with_its_own_digits(
    api, fact, message,
):
    lut = api.session.lut("nfet")

    # The rows the tab opens with, with the fact in the row of its own
    # name or in place of ID, where the bias fields are rows 0 and 1.
    facts = _default(lut)[:3]
    place = next(
        (index for index, one in enumerate(facts) if one[0] == fact[0]), 2,
    )
    facts[place] = fact
    payload = {"rows": _rows(lut, *facts)}

    planned = api.plan(payload)

    assert planned["problems"] == [
        {"name": fact[0], "row": place + 2, "message": message},
    ]

    with pytest.raises(ValueError) as caught:
        api.calculate(payload)

    assert str(caught.value) == message


def test_the_old_fixed_example_and_its_jargon_are_gone(api):
    lut = api.session.lut("nfet")
    payload = {"rows": _rows(lut, ("gm/ID", "15"), ("L", f"{lut.L[1]:.6g}"),
                             ("W", "2"))}

    message = api.plan(payload)["problems"][0]["message"]

    assert "10u" not in message
    assert "Slots" not in message and "SPICE" not in message
    assert "W = 2 is 2 m, as a value without a prefix is in m" in message


def test_a_bias_is_held_to_the_table_as_typed(api):
    lut = api.session.lut("nfet")
    facts = _default(lut)

    # Twelve hundred volts is a slip for millivolts, while 3.5 V is just
    # past the table, and the VDS field is the first row sent.
    for VDS, message in (
        ("1200", f"VDS = 1200 is 1.2 kV, {_si('V', 'm (milli)')} Did you mean 1200m (1.2 V)?"),
        ("3.5", "VDS = 3.5 is outside the VDS the table holds, 0.2 to 3."),
        ("3500m",
         "VDS = 3500m is outside the VDS the table holds, 200m to 3000m."),
    ):
        planned = api.plan({"rows": _rows(lut, *facts, VDS=VDS)})

        assert planned["problems"] == [
            {"name": "VDS", "row": 0, "message": message},
        ]


def test_a_value_just_past_the_table_is_not_offered_at_another_scale(api):
    # A VSB of 1.5 V on a table that stops at 1 V was not meant as
    # 1.5 mV, although 1.5 mV is inside it.
    lut = api.session.lut("nfet")
    planned = api.plan({"rows": _rows(lut, *_default(lut), VSB="1.5")})

    assert planned["problems"] == [{
        "name": "VSB", "row": 1,
        "message": "VSB = 1.5 is outside the VSB the table holds, 0 to 1.",
    }]


def test_a_current_is_held_to_what_a_sensible_width_carries_there(api):
    lut = api.session.lut("nfet")
    L = f"{lut.L[1]:.6g}"

    # At this gm/ID and length the density is pinned, so a current that
    # would need a device wider than a millimetre is refused, and 1 A
    # is a microamp or a milliamp at that density.
    density = lut.lookup_by_gmid(
        15.0, L=float(L), VDS=float(f"{lut.VDS[2]:.6g}"), VSB=0.0,
    )["id"] / lut.W_eff
    widest = density * (1e-3 - lut.dW)

    payload = {"rows": _rows(lut, ("gm/ID", "15"), ("L", L),
                             ("ID", f"{widest * 1.5:.4g}"))}

    message = api.plan(payload)["problems"][0]["message"]

    assert message.startswith(
        f"ID = {widest * 1.5:.4g} is outside the currents the table gives "
        f"at this gate and length, "
    )

    payload = {"rows": _rows(lut, ("gm/ID", "15"), ("L", L), ("ID", "1"))}

    assert api.plan(payload)["problems"][0]["message"] == (
        f"ID = 1 is 1 A, {_si('A', 'u (micro) or m (milli)')} Did you mean 1u (1 µA) or 1m (1 mA)?"
    )

    # A current that fits is taken as it is.
    payload = {"rows": _rows(lut, ("gm/ID", "15"), ("L", L),
                             ("ID", f"{widest / 2:.4g}"))}

    assert api.plan(payload)["problems"] == []


def test_v_star_is_held_to_what_the_table_reaches(api):
    lut = api.session.lut("nfet")
    L = f"{lut.L[1]:.6g}"

    planned = api.plan({"rows": _rows(lut, ("V*", "150"), ("L", L),
                                      ("ID", "100u"))})

    assert planned["problems"][0]["message"] == (
        f"V* = 150 is 150 V, {_si('V', 'm (milli)')} Did you mean 150m (150 mV)?"
    )

    planned = api.plan({"rows": _rows(lut, ("V*", "150m"), ("L", L),
                                      ("ID", "100u"))})

    assert planned["problems"] == []


def test_a_refusal_the_same_for_both_devices_is_said_once(api):
    lut = api.session.lut("nfet")
    rows = _rows(lut, ("gm/ID", "15"), ("L", "20u"), ("ID", "100u"))

    planned = api.plan({"device": "both", "rows": rows})

    assert [problem["message"] for problem in planned["problems"]] == [
        "L = 20u is outside the lengths the table holds, 0.3u to 1.74u.",
    ]

    with pytest.raises(ValueError, match=r"^L = 20u is outside"):
        api.calculate({"device": "both", "rows": rows})


def test_an_input_error_is_kept_apart_from_the_line(api):
    # The line says what the facts set, whatever is wrong with one of
    # their values, which is said at its row on its own.
    lut = api.session.lut("nfet")
    rows = _rows(lut, ("gm/ID", "15"), ("L", f"{lut.L[1]:.6g}"), ("W", "2"))

    planned = api.plan({"rows": rows})

    assert planned["text"] == (
        "gm/ID sets the gate, L the length and W the width."
    )
    assert planned["facts_ok"]
    assert not planned["ok"]
    assert [problem["row"] for problem in planned["problems"]] == [4]
    assert "Did you mean" not in planned["text"]

    # A fact too many is the line's to say, with nothing at the rows.
    rows = _rows(lut, *_default(lut)[:3], ("VGS", "1"))
    planned = api.plan({"rows": rows})

    assert not planned["facts_ok"]
    assert planned["problems"] == []


def test_a_value_the_table_doesnt_reach_is_said_in_the_scale_typed(api):
    lut = api.session.lut("nfet")
    rows = _rows(lut, ("gm/ID", "15"), ("ft", "1"), ("ID", "100u"))

    with pytest.raises(ValueError) as caught:
        api.calculate({"rows": rows})

    message = str(caught.value)

    assert message.startswith(
        "ft = 1 is not reached with gm/ID = 15 at any characterised "
        "length, as the table spans "
    )
    assert "e+0" not in message
    assert message.endswith("there. Did you mean 1G (1 GHz)?")

    # A listed value is named once.
    rows = _rows(lut, ("gm/ID", "15"), ("ft", "1, 1G"), ("ID", "100u"))

    with pytest.raises(ValueError) as caught:
        api.calculate({"rows": rows})

    assert str(caught.value).startswith("ft = 1 is not reached")


def test_a_range_in_a_chart_is_offered_at_one_scale(api):
    lut = api.session.lut("nfet")
    rows = _rows(lut, ("gm/ID", "15"), ("L", f"{lut.L[1]:.6g}"),
                 ("W", "1:100"), ("ID", "10u"))

    with pytest.raises(ValueError) as caught:
        api.plot({"charts": [
            {"device": "nfet", "rows": rows, "quantities": ["gm_gds"]},
        ]})

    assert str(caught.value) == (
        f"W = 1:100 is 1 m to 100 m, {_si('m')} Did you mean 1u:100u (1 µm to "
        f"100 µm)?"
    )


@pytest.mark.parametrize(
    "raw, message",
    [
        ("5:", "'5:' is not a range. Write it as low:high, with a number on "
               "each side of the colon."),
        ("1:2:3", "'1:2:3' is not a range. Write it as low:high, which for "
                  "the first and last of these is 1:3."),
        ("25:5", "'25:5' runs the wrong way, as a range needs low:high with "
                 "low below high, which is 5:25."),
        ("5:5", "'5:5' is one value, as a range needs low:high with low "
                "below high. To hold it, write 5 alone."),
    ],
)
def test_a_range_written_wrongly_is_shown_with_its_own_numbers(raw, message):
    with pytest.raises(ValueError) as caught:
        ui.parse_slot(raw)

    assert str(caught.value) == message


# ----------------------------------------------------------------------
# The page
# ----------------------------------------------------------------------

def _function(name):
    """The text of one function of the page's script."""

    start = PAGE.index(f"function {name}(")
    end = PAGE.index("\n}\n", start)

    return PAGE[start:end]


def test_the_bias_has_fields_of_its_own_and_the_rows_no_longer_offer_it():
    bias = _function("biasLine")

    assert 'field({name: "VDS"' in bias and 'field({name: "VSB"' in bias

    forms = _function("buildForms")

    assert 'biasLine(d.VDS, "op")' in forms
    assert 'biasLine(d.VDS, "match")' in forms
    assert '{var: "VDS"' not in forms and '{var: "VSB"' not in forms

    # The rows the tabs open with, and no spare row, as a row is added
    # with + Add a quantity and taken away with its ×.
    assert re.search(
        r'\{var: "gm/ID", value: "15"\},\s*\{var: "L", value: d\.L\},\s*'
        r'\{var: "ID", value: "100u"\},\s*\]\)',
        forms,
    )
    assert re.search(
        r'\{var: "gm/ID", value: "10"\},\s*\{var: "ID", value: "20u"\},\s*'
        r'\], "nfet", true\)',
        forms,
    )
    assert not re.search(r"\bspare\b", PAGE)

    assert 'const BIAS_FIELDS = ["VDS", "VSB"];' in PAGE
    assert ".filter(v => !left.includes(v))" in _function("factQuantities")


def test_the_page_sends_the_bias_fields_as_rows():
    assert (
        'return [{var: "VDS", value: v.VDS}, {var: "VSB", value: v.VSB}, '
        "...readRows(box)];" in _function("knownRows")
    )
    assert 'rows: knownRows("op-form", "op-rows")' in _function("runOp")
    assert 'rows: knownRows("match-form", "match-rows")' in (
        _function("runMatch")
    )


def test_the_page_asks_for_the_line_a_moment_after_a_change():
    assert "setTimeout(() => showPlan(tab), 250)" in _function("askPlan")

    shown = _function("showPlan")

    assert 'api("plan"' in shown
    assert "if (asked !== PLAN[tab].asked) return;" in shown

    # The line and the hint are set as text, as they quote what was
    # typed.
    assert "line.textContent = r.text;" in shown
    assert "hint.textContent = r.expressions || EXPRESSIONS_HINT;" in shown

    forms = _function("buildForms")

    assert 'addEventListener("input", () => askPlan(tab))' in forms
    assert '<p class="plan" id="op-plan"></p>' in forms
    assert '<p class="plan" id="match-plan"></p>' in forms


def test_the_page_keeps_no_rows_from_an_earlier_visit():
    # Nothing on the page is kept between visits, so no row naming VDS
    # or VSB can come back from before the bias had fields of its own,
    # and a row that names one is left out.
    for keeper in ("localStorage", "sessionStorage", "indexedDB",
                   "document.cookie", "location.search"):
        assert keeper not in PAGE, keeper

    # The browser's history keeps only the tab, the place in the Guide,
    # how far the page was scrolled and what had the focus, so Back
    # returns there, and never a row.
    for name in ("remember", "walkHistory"):
        kept = _function(name)
        assert "rows" not in kept and "value" not in kept, name

    states = re.findall(r"history\.(?:push|replace)State\(([^,]*),", PAGE)
    assert states == [
        "here", "state", "{tab: CURRENT_TAB}",
    ], states

    assert (
        "const kept = list.filter(row => row.var && "
        "!notOffered(matching).includes(row.var));"
        in _function("factRows")
    )


def test_the_matching_rows_do_not_offer_a_length():
    # Matching chooses the length itself, so L is left out of its rows
    # as VDS and VSB are left out of both tabs' rows.
    assert 'return matching ? BIAS_FIELDS.concat(["L"]) : BIAS_FIELDS;' in (
        _function("notOffered")
    )
    assert "const left = notOffered(matching);" in _function("factQuantities")

    forms = _function("buildForms")

    assert re.search(
        r'\{var: "ID", value: "20u"\},\s*\], "nfet", true\)',
        forms,
    )
    assert 'factRows(readRows(box), event.target.value, tab === "match")' in (
        forms
    )

    # Nor does a list, which matching refuses.
    assert 'return matching ? "value" : "value, or a comma list";' in (
        _function("valuePlaceholder")
    )


def test_a_row_starts_empty_when_its_quantity_changes():
    # A row given another quantity doesn't keep the value it held for
    # the one before.
    assert "quantityChanged(event.target);" in _function("buildForms")

    changed = _function("quantityChanged")

    assert 'input.value = "";' in changed
    assert 'showFormulas(matching ? "match-form" : "op-form");' in changed


def test_a_quantity_is_chosen_from_a_table_of_what_it_sets():
    """
    A row's quantity is a button that opens a table, with a column for
    each of the gate, the length and the width, and the quantities that
    set the gate or the length across both, in both colours. Choosing
    one tells the form, as a select would, so the line under the rows is
    asked again.
    """

    table = _function("factTable")

    for column in ("Sets the gate", "Sets the length", "Sets the width"):
        assert column in table, column

    assert '<td class="t-both" colspan="2">' in table
    assert '<td class="t-width" rowspan="2">' in table
    assert ".t-both { background: linear-gradient(" in PAGE

    chosen = _function("setQuantity")

    assert 'button.dispatchEvent(new Event("change", {bubbles: true}))' in chosen

    # The plain names, without a few words in brackets after each, which
    # the line at the foot of the table and under the row give instead.
    assert "optionText" not in PAGE
    assert "<option" not in _function("factRows")
    assert "found.meaning" in _function("aboutQuantity")

    # The arrow keys walk the table and Escape closes it.
    keys = _function("initPicker")

    assert 'event.key === "Escape"' in keys and "ArrowRight" in keys


def test_a_derived_quantity_is_starred_with_its_formula_at_the_foot():
    """
    ft_est is gm/(2π cgg), which its name alone doesn't say, so it has
    an asterisk wherever it is named and its formula at the foot of the
    form, while gm/ID, whose formula is itself, has neither.
    """

    assert '"<sup>*</sup>"' in _function("quantityName")
    assert "found.formula !== quantity" in _function("formulaOf")

    shown = _function("showFormulas")

    assert '.querySelector(".formulas")' in shown
    assert "formulaOf(q)" in shown

    # The Operating point, Matching and Plots forms each have the foot.
    assert PAGE.count('<p class="formulas"></p>') == 3


def test_rows_are_added_and_taken_away_up_to_one_each_for_the_gate_length_and_width():
    assert "function rowLimit(matching) { return matching ? 2 : 3; }" in PAGE

    rows = _function("factRows")

    assert "kept.length < rowLimit(matching)" in rows
    assert "+ Add a quantity" in rows
    assert 'aria-label="Remove row ${i + 1}"' in rows

    # A row taken away numbers the rows afresh, as the server places its
    # messages by a row's number.
    assert "readRows(box).filter((_, i) => i !== at)" in _function("initRows")
    assert "el(box).innerHTML = factRows(" in _function("redrawRows")


def test_the_guide_says_how_the_rows_are_used():
    # What the tabs' lists of help said is in the Guide now, and each tab
    # opens with one line that links to its section.
    from moslut import ui_help

    guide = {section["id"]: section["html"] for section in ui_help.guide()}
    op, match = guide["op"], guide["match"]

    assert "the button chooses the" in op
    assert "three facts fix it" in op
    assert "one too many" in op and "one too few" in op
    assert "A row is taken away with its × to\ndrop its fact" in op
    assert "only reported" in op
    assert "VDS and VSB are given under Bias" in op
    assert "Device, VDS and VSB are as on Operating point" in match
    assert "the line under\nthe rows says what each one sets" in match

    for tab in ("op", "match"):
        assert f'<a href="#guide-{tab}">More in the Guide</a></p>' in PAGE

    # The hint under Also report.
    assert 'const EXPRESSIONS_HINT = "Only reported at the result, not set.";' in (
        PAGE
    )


def test_the_page_shows_what_is_wrong_with_a_row_at_that_row():
    shown = _function("showPlan")

    assert "showRowProblems(form, box, r.problems || []);" in shown

    # The line is coloured by the facts alone, as a wrong value is
    # shown at its row.
    assert "(r.facts_ok === undefined ? r.ok : r.facts_ok)" in shown

    at = _function("showRowProblems")

    # The rows are numbered as they are sent, the bias fields first,
    # and the message is set as text, as it quotes what was typed.
    assert '`[data-name="${problem.row === 0 ? "VDS" : "VSB"}"]`' in at
    assert "`[data-val=\"${problem.row - 2}\"]`" in at
    assert "note.textContent = problem.message;" in at
    assert 'input.classList.add("wrong");' in at
    assert 'scope.querySelectorAll(".rowmsg:not(.numbermsg)").forEach' in at
    assert ".rowmsg {" in PAGE and "input.wrong {" in PAGE


def test_the_page_suggests_expressions_that_read_the_physical_cgd():
    # The intrinsic cgd is about zero in saturation, so gm/cgd is not an
    # example to give, and 2*ID/gm is V*, which the result already
    # holds, and which a row sets.
    assert 'placeholder: "gm/cgd_tot, cgd_tot/cgg_tot"' in _function(
        "buildForms"
    )
    assert 'id="yexpr" placeholder="gm/cgd_tot"' in PAGE
    assert "<b>gm/cgd</b>" not in PAGE


def test_a_width_the_page_fills_in_stays_inside_what_a_row_takes(api):
    lut = api.session.lut("nfet")
    ranges = api.state({})["devices"]["nfet"]["ranges"]

    assert ranges["W"] == [lut.L[0] / 2, ui.WIDEST]

    filled = _function("fullRange")

    assert "const widths = ranges.W || [0, Infinity];" in filled
    assert "eng(within(current / density[1] + offset))" in filled
    assert "eng(within(current / density[0] + offset))" in filled
