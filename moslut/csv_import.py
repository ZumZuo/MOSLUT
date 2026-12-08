"""
This module reads a CSV file with one row per bias point and writes it
as a moslut table, which is how we bring in the numbers of a flow that
is neither moslut's own ngspice characterisation nor its Spectre deck,
such as an "Export > CSV" from ADE, an ocnPrint from OCEAN or a wrdata
from ngspice. The table format itself is described in database.py and
in docs/table-format.md, and the importer is described for a user in
docs/importing.md.

The file
--------
Blank lines and comments (lines starting with "#" or "*") are skipped.
The header is the first line that has names where the line after it
has numbers in the same number of columns, and every line after it is
one bias point, which is what we call the long format. The lines above
the header, such as the preamble of Spectre's MDL ("Analysis Type :
dc") or the "sep=;" line of Excel, are skipped and reported, and so is
a line further down that repeats the header, as a tool that writes one
block per sweep value may do. When the first line holds only numbers,
the comment just above it is taken as the header, as numpy.savetxt()
writes it ("# L,VSB,VDS,VGS,..."). The delimiter is found from the
header and the first row when it isn't given, among a comma, a
semicolon, a tab and whitespace. With whitespace, a unit in brackets
that follows a name after a space ("gm (S)") is kept with that name,
and so is an expression with spaces in it until its brackets and
quotes are closed (OP("/M0" "gm") as ocnPrint writes it). The file may
be in UTF-8 (with or without a byte-order mark), in UTF-16 with a
byte-order mark (as Excel saves "Unicode text") or in Latin-1, and it
is read in chunks, so a file of millions of rows is held as numbers
rather than as text.

The four axes L, VSB, VDS and VGS are columns, where VSB may be left
out, in which case it is a single point at 0 V, and L and VDS may be
left out when meta gives them a single value (meta["L"] = 1e-6, for
example). Every other column that we recognise is a quantity on the
grid, as in database.QUANTITIES, or L_EFF and CGBO, which take one value
per length and so must be the same along the other three axes. A column
that we don't recognise is ignored and reported.

The axes are the sorted unique values of each axis column, where values
that differ by less than 1e-9 of the span of the axis are taken to be
the same point, as text that a simulator exports is rounded. Every
combination of the axis values has to appear exactly once, but the rows
can come in any order, as the arrays are filled in [L, VSB, VDS, VGS]
order from where each row falls on the grid.

Matching the columns
--------------------
A column can be given to a moslut name by the map, which is the
`columns` argument (or the [columns] table of a map file). Its keys are
the moslut names of the axes and the arrays without regard to case, and
each value is either the header of the column or a dict with any of

    column    the header, or the column's number counted from 1
    unit      the unit the column is in, such as "um", "uA", "fF" or
              "mS", which must be one for that quantity
    scale     a number that the column is multiplied by, in place of
              a unit
    sign      -1 to negate the column, 1 to keep it as it is, or "abs"
              to take its magnitude, which turns off the automatic
              handling of signs below for that column

where a dict without "column" applies to the column that is matched on
its own. A name given as False (or "") is not imported at all.

A column that the map doesn't name is matched on its own when its
header names a moslut quantity. To find the name, we take the text
inside the brackets of an ngspice vector ("@m.xm1.m0[gm]") or the last
quoted string of an expression (OP("/M0" "gm")), and otherwise we remove
a unit or an instance name in brackets at the end ("gm (S)", "id [A]",
"Id(M1)") and an instance prefix up to the last ":" ("M0:gm",
"/I0/M1:gm", "XM1.M0:gm"). A slash ends an instance path only when the
header starts with one ("/vgs", as ADE names a net), so that a ratio
such as "gm/id" is not read as id, and the keyword arguments of an
expression are left out, so getData("/M0:gm" ?result "dcOpInfo") is
read as gm. What is left is compared with the moslut names without
regard to case, and on top of those names the aliases we know are

    ids        ID, which in Spectre is the channel current alone
    vt         VTH
    gmbs       GMB, as both ngspice and Spectre call it
    vgsteff    VOV, as BSIM calls it
    cjd, cjs   CAPBD and CAPBS, as Spectre calls them
    leff       L_EFF
    vbs        VSB, negated for an NFET and kept as it is for a PFET,
               as the table stores V_SB for an NFET and V_BS for a PFET

so "l", "vgs", "vds", "vsb", "id", "gm", "gds", "gmb", "vth", "vdsat" and
the rest are matched as the moslut names they are. Two columns that
would both be the same name are an error, which the map settles.

A unit in brackets in the header is applied, so a column headed
"L (um)" is read in micrometres and one headed "id (uA)" in microamperes,
while a unit for another kind of quantity ("gm (V)") is an error.

Numbers
-------
A cell is a plain number ("0.0012", "1.2e-3") or a number with a scale
factor as SPICE writes it, which is one of

    t 1e12    g 1e9    meg 1e6    k 1e3    m 1e-3    mil 25.4e-6
    u 1e-6    (also µ)    n 1e-9    p 1e-12    f 1e-15    a 1e-18

without regard to case apart from "a", so "M" is milli and "MEG" is
mega as they are in SPICE (in Spectre and in the suffix notation of
OCEAN, "M" is mega, but no quantity in a table comes near 1e6, so this
doesn't arise). Letters after the scale factor are a unit and are
ignored, so "12.3mS" and "1.2uA" are read as 12.3e-3 and 1.2e-6, while
"1.5V" is 1.5, and as in SPICE the first letter is a scale factor
whenever it is one, so "3F" is 3e-15. The atto is only read in lower
case, as Spectre and the suffix notation of OCEAN write it ("15.7a" or
"15.7aA" is 15.7e-18), while a capital "A" after a number is taken as
amperes ("0.4A" is 0.4). When the delimiter isn't a comma, a comma in a
cell that has no point is taken as the decimal point ("1,5e-3"). "nan" and "inf"
are read as they are, and check() then reports them. A cell that is not
a number is an error which gives its line and its column.

Signs
-----
The table stores both polarities as positive magnitudes on
source-referenced axes, so for a PFET, VGS is V_SG, VDS is V_SD and VSB
is V_BS, where a positive VSB is a reverse bias of the source junction
for either device. Therefore, for a PFET we negate each of the VGS, VDS
and VSB axes when all of its values are at or below 0 V (which is V_GS,
V_DS and V_SB as a simulator gives them), and we take the magnitude of
ID, GM, GDS, GMB, VTH and VDSAT when they are negative at most points,
as Spectre gives ID and VTH of a PFET with a negative sign (and perhaps
VDSAT, which we haven't confirmed). The
capacitances and the other arrays keep the signs they come with, which
for a PFET are those of an NFET. For an NFET nothing is changed, and an
axis that is all negative is only remarked on. A sign in the map turns
this off for its column, and what was changed is recorded in the
table's "notes".
"""

