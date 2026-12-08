"""
The CSV importer, tested by writing the analytic fixture out as CSV
files in the shapes that simulators and their tools export, importing
them and comparing what MOSLUT loads with the fixture's own arrays. The
grid is small so that every test writes its file in milliseconds.
"""

from __future__ import annotations

import sys

import numpy as np
import pytest

from conftest import W_CHAR, reduced_arrays

from moslut import MOSLUT, database
from moslut.cli import main
from moslut import csv_import
from moslut.csv_import import (
    import_csv,
    parse_number,
    read_csv_grid,
    read_map,
)


L = np.array([0.3e-6, 1.0e-6])
VSB = np.array([0.0, 0.5])
VDS = np.array([0.2, 1.0, 1.8])
VGS = np.linspace(0.0, 1.8, 10)

ARRAYS = reduced_arrays(L=L, VSB=VSB, VDS=VDS, VGS=VGS)

NFET = {"device_type": "nfet", "W": W_CHAR}
PFET = {"device_type": "pfet", "W": W_CHAR}

# float32 carries about seven digits, and the text is written with
# nine, so a value can land one step of float32 away from the
# fixture's own value cast to float32.
RTOL = 2.5e-7


def _rows(names, *, vsb=VSB, transform=None):
    """
    Return one dict per bias point, in [L, VSB, VDS, VGS] order, with
    the axes and the named arrays.
    """

    rows = []
    grid = {"L": L, "VSB": vsb, "VDS": VDS, "VGS": VGS}

    for index in np.ndindex(len(L), len(vsb), len(VDS), len(VGS)):
        row = {name: grid[name][i] for name, i in zip(database.AXES, index)}

        source = (index[0], list(VSB).index(vsb[index[1]]), index[2], index[3])

        for name in names:
            row[name] = ARRAYS[name][source]

        if transform is not None:
            row = transform(row)

        rows.append(row)

    return rows


def _write(path, header, rows, columns, *, delimiter=",", formatter=None,
           preamble=(), shuffle=False):
    """
    Write rows as a CSV file, where `columns` gives the key of each
    header in the rows.
    """

    formatter = formatter or (lambda name, value: f"{value:.9e}")

    rows = list(rows)

    if shuffle:
        order = np.random.default_rng(7).permutation(len(rows))
        rows = [rows[i] for i in order]

    lines = list(preamble)
    lines.append(delimiter.join(header))

    for row in rows:
        lines.append(
            delimiter.join(formatter(key, row[key]) for key in columns)
        )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return path


def _assert_matches(table, names, *, vsb=VSB):
    """Check that a table's arrays equal the fixture's, to float32."""

    lut = MOSLUT(table)

    np.testing.assert_allclose(lut.L, L, rtol=1e-12)
    np.testing.assert_allclose(lut.VSB, vsb, rtol=1e-12, atol=1e-15)
    np.testing.assert_allclose(lut.VDS, VDS, rtol=1e-12)
    np.testing.assert_allclose(lut.VGS, VGS, rtol=1e-12, atol=1e-15)

    columns = [list(VSB).index(value) for value in vsb]

    for name in names:
        expected = ARRAYS[name][:, columns].astype(np.float32)
        loaded = np.asarray(lut.get(name.lower()))

        np.testing.assert_allclose(
            loaded, expected, rtol=RTOL, atol=0, err_msg=name,
        )

    return lut


# ----------------------------------------------------------------------
# Numbers
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, value",
    [
        ("1.5", 1.5),
        ("-2", -2.0),
        (".5", 0.5),
        ("1e-3", 1e-3),
        ("1.25E+2", 125.0),
        ("3t", 3e12),
        ("3g", 3e9),
        ("2MEG", 2e6),
        ("2Meg", 2e6),
        ("2meg", 2e6),
        ("4k", 4e3),
        ("4K", 4e3),
        ("1M", 1e-3),
        ("1m", 1e-3),
        ("1mil", 25.4e-6),
        ("2.5u", 2.5e-6),
        ("2.5µ", 2.5e-6),
        ("2.5μ", 2.5e-6),
        ("7n", 7e-9),
        ("5p", 5e-12),
        ("100f", 100e-15),
        ("3F", 3e-15),
        ("12.3mS", 12.3e-3),
        ("1.2uA", 1.2e-6),
        ("1.2 uA", 1.2e-6),
        ("1.5V", 1.5),
        ("0.4A", 0.4),
        ("1e-3m", 1e-6),
        ("  -4.2e-1m ", -4.2e-4),
        ("15.7a", 15.7e-18),
        ("15.7aA", 15.7e-18),
        ("15.7 aF", 15.7e-18),
    ],
)
def test_numbers_are_read_as_spice_writes_them(text, value):
    assert parse_number(text) == pytest.approx(value, rel=1e-15)


def test_a_decimal_comma_is_read_when_the_comma_is_not_the_delimiter():
    assert parse_number("1,5e-3", decimal_comma=True) == pytest.approx(1.5e-3)

    with pytest.raises(ValueError):
        parse_number("1,5e-3")


@pytest.mark.parametrize("text", ["abc", "1.2.3", "--1", "1e", "", "u1"])
def test_something_that_is_not_a_number_is_refused(text):
    with pytest.raises(ValueError):
        parse_number(text)


def test_nan_and_infinity_are_read_as_they_are():
    assert np.isnan(parse_number("NaN"))
    assert parse_number("-inf") == -np.inf


