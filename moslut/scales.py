"""
The scale a number was meant at.

Every value in moslut is in SI units, so a width of 2 is 2 m and a
current of 100 is 100 A, while a suffix as in SPICE gives the scale, so
2u is 2 µm. Leaving the suffix out, or typing the wrong one, is the
usual slip in a form, and when a value is far outside what makes sense
for its quantity we suggest the same digits with the suffix that brings
them inside, so W = 2 gives 2u, rather than a fixed example. This
module holds the suffixes, those suggestions, and the way a range is
written in the scale that was typed, so that a message can be read
against what was typed.
"""

import math
import re


# The suffixes we write, largest first, with the factor and the SI
# prefix that each stands for. "Meg" is written in full, as in SPICE an
# "M" is milli.
SUFFIXES = (
    ("T", 1e12, "T"),
    ("G", 1e9, "G"),
    ("Meg", 1e6, "M"),
    ("k", 1e3, "k"),
    ("", 1.0, ""),
    ("m", 1e-3, "m"),
    ("u", 1e-6, "µ"),
    ("n", 1e-9, "n"),
    ("p", 1e-12, "p"),
    ("f", 1e-15, "f"),
    ("a", 1e-18, "a"),
)

_FACTOR = {suffix: factor for suffix, factor, _ in SUFFIXES}
_PREFIX = {suffix: prefix for suffix, _, prefix in SUFFIXES}

# One number as a form takes it, where the exponent and the suffix are
# the scale and the rest are the digits we keep.
_TYPED = re.compile(
    r"^\s*\+?(-?(?:\d+\.?\d*|\.\d+))(?:[eE]([-+]?\d+))?\s*"
    r"(meg|[tgkmunµpfa])?\s*$",
    re.IGNORECASE,
)

# Where a number still reads plainly in a scale, as 0.28u does and
# 0.00028m doesn't.
_PLAIN = (0.1, 1e4)

# The channel lengths and the widths of any process we know of, in m,
# against which meant() reads the scale a dimension was given in. They
# are narrower than what the table formats accept, so that an axis from
# 300 to 1000 is read as nanometres rather than as lengths up to a
# millimetre.
LENGTHS = (1e-8, 1e-4)
WIDTHS = (1e-8, 1e-2)


def typed(text):
    """
    The digits, the suffix and the exponent of one typed number, as
    ("2.5", "u", 0) for 2.5u, ("2", "", 0) for 2 and ("2", "", -3) for
    2e-3, or None when it isn't one number.

    The suffix is given as we write it, which is u for µ and Meg for any
    spelling of it, and a point with nothing after it is dropped from
    the digits.
    """

    match = _TYPED.match(str(text))

    if match is None:
        return None

    digits, exponent, suffix = match.groups()

    if digits.endswith("."):
        digits = digits[:-1]

    if suffix is None:
        suffix = ""
    elif suffix.lower() == "meg":
        suffix = "Meg"
    elif suffix == "µ":
        suffix = "u"
    else:
        suffix = suffix.lower()

    return digits, suffix, int(exponent) if exponent else 0


def rescaled(text, low, high, *, prefer=(), limit=2):
    """
    The number typed as `text` with each other suffix that puts it
    between low and high, as it would be typed ("2u"), at most `limit`
    of them.

    The suffixes in `prefer` come first and in its order, as they are
    the scales that a quantity is usually written in, and the rest
    follow by how near they put the value to the middle of the range on
    a log scale. A number that isn't one, or is zero or negative, has
    no suggestion.
    """

    parts = typed(text)

    if parts is None or not high > 0:
        return []

    digits, suffix, exponent = parts
    number = float(digits)

    if not number > 0 or not math.isfinite(number):
        return []

    was = number * _FACTOR[suffix] * 10.0 ** exponent
    middle = math.sqrt(low * high) if low > 0 else high
    found = []

    for candidate, factor, _ in SUFFIXES:
        value = number * factor

        if math.isclose(value, was) or not low <= value <= high:
            continue

        rank = prefer.index(candidate) if candidate in prefer else len(prefer)
        found.append(
            (rank, abs(math.log10(value / middle)), digits + candidate)
        )

    return [text for _, _, text in sorted(found)[:limit]]


def rescaled_range(low_text, high_text, low, high, *, prefer=(), limit=2):
    """
    rescaled() for a range typed as low_text:high_text, where both ends
    take the same suffix and both have to land between low and high, as
    "1u:100u" for 1:100.
    """

    ends = [typed(low_text), typed(high_text)]

    if None in ends or not high > 0:
        return []

    numbers = [float(digits) for digits, _, _ in ends]

    if not all(number >= 0 and math.isfinite(number) for number in numbers):
        return []

    was = [
        number * _FACTOR[suffix] * 10.0 ** exponent
        for number, (_, suffix, exponent) in zip(numbers, ends)
    ]
    middle = math.sqrt(low * high) if low > 0 else high
    found = []

    for candidate, factor, _ in SUFFIXES:
        values = [number * factor for number in numbers]

        if all(map(math.isclose, values, was)) or not all(
            low <= value <= high for value in values
        ):
            continue

        centre = math.sqrt(max(values[0], 1e-300) * values[1])
        rank = prefer.index(candidate) if candidate in prefer else len(prefer)
        found.append((
            rank,
            abs(math.log10(centre / middle)),
            f"{ends[0][0]}{candidate}:{ends[1][0]}{candidate}",
        ))

    return [text for _, _, text in sorted(found)[:limit]]


