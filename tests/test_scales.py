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