@pytest.mark.parametrize(
    "header, name, unit",
    [
        ("gm", "gm", None),
        ("M0:gm", "gm", None),
        ("/I0/M1:gm", "gm", None),
        ("XM1.M0:gm", "gm", None),
        ("gm (S)", "gm", "S"),
        ("id [A]", "id", "A"),
        ("M0:cgg (fF)", "cgg", "fF"),
        ("L(um)", "L", "um"),
        ("@m.xm1.m0[gm]", "gm", None),
        ("@m0[gmbs]", "gmbs", None),
        ("Id(M1)", "Id", None),
        ('OP("/I0/M0" "gm")', "gm", None),
        ("v(g)", "v", None),
        ('OP("/M0" "id") (A)', "id", "A"),
        ('getData("/M0:gm" ?result "dcOpInfo")', "gm", None),
        ('v("/vgs" ?result "dc")', "vgs", None),
        ("/vgs", "vgs", None),
        ("gm/id", "gm/id", None),
        ("gm/Id (1/V)", "gm/Id", None),
    ],
)
def test_headers_are_stripped_of_instances_and_units(header, name, unit):
    assert csv_import._split_header(header) == (name, unit)


@pytest.mark.parametrize(
    "unit, scale, base",
    [
        ("um", 1e-6, "m"),
        ("m", 1.0, "m"),
        ("uA", 1e-6, "A"),
        ("mA", 1e-3, "A"),
        ("fF", 1e-15, "F"),
        ("aF", 1e-18, "F"),
        ("mS", 1e-3, "S"),
        ("uA/V", 1e-6, "S"),
        ("mV", 1e-3, "V"),
        ("A^2/Hz", 1.0, "A^2/Hz"),
    ],
)
def test_units_in_headers(unit, scale, base):
    assert csv_import._parse_unit(unit) == (pytest.approx(scale), base)


@pytest.mark.parametrize("text", ["M1", "g", "MS", "xyz", ""])
def test_what_is_not_a_unit(text):
    assert csv_import._parse_unit(text) is None


# ----------------------------------------------------------------------
# The shapes that tools export
# ----------------------------------------------------------------------

def test_ade_style_headers_with_instance_prefixes_and_units(tmp_path):
    names = ["ID", "GM", "GDS", "GMB", "VTH", "CGG", "CGD", "CGDO"]

    header = [
        "L (um)", "vsb", "vds", "vgs",
        "/I0/M0:ids (A)", "/I0/M0:gm (S)", "/I0/M0:gds (A/V)",
        "/I0/M0:gmbs (mS)", "/I0/M0:vth (V)", "M0:cgg (fF)", "M0:cgd",
        "M0:cgdo [F]", "/I0/M0:region",
    ]

    def formatter(name, value):
        scale = {"L": 1e-6, "GMB": 1e-3, "CGG": 1e-15}.get(name, 1.0)

        return f"{value / scale:.9e}"

    rows = _rows(names, transform=lambda row: {**row, "region": 2})

    path = _write(
        tmp_path / "ade.csv",
        header,
        rows,
        ["L", "VSB", "VDS", "VGS", *names, "region"],
        formatter=lambda name, value: (
            "2" if name == "region" else formatter(name, value)
        ),
    )

    result = import_csv(
        path,
        meta={**NFET, "technology": "synthetic"},
        output=tmp_path / "ade.npz",
    )

    _assert_matches(result.path, names)

    mapped = {name: header for name, header, _ in result.grid.columns}

    assert mapped["ID"] == "/I0/M0:ids (A)"
    assert mapped["GMB"] == "/I0/M0:gmbs (mS)"
    assert ("/I0/M0:region", "not a moslut name") in result.grid.ignored

    assert result.grid.delimiter == "comma-separated"
    assert result.report.ok
    assert result.report.warnings == []

    # The matrix entries were matched on their own, so we say how they
    # were taken.
    assert any("intrinsic matrix" in text for text in result.grid.remarks)

    info = database.describe(result.path)

    assert info["provenance"]["source"] == "ade.csv"
    assert info["provenance"]["notes"].startswith("Imported from ade.csv")
    assert info["technology"] == "synthetic"
    assert info["dtype"] == "float32"


def test_ngspice_wrdata_with_whitespace_and_comments(tmp_path):
    names = ["ID", "GM", "GDS", "VDSAT", "CAPBD"]

    header = [
        "l", "vsb", "vds", "vgs",
        "@m.xm1.m0[id]", "@m.xm1.m0[gm]", "@m.xm1.m0[gds]",
        "@m.xm1.m0[vdsat]", "@m.xm1.m0[capbd]",
    ]

    rows = _rows(names)

    lines = [
        "* written by wrdata",
        "",
        "# the second comment",
        "   ".join(header),
    ]

    for index, row in enumerate(rows):
        gap = " " * (1 + index % 4)
        lines.append(
            gap + gap.join(f"{row[key]:.9e}" for key in [
                "L", "VSB", "VDS", "VGS", *names,
            ])
        )

        if index == 5:
            lines.append("")

    path = tmp_path / "wrdata.txt"
    path.write_text("\n".join(lines) + "\n")

    result = import_csv(path, meta=NFET, output=tmp_path / "wrdata.npz")

    _assert_matches(result.path, names)
    assert result.grid.delimiter == "whitespace-separated"
    assert result.grid.rows == len(rows)


def test_semicolons_with_engineering_suffixes(tmp_path):
    names = ["ID", "GM", "GDS", "CGS_TOT"]

    header = [
        "XM1.M0:l", "XM1.M0:vsb", "vds", "vgs", "id", "gm", "gds", "cgs_tot",
    ]

    units = {"ID": "A", "GM": "S", "GDS": "S", "CGS_TOT": "F"}

    def suffixed(name, value):
        if value == 0:
            return "0"

        for suffix, scale in (
            ("", 1.0), ("m", 1e-3), ("u", 1e-6), ("n", 1e-9),
            ("p", 1e-12), ("f", 1e-15),
        ):
            if abs(value) >= scale:
                unit = units.get(name, "")

                # The current is given with µ for micro, as some
                # tools write it.
                if suffix == "u" and name == "ID":
                    suffix = "µ"

                return f"{value / scale:.9g}{suffix}{unit}"

        return f"{value / 1e-18:.9g}e-18"

    path = _write(
        tmp_path / "suffixes.csv",
        header,
        _rows(names),
        ["L", "VSB", "VDS", "VGS", *names],
        delimiter=";",
        formatter=suffixed,
    )

    text = path.read_text(encoding="utf-8")

    assert "µA" in text and "mS" in text and "fF" in text

    result = import_csv(path, meta=NFET, output=tmp_path / "suffixes.npz")

    _assert_matches(result.path, names)
    assert result.grid.delimiter == "semicolon-separated"


