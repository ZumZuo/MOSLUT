"""
The suggestions that keep the digits typed and change only the scale,
and the ranges written in the scale that was typed (moslut.scales).

These need no tables.
"""

import pytest

from moslut import scales


# The widths and the lengths of a table like the GF180MCU ones, in m.
WIDTHS = (280e-9, 1e-3)
LENGTHS = (280e-9, 9.862269e-6)


@pytest.mark.parametrize(
    "text, parts",
    [
        ("2", ("2", "", 0)),
        ("2.5u", ("2.5", "u", 0)),
        (" 100 ", ("100", "", 0)),
        ("1.5Meg", ("1.5", "Meg", 0)),
        ("1.5MEG", ("1.5", "Meg", 0)),
        ("817M", ("817", "m", 0)),
        ("3µ", ("3", "u", 0)),
        ("2.", ("2", "", 0)),
        ("+4n", ("4", "n", 0)),
        ("2e-3", ("2", "", -3)),
        ("2:3", None),
        ("abc", None),
    ],
)
def test_a_typed_number_splits_into_its_digits_and_its_scale(text, parts):
    assert scales.typed(text) == parts


@pytest.mark.parametrize(
    "text, bounds, prefer, expected",
    [
        # The user's case, where W = 2 is two metres and the digits in
        # micrometres are the width that was meant, as 2n and 2m lie
        # outside the widths.
        ("2", WIDTHS, ("u", "n", "m"), ["2u"]),
        ("500", LENGTHS, ("u", "n", "m"), ["500n"]),
        ("2m", WIDTHS, ("u", "n", "m"), ["2u"]),
        # Two scales that both make sense are both offered, the usual
        # one first.
        ("0.5", WIDTHS, ("u", "n", "m"), ["0.5u", "0.5m"]),
        ("300", WIDTHS, ("u", "n", "m"), ["300u", "300n"]),
        # The digits are kept as they were typed.
        ("2.50", WIDTHS, ("u", "n", "m"), ["2.50u"]),
        ("2e-3", WIDTHS, ("u", "n", "m"), ["2u"]),
        # Without a preference, the nearest the middle comes first.
        ("1", (5e6, 5e9), (), ["1G"]),
        # No scale puts 50 inside the lengths, so none is offered.
        ("50", LENGTHS, ("u", "n", "m"), []),
        ("0", WIDTHS, (), []),
        ("-2", WIDTHS, (), []),
        ("x", WIDTHS, (), []),
    ],
)
def test_a_suggestion_keeps_the_digits_and_changes_the_scale(
    text, bounds, prefer, expected,
):
    assert scales.rescaled(text, *bounds, prefer=prefer) == expected


def test_a_suggestion_is_never_the_value_typed():
    # 2m is inside the range as typed, so the only other scale offered
    # is the one that is not the same value.
    assert scales.rescaled("2m", 1e-6, 1e-2, prefer=("m", "u")) == ["2u"]


def test_at_most_two_scales_are_offered():
    found = scales.rescaled("1", 1e-12, 1e12, prefer=("u", "n", "m"))

    assert found == ["1u", "1n"]


def test_a_range_takes_one_scale_for_both_ends():
    assert scales.rescaled_range(
        "1", "100", *WIDTHS, prefer=("u", "n", "m"),
    ) == ["1u:100u"]

    # The ends keep their own digits, whatever scale each was typed in.
    assert scales.rescaled_range(
        "0.5", "2", *LENGTHS, prefer=("u", "n"),
    ) == ["0.5u:2u"]

    assert scales.rescaled_range("1", "2000", *LENGTHS) == []


@pytest.mark.parametrize(
    "low, high, suffix, expected",
    [
        # In the scale typed, when both ends read plainly in it.
        (2.8e-7, 9.862269e-6, "u", "0.28u to 9.86u"),
        (2.8e-7, 9.862269e-6, "n", "280n to 9860n"),
        (0.1, 3.3000000000000016, "", "0.1 to 3.3"),
        (0.0, 1.2, "", "0 to 1.2"),
        (100e-3, 3.3, "m", "100m to 3300m"),
        # And with a suffix of its own for each end when they don't.
        (2.8e-7, 9.862269e-6, "", "280n to 9.86u"),
        (5.077e6, 4.961e9, "", "5.08Meg to 4.96G"),
        (2.0 / 30.87, 3.3, "", "64.8m to 3.3"),
        # A range open below.
        (None, 0.5148, "", "up to 0.514"),
        (None, 0.5148, "m", "up to 514m"),
    ],
)
def test_a_range_is_written_in_the_scale_that_was_typed(
    low, high, suffix, expected,
):
    assert scales.span(low, high, suffix) == expected