def spoken(value, unit):
    """A value with an SI prefix and its unit, as 2 µm for 2e-6 m."""

    value = float(value) + 0.0

    if value == 0 or not math.isfinite(value):
        return f"{value:g} {unit}"

    for _, factor, prefix in SUFFIXES:
        if abs(value) >= factor * (1 - 1e-9):
            return f"{value / factor:.4g} {prefix}{unit}"

    return f"{value:g} {unit}"


def written(value, suffix=None):
    """
    A value as it would be typed, in the scale of `suffix` (0.28u for
    2.8e-7 in u), or with the suffix that suits it when none is given
    (280n).
    """

    value = float(value) + 0.0

    if suffix is None:
        if value == 0 or not math.isfinite(value):
            return f"{value:g}"

        suffix = next(
            (
                one for one, factor, _ in SUFFIXES
                if abs(value) >= factor * (1 - 1e-9)
            ),
            "a",
        )

    return f"{value / _FACTOR[suffix]:.4g}{suffix}"


def _inward(value, up, figures=3):
    """A value rounded to `figures` figures, up or down as asked."""

    if value == 0 or not math.isfinite(value):
        return value

    step = 10.0 ** (math.floor(math.log10(abs(value))) - figures + 1)
    scaled = value / step
    nearest = round(scaled)

    if math.isclose(scaled, nearest, rel_tol=1e-9, abs_tol=1e-9):
        whole = nearest
    else:
        whole = math.ceil(scaled) if up else math.floor(scaled)

    return float(f"{whole * step:.{figures + 1}g}")


def span(low, high, suffix=""):
    """
    The range from low to high as it would be typed, in the scale of
    `suffix` when both ends read plainly in it (0.28u to 9.86u, for a
    length typed in u), and with a suffix of its own for each end
    otherwise (280n to 9.86u).

    The ends are rounded inwards to three figures, so that either end,
    typed back, lies inside the range, and a range with no low end (a
    low of None) is written "up to" its high one.
    """

    high = _inward(high, up=False)

    if low is None:
        return f"up to {written(high, suffix if _plain(high, suffix) else None)}"

    low = _inward(low, up=True)

    if _plain(low, suffix) and _plain(high, suffix):
        return f"{written(low, suffix)} to {written(high, suffix)}"

    return f"{written(low)} to {written(high)}"


def span_in(low, high, suffix, unit):
    """
    span() for a field that has a unit of its own, as 0.28 µm to
    9.86 µm for lengths in a field in um, rounded inwards in the same
    way.
    """

    low, high = _inward(low, up=True), _inward(high, up=False)
    factor, prefix = _FACTOR[suffix], _PREFIX[suffix]

    return (
        f"{low / factor + 0.0:.4g} {prefix}{unit} to "
        f"{high / factor + 0.0:.4g} {prefix}{unit}"
    )


def _plain(value, suffix):
    size = abs(value) / _FACTOR[suffix]

    return value == 0 or _PLAIN[0] <= size < _PLAIN[1]


def meant(values, low, high, order=("u", "n", "m")):
    """
    The first suffix in `order` that brings every one of `values`
    between low and high, or None, for a number given in SI units that
    was meant in another scale (a length of 0.5 meant as 0.5 µm).
    """

    for suffix in order:
        factor = _FACTOR[suffix]

        if all(low <= abs(value) * factor <= high for value in values):
            return suffix

    return None


def in_si(value, suffix, unit):
    """
    A number given in SI units as it reads at the scale it was meant
    in, and as it is written in SI units, as "0.3 um is 0.3e-6" for a
    length of 0.3 meant in um, in ASCII as the messages of the table
    formats are. A thousandth is written out ("3300 mV is 3.3"), as
    e-3 reads no better.
    """

    if suffix == "m":
        si = f"{value * _FACTOR[suffix]:g}"
    else:
        si = f"{value:g}e{round(math.log10(_FACTOR[suffix]))}"

    return f"{value:g} {suffix}{unit} is {si}"


def prefix(suffix):
    """The SI prefix a suffix stands for, µ for u and M for Meg."""

    return _PREFIX[suffix]


def factor(suffix):
    """The factor a suffix stands for, 1e-6 for u."""

    return _FACTOR[suffix]