def test_tabs_and_a_decimal_comma(tmp_path):
    names = ["ID", "GM", "GDS"]

    path = _write(
        tmp_path / "tabs.tsv",
        ["L", "VSB", "VDS", "VGS", "ID", "GM", "GDS"],
        _rows(names),
        ["L", "VSB", "VDS", "VGS", *names],
        delimiter="\t",
        formatter=lambda name, value: f"{value:.9e}".replace(".", ","),
    )

    result = import_csv(path, meta=NFET, output=tmp_path / "tabs.npz")

    _assert_matches(result.path, names)
    assert result.grid.delimiter == "tab-separated"


def test_a_header_in_a_comment_as_numpy_writes_it(tmp_path):
    names = ["ID", "GM", "GDS"]
    rows = _rows(names)

    data = np.array([
        [row[key] for key in ["L", "VSB", "VDS", "VGS", *names]]
        for row in rows
    ])

    path = tmp_path / "savetxt.csv"
    np.savetxt(path, data, delimiter=",", header="L,VSB,VDS,VGS,ID,GM,GDS")

    assert path.read_text().startswith("# L,VSB,VDS,VGS,ID,GM,GDS\n")

    result = import_csv(path, meta=NFET, output=tmp_path / "savetxt.npz")

    _assert_matches(result.path, names)
    assert result.grid.rows == len(rows)


def test_a_file_without_a_header_is_refused(tmp_path):
    path = tmp_path / "bare.csv"
    path.write_text(
        "1e-6,0,0.5,0.6,1e-5,1e-4,1e-6\n"
        "1e-6,0,0.5,0.7,2e-5,2e-4,2e-6\n"
    )

    with pytest.raises(ValueError) as error:
        read_csv_grid(path)

    assert str(error.value) == (
        "Line 1 holds numbers rather than the names of the columns. The "
        "first line that isn't a comment has to be a header, such as "
        "L,VSB,VDS,VGS,ID,GM,GDS."
    )


def test_shuffled_rows_give_the_same_table(tmp_path):
    names = ["ID", "GM", "GDS", "GMB", "VTH"]
    header = ["L", "VSB", "VDS", "VGS", *names]

    ordered = _write(
        tmp_path / "ordered.csv", header, _rows(names), header,
    )
    shuffled = _write(
        tmp_path / "shuffled.csv", header, _rows(names), header, shuffle=True,
    )

    assert ordered.read_text() != shuffled.read_text()

    first = import_csv(ordered, meta=NFET, output=tmp_path / "a.npz")
    second = import_csv(shuffled, meta=NFET, output=tmp_path / "b.npz")

    _assert_matches(second.path, names)

    for name in names:
        np.testing.assert_array_equal(
            MOSLUT(first.path).get(name.lower()),
            MOSLUT(second.path).get(name.lower()),
        )


def test_axis_values_that_differ_by_rounding_are_one_point(tmp_path):
    names = ["ID", "GM", "GDS"]
    header = ["L", "VSB", "VDS", "VGS", *names]

    rows = _rows(names)

    # Half of the rows give VGS a few parts in 1e12 away from the
    # others, as text that went through float arithmetic can.
    for index, row in enumerate(rows):
        if index % 2:
            row["VGS"] = row["VGS"] * (1 + 3e-12) + 1e-13

    path = _write(
        tmp_path / "rounded.csv", header, rows, header,
        formatter=lambda name, value: repr(float(value)),
    )

    grid = read_csv_grid(path)

    assert len(grid.axes["VGS"]) == len(VGS)
    np.testing.assert_allclose(grid.axes["VGS"], VGS, rtol=1e-10, atol=1e-12)


def test_a_pfet_with_signed_voltages_and_currents(tmp_path):
    names = ["ID", "GM", "GDS", "GMB", "VTH", "VDSAT", "CGG", "CGS"]

    def signed(row):
        row = dict(row)

        # This is how Spectre gives a PFET: V_GS, V_DS and V_SB at or
        # below 0 V, and ID, VTH and VDSAT negative, while gm, gds and
        # gmbs and the capacitances keep the signs of an NFET.
        for name in ("VGS", "VDS", "VSB", "ID", "VTH", "VDSAT"):
            row[name] = -row[name]

        return row

    header = ["l", "vsb", "vds", "vgs", "M0:id", "M0:gm", "M0:gds",
              "M0:gmbs", "M0:vth", "M0:vdsat", "M0:cgg", "M0:cgs"]

    path = _write(
        tmp_path / "pfet.csv",
        header,
        _rows(names, transform=signed),
        ["L", "VSB", "VDS", "VGS", *names],
    )

    result = import_csv(path, meta=PFET, output=tmp_path / "pfet.npz")

    lut = _assert_matches(result.path, names)

    assert lut.device_type == "pfet"

    changes = " ".join(result.grid.changes)

    for name in ("VGS", "VDS", "VSB"):
        assert f"{name} was at or below 0 V throughout" in changes

    for name in ("ID", "VTH", "VDSAT"):
        assert f"{name} was negative at" in changes

    assert "GM was" not in changes

    notes = database.describe(result.path)["provenance"]["notes"]

    assert "VGS was at or below 0 V throughout, so we negated it" in notes
    assert "ID was negative at 100 % of the points" in notes

    assert result.report.ok
    assert result.report.warnings == []