def test_the_ends_of_a_range_are_rounded_inwards():
    # Either end typed back lies inside, as the page and the server
    # hold a value to the range as it is, and 1.7496 to three figures
    # would otherwise be 1.75, past the end.
    low, high = 1.234e-7, 1.7496e-6

    written = scales.span(low, high, "u")

    assert written == "0.124u to 1.74u"

    for end in written.split(" to "):
        value = float(end[:-1]) * 1e-6

        assert low <= value <= high


@pytest.mark.parametrize(
    "value, unit, expected",
    [
        (2e-6, "m", "2 µm"),
        (2.0, "m", "2 m"),
        (1200.0, "V", "1.2 kV"),
        (1e-13, "F", "100 fF"),
        (1.5e6, "Ω", "1.5 MΩ"),
        (0.0, "A", "0 A"),
    ],
)
def test_a_value_is_spoken_with_its_si_prefix(value, unit, expected):
    assert scales.spoken(value, unit) == expected


def test_a_value_given_in_si_units_is_read_at_the_scale_it_was_meant_in():
    # A length axis from 0.3 to 1.75 was meant in micrometres, and one
    # from 180 to 10000 in nanometres, as in micrometres it would run
    # to a centimetre. One from 300 to 1000 is nanometres too, as no
    # channel is a millimetre long, although the table format would
    # take it.
    assert scales.meant([0.3, 1.7496], *scales.LENGTHS, ("u", "n")) == "u"
    assert scales.meant([180, 10000], *scales.LENGTHS, ("u", "n")) == "n"
    assert scales.meant([300, 1000], *scales.LENGTHS, ("u", "n")) == "n"
    assert scales.meant([1e9], *scales.LENGTHS, ("u", "n")) is None

    # A width of 2 is 2 um, and one of 0.5 is half a micrometre.
    assert scales.meant([2], *scales.WIDTHS, ("u", "n")) == "u"
    assert scales.meant([0.5], *scales.WIDTHS, ("u", "n")) == "u"

    assert scales.in_si(0.3, "u", "m") == "0.3 um is 0.3e-6"
    assert scales.in_si(180, "n", "m") == "180 nm is 180e-9"
    assert scales.in_si(3300, "m", "V") == "3300 mV is 3.3"


# ----------------------------------------------------------------------
# Numbers with a prefix and a unit (scales.read), which the server and
# the page read every value with
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "suffix, factor",
    [
        ("T", 1e12), ("G", 1e9), ("Meg", 1e6), ("MEG", 1e6), ("meg", 1e6),
        ("k", 1e3), ("K", 1e3), ("m", 1e-3), ("M", 1e-3), ("u", 1e-6),
        ("U", 1e-6), ("µ", 1e-6), ("μ", 1e-6), ("n", 1e-9),
        ("N", 1e-9), ("p", 1e-12), ("P", 1e-12), ("f", 1e-15),
        ("a", 1e-18), ("t", 1e12), ("g", 1e9),
    ],
)
def test_every_prefix_scales_a_number_in_any_case(suffix, factor):
    assert scales.read(f"3{suffix}", None) == pytest.approx(3 * factor)


@pytest.mark.parametrize(
    "unit, typed",
    [
        ("A", ["100uA", "100ua", "0.1mA", "100e-6A"]),
        ("V", ["100uV", "100uv", "0.1mV", "0.1mv"]),
        ("m", ["100um", "0.1mm", "100000nm"]),
        ("F", ["100uF", "100uf", "0.1mF"]),
        ("S", ["100uS", "100us", "0.1mS"]),
        ("Hz", ["100uHz", "0.1mHz", "100uhz"]),
        ("Ω", ["100uohm", "100uΩ", "100uOhms", "0.1mohm"]),
        ("C", ["100uC"]),
        ("A/m", ["100uA/m"]),
        ("S/m", ["100uS/m"]),
        ("F/m", ["100uF/m"]),
        ("A²/Hz", ["100uA²/Hz", "100uA^2/Hz"]),
        ("1/V", ["100u/V", "100u1/V"]),
        ("%", ["100u%"]),
    ],
)
def test_every_unit_is_taken_in_its_own_field(unit, typed):
    for text in typed:
        assert scales.read(text, unit, "x") == pytest.approx(1e-4), text