from __future__ import annotations

import codecs
import csv
import itertools
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import database
from . import scales


__all__ = [
    "ALIASES",
    "SCALE_FACTORS",
    "CSVGrid",
    "ImportResult",
    "parse_number",
    "read_map",
    "read_csv_grid",
    "import_csv",
    "format_import",
]


# ----------------------------------------------------------------------
# Names
# ----------------------------------------------------------------------

# lower-case name -> the member's name in the table
_NAMES = {}

for _name in database.AXES:
    _NAMES[_name.lower()] = _name

for _quantity in database.QUANTITIES:
    _NAMES[_quantity.key] = _quantity.array

for _name in database.PER_LENGTH:
    _NAMES[_name.lower()] = _name

ALIASES = {
    "ids": "ID",
    "vt": "VTH",
    "gmbs": "GMB",
    "vgsteff": "VOV",
    "cjd": "CAPBD",
    "cjs": "CAPBS",
    "leff": "L_EFF",
    "vbs": "VSB",
}

# These come signed for a PFET from some simulators, and the table
# stores them as magnitudes.
_MAGNITUDES = ("ID", "GM", "GDS", "GMB", "VTH", "VDSAT")

_VOLTAGE_AXES = ("VSB", "VDS", "VGS")

# The axes that may be given a single value in meta in place of a
# column, with the value VSB takes when it is given neither way.
_SINGLE_AXES = ("L", "VSB", "VDS")


def _unit_of(name):
    """The SI unit of a member, as "m", "V", "A" and so on."""

    if name == "L":
        return "m"

    if name in database.AXES:
        return "V"

    if name in database.PER_LENGTH:
        return database.PER_LENGTH[name][0]

    return database.BY_ARRAY[name].unit


_KINDS = {
    "m": "a length",
    "V": "a voltage",
    "A": "a current",
    "S": "a conductance",
    "F": "a capacitance",
    "C": "a charge",
    "A^2/Hz": "a noise density",
}


# ----------------------------------------------------------------------
# Numbers and units
# ----------------------------------------------------------------------

SCALE_FACTORS = {
    "t": 1e12,
    "g": 1e9,
    "meg": 1e6,
    "k": 1e3,
    "m": 1e-3,
    "mil": 25.4e-6,
    "u": 1e-6,
    "\u00b5": 1e-6,
    "\u03bc": 1e-6,
    "n": 1e-9,
    "p": 1e-12,
    "f": 1e-15,
}

# This one is read only in lower case, as parse_number() explains.
_ATTO = 1e-18

_NUMBER = re.compile(
    r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)"
    "\\s*([A-Za-z\u00b5\u03bc][A-Za-z0-9\u00b5\u03bc\u03a9/^*\u00b2]*)?$"
)

_SPECIAL = {
    "nan": float("nan"),
    "+nan": float("nan"),
    "-nan": float("nan"),
    "inf": float("inf"),
    "+inf": float("inf"),
    "-inf": -float("inf"),
    "infinity": float("inf"),
    "+infinity": float("inf"),
    "-infinity": -float("inf"),
}


def parse_number(text, *, decimal_comma=False):
    """
    Read one number as SPICE writes it, such as "1.2e-6", "1.2u" or
    "1.2uA", and return it as a float. A ValueError says what is wrong.
    """

    cell = str(text).strip()

    if decimal_comma and "," in cell and "." not in cell:
        cell = cell.replace(",", ".")

    match = _NUMBER.match(cell)

    if match is None:
        if cell.lower() in _SPECIAL:
            return _SPECIAL[cell.lower()]

        if not cell:
            raise ValueError("the cell is empty")

        raise ValueError(f"'{cell}' is not a number")

    value = float(match.group(1))
    letters = match.group(2)

    if not letters:
        return value

    low = letters.lower()

    # A letter e straight after the digits is an exponent without its
    # digits, rather than a unit.
    if low[0] == "e":
        raise ValueError(f"'{cell}' is not a number")

    # A lower-case a is atto, as Spectre and the suffix notation of
    # OCEAN write it ("15.7a", "15.7aA"), while a capital A on its own is
    # the unit of a current ("1.2A").
    if letters[0] == "a":
        return value * _ATTO

    if low.startswith("meg"):
        return value * SCALE_FACTORS["meg"]

    if low.startswith("mil"):
        return value * SCALE_FACTORS["mil"]

    return value * SCALE_FACTORS.get(low[0], 1.0)


_BASE_UNITS = {
    "a": "A",
    "s": "S",
    "a/v": "S",
    "mho": "S",
    "v": "V",
    "f": "F",
    "c": "C",
    "a^2/hz": "A^2/Hz",
    "a2/hz": "A^2/Hz",
    "a**2/hz": "A^2/Hz",
    "a\u00b2/hz": "A^2/Hz",
}

_UNIT_PREFIXES = {
    "": 1.0,
    "a": 1e-18,
    "f": 1e-15,
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "\u00b5": 1e-6,
    "\u03bc": 1e-6,
    "m": 1e-3,
    "k": 1e3,
}


def _parse_unit(text):
    """
    Return (scale, SI unit) for a unit such as "uA", "fF" or "um", or
    None when the text is not a unit we know. The prefix is case
    sensitive, as "m" is milli and "M" is not a prefix here, while the
    unit after it isn't, apart from the metre, which is "m" only.
    """

    text = str(text).strip().replace(" ", "")

    for prefix, scale in _UNIT_PREFIXES.items():
        if not text.startswith(prefix):
            continue

        rest = text[len(prefix):]

        if rest == "m":
            return scale, "m"

        base = _BASE_UNITS.get(rest.lower())

        if base is not None:
            return scale, base

    return None


def _scale_for(name, unit, where):
    """The factor that turns a column in `unit` into SI units for `name`."""

    parsed = _parse_unit(unit)
    wanted = _unit_of(name)

    if parsed is None:
        raise ValueError(
            f"{where}: '{unit}' is not a unit we know. Give a unit such "
            f"as 'u{wanted}' or a scale in the map."
        )

    scale, base = parsed

    if base != wanted:
        raise ValueError(
            f"{where} is in {unit}, which is {_KINDS.get(base, base)}, "
            f"while {name} is {_KINDS.get(wanted, wanted)} in {wanted}."
        )

    return scale