def test_vbs_from_the_device_is_negated_only_for_an_nfet(tmp_path):
    names = ["ID", "GM", "GDS"]

    def as_vbs(sign):
        def transform(row):
            return {**row, "VBS": sign * row["VSB"]}

        return transform

    header = ["L", "M0:vbs", "VDS", "VGS", *names]

    nfet = _write(
        tmp_path / "nfet_vbs.csv",
        header,
        _rows(names, transform=as_vbs(-1)),
        ["L", "VBS", "VDS", "VGS", *names],
    )

    result = import_csv(nfet, meta=NFET, output=tmp_path / "nfet_vbs.npz")
    _assert_matches(result.path, names)

    # For a PFET, V_BS is a positive reverse bias and is what the table
    # stores, so it is kept as it is.
    pfet = _write(
        tmp_path / "pfet_vbs.csv",
        header,
        _rows(names, transform=as_vbs(1)),
        ["L", "VBS", "VDS", "VGS", *names],
    )

    result = import_csv(pfet, meta=PFET, output=tmp_path / "pfet_vbs.npz")
    _assert_matches(result.path, names)


def test_without_a_vsb_column_the_table_is_at_zero_body_bias(tmp_path):
    names = ["ID", "GM", "GDS", "GMB"]
    header = ["L", "VDS", "VGS", *names]

    path = _write(
        tmp_path / "no_vsb.csv",
        header,
        _rows(names, vsb=np.array([0.0])),
        header,
    )

    result = import_csv(path, meta=NFET, output=tmp_path / "no_vsb.npz")

    _assert_matches(result.path, names, vsb=np.array([0.0]))

    assert ("VSB", None, "0 V, as the file has no VSB column") in (
        result.grid.columns
    )
    assert any(
        "VSB has the single value" in note for note in result.report.notes
    )


def test_a_single_length_can_be_given_in_meta(tmp_path):
    names = ["ID", "GM", "GDS"]
    header = ["VSB", "VDS", "VGS", *names]

    rows = [row for row in _rows(names) if row["L"] == L[1]]

    path = _write(tmp_path / "one_length.csv", header, rows, header)

    result = import_csv(
        path,
        meta={**NFET, "L": "1u"},
        output=tmp_path / "one_length.npz",
    )

    lut = MOSLUT(result.path)

    assert lut.L.tolist() == [1e-6]

    np.testing.assert_allclose(
        lut.get("id")[0],
        ARRAYS["ID"][1].astype(np.float32),
        rtol=RTOL,
    )


def test_per_length_columns_are_reduced_to_one_value_per_length(tmp_path):
    names = ["ID", "GM", "GDS"]
    header = ["L", "VSB", "VDS", "VGS", *names, "L_EFF", "CGBO"]

    def geometry(row):
        return {**row, "L_EFF": row["L"] - 2e-8, "CGBO": 1e-13 * row["L"]}

    path = _write(
        tmp_path / "geometry.csv",
        header,
        _rows(names, transform=geometry),
        header,
    )

    result = import_csv(path, meta=NFET, output=tmp_path / "geometry.npz")
    lut = MOSLUT(result.path)

    np.testing.assert_allclose(lut.L_eff, L - 2e-8, rtol=1e-9)


# ----------------------------------------------------------------------
# The map
# ----------------------------------------------------------------------

def test_the_map_gives_columns_units_scales_and_signs(tmp_path):
    names = ["ID", "GM", "GDS", "VTH"]

    header = ["len", "body", "drain", "gate", "I(VD)", "gm_mS", "out", "vth"]

    def transform(row):
        return {**row, "ID": -row["ID"], "L": row["L"] / 1e-6,
                "GM": row["GM"] / 1e-3}

    path = _write(
        tmp_path / "mapped.csv",
        header,
        _rows(names, transform=transform),
        ["L", "VSB", "VDS", "VGS", *names],
    )

    columns = {
        "L": {"column": "len", "unit": "um"},
        "vsb": "body",
        "VDS": "drain",
        "VGS": 4,
        "id": {"column": "I(VD)", "sign": -1},
        "gm": {"column": "gm_mS", "scale": 1e-3},
        "GDS": "out",
        "vth": False,
    }

    result = import_csv(
        path,
        columns=columns,
        meta=NFET,
        output=tmp_path / "mapped.npz",
    )

    _assert_matches(result.path, ["ID", "GM", "GDS"])

    assert not MOSLUT(result.path).has("vth")
    assert ("vth", "VTH is left out by the map") in result.grid.ignored

    how = {name: detail for name, _, detail in result.grid.columns}

    assert how["L"] == "in um"
    assert how["ID"] == "negated, from the map"
    assert how["GM"] == "scaled by 0.001"


def test_two_columns_for_one_name_are_settled_by_the_map(tmp_path):
    names = ["ID", "GM", "GDS"]
    header = ["L", "VSB", "VDS", "VGS", "M0:id", "M0:ids", "M0:gm", "M0:gds"]

    def leaky(row):
        return {**row, "IDS": row["ID"], "ID": row["ID"] + 1e-12}

    path = _write(
        tmp_path / "both.csv",
        header,
        _rows(names, transform=leaky),
        ["L", "VSB", "VDS", "VGS", "ID", "IDS", "GM", "GDS"],
    )

    with pytest.raises(ValueError) as error:
        import_csv(path, meta=NFET, output=tmp_path / "both.npz")

    assert (
        "The columns 'M0:id' and 'M0:ids' would all be read as ID. Say "
        "which one in the map, as in id = \"M0:id\"."
    ) == str(error.value)

    result = import_csv(
        path,
        columns={"id": "M0:ids"},
        meta=NFET,
        output=tmp_path / "both.npz",
    )

    _assert_matches(result.path, names)
    assert ("M0:id", "ID is 'M0:ids' in the map") in result.grid.ignored