@pytest.mark.parametrize(
    "text, unit, value",
    [
        # A and F alone are the units, a and f alone atto and femto.
        ("2A", "A", 2.0),
        ("2a", "A", 2e-18),
        ("5F", "F", 5.0),
        ("5f", "F", 5e-15),
        # m alone is milli in any field, a length included.
        ("2m", "m", 2e-3),
        ("2M", "m", 2e-3),
        ("2mm", "m", 2e-3),
        ("1MHz", "Hz", 1e-3),
        ("1MegHz", "Hz", 1e6),
        # The digits and the exponent are read as one number.
        ("2e-6", "m", 2e-6),
        ("2E3u", "m", 2e-3),
        (" 100 uA ", "A", 100e-6),
        ("-0.5V", "V", -0.5),
        (".5", "", 0.5),
        ("1k", "", 1e3),
    ],
)
def test_a_lone_a_f_and_m_read_as_spice_and_the_page_say(text, unit, value):
    assert scales.read(text, unit, "x") == pytest.approx(value)


def test_a_value_reads_as_it_always_has_to_the_last_bit():
    # 100u was float("100") * 1e-6, which the golden check holds to.
    assert scales.read("100u", "A") == float("100") * 1e-6
    assert scales.read("2e-3", "m") == float("2e-3")


@pytest.mark.parametrize(
    "text, unit, name, message",
    [
        ("100mV", "A", "ID", "ID is a current, so its unit is A, not V."),
        ("1uA", "m", "L", "L is a length, so its unit is m, not A."),
        ("2A", "m", "W", "W is a length, so its unit is m, not A."),
        ("5F", "A", "ID", "ID is a current, so its unit is A, not F."),
        ("1pF", "S", "gm", "gm is a conductance, so its unit is S, not F."),
        ("1GHz", "F", "cgg", "cgg is a capacitance, so its unit is F, not Hz."),
        ("50V", "", "gm_gds", "gm_gds is a ratio, so it takes no unit, not V."),
        ("15V", "1/V", "gm/ID", "gm/ID is in 1/V, not V."),
        ("2V", "%", "Mismatch budget",
         "Mismatch budget is a percentage, so its unit is %, not V."),
    ],
)
def test_a_unit_of_the_wrong_kind_is_refused_plainly(text, unit, name, message):
    with pytest.raises(ValueError) as caught:
        scales.read(text, unit, name)

    assert str(caught.value) == message


@pytest.mark.parametrize("text", ["2x", "1e", "u", "", "2uu", "2 u A", "1:2"])
def test_what_is_no_number_is_refused_with_examples_in_its_unit(text):
    with pytest.raises(ValueError, match=r"is not a number\. A value is digits"):
        scales.read(text, "A", "ID")


def test_no_unit_given_takes_any():
    assert scales.read("1uA", None) == pytest.approx(1e-6)
    assert scales.read("1uV", None) == pytest.approx(1e-6)


@pytest.mark.parametrize(
    "values, unit, joined, said",
    [
        ([100e-6], "A", ", ", "100 µA"),
        ([2e-3], "m", ", ", "2 mm"),
        ([2.0], "m", ", ", "2 m"),
        ([0.1, 0.4], "V", " to ", "100 mV to 400 mV"),
        ([0.5e-6, 1e-6, 2e-6], "m", ", ", "500 nm, 1 µm, 2 µm"),
        ([15.0], "1/V", ", ", "15 V⁻¹"),
        ([1000.0], "", ", ", "1000"),
        ([2.0], "%", ", ", "2 %"),
        ([1.5e6], "Hz", ", ", "1.5 MHz"),
    ],
)
def test_a_value_is_said_as_it_was_read(values, unit, joined, said):
    assert scales.read_as(values, unit, joined=joined) == said


def test_the_page_is_sent_the_parser_s_own_table():
    table = scales.table()

    assert [row[0] for row in table["prefixes"]] == [
        "T", "G", "Meg", "k", "m", "u", "n", "p", "f", "a",
    ]
    assert table["units"]["A"][1] == ["A"]
    assert table["units"]["Ω"][1] == ["Ω", "ohm", "ohms"]
    assert table["units"][""][1] == []


def test_a_suggestion_keeps_the_unit_that_was_typed():
    assert scales.rescaled("2A", 1e-7, 1e-3, prefer=("u",)) == ["2uA"]
    assert scales.typed("2uA") == ("2", "u", 0)
    assert scales.typed("2mm") == ("2", "m", 0)