# ----------------------------------------------------------------------
# Headers
# ----------------------------------------------------------------------

_NGSPICE_VECTOR = re.compile(r"^@.*\[([^\[\]]+)\]$")
_TRAILING_BRACKET = re.compile(r"^(.*?)\s*[(\[]([^()\[\]]*)[)\]]$")
_QUOTED = re.compile(r"""["']([^"']+)["']""")
_KEYWORD = re.compile(r"""\?\w+\s*(?:"[^"]*"|'[^']*'|[^\s()]+)""")


def _split_header(header):
    """
    Return (bare name, unit or None) of a header, so "M0:gm (mS)" gives
    ("gm", "mS") and "@m.xm1.m0[gm]" gives ("gm", None).
    """

    text = header.strip()

    match = _NGSPICE_VECTOR.match(text)

    if match:
        return match.group(1).strip(), None

    unit = None
    match = _TRAILING_BRACKET.match(text)

    if match and match.group(1).strip() and not _QUOTED.search(
        match.group(2)
    ) and _parse_unit(match.group(2)) is not None:
        unit = match.group(2).strip()
        text = match.group(1).strip()

    if text.endswith(")"):
        # An expression such as OP("/I0/M0" "gm") or
        # getData("/M0:gm" ?result "dcOpInfo") names the quantity in its
        # last quoted string, once the keyword arguments are left out.
        quoted = _QUOTED.findall(_KEYWORD.sub("", text))

        if quoted:
            text = quoted[-1]
        else:
            # An instance name in brackets, as in Id(M1).
            match = _TRAILING_BRACKET.match(text)

            if match and match.group(1).strip():
                text = match.group(1)

    text = text.strip().strip("\"'").strip()

    # An instance prefix ends in a colon ("/I0/M1:gm"), while a slash is
    # taken as the end of a path only when the header starts with one
    # ("/vgs", as ADE names a net), so that a ratio such as gm/id is not
    # read as id.
    if ":" in text:
        text = text.rsplit(":", 1)[1]
    elif text.startswith("/"):
        text = text.rsplit("/", 1)[1]

    return text.strip(), unit


def _known(bare):
    """The member a bare header names, or None."""

    key = bare.lower()

    return _NAMES.get(key) or ALIASES.get(key)


# ----------------------------------------------------------------------
# The map
# ----------------------------------------------------------------------

def _names_list():
    return ", ".join(
        [*database.AXES, *database.BY_ARRAY, *database.PER_LENGTH]
    )


def _normalise_map(columns):
    """
    Turn the map into {member: None or a dict with "column", "scale"
    and "sign"}, checking each entry.
    """

    spec = {}

    for key, value in (columns or {}).items():
        name = _NAMES.get(str(key).strip().lower())

        if name is None:
            hint = ""

            if str(key).strip().lower() in ALIASES:
                hint = (
                    f" ({key} is matched in a header on its own, while "
                    f"the map takes the moslut name, which is "
                    f"{ALIASES[str(key).strip().lower()]})"
                )

            raise ValueError(
                f"'{key}' in the map is not a moslut name{hint}. The names "
                f"are: {_names_list()}."
            )

        if name in spec:
            raise ValueError(f"{name} is given twice in the map.")

        if value is None or value is False or (
            isinstance(value, str) and not value.strip()
        ):
            spec[name] = None
            continue

        if isinstance(value, (str, int)) and not isinstance(value, bool):
            value = {"column": value}

        if not isinstance(value, dict):
            raise ValueError(
                f"The map gives {name} as {value!r}, while it takes a "
                f"header or a table with column, unit, scale and sign."
            )

        unknown = [entry for entry in value if entry not in (
            "column", "unit", "scale", "sign",
        )]

        if unknown:
            raise ValueError(
                f"The map's entry for {name} has {', '.join(unknown)}, "
                f"while it may only have column, unit, scale and sign."
            )

        entry = {"column": value.get("column")}

        if "unit" in value and "scale" in value:
            raise ValueError(
                f"The map gives {name} both a unit and a scale, so we "
                f"can't tell which one it means."
            )

        if "unit" in value:
            entry["scale"] = _scale_for(
                name, value["unit"], f"{name} in the map",
            )
            entry["how"] = f"in {value['unit']}"

        elif "scale" in value:
            try:
                entry["scale"] = parse_number(value["scale"])

            except ValueError as error:
                raise ValueError(
                    f"The map's scale for {name}: {error}."
                ) from error

            entry["how"] = f"scaled by {entry['scale']:g}"

        if "sign" in value:
            sign = value["sign"]

            if isinstance(sign, str) and sign.strip().lower() == "abs":
                entry["sign"] = "abs"
            else:
                try:
                    sign = float(sign)
                except (TypeError, ValueError):
                    sign = None

                if sign not in (1.0, -1.0):
                    raise ValueError(
                        f"The map's sign for {name} is {value['sign']!r}, "
                        f"while it can be 1, -1 or \"abs\"."
                    )

                entry["sign"] = sign

        spec[name] = entry

    return spec


def read_map(path):
    """
    Read a map file in TOML, with a [columns] table as described in the
    module docstring and an optional [meta] table, and return
    (columns, meta) as two dicts.
    """

    try:
        import tomllib

    except ImportError:
        try:
            import tomli as tomllib

        except ImportError as error:
            raise ImportError(
                "Reading a map file on Python 3.10 or older needs tomli, "
                "which is installed with: pip install tomli"
            ) from error

    path = Path(path)

    with path.open("rb") as handle:
        try:
            data = tomllib.load(handle)

        except tomllib.TOMLDecodeError as error:
            raise ValueError(f"{path} is not valid TOML: {error}") from error

    unknown = [key for key in data if key not in ("columns", "meta")]

    if unknown:
        raise ValueError(
            f"{path} has {', '.join(unknown)}, while a map file may only "
            f"have the tables [columns] and [meta]."
        )

    columns = data.get("columns", {})
    meta = data.get("meta", {})

    for table, value in (("columns", columns), ("meta", meta)):
        if not isinstance(value, dict):
            raise ValueError(f"In {path}, [{table}] must be a table.")

    return dict(columns), dict(meta)


# ----------------------------------------------------------------------
# Reading the file
# ----------------------------------------------------------------------