def test_read_map(tmp_path):
    path = tmp_path / "map.toml"
    path.write_text(
        "[columns]\n"
        "L = { column = \"len\", unit = \"um\" }\n"
        "gm = \"M0:gm\"\n"
        "\n"
        "[meta]\n"
        "technology = \"gf180mcu\"\n"
        "vdd = 3.3\n"
    )

    columns, meta = read_map(path)

    assert columns == {"L": {"column": "len", "unit": "um"}, "gm": "M0:gm"}
    assert meta == {"technology": "gf180mcu", "vdd": 3.3}

    path.write_text("[colums]\ngm = \"M0:gm\"\n")

    with pytest.raises(ValueError, match=r"has colums, while a map file"):
        read_map(path)


# ----------------------------------------------------------------------
# What is refused
# ----------------------------------------------------------------------

BASIC = ["L", "VSB", "VDS", "VGS", "ID", "GM", "GDS"]


def _basic(tmp_path, rows=None, header=None, columns=None, name="basic.csv"):
    return _write(
        tmp_path / name,
        header or BASIC,
        _rows(["ID", "GM", "GDS"]) if rows is None else rows,
        columns or BASIC,
    )


def test_a_missing_point_is_refused(tmp_path):
    rows = _rows(["ID", "GM", "GDS"])
    del rows[17]

    with pytest.raises(ValueError) as error:
        import_csv(
            _basic(tmp_path, rows), meta=NFET, output=tmp_path / "x.npz",
        )

    assert str(error.value) == (
        "The rows don't make a full grid of 2 x 2 x 3 x 10 = 120 points on "
        "L, VSB, VDS, VGS: 1 point is missing, such as L = 300 nm, "
        "VSB = 0 V, VDS = 1 V, VGS = 1.4 V."
    )
    assert not (tmp_path / "x.npz").exists()


def test_a_duplicate_point_is_refused(tmp_path):
    rows = _rows(["ID", "GM", "GDS"])
    rows.insert(40, dict(rows[3]))
    del rows[90]

    with pytest.raises(ValueError) as error:
        import_csv(
            _basic(tmp_path, rows), meta=NFET, output=tmp_path / "x.npz",
        )

    assert str(error.value) == (
        "The rows don't make a full grid of 2 x 2 x 3 x 10 = 120 points on "
        "L, VSB, VDS, VGS: 1 point is missing, such as L = 1 um, "
        "VSB = 0 V, VDS = 1.8 V, VGS = 1.8 V, and 1 point is given more than "
        "once, such as L = 300 nm, VSB = 0 V, VDS = 200 mV, VGS = 600 mV "
        "on lines 5 and 42."
    )


def test_a_cell_that_is_not_a_number_is_refused(tmp_path):
    path = _basic(tmp_path)

    lines = path.read_text().splitlines()
    cells = lines[8].split(",")
    cells[5] = "n/a"
    lines[8] = ",".join(cells)
    path.write_text("\n".join(lines) + "\n")

    with pytest.raises(ValueError) as error:
        import_csv(path, meta=NFET, output=tmp_path / "x.npz")

    assert str(error.value) == "Line 9, column 'GM': 'n/a' is not a number."


def test_an_empty_cell_is_refused(tmp_path):
    path = _basic(tmp_path)

    lines = path.read_text().splitlines()
    cells = lines[3].split(",")
    cells[6] = ""
    lines[3] = ",".join(cells)
    path.write_text("\n".join(lines) + "\n")

    with pytest.raises(ValueError) as error:
        import_csv(path, meta=NFET, output=tmp_path / "x.npz")

    assert str(error.value) == "Line 4, column 'GDS': the cell is empty."


def test_a_row_with_the_wrong_number_of_fields_is_refused(tmp_path):
    path = _basic(tmp_path)

    lines = path.read_text().splitlines()
    lines[6] = lines[6] + ",1.0"
    path.write_text("\n".join(lines) + "\n")

    with pytest.raises(ValueError) as error:
        import_csv(path, meta=NFET, output=tmp_path / "x.npz")

    assert str(error.value) == "Line 7 has 8 fields, while the header has 7."


def test_an_unknown_name_in_the_map_is_refused(tmp_path):
    with pytest.raises(ValueError) as error:
        import_csv(
            _basic(tmp_path),
            columns={"transconductance": "GM"},
            meta=NFET,
            output=tmp_path / "x.npz",
        )

    assert str(error.value).startswith(
        "'transconductance' in the map is not a moslut name. The names "
        "are: L, VSB, VDS, VGS, ID, GM, GDS, GMB,"
    )

    with pytest.raises(ValueError, match=r"'gmbs' in the map is not a moslut "
                       r"name \(gmbs is matched in a header on its own"):
        import_csv(
            _basic(tmp_path),
            columns={"gmbs": "GM"},
            meta=NFET,
            output=tmp_path / "x.npz",
        )


def test_a_column_the_map_names_must_be_in_the_file(tmp_path):
    with pytest.raises(ValueError) as error:
        import_csv(
            _basic(tmp_path),
            columns={"gm": "M0:gm"},
            meta=NFET,
            output=tmp_path / "x.npz",
        )

    assert str(error.value) == (
        "The map gives the column 'M0:gm' for GM, which is not in the "
        "file. Its columns are: 'L', 'VSB', 'VDS', 'VGS', 'ID', 'GM', "
        "'GDS'."
    )


@pytest.mark.parametrize("dropped", ["ID", "GM", "GDS"])
def test_a_table_needs_id_gm_and_gds(tmp_path, dropped):
    columns = [name for name in BASIC if name != dropped]

    path = _basic(tmp_path, header=columns, columns=columns)

    with pytest.raises(ValueError) as error:
        import_csv(path, meta=NFET, output=tmp_path / "x.npz")

    assert str(error.value).startswith(
        f"No column was found for {dropped}, which a table needs."
    )


@pytest.mark.parametrize(
    "dropped, message",
    [
        ("VGS", "No column was found for VGS. Map the column that holds "
                "it, as in VGS = \"v(g)\". A file with one column per sweep "
                "value has to be turned into one row per point first, as in "
                "docs/importing.md."),
        ("VDS", "No column was found for VDS. Map the column that holds "
                "it, or give a single value in meta (such as VDS=1.2)."),
        ("L", "No column was found for L. Map the column that holds it, "
              "or give a single value in meta (such as L=1u)."),
    ],
)
def test_a_missing_axis_is_refused(tmp_path, dropped, message):
    columns = [name for name in BASIC if name != dropped]

    path = _basic(tmp_path, header=columns, columns=columns)

    with pytest.raises(ValueError) as error:
        import_csv(path, meta=NFET, output=tmp_path / "x.npz")

    assert str(error.value) == message


def test_a_length_in_micrometres_without_a_unit_is_refused(tmp_path):
    rows = _rows(["ID", "GM", "GDS"], transform=lambda row: {
        **row, "L": row["L"] / 1e-6,
    })

    with pytest.raises(ValueError) as error:
        import_csv(
            _basic(tmp_path, rows), meta=NFET, output=tmp_path / "x.npz",
        )

    assert str(error.value) == (
        "The L axis (from 'L') runs from 0.3 to 1, which is not a channel "
        "length in metres. If the column is in micrometres, give it "
        "unit = \"um\" in the map, or head it \"L (um)\"."
    )


def test_a_length_in_nanometres_without_a_unit_is_refused_as_such(tmp_path):
    # In micrometres the axis would run to a millimetre, so the unit
    # named is the one it was written in.
    rows = _rows(["ID", "GM", "GDS"], transform=lambda row: {
        **row, "L": row["L"] / 1e-9,
    })

    with pytest.raises(ValueError) as error:
        import_csv(
            _basic(tmp_path, rows), meta=NFET, output=tmp_path / "x.npz",
        )

    assert str(error.value) == (
        "The L axis (from 'L') runs from 300 to 1000, which is not a "
        "channel length in metres. If the column is in nanometres, give it "
        "unit = \"nm\" in the map, or head it \"L (nm)\"."
    )


def test_a_unit_of_the_wrong_kind_is_refused(tmp_path):
    header = ["L", "VSB", "VDS", "VGS", "ID", "gm (V)", "GDS"]

    with pytest.raises(ValueError) as error:
        import_csv(
            _basic(tmp_path, header=header),
            meta=NFET,
            output=tmp_path / "x.npz",
        )

    assert str(error.value) == (
        "The column 'gm (V)' is in V, which is a voltage, while GM is a "
        "conductance in S."
    )


def test_a_per_length_column_that_varies_is_refused(tmp_path):
    header = [*BASIC, "L_EFF"]

    rows = _rows(["ID", "GM", "GDS"], transform=lambda row: {
        **row, "L_EFF": row["L"] - 1e-8 * row["VDS"],
    })

    with pytest.raises(ValueError) as error:
        import_csv(
            _basic(tmp_path, rows, header=header, columns=header),
            meta=NFET,
            output=tmp_path / "x.npz",
        )

    assert str(error.value) == (
        "L_EFF takes one value per length, but at L = 300 nm the file "
        "gives it from 2.82e-07 to 2.98e-07."
    )


def test_a_sign_in_the_map_needs_a_column(tmp_path):
    with pytest.raises(ValueError) as error:
        import_csv(
            _basic(tmp_path),
            columns={"vth": {"sign": -1}},
            meta=NFET,
            output=tmp_path / "x.npz",
        )

    assert str(error.value) == (
        "The map gives a unit, scale or sign for VTH, but no column was "
        "found for it. Give its column in the map."
    )


def test_a_map_file_on_an_old_python_says_what_to_install(
    tmp_path, monkeypatch,
):
    path = tmp_path / "map.toml"
    path.write_text("[columns]\n")

    # Setting a module to None in sys.modules makes importing it fail,
    # which is what Python 3.10 without tomli does.
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)

    with pytest.raises(ImportError, match="pip install tomli"):
        read_map(path)


def test_the_device_type_is_required(tmp_path):
    with pytest.raises(ValueError, match="meta must give 'device_type'"):
        import_csv(
            _basic(tmp_path), meta={"W": W_CHAR}, output=tmp_path / "x.npz",
        )


# ----------------------------------------------------------------------
# The command
# ----------------------------------------------------------------------

def test_moslut_import_csv_with_a_map_file(tmp_path, capsys):
    names = ["ID", "GM", "GDS", "GMB", "VTH"]

    def transform(row):
        return {**row, "ID": -row["ID"], "GM": row["GM"] / 1e-3}

    path = _write(
        tmp_path / "sweep.csv",
        ["L (um)", "vsb", "vds", "vgs", "I(VD)", "gm_mS", "M0:gds", "M0:gmbs",
         "M0:vth", "M0:region"],
        _rows(names, transform=lambda row: {**transform(row), "region": 2}),
        ["L", "VSB", "VDS", "VGS", *names, "region"],
        formatter=lambda name, value: (
            f"{value / 1e-6:.9e}" if name == "L" else f"{value:.9e}"
        ),
    )

    map_file = tmp_path / "map.toml"
    map_file.write_text(
        "[columns]\n"
        "id = { column = \"I(VD)\", sign = -1 }\n"
        "gm = { column = \"gm_mS\", scale = 1e-3 }\n"
        "\n"
        "[meta]\n"
        "technology = \"synthetic\"\n"
        "corner = \"typical\"\n"
        "vdd = 3.3\n"
    )

    output = tmp_path / "sweep.npz"

    status = main([
        "import", "csv", str(path),
        "-o", str(output),
        "--type", "nfet",
        "--W", "2u",
        "--map", str(map_file),
        "--set", "temperature=27",
        "--set", "model=synthetic_nfet",
    ])

    printed = capsys.readouterr().out

    assert status == 0, printed

    assert printed.startswith("Read sweep.csv: 120 rows, comma-separated\n")
    assert "  L        'L (um)', in um\n" in printed
    assert "  ID       'I(VD)', negated, from the map\n" in printed
    assert "  GM       'gm_mS', scaled by 0.001\n" in printed
    assert "  GMB      'M0:gmbs'\n" in printed
    assert "Ignored\n  'M0:region' (not a moslut name)\n" in printed
    assert (
        f"Wrote {output}, a grid of 2 x 2 x 3 x 10 = 120 points\n" in printed
    )
    assert "What it offers" in printed
    assert "Nothing looks wrong." in printed

    _assert_matches(output, names)

    info = database.describe(output)

    assert info["W"] == pytest.approx(2e-6)
    assert info["temperature"] == 27.0
    assert info["vdd"] == 3.3
    assert info["model"] == "synthetic_nfet"
    assert info["technology"] == "synthetic"