_DELIMITER_NAMES = {
    ",": ",",
    "comma": ",",
    ";": ";",
    "semicolon": ";",
    "\t": "\t",
    "\\t": "\t",
    "tab": "\t",
    " ": None,
    "space": None,
    "whitespace": None,
}

_DESCRIBED = {
    ",": "comma-separated",
    ";": "semicolon-separated",
    "\t": "tab-separated",
    None: "whitespace-separated",
}

# How many lines of content we look through for the header, and how
# many rows are turned into numbers at a time.
_LOOK_AHEAD = 200
_CHUNK = 1 << 16


def _count(number, noun):
    return f"{number:,} {noun}" if number == 1 else f"{number:,} {noun}s"


def _encoding(path):
    """
    The encoding of a file, which is UTF-16 when it starts with that
    byte-order mark (as Excel saves "Unicode text"), UTF-8 when the whole
    file reads as UTF-8 and Latin-1 otherwise. The file is read in blocks
    so that a large one is never held in memory.
    """

    with open(path, "rb") as handle:
        if handle.read(2) in (b"\xff\xfe", b"\xfe\xff"):
            return "utf-16"

        handle.seek(0)
        decoder = codecs.getincrementaldecoder("utf-8")()

        try:
            for block in iter(lambda: handle.read(1 << 22), b""):
                decoder.decode(block)

            decoder.decode(b"", final=True)

        except UnicodeDecodeError:
            return "latin-1"

    return "utf-8-sig"


def _content(numbered):
    """
    Yield (line number, line) for each line that is not blank and not a
    comment, from an iterator over the lines of a file.
    """

    for number, line in numbered:
        line = line.rstrip("\r\n")

        if line.strip() and not line.lstrip().startswith(("#", "*")):
            yield number, line


def _chunks(items, size):
    chunk = []

    for item in items:
        chunk.append(item)

        if len(chunk) == size:
            yield chunk
            chunk = []

    if chunk:
        yield chunk


def _split(line, delimiter):
    if delimiter is None:
        return line.split()

    cells = next(csv.reader([line], delimiter=delimiter))

    return [cell.strip() for cell in cells]


def _unclosed(text):
    """Whether a header has a bracket or a quote that it hasn't closed."""

    return (
        text.count("(") > text.count(")")
        or text.count("[") > text.count("]")
        or text.count('"') % 2 == 1
    )


def _split_whitespace_header(line):
    """
    Split a whitespace-separated header, keeping a unit in brackets with
    the name before it, so "gm (S)" stays one header, and keeping an
    expression whole until its brackets and quotes are closed, as in the
    header OP("/M0" "gm") (S) that ocnPrint writes.
    """

    fields = []

    for token in line.split():
        if fields and (
            _unclosed(fields[-1])
            or (token[:1] in "([" and token[-1:] in ")]")
        ):
            fields[-1] = f"{fields[-1]} {token}"
        else:
            fields.append(token)

    return fields


def _detect(header, first):
    """Find the delimiter from the header and the first row."""

    counts = sorted(
        ((header.count(mark), mark) for mark in (",", ";", "\t")),
        reverse=True,
    )

    for count, mark in counts:
        if count and len(_split(first, mark)) == len(_split(header, mark)):
            return mark

    # A mark that only the header has (as in the ngspice vector v(d,s))
    # doesn't separate the rows, so it can't be the delimiter.
    in_row = sorted(
        ((first.count(mark), mark) for mark in (",", ";", "\t")),
        reverse=True,
    )

    if in_row[0][0]:
        return in_row[0][1]

    return None


def _share_of_numbers(cells, delimiter):
    """The fraction of the cells that are numbers."""

    count = 0

    for cell in cells:
        try:
            parse_number(cell, decimal_comma=delimiter != ",")
            count += 1

        except ValueError:
            pass

    return count / len(cells) if cells else 0.0


def _trimmed(cells):
    """The cells without the empty ones that a delimiter at the end gives."""

    end = len(cells)

    while end and not cells[end - 1]:
        end -= 1

    return cells[:end]


def _header_cells(line, delimiter):
    if delimiter is None:
        return _split_whitespace_header(line)

    return _split(line, delimiter)


def _find_header(lines, comments, delimiter, given):
    """
    Return (index of the header in `lines`, the header as (line number,
    text), the delimiter), where `lines` are the first lines of the file
    that aren't blank or comments.

    The header is the first line that has names where the line after it
    has numbers in the same number of columns, so that the lines a tool
    writes above the header ("Analysis Type : dc" from Spectre's MDL, or
    "sep=;" from Excel) are skipped. When the first line holds only
    numbers, the header is the comment just above it, as numpy.savetxt()
    writes it ("# L,VSB,..."), and without such a comment the file has
    no header. When no line looks like a header, it is the first line,
    and what is wrong with the file is found later.
    """

    def delimiter_of(index):
        if given:
            return delimiter

        return _detect(lines[index][1], lines[min(index + 1, len(lines) - 1)][1])

    number, line = lines[0]
    found = delimiter_of(0)
    fields = _split(line, found)

    if _share_of_numbers(fields, found) == 1.0:
        if comments:
            text = comments[-1].lstrip().lstrip("#*").strip()

            if len(_header_cells(text, found)) == len(fields):
                return -1, (number, text), found

        raise ValueError(
            f"Line {number} holds numbers rather than the names of the "
            f"columns. The first line that isn't a comment has to be a "
            f"header, such as L,VSB,VDS,VGS,ID,GM,GDS."
        )

    for index in range(len(lines) - 1):
        mark = delimiter_of(index)
        head = _trimmed(_header_cells(lines[index][1], mark))
        row = _trimmed(_split(lines[index + 1][1], mark))

        if len(head) != len(row) or len(row) < 2:
            continue

        if (
            _share_of_numbers(head, mark) >= 0.5
            or _share_of_numbers(row, mark) <= 0.5
        ):
            continue

        if index + 2 < len(lines) and len(
            _trimmed(_split(lines[index + 2][1], mark))
        ) != len(row):
            continue

        return index, lines[index], mark

    return 0, lines[0], found


def _numbers(cells, lines, header, *, decimal_comma):
    """Turn one column of cells into floats, naming a cell that isn't one."""

    try:
        return np.asarray(cells, dtype=float)

    except ValueError:
        pass

    values = np.empty(len(cells))

    for index, cell in enumerate(cells):
        try:
            values[index] = parse_number(cell, decimal_comma=decimal_comma)

        except ValueError as error:
            raise ValueError(
                f"Line {lines[index]}, column '{header}': {error}."
            ) from error

    return values