def test_moslut_import_csv_float64(tmp_path, capsys):
    output = tmp_path / "x.npz"

    status = main([
        "import", "csv", str(_basic(tmp_path)), "-o", str(output),
        "--type", "nfet", "--W", "2u", "--float64",
    ])

    assert status == 0
    assert database.describe(output)["dtype"] == "float64"

    np.testing.assert_allclose(
        MOSLUT(output).get("gm"), ARRAYS["GM"], rtol=1e-8,
    )


def test_the_command_line_replaces_the_map_files_meta(tmp_path, capsys):
    map_file = tmp_path / "map.toml"
    map_file.write_text(
        "[meta]\ndevice_type = \"pfet\"\nw = 5e-6\ncorner = \"ss\"\n"
    )

    output = tmp_path / "x.npz"

    status = main([
        "import", "csv", str(_basic(tmp_path)), "-o", str(output),
        "--map", str(map_file), "--type", "nfet", "--W", "2u",
        "--set", "Corner=tt", "--delimiter", "Comma",
    ])

    assert status == 0, capsys.readouterr()

    info = database.describe(output)

    assert info["device_type"] == "nfet"
    assert info["W"] == pytest.approx(2e-6)
    assert info["corner"] == "tt"


def test_moslut_import_csv_reports_an_error(tmp_path, capsys):
    rows = _rows(["ID", "GM", "GDS"])
    rows.append(dict(rows[0]))

    status = main([
        "import", "csv", str(_basic(tmp_path, rows)), "-o",
        str(tmp_path / "x.npz"), "--type", "nfet", "--W", "2u",
    ])

    captured = capsys.readouterr()

    assert status == 1
    assert captured.out == ""
    assert captured.err.startswith(
        "moslut import: The rows don't make a full grid"
    )
    assert "given more than once" in captured.err


@pytest.mark.parametrize(
    "arguments, message",
    [
        (["--W", "2u"], "moslut import: give the device type with --type"),
        (["--type", "nfet"], "moslut import: give the drawn width with --W"),
        (["--type", "nfet", "--W", "2u", "--set", "vdd"],
         "moslut import: --set takes key=value, got 'vdd'."),
        (["--type", "nfet", "--W", "2u", "--delimiter", "pipe"],
         "moslut import: The delimiter must be a comma"),
        (["--type", "nfet", "--set", "w=2u", "--W", "3u", "--set", "L=1u"],
         "moslut import: L is both a column ('L') and a single value"),
    ],
)
def test_moslut_import_csv_says_what_is_missing(
    tmp_path, capsys, arguments, message,
):
    status = main([
        "import", "csv", str(_basic(tmp_path)), "-o",
        str(tmp_path / "x.npz"), *arguments,
    ])

    assert status == 1
    assert capsys.readouterr().err.startswith(message)


def test_moslut_import_csv_with_a_missing_file(tmp_path, capsys):
    status = main([
        "import", "csv", str(tmp_path / "none.csv"), "-o",
        str(tmp_path / "x.npz"), "--type", "nfet", "--W", "2u",
    ])

    assert status == 1
    assert capsys.readouterr().err == (
        f"moslut import: No file at {tmp_path / 'none.csv'}.\n"
    )


# ----------------------------------------------------------------------
# More of the shapes that tools export
# ----------------------------------------------------------------------

def _suffix(value):
    """A number in the suffix notation of OCEAN, such as 15.7a or 2.3m."""

    if value == 0:
        return "0"

    for suffix, scale in (
        ("", 1.0), ("m", 1e-3), ("u", 1e-6), ("n", 1e-9), ("p", 1e-12),
        ("f", 1e-15), ("a", 1e-18),
    ):
        if abs(value) >= scale:
            return f"{value / scale:.9g}{suffix}"

    return f"{value:.9e}"


def test_an_ocnprint_file_with_expressions_in_its_header(tmp_path):
    names = ["ID", "GM", "GDS", "CGD_TOT", "CGB_TOT"]

    header = [
        "L (m)", "vsb (V)", "vds (V)", "vgs (V)",
        'OP("/M0" "id") (A)', 'OP("/M0" "gm") (S)', 'OP("/M0" "gds") (S)',
        'OP("/M0" "cgd_tot") (F)', 'getData("/M0:cgb_tot" ?result "dc")',
    ]

    path = tmp_path / "ocean.txt"
    lines = ["".join(f"{text:<40}" for text in header)]

    for row in _rows(names):
        lines.append("".join(
            f"{_suffix(row[key]):<40}"
            for key in ["L", "VSB", "VDS", "VGS", *names]
        ))

    path.write_text("\n".join(lines) + "\n")

    # Some of the currents and capacitances are below 1e-15, so the
    # file has values in atto, which must not be read as amperes.
    assert any(cell.endswith("a") for cell in path.read_text().split())

    result = import_csv(path, meta=NFET, output=tmp_path / "ocean.npz")

    _assert_matches(result.path, names)
    assert result.grid.delimiter == "whitespace-separated"