# ----------------------------------------------------------------------
# The grid
# ----------------------------------------------------------------------

def _cluster(values, tolerance):
    """
    Return (axis, index of each value on it), where values that differ
    by less than `tolerance` times the span are the same point.
    """

    order = np.argsort(values, kind="stable")
    ordered = values[order]

    gap = tolerance * (ordered[-1] - ordered[0])

    starts = np.flatnonzero(np.concatenate(([True], np.diff(ordered) > gap)))
    ends = np.append(starts[1:], len(ordered))

    # Each point takes a value that is in the file, from the middle of
    # its cluster, rather than a mean that the file never wrote, and
    # adding zero turns a -0.0 into 0.
    axis = ordered[(starts + ends - 1) // 2] + 0.0

    labels = np.empty(len(values), dtype=np.intp)
    labels[order] = np.repeat(np.arange(len(starts)), ends - starts)

    return axis, labels


def _point(axes, index):
    return ", ".join(
        f"{name} = "
        f"{database._engineering(axes[name][i], database.AXIS_UNITS[name])}"
        for name, i in zip(database.AXES, index)
    )


def _points(count):
    return f"{count:,} point is" if count == 1 else f"{count:,} points are"


def _check_bounds(name, axis, detail):
    """Say how to fix an axis that is not in SI units, before write() does."""

    if name == "L":
        low, high = database._LENGTH_BOUNDS

        if axis[0] < low or axis[-1] > high:
            # The unit named is the one that brings the axis inside the
            # lengths of a process, so an axis that runs from 180 to
            # 10000 is taken to be in nanometres.
            suffix = scales.meant(
                [axis[0], axis[-1]], *scales.LENGTHS, ("u", "n"),
            ) or "u"
            unit, name = {
                "u": ("um", "micrometres"), "n": ("nm", "nanometres"),
            }[suffix]

            raise ValueError(
                f"The L axis ({detail}) runs from {axis[0]:g} to "
                f"{axis[-1]:g}, which is not a channel length in metres. "
                f"If the column is in {name}, give it unit = \"{unit}\" "
                f"in the map, or head it \"L ({unit})\"."
            )

    elif np.max(np.abs(axis)) > database._VOLTAGE_BOUND:
        raise ValueError(
            f"The {name} axis reaches {np.max(np.abs(axis)):g}, which is "
            f"not a bias in volts. If the column is in millivolts, give "
            f"it unit = \"mV\" in the map."
        )


@dataclass
class CSVGrid:
    """
    What read_csv_grid() found in a file.

    axes        L, VSB, VDS and VGS, each sorted and in SI units
    arrays      the grid arrays, indexed [L, VSB, VDS, VGS]
    per_length  L_EFF and CGBO, with one value per length
    columns     (name, header, how) for each member that was read, where
                the header is None for an axis that is not a column
    ignored     (header, why) for each column that was not read
    changes     what was done to the numbers, for the table's notes
    remarks     what is worth knowing but was not changed
    rows        the number of bias points in the file
    delimiter   how the file is separated, as "comma-separated" and so on
    """

    path: Path
    axes: dict
    arrays: dict
    per_length: dict = field(default_factory=dict)
    columns: list = field(default_factory=list)
    ignored: list = field(default_factory=list)
    changes: list = field(default_factory=list)
    remarks: list = field(default_factory=list)
    rows: int = 0
    delimiter: str = ""


def _match_columns(headers, spec, device_type):
    """
    Return {member: (index, how, scale, sign)} and the ignored columns,
    where sign is None when the automatic handling applies.
    """

    chosen = {}
    used = set()

    def find(wanted, name):
        if isinstance(wanted, int) and not isinstance(wanted, bool):
            if not 1 <= wanted <= len(headers):
                raise ValueError(
                    f"The map gives column {wanted} for {name}, while the "
                    f"file has {len(headers)} columns."
                )

            return wanted - 1

        wanted = str(wanted)
        found = [i for i, header in enumerate(headers) if header == wanted]

        if not found:
            found = [
                i for i, header in enumerate(headers)
                if header.strip().lower() == wanted.strip().lower()
            ]

        if not found:
            raise ValueError(
                f"The map gives the column '{wanted}' for {name}, which is "
                f"not in the file. Its columns are: "
                + ", ".join(f"'{header}'" for header in headers)
                + "."
            )

        if len(found) > 1:
            raise ValueError(
                f"The file has {len(found)} columns headed '{wanted}', so "
                f"give {name} by its number in the map, as in "
                f"column = {found[0] + 1}."
            )

        return found[0]

    for name, entry in spec.items():
        if entry is None or entry["column"] is None:
            continue

        index = find(entry["column"], name)

        if index in used:
            raise ValueError(
                f"The map gives the column '{headers[index]}' to more than "
                f"one name."
            )

        used.add(index)
        chosen[name] = index

    automatic = {}
    ignored = []

    for index, header in enumerate(headers):
        if index in used or not header.strip():
            continue

        name = _known(_split_header(header)[0])

        if name is None:
            ignored.append((header, "not a moslut name"))

        elif name in spec and spec[name] is None:
            ignored.append((header, f"{name} is left out by the map"))

        elif name in chosen:
            ignored.append(
                (header, f"{name} is '{headers[chosen[name]]}' in the map")
            )

        else:
            automatic.setdefault(name, []).append(index)

    for name, entry in spec.items():
        if entry is None or entry["column"] is not None:
            continue

        if name not in automatic:
            raise ValueError(
                f"The map gives a unit, scale or sign for {name}, but no "
                f"column was found for it. Give its column in the map."
            )

    for name, indices in automatic.items():
        if len(indices) > 1:
            listed = " and ".join(f"'{headers[i]}'" for i in indices)

            raise ValueError(
                f"The columns {listed} would all be read as {name}. Say "
                f"which one in the map, as in "
                f"{name.lower()} = \"{headers[indices[0]]}\"."
            )

        chosen[name] = indices[0]

    matched = {}

    for name, index in chosen.items():
        header = headers[index]
        bare, unit = _split_header(header)
        entry = spec.get(name) or {}
        how = []

        if "scale" in entry:
            scale = entry["scale"]
            how.append(entry["how"])

        elif unit is not None:
            scale = _scale_for(name, unit, f"The column '{header}'")

            if scale != 1.0:
                how.append(f"in {unit}")

        else:
            scale = 1.0

        sign = entry.get("sign")

        if sign is not None:
            how.append(
                "magnitude taken, from the map" if sign == "abs"
                else "negated, from the map" if sign < 0
                else "sign kept, from the map"
            )

        elif name == "VSB" and bare.lower() == "vbs":
            # V_BS is what a PFET's table stores, and an NFET's stores
            # V_SB, which is its negative.
            if device_type == "nfet":
                sign = -1.0
                how.append("negated, as it is V_BS")
            else:
                sign = 1.0

        matched[name] = (index, how, scale, sign)

    return matched, ignored


def _apply_signs(name, values, device_type, how, changes, remarks):
    """The automatic handling of signs, for a column without a sign."""

    finite = values[np.isfinite(values)]

    if name in _VOLTAGE_AXES:
        all_negative = bool(
            finite.size and np.all(finite <= 0) and np.any(finite < 0)
        )
        mixed = bool(finite.size and np.any(finite < 0) and np.any(finite > 0))

        if device_type == "pfet" and all_negative:
            stored = {"VGS": "V_SG", "VDS": "V_SD", "VSB": "V_BS"}[name]

            how.append("negated")
            changes.append(
                f"{name} was at or below 0 V throughout, so we negated it, "
                f"as a PFET's {name} is stored as {stored}."
            )
            return -values

        if device_type == "pfet" and mixed and name != "VSB":
            remarks.append(
                f"{name} takes both signs, so we kept it as it is. If it "
                f"holds the PFET's V_{name[1:]} as a simulator gives it, "
                f"give it sign = -1 in the map."
            )

        if device_type == "nfet" and all_negative:
            if name == "VSB":
                remarks.append(
                    "VSB is at or below 0 V throughout, which is a forward "
                    "body bias for an NFET. If the column holds V_BS, give "
                    "it sign = -1 in the map."
                )
            else:
                remarks.append(
                    f"{name} is at or below 0 V throughout, which is "
                    f"unusual for an NFET. If this is a PFET, give the "
                    f"device type as pfet."
                )

        return values

    if device_type == "pfet" and name in _MAGNITUDES:
        nonzero = finite[finite != 0]
        negative = np.count_nonzero(nonzero < 0)

        if nonzero.size and negative > nonzero.size / 2:
            share = 100.0 * negative / finite.size

            how.append("magnitude taken")
            changes.append(
                f"{name} was negative at {share:.3g} % of the points, so "
                f"we took its magnitude."
            )
            return np.abs(values)

    return values


def read_csv_grid(
    path,
    *,
    columns=None,
    device_type="nfet",
    delimiter=None,
    fixed=None,
    tolerance=1e-9,
):
    """
    Read a CSV file in the long format and return a CSVGrid with its
    axes and its arrays in SI units, without writing anything.

    Parameters
    ----------
    path : path-like
        The CSV file.

    columns : dict, optional
        The map from moslut names to columns, as in the module
        docstring.

    device_type : {"nfet", "pfet"}
        This decides how the signs are handled.

    delimiter : str, optional
        ",", ";", "\\t" or None for whitespace, or "comma", "semicolon",
        "tab" and "whitespace". It is found from the file when it isn't
        given.

    fixed : dict, optional
        A single value for L, VSB or VDS when the file has no column for
        it, such as {"L": 1e-6}. VSB is 0 V when it is given neither
        way.

    tolerance : float
        Axis values closer than this fraction of the axis span are the
        same point.
    """

    path = Path(path)
    device_type = str(device_type).strip().lower()

    if device_type not in ("nfet", "pfet"):
        raise ValueError(
            f"The device type must be 'nfet' or 'pfet', got '{device_type}'."
        )

    spec = _normalise_map(columns)

    fixed = {str(key).upper(): value for key, value in (fixed or {}).items()}

    for key in fixed:
        if key not in _SINGLE_AXES:
            raise ValueError(
                f"Only {', '.join(_SINGLE_AXES)} can be given a single "
                f"value, not {key}."
            )

    if not path.is_file():
        raise FileNotFoundError(f"No file at {path}.")

    given = delimiter is not None

    if given:
        key = delimiter if delimiter in _DELIMITER_NAMES else (
            str(delimiter).strip().lower()
        )

        if key not in _DELIMITER_NAMES:
            raise ValueError(
                f"The delimiter must be a comma, a semicolon, a tab or "
                f"whitespace, got {delimiter!r}."
            )

        delimiter = _DELIMITER_NAMES[key]

    changes = []
    remarks = []

    with open(path, encoding=_encoding(path), newline=None) as handle:
        numbered = enumerate(handle, start=1)

        # The comments above the first line of content, one of which may
        # be the header, and the first lines of content, among which we
        # look for the header.
        comments = []
        lines = []

        for number, line in numbered:
            line = line.rstrip("\r\n")

            if not line.strip():
                continue

            if line.lstrip().startswith(("#", "*")):
                if not lines:
                    comments.append(line)

                continue

            lines.append((number, line))

            if len(lines) == _LOOK_AHEAD:
                break

        if not lines:
            raise ValueError(f"{path.name} has no header and no rows.")

        index, header_line, delimiter = _find_header(
            lines, comments, delimiter, given,
        )

        if index == 1:
            remarks.append(
                f"Line {lines[0][0]}, above the header, was skipped."
            )
        elif index > 1:
            remarks.append(
                f"Lines {lines[0][0]} to {lines[index - 1][0]}, above the "
                f"header, were skipped."
            )

        # A delimiter at the end of the header gives empty names, which
        # we let go as we do for the rows.
        headers = _trimmed([
            header.strip()
            for header in _header_cells(header_line[1], delimiter)
        ])

        width = len(headers)

        matched, ignored = _match_columns(headers, spec, device_type)

        for name in database.AXES:
            if name in matched and name in fixed:
                raise ValueError(
                    f"{name} is both a column "
                    f"('{headers[matched[name][0]]}') and a single value "
                    f"in meta, so we can't tell which one to use."
                )

        if "VGS" not in matched:
            raise ValueError(
                "No column was found for VGS. Map the column that holds "
                "it, as in VGS = \"v(g)\". A file with one column per "
                "sweep value has to be turned into one row per point "
                "first, as in docs/importing.md."
            )

        for name in ("L", "VDS"):
            if name not in matched and name not in fixed:
                raise ValueError(
                    f"No column was found for {name}. Map the column that "
                    f"holds it, or give a single value in meta (such as "
                    f"{'L=1u' if name == 'L' else 'VDS=1.2'})."
                )

        missing = [name for name in database.REQUIRED if name not in matched]

        if missing:
            raise ValueError(
                f"No column was found for {', '.join(missing)}, which a "
                f"table needs. The columns are: "
                + ", ".join(f"'{header}'" for header in headers)
                + ". Map them, as in GM = \"M0:gm\"."
            )

        # The rows are read in chunks and each chunk is turned into
        # numbers straight away, so that a file of millions of rows is
        # held as floats rather than as text.
        wanted = sorted({entry[0] for entry in matched.values()})
        parts = {column: [] for column in wanted}
        line_numbers = []
        repeats = 0
        header_text = header_line[1].strip()

        rest = itertools.chain(lines[index + 1:], _content(numbered))

        for chunk in _chunks(rest, _CHUNK):
            numbers = []
            texts = []

            for number, line in chunk:
                # A tool that writes one block per sweep value may repeat
                # the header above each block.
                if line.strip() == header_text:
                    repeats += 1
                else:
                    numbers.append(number)
                    texts.append(line)

            if delimiter is None:
                split = [line.split() for line in texts]
            else:
                split = [
                    [cell.strip() for cell in cells]
                    for cells in csv.reader(texts, delimiter=delimiter)
                ]

            for number, cells in zip(numbers, split):
                if len(cells) != width:
                    # A delimiter at the end of the line gives empty
                    # cells, which we let go.
                    if len(cells) < width or any(cells[width:]):
                        raise ValueError(
                            f"Line {number} has {len(cells)} fields, while "
                            f"the header has {width}."
                        )

            for column in wanted:
                parts[column].append(
                    _numbers(
                        [cells[column] for cells in split],
                        numbers,
                        headers[column],
                        decimal_comma=delimiter != ",",
                    )
                )

            line_numbers.extend(numbers)

    if not line_numbers:
        raise ValueError(f"{path.name} has a header but no rows.")

    if repeats:
        remarks.append(
            f"The header was repeated on {_count(repeats, 'line')}, which "
            f"{'was' if repeats == 1 else 'were'} skipped."
        )

    numbers = line_numbers
    columns_read = {
        column: np.concatenate(parts[column]) for column in wanted
    }
    del parts

    described = []
    values = {}

    for name in [*database.AXES, *database.BY_ARRAY, *database.PER_LENGTH]:
        if name not in matched:
            continue

        index, how, scale, sign = matched[name]
        header = headers[index]

        column = columns_read.pop(index) * scale

        if sign == "abs":
            column = np.abs(column)
        elif sign is not None:
            column = column * sign
        else:
            column = _apply_signs(
                name, column, device_type, how, changes, remarks,
            )

        values[name] = column
        described.append((name, header, ", ".join(how)))

    # ------------------------------------------------------------------
    # The axes
    # ------------------------------------------------------------------

    axes = {}
    labels = []
    count = len(numbers)

    for name in database.AXES:
        if name in values:
            column = values[name]
            bad = ~np.isfinite(column)

            if np.any(bad):
                first = int(np.flatnonzero(bad)[0])

                raise ValueError(
                    f"Line {numbers[first]}: {name} is {column[first]:g}, "
                    f"while an axis must be finite."
                )

            axis, label = _cluster(column, tolerance)
            detail = f"from '{headers[matched[name][0]]}'"

        else:
            single = fixed.get(name, 0.0 if name == "VSB" else None)

            try:
                single = parse_number(single)

            except ValueError as error:
                raise ValueError(f"meta's {name}: {error}.") from error

            if name != "L":
                single = float(
                    _apply_signs(
                        name, np.array([single]), device_type, [], changes,
                        remarks,
                    )[0]
                )

            axis = np.array([single])
            label = np.zeros(count, dtype=np.intp)

            detail = (
                "from meta" if name in fixed
                else "as the file has no VSB column"
            )

            value = database._engineering(single, database.AXIS_UNITS[name])

            described.insert(
                list(database.AXES).index(name),
                (name, None, f"{value}, {detail}"),
            )

        _check_bounds(name, axis, detail)

        axes[name] = axis
        labels.append(label)

    shape = tuple(len(axes[name]) for name in database.AXES)
    total = int(np.prod(shape))

    flat = np.ravel_multi_index(tuple(labels), shape)
    counts = np.bincount(flat, minlength=total)

    absent = np.flatnonzero(counts == 0)
    repeated = np.flatnonzero(counts > 1)

    if absent.size or repeated.size:
        parts = []

        if absent.size:
            example = np.unravel_index(absent[0], shape)

            parts.append(
                f"{_points(absent.size)} missing, such as "
                f"{_point(axes, example)}"
            )

        if repeated.size:
            example = np.unravel_index(repeated[0], shape)
            where = [numbers[i] for i in np.flatnonzero(flat == repeated[0])]

            lines_given = ", ".join(str(n) for n in where[:-1])

            parts.append(
                f"{_points(repeated.size)} given more than once, such as "
                f"{_point(axes, example)} on lines {lines_given} and "
                f"{where[-1]}"
            )

        raise ValueError(
            f"The rows don't make a full grid of "
            f"{' x '.join(str(n) for n in shape)} = {total:,} points on "
            f"{', '.join(database.AXES)}: " + ", and ".join(parts) + "."
        )

    # ------------------------------------------------------------------
    # The arrays
    # ------------------------------------------------------------------

    arrays = {}
    per_length = {}

    for name in list(values):
        if name in database.AXES:
            continue

        column = values.pop(name)

        if name in database.PER_LENGTH:
            by_length = np.empty(shape[0])

            for index in range(shape[0]):
                here = column[labels[0] == index]
                low, high = float(np.min(here)), float(np.max(here))

                if high - low > 1e-6 * max(abs(low), abs(high)):
                    raise ValueError(
                        f"{name} takes one value per length, but at "
                        f"L = {database._engineering(axes['L'][index], 'm')} "
                        f"the file gives it from {low:g} to {high:g}."
                    )

                by_length[index] = here[0]

            per_length[name] = by_length
            continue

        grid = np.empty(total)
        grid[flat] = column
        arrays[name] = grid.reshape(shape)

    automatic_matrix = [
        name for name in arrays
        if database.BY_ARRAY[name].group == "matrix"
        and spec.get(name) is None
    ]

    if automatic_matrix:
        remarks.append(
            f"{', '.join(n.lower() for n in automatic_matrix)} "
            f"{'was' if len(automatic_matrix) == 1 else 'were'} read as "
            f"the intrinsic matrix without the overlap, which is how "
            f"BSIM gives it in ngspice. Spectre's cgg, cgd and the like "
            f"include the overlap, so from Spectre they belong in the "
            f"_TOT arrays as magnitudes, as in "
            f"cgd_tot = {{column = \"M0:cgd\", sign = \"abs\"}}."
        )

    return CSVGrid(
        path=path,
        axes=axes,
        arrays=arrays,
        per_length=per_length,
        columns=described,
        ignored=ignored,
        changes=changes,
        remarks=remarks,
        rows=count,
        delimiter=_DESCRIBED[delimiter],
    )


# ----------------------------------------------------------------------
# Writing the table
# ----------------------------------------------------------------------

@dataclass
class ImportResult:
    """
    What import_csv() did. It stands for the table it wrote, so it can
    be given to MOSLUT() or open() in place of the path.

    path      the table that was written
    report    database.check()'s Report on that table
    grid      the CSVGrid that was read, with what was mapped, ignored
              and changed
    """

    path: Path
    report: database.Report
    grid: CSVGrid

    def __fspath__(self):
        return str(self.path)


def import_csv(
    path,
    *,
    columns=None,
    meta,
    output,
    delimiter=None,
    dtype="float32",
):
    """
    Read a CSV file in the long format and write it as a table.

    Parameters
    ----------
    path : path-like
        The CSV file, as described in the module docstring.

    columns : dict, optional
        The map from moslut names to columns.

    meta : dict
        What database.write() takes as meta, where "device_type" and
        "W" are required. A number may be given as text with a scale
        factor ("2.8u"). It may also give L, VSB or VDS a single value
        when the file has no column for them. "source" is the name of
        the CSV file unless meta gives it, and what the importer
        changed is added to "notes".

    output : path-like
        The table to write.

    delimiter : str, optional
        As for read_csv_grid().

    dtype : {"float32", "float64"}
        The storage precision of the grid arrays.

    Returns
    -------
    ImportResult
        .path is the table and .report is what database.check() found
        in it, which is returned whatever its warnings are.
    """

    path = Path(path)

    meta = dict(meta or {})
    fixed = {}
    cleaned = {}

    for key, value in meta.items():
        upper = str(key).strip().upper()

        if upper in _SINGLE_AXES:
            fixed[upper] = value
            continue

        known = database._META_BY_KEY.get(str(key).strip().lower())

        if known is not None and known[1] is float and isinstance(value, str):
            try:
                value = parse_number(value)

            except ValueError as error:
                raise ValueError(f"meta's {key}: {error}.") from error

        cleaned[key] = value

    by_lower = {str(key).strip().lower(): key for key in cleaned}

    if "device_type" not in by_lower:
        raise ValueError(
            "meta must give 'device_type', which is \"nfet\" or \"pfet\"."
        )

    device_type = str(cleaned[by_lower["device_type"]]).strip().lower()

    grid = read_csv_grid(
        path,
        columns=columns,
        device_type=device_type,
        delimiter=delimiter,
        fixed=fixed,
    )

    if "source" not in by_lower:
        cleaned["source"] = path.name

    text = f"Imported from {path.name} by moslut's CSV importer."

    if grid.changes:
        text += " " + " ".join(grid.changes)

    if "notes" in by_lower:
        earlier = str(cleaned[by_lower["notes"]]).strip()
        cleaned[by_lower["notes"]] = f"{earlier} {text}" if earlier else text
    else:
        cleaned["notes"] = text

    written = database.write(
        output,
        axes=grid.axes,
        arrays={**grid.arrays, **grid.per_length},
        meta=cleaned,
        dtype=dtype,
    )

    return ImportResult(
        path=written,
        report=database.check(written),
        grid=grid,
    )


def format_import(result):
    """The text that `moslut import csv` prints about an import."""

    grid = result.grid

    lines = [
        f"Read {grid.path.name}: {grid.rows:,} rows, {grid.delimiter}",
        "",
        "Mapped",
    ]

    for name, header, how in grid.columns:
        source = f"'{header}'" if header is not None else ""
        detail = ", ".join(text for text in (source, how) if text)

        lines.append(f"  {name:<8} {detail}")

    if grid.ignored:
        lines += ["", "Ignored"]
        lines += [f"  '{header}' ({why})" for header, why in grid.ignored]

    if grid.changes:
        lines += ["", "Changed"]
        lines += [f"  - {text}" for text in grid.changes]

    if grid.remarks:
        lines += ["", "Remarks"]
        lines += [f"  - {text}" for text in grid.remarks]

    shape = tuple(len(grid.axes[name]) for name in database.AXES)

    lines += [
        "",
        f"Wrote {result.path}, a grid of "
        f"{' x '.join(str(n) for n in shape)} = {int(np.prod(shape)):,} "
        f"points",
        "",
    ]

    return "\n".join(lines) + "\n" + result.report.format()


def command(args):
    """
    Run `moslut import csv` on the arguments that moslut.cli parsed, and
    return the exit status.
    """

    try:
        columns, meta = read_map(args.map) if args.map else ({}, {})

        # What the command line gives replaces what the map file gives,
        # whatever the case of the key, so we keep each key under its
        # lower-case form until the end.
        given = {str(key).lower(): (key, value) for key, value in meta.items()}

        for item in args.set or []:
            key, equals, value = item.partition("=")

            if not equals or not key.strip():
                raise ValueError(f"--set takes key=value, got '{item}'.")

            given[key.strip().lower()] = (key.strip(), value.strip())

        if args.type:
            given["device_type"] = ("device_type", args.type)

        if args.W:
            given["w"] = ("W", args.W)

        meta = dict(given.values())

        if "device_type" not in given:
            raise ValueError(
                "give the device type with --type nfet or --type pfet, or "
                "as device_type in the map's [meta]."
            )

        if "w" not in given:
            raise ValueError(
                "give the drawn width with --W (such as --W 2.8u), or as W "
                "in the map's [meta]."
            )

        result = import_csv(
            args.file,
            columns=columns,
            meta=meta,
            output=args.output,
            delimiter=args.delimiter,
            dtype="float64" if args.float64 else "float32",
        )

    except (ValueError, OSError, ImportError) as error:
        print(f"moslut import: {error}", file=sys.stderr)
        return 1

    print(format_import(result), end="")

    return 0 if result.report.ok else 1