def test_lines_above_the_header_and_repeated_headers_are_skipped(tmp_path):
    names = ["ID", "GM", "GDS"]
    rows = _rows(names)

    header = "length          sb      ds      gs      id      gm      gds"
    body = [
        "  ".join(
            f"{row[key]:.9e}"
            for key in ["L", "VSB", "VDS", "VGS", *names]
        )
        for row in rows
    ]

    # This is the preamble of Spectre's MDL with -tab, and the header is
    # written again above the second half of the rows, as a tool that
    # writes one block per length might.
    half = len(body) // 2
    text = [
        "Exported variables from PSF results directory:  char.raw",
        "",
        "Measurement Name   :  op",
        "Analysis Type      :  dc",
        header,
        *body[:half],
        header,
        *body[half:],
    ]

    path = tmp_path / "mdl.txt"
    path.write_text("\n".join(text) + "\n")

    result = import_csv(
        path,
        columns={"L": "length", "VSB": "sb", "VDS": "ds", "VGS": "gs"},
        meta=NFET,
        output=tmp_path / "mdl.npz",
    )

    _assert_matches(result.path, names)

    assert result.grid.rows == len(rows)
    assert "Lines 1 to 4, above the header, were skipped." in (
        result.grid.remarks
    )
    assert "The header was repeated on 1 line, which was skipped." in (
        result.grid.remarks
    )


def test_a_ratio_such_as_gm_over_id_is_not_read_as_id(tmp_path):
    names = ["ID", "GM", "GDS"]

    def transform(row):
        return {
            **row,
            "gm/id": row["GM"] / max(row["ID"], 1e-30),
            "gm/gds": row["GM"] / row["GDS"],
        }

    path = _write(
        tmp_path / "ratios.csv",
        ["L", "VSB", "VDS", "VGS", "id", "gm", "gds", "gm/id", "gm/gds"],
        _rows(names, transform=transform),
        ["L", "VSB", "VDS", "VGS", *names, "gm/id", "gm/gds"],
    )

    result = import_csv(path, meta=NFET, output=tmp_path / "ratios.npz")

    _assert_matches(result.path, names)

    assert ("gm/id", "not a moslut name") in result.grid.ignored
    assert ("gm/gds", "not a moslut name") in result.grid.ignored


def test_excel_unicode_text_with_a_separator_line(tmp_path):
    names = ["ID", "GM", "GDS"]

    path = _write(
        tmp_path / "plain.txt",
        ["L", "VSB", "VDS", "VGS", "Id", "gm", "gds"],
        _rows(names),
        ["L", "VSB", "VDS", "VGS", *names],
        delimiter="\t",
    )

    # Excel saves "Unicode text" as UTF-16 with a byte-order mark and
    # Windows line endings, and some exports start with a "sep=" line.
    text = "sep=\t\n" + path.read_text()
    unicode_path = tmp_path / "unicode.txt"
    unicode_path.write_bytes(text.replace("\n", "\r\n").encode("utf-16"))

    result = import_csv(
        unicode_path, meta=NFET, output=tmp_path / "unicode.npz",
    )

    _assert_matches(result.path, names)
    assert result.grid.delimiter == "tab-separated"
    assert "Line 1, above the header, was skipped." in result.grid.remarks


def test_a_comma_in_a_whitespace_header_is_not_the_delimiter(tmp_path):
    names = ["ID", "GM", "GDS"]

    path = _write(
        tmp_path / "wrdata.txt",
        ["L", "VSB", "VDS", "VGS", "id", "gm", "gds", "v(d,s)"],
        _rows(names, transform=lambda row: {**row, "vds2": row["VDS"]}),
        ["L", "VSB", "VDS", "VGS", *names, "vds2"],
        delimiter="   ",
    )

    result = import_csv(path, meta=NFET, output=tmp_path / "wrdata.npz")

    _assert_matches(result.path, names)
    assert result.grid.delimiter == "whitespace-separated"


def test_a_delimiter_at_the_end_of_the_header_only(tmp_path):
    names = ["ID", "GM", "GDS"]

    path = _basic(tmp_path)
    lines = path.read_text().splitlines()
    lines[0] += ","
    path.write_text("\n".join(lines) + "\n")

    result = import_csv(path, meta=NFET, output=tmp_path / "x.npz")

    _assert_matches(result.path, names)


def test_rows_are_read_in_chunks_without_losing_their_place(
    tmp_path, monkeypatch,
):
    # A chunk of seven rows doesn't divide the grid, so the rows of the
    # last chunk and the line numbers in a message both have to carry
    # over from one chunk to the next.
    monkeypatch.setattr(csv_import, "_CHUNK", 7)

    names = ["ID", "GM", "GDS", "GMB", "VTH"]

    path = _write(
        tmp_path / "chunks.csv",
        ["L", "VSB", "VDS", "VGS", "id", "gm", "gds", "gmb", "vth"],
        _rows(names),
        ["L", "VSB", "VDS", "VGS", *names],
        shuffle=True,
    )

    result = import_csv(path, meta=NFET, output=tmp_path / "chunks.npz")

    _assert_matches(result.path, names)

    lines = path.read_text().splitlines()
    cells = lines[100].split(",")
    cells[5] = "n/a"
    lines[100] = ",".join(cells)
    path.write_text("\n".join(lines) + "\n")

    with pytest.raises(ValueError) as error:
        import_csv(path, meta=NFET, output=tmp_path / "chunks.npz")

    assert str(error.value) == "Line 101, column 'gm': 'n/a' is not a number."
