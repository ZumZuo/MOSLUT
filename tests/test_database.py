"""
Tests of the table format in moslut/database.py, which covers write(),
describe(), format_description(), check(), the Report it returns and
check_capacitance_rows().

We write each table in the test from the same analytic law and on the
same grid as the fixtures in conftest.py, so a good table here gives the
fixtures' numbers and a broken one differs from it in one known way.
"""

import datetime
import os
import re
from pathlib import Path

import numpy as np
import pytest

import moslut
from moslut import database
from moslut.lut import MOSLUT

from conftest import (
    MINIMAL_ARRAYS,
    W_CHAR,
    WINT_NFET,
    build_arrays,
    reduced_arrays,
)


# ----------------------------------------------------------------------
# Tables to work on
# ----------------------------------------------------------------------

META = {
    "device_type": "nfet",
    "technology": "synthetic",
    "model": "synthetic_nfet",
    "corner": "typical",
    "W": W_CHAR,
    "W_eff": W_CHAR - 2.0 * WINT_NFET,
    "nf": 1.0,
}


def _axes(*, n_l=4, n_vsb=3, n_vds=5, n_vgs=41):
    """The grid of write_lut() and write_reduced_lut() in conftest.py."""

    return {
        "L": 0.3e-6 * 1.8 ** np.arange(n_l),
        "VSB": np.linspace(0.0, 1.0, n_vsb),
        "VDS": np.linspace(0.2, 3.0, n_vds),
        "VGS": np.linspace(0.0, 3.3, n_vgs),
    }


def _table(*, keep=None, **grid):
    """
    The keyword arguments of write() for a table that carries the
    arrays in `keep`, or every array the fixtures build when it is None.
    """

    axes = _axes(**grid)
    arrays = reduced_arrays(**axes)

    if keep is not None:
        arrays = {name: arrays[name] for name in keep}

    return {"axes": axes, "arrays": arrays, "meta": dict(META)}


def _write(path, *, arrays=None, meta=None, keep=None, dtype="float64",
           **grid):
    """
    Write a table and return its path. `arrays` is a function that
    takes the arrays and returns them changed, and `meta` holds keys to
    add to META or, with the value None, to leave out.
    """

    table = _table(keep=keep, **grid)

    if arrays is not None:
        table["arrays"] = arrays(table["arrays"])

    table["meta"].update(meta or {})

    return database.write(path, dtype=dtype, **table)


def _rewrite(source, target, **changes):
    """
    Copy the members of the .npz at `source` into `target` with
    `changes` put in, or taken out where the value is None, and return
    `target`. We use it to make the files that write() would refuse.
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


def _scaled(factor, *names):
    def change(arrays):
        return {**arrays, **{name: factor * arrays[name] for name in names}}

    return change


def _replaced(name, function):
    def change(arrays):
        return {**arrays, name: function(arrays)}

    return change


def _set(values, index, value):
    values = np.array(values, dtype=float)
    values[index] = value

    return values


# ----------------------------------------------------------------------
# write(): what goes in comes back out
# ----------------------------------------------------------------------

@pytest.mark.parametrize("dtype", ["float64", "float32"])
def test_write_gives_back_every_array_axis_and_member(tmp_path, dtype):
    axes = _axes()
    arrays = reduced_arrays(**axes)

    # The fixtures build every grid array except the noise densities.
    arrays["STH"] = 4.0 * 1.380649e-23 * 300.15 * (2.0 / 3.0) * arrays["GM"]
    arrays["SFL"] = 1e-12 * arrays["ID"] ** 2

    assert set(arrays) == set(database.BY_ARRAY)

    per_length = {
        "L_EFF": axes["L"] - 1e-8,
        "CGBO": 1e-13 * axes["L"],
    }

    meta = {
        **META,
        "device": "3.3 V NMOS",
        "nf": 2.0,
        "vdd": 3.3,
        "temperature": 27.0,
        "avt": 5e-9,
        "abeta": 7e-9,
        "mismatch_dl": 1.5e-7,
        "mismatch_dw": -1e-7,
        "simulator": "ngspice-45",
        "source": "a test",
        "profile": "synthetic.toml",
        "profile_sha256": "0" * 64,
        "created": "2026-12-01",
        "generator": "a test",
        "notes": "written by a test",
    }

    path = database.write(
        tmp_path / "every.npz",
        axes=axes,
        arrays={**arrays, **per_length},
        meta=meta,
        dtype=dtype,
    )

    assert path == tmp_path / "every.npz"

    with np.load(path) as data:
        assert int(data["schema"]) == database.SCHEMA

        for name, values in axes.items():
            assert data[name].dtype == np.float64
            np.testing.assert_array_equal(data[name], values)

        for name, values in arrays.items():
            assert data[name].dtype == np.dtype(dtype)
            np.testing.assert_array_equal(data[name], values.astype(dtype))

        # The geometry stays float64 whatever the grid arrays are.
        for name, values in per_length.items():
            assert data[name].dtype == np.float64
            np.testing.assert_array_equal(data[name], values)

        for key, value in meta.items():
            member = {"W_eff": "W_EFF", "nf": "NF"}.get(key, key)

            assert data[member].item() == value, key


def test_write_matches_names_without_regard_to_case(tmp_path):
    axes = _axes()
    arrays = reduced_arrays(**axes)

    path = database.write(
        tmp_path / "cases.npz",
        axes={"l": axes["L"], "vsb": axes["VSB"], "Vds": axes["VDS"],
              "VGS": axes["VGS"]},
        arrays={
            "id": arrays["ID"],
            "Gm": arrays["GM"],
            "GDS": arrays["GDS"],
            "cgg_tot": arrays["CGG_TOT"],
            "l_eff": axes["L"],
        },
        meta={"DEVICE_TYPE": " NFET ", "w": W_CHAR, "w_EFF": 1.98e-6,
              "Nf": 1, "VDD": 3.3},
        dtype="float64",
    )

    with np.load(path) as data:
        assert set(data.files) == {
            "schema", "device_type", "W", "W_EFF", "NF", "vdd",
            "created", "generator",
            "L", "VSB", "VDS", "VGS",
            "ID", "GM", "GDS", "CGG_TOT", "L_EFF",
        }

        assert str(data["device_type"]) == "nfet"

    table = MOSLUT.load(path)

    assert table.device_type == "nfet"
    assert table.vdd == 3.3
    np.testing.assert_array_equal(table.get("gm"), arrays["GM"])


def test_write_records_the_schema_the_time_and_the_generator(tmp_path):
    # The time of day is to the second, so the bounds are too.
    now = datetime.datetime.now(datetime.timezone.utc)
    before = now.replace(microsecond=0)
    path = _write(tmp_path / "dated.npz", keep=MINIMAL_ARRAYS)
    after = datetime.datetime.now(datetime.timezone.utc)

    with np.load(path) as data:
        assert int(data["schema"]) == 2
        assert re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", str(data["created"])
        )
        created = datetime.datetime.strptime(
            str(data["created"]), "%Y-%m-%dT%H:%M:%SZ"
        ).replace(tzinfo=datetime.timezone.utc)
        assert before <= created <= after
        assert str(data["generator"]) == f"moslut {moslut.__version__}"


def test_write_keeps_the_name_it_is_given(tmp_path):
    """
    numpy adds .npz to a file name that lacks it, so a table written to
    "nfet" would end up somewhere else than where it was asked to go.
    """

    path = _write(tmp_path / "nested" / "nfet", keep=MINIMAL_ARRAYS)

    assert path == tmp_path / "nested" / "nfet"
    assert sorted(p.name for p in path.parent.iterdir()) == ["nfet"]

    assert MOSLUT.load(path).has("gm_id")


def test_write_leaves_no_partial_file_behind(tmp_path):
    _write(tmp_path / "table.npz")

    assert [p.name for p in tmp_path.iterdir()] == ["table.npz"]


def test_write_that_fails_part_way_leaves_the_old_table_alone(tmp_path):
    """
    We interrupt the write after it has put half a table in the file,
    as a full disk would, and the table that was there before must
    still be there and nothing else.
    """

    path = _write(tmp_path / "table.npz", keep=MINIMAL_ARRAYS)
    before = path.read_bytes()

    def interrupted(handle, **members):
        handle.write(b"PK\x03\x04 half a table")
        raise OSError("No space left on device")

    original = np.savez_compressed
    np.savez_compressed = interrupted

    try:
        with pytest.raises(OSError, match="No space left on device"):
            _write(path)

    finally:
        np.savez_compressed = original

    assert [p.name for p in tmp_path.iterdir()] == ["table.npz"]
    assert path.read_bytes() == before


def test_write_that_cannot_rename_leaves_no_partial_file(tmp_path):
    # A directory where the table should go lets the data be written
    # in full and then stops the rename at the end.
    target = tmp_path / "table.npz"
    target.mkdir()

    with pytest.raises(OSError):
        _write(target, keep=MINIMAL_ARRAYS)

    assert [p.name for p in tmp_path.iterdir()] == ["table.npz"]
    assert target.is_dir()


# ----------------------------------------------------------------------
# write(): what it refuses
# ----------------------------------------------------------------------

def _without(mapping, *names):
    return {key: value for key, value in mapping.items() if key not in names}


REFUSALS = [
    pytest.param(
        {"arrays": lambda arrays: _without(arrays, "GDS")},
        "A table needs ID, GM and GDS, and GDS is missing.",
        id="no gds",
    ),
    pytest.param(
        {"arrays": lambda arrays: _without(arrays, "GM", "GDS")},
        "A table needs ID, GM and GDS, and GM and GDS are missing.",
        id="no gm or gds",
    ),
    pytest.param(
        {"arrays": lambda arrays: {**arrays, "GAIN": arrays["GM"]}},
        "'GAIN' is not an array a table carries. The names are: ID, GM, "
        "GDS, GMB,",
        id="unknown array",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "colour": "blue"}},
        "'colour' is not something a table records. The names are: "
        "device_type, technology,",
        id="unknown meta key",
    ),
    pytest.param(
        {"arrays": lambda arrays: {**arrays, "GM": arrays["GM"][..., :-1]}},
        "GM has shape (4, 3, 5, 40), but the axes make the grid "
        "(4, 3, 5, 41). Arrays are indexed [L, VSB, VDS, VGS].",
        id="wrong shape",
    ),
    pytest.param(
        {"arrays": lambda arrays: {**arrays, "L_EFF": np.ones(3) * 1e-6}},
        "L_EFF has shape (3,), but it takes one value per length, so (4,).",
        id="wrong length geometry",
    ),
    pytest.param(
        {"axes": lambda axes: {**axes, "VGS": axes["VGS"][::-1]}},
        "The VGS axis must be strictly increasing. Sort it, and reorder "
        "the arrays along that dimension to match.",
        id="decreasing axis",
    ),
    pytest.param(
        {"axes": lambda axes: {**axes, "VDS": _set(axes["VDS"], 1, 0.2)}},
        "The VDS axis must be strictly increasing.",
        id="repeated axis value",
    ),
    pytest.param(
        {"axes": lambda axes: {**axes, "VSB": []}},
        "The VSB axis must be a non-empty 1-D sequence, got an array of "
        "shape (0,).",
        id="empty axis",
    ),
    pytest.param(
        {"axes": lambda axes: {**axes, "L": np.ones((2, 2)) * 1e-6}},
        "The L axis must be a non-empty 1-D sequence, got an array of "
        "shape (2, 2).",
        id="axis not 1-D",
    ),
    pytest.param(
        {"axes": lambda axes: {**axes, "VSB": [0.0, np.nan, 1.0]}},
        "The VSB axis contains NaN or infinity.",
        id="nan in an axis",
    ),
    pytest.param(
        {"axes": lambda axes: _without(axes, "VGS")},
        "axes must hold exactly L, VSB, VDS and VGS, where VGS is missing.",
        id="missing axis",
    ),
    pytest.param(
        {"axes": lambda axes: {**axes, "VBS": axes["VSB"]}},
        "axes must hold exactly L, VSB, VDS and VGS, where VBS is not an "
        "axis.",
        id="extra axis",
    ),
    pytest.param(
        {"axes": lambda axes: {**axes, "L": axes["L"] * 1e6}},
        # The example is the axis's own first length, in micrometres.
        "The L axis runs from 0.3 to 1.7496, which is not a channel "
        "length in metres. Lengths are in SI units, so 0.3 um is 0.3e-6.",
        id="L in micrometres",
    ),
    pytest.param(
        {"axes": lambda axes: {**axes, "VGS": axes["VGS"] * 1e3}},
        "The VGS axis reaches 3300, which is not a bias in volts. "
        "Voltages are in SI units, so 3300 mV is 3.3.",
        id="VGS in millivolts",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "W": 2.0}},
        "W=2 is not a device width in metres. Widths are in SI units, so "
        "2 um is 2e-6.",
        id="W in micrometres",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "W_eff": 1.98}},
        "W_EFF=1.98 is not a device width in metres.",
        id="W_eff in micrometres",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "vdd": 0.0}},
        "vdd=0 is not a supply voltage in volts.",
        id="vdd zero",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "vdd": -3.3}},
        "vdd=-3.3 is not a supply voltage in volts.",
        id="vdd negative",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "vdd": 3300}},
        "vdd=3300 is not a supply voltage in volts.",
        id="vdd in millivolts",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "vdd": "high"}},
        "'vdd' must be a number, got 'high'.",
        id="vdd not a number",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "temperature": float("nan")}},
        "'temperature' must be finite, got nan.",
        id="temperature not finite",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "nf": 0.5}},
        "nf=0.5 must be at least 1.",
        id="nf below 1",
    ),
    pytest.param(
        {"meta": lambda meta: {**meta, "device_type": "nmos"}},
        "device_type must be 'nfet' or 'pfet', not 'nmos'.",
        id="device_type nmos",
    ),
    pytest.param(
        {"meta": lambda meta: _without(meta, "device_type")},
        "meta must give 'device_type', which is \"nfet\" or \"pfet\".",
        id="no device_type",
    ),
    pytest.param(
        {"meta": lambda meta: _without(meta, "W")},
        "meta must give 'W', which is the drawn width the device was "
        "simulated at, in m.",
        id="no W",
    ),
    pytest.param(
        {"arrays": lambda arrays: {**arrays, "GM": arrays["GM"] + 0j}},
        "GM must hold real numbers.",
        id="complex",
    ),
    pytest.param(
        {"arrays": lambda arrays: {
            **arrays, "ID": np.full(arrays["ID"].shape, "1e-6"),
        }},
        "ID must hold real numbers.",
        id="text",
    ),
    pytest.param(
        {"arrays": lambda arrays: {**arrays, "gm": arrays["GM"]}},
        "'GM' was given more than once.",
        id="given twice",
    ),
    pytest.param(
        {"dtype": "float16"},
        "dtype must be 'float64' or 'float32', got 'float16'.",
        id="float16",
    ),
]


@pytest.mark.parametrize("changes, message", REFUSALS)
def test_write_refuses_a_table_that_breaks_the_format(
    tmp_path, changes, message
):
    table = {**_table(keep=MINIMAL_ARRAYS + ("CGG_TOT",)), "dtype": "float64"}

    for part, change in changes.items():
        table[part] = change(table[part]) if callable(change) else change

    with pytest.raises(ValueError) as caught:
        database.write(tmp_path / "refused.npz", **table)

    assert message in str(caught.value)

    # Nothing is written, not even the partial file.
    assert list(tmp_path.iterdir()) == []


# ----------------------------------------------------------------------
# describe()
# ----------------------------------------------------------------------

DESCRIPTION_KEYS = {
    "path", "size_bytes", "schema",
    "device_type", "technology", "device", "model", "corner",
    "W", "W_eff", "nf", "vdd", "temperature",
    "constants", "provenance",
    "axes", "shape", "arrays", "per_length", "unused", "dtype", "defects",
}


def test_describe_reads_a_first_generation_table(synthetic_nfet_path):
    info = database.describe(synthetic_nfet_path)

    assert set(info) == DESCRIPTION_KEYS

    assert info["path"] == synthetic_nfet_path
    assert info["size_bytes"] == synthetic_nfet_path.stat().st_size
    assert info["schema"] == 1

    assert info["device_type"] == "nfet"
    assert info["technology"] == "synthetic"
    assert info["model"] == "synthetic_nfet"
    assert info["corner"] == "typical"
    assert info["W"] == W_CHAR
    assert info["W_eff"] == W_CHAR - 2.0 * WINT_NFET
    assert info["nf"] == 1.0

    # A first-generation table records none of these.
    for key in ("device", "vdd", "temperature"):
        assert info[key] is None, key

    assert info["constants"] == {}
    assert info["provenance"] == {}

    for name, values in _axes().items():
        np.testing.assert_array_equal(info["axes"][name], values)

    assert info["shape"] == (4, 3, 5, 41)

    # The arrays are listed in the order the file holds them.
    assert info["arrays"] == [
        name for name in build_arrays(**_axes()) if name in database.BY_ARRAY
    ]
    assert set(info["arrays"]) == set(MOSLUT.BASE_QUANTITIES.values())

    assert info["per_length"] == ["L_EFF", "CGBO"]
    assert info["unused"] == []
    assert info["dtype"] == "float64"
    assert info["defects"] == []


def test_describe_reads_everything_a_schema_2_table_records(tmp_path):
    meta = {
        "device": "3.3 V NMOS",
        "vdd": 3.3,
        "temperature": 27.0,
        "avt": 5e-9,
        "abeta": 7e-9,
        "mismatch_dl": 1.5e-7,
        "mismatch_dw": -1e-7,
        "simulator": "ngspice-45",
        "created": "2026-12-01",
        "notes": "written by a test",
    }

    path = _write(
        tmp_path / "recorded.npz",
        keep=MINIMAL_ARRAYS + ("CGG_TOT",),
        meta=meta,
        dtype="float32",
    )

    info = database.describe(path)

    assert set(info) == DESCRIPTION_KEYS
    assert info["schema"] == 2

    assert info["device"] == "3.3 V NMOS"
    assert info["vdd"] == 3.3
    assert info["temperature"] == 27.0

    assert info["constants"] == {
        "avt": 5e-9,
        "abeta": 7e-9,
        "mismatch_dl": 1.5e-7,
        "mismatch_dw": -1e-7,
    }

    assert info["provenance"] == {
        "simulator": "ngspice-45",
        "created": "2026-12-01",
        "generator": f"moslut {moslut.__version__}",
        "notes": "written by a test",
    }

    assert info["arrays"] == ["ID", "GM", "GDS", "CGG_TOT"]
    assert info["per_length"] == []
    assert info["dtype"] == "float32"
    assert info["defects"] == []


def test_describe_gives_none_for_what_a_table_does_not_record(tmp_path):
    path = _write(
        tmp_path / "bare.npz",
        keep=MINIMAL_ARRAYS,
        meta={"technology": None, "model": None, "corner": None,
              "W_eff": None, "nf": None},
    )

    info = database.describe(path)

    for key in ("technology", "device", "model", "corner", "W_eff", "nf",
                "vdd", "temperature"):
        assert info[key] is None, key

    assert info["constants"] == {}
    assert set(info["provenance"]) == {"created", "generator"}

    assert info["W"] == W_CHAR
    assert info["defects"] == []


def test_describe_lists_the_members_moslut_does_not_read(tmp_path):
    path = _rewrite(
        _write(tmp_path / "table.npz", keep=MINIMAL_ARRAYS),
        tmp_path / "extra.npz",
        GAIN=np.ones(3),
        comment="measured on Tuesday",
    )

    info = database.describe(path)

    assert info["unused"] == ["GAIN", "comment"]
    assert info["defects"] == []


def test_describe_reads_text_stored_as_bytes(tmp_path, synthetic_nfet_path):
    path = _rewrite(
        synthetic_nfet_path,
        tmp_path / "bytes.npz",
        device_type=np.bytes_(b" NFET "),
        model=np.bytes_(b"nfet_03v3"),
    )

    info = database.describe(path)

    assert info["device_type"] == "nfet"
    assert info["model"] == "nfet_03v3"
    assert info["defects"] == []


GRID = (4, 3, 5, 41)

DEFECTS = [
    pytest.param(
        {"GM": np.zeros((4, 3, 5, 40))},
        ["GM has shape (4, 3, 5, 40), but the axes make the grid "
         "(4, 3, 5, 41)."],
        id="wrong shape",
    ),
    pytest.param(
        {"L_EFF": np.ones(3)},
        ["L_EFF has shape (3,), but it takes one value per length, so "
         "(4,)."],
        id="wrong length geometry",
    ),
    pytest.param(
        {"device_type": "nmos"},
        ["device_type must be 'nfet' or 'pfet', not 'nmos'."],
        id="device_type nmos",
    ),
    pytest.param(
        {"schema": 3},
        ["it is schema 3, which is newer than the schema 2 that this "
         "version of moslut reads."],
        id="newer schema",
    ),
    pytest.param(
        {"schema": "two"},
        ["'schema' is not an integer."],
        id="schema not an integer",
    ),
    pytest.param(
        {"W": "wide"},
        ["'W' is not a number.", "W is not a single number."],
        id="W not a number",
    ),
    pytest.param(
        {"W": np.array([2e-6, 2e-6])},
        ["W is not a single number."],
        id="W per length",
    ),
    pytest.param(
        {"W_EFF": np.array([1.98e-6, 1.98e-6])},
        ["W_EFF is not a single number."],
        id="W_EFF not a single number",
    ),
    pytest.param(
        {"NF": np.ones(4)},
        ["NF is not a single number."],
        id="NF not a single number",
    ),
    pytest.param(
        {"GDS": np.zeros(GRID, dtype=complex)},
        ["GDS holds complex128, not real numbers."],
        id="complex array",
    ),
    pytest.param(
        {"ID": np.full(GRID, "x")},
        ["ID holds <U1, not real numbers."],
        id="text array",
    ),
    pytest.param(
        {"L": np.ones((2, 2)) * 1e-6},
        ["the L axis is not 1-D.",
         "ID has shape (4, 3, 5, 41), but the axes make the grid "
         "(0, 3, 5, 41)."],
        id="axis not 1-D",
    ),
]


@pytest.mark.parametrize("changes, defects", DEFECTS)
def test_describe_lists_what_is_wrong_with_the_structure(
    tmp_path, synthetic_nfet_path, changes, defects
):
    path = _rewrite(synthetic_nfet_path, tmp_path / "defective.npz",
                    **changes)

    found = database.describe(path)["defects"]

    for defect in defects:
        assert defect in found

    # A defect is what keeps a table from loading, so check() calls it
    # an error.
    report = database.check(path)

    assert not report.ok
    assert f"defective.npz: {defects[0]}" in report.errors


@pytest.mark.parametrize("missing", ["device_type", "W", "VGS", "GDS"])
def test_describe_refuses_a_file_without_what_a_table_needs(
    tmp_path, synthetic_nfet_path, missing
):
    path = _rewrite(synthetic_nfet_path, tmp_path / "partial.npz",
                    **{missing: None})

    with pytest.raises(ValueError) as caught:
        database.describe(path)

    assert str(caught.value) == (
        f"{path} is not a moslut table: it has no '{missing}'."
    )


def test_describe_refuses_a_file_that_is_not_an_archive(tmp_path):
    path = tmp_path / "notes.npz"
    path.write_text("these are not the numbers you are looking for")

    with pytest.raises(ValueError) as caught:
        database.describe(path)

    assert str(caught.value) == (
        f"{path} is not a moslut table: it is not an .npz archive."
    )


def test_describe_says_when_there_is_no_file(tmp_path):
    with pytest.raises(FileNotFoundError) as caught:
        database.describe(tmp_path / "absent.npz")

    assert str(caught.value) == f"No file at {tmp_path / 'absent.npz'}."


# ----------------------------------------------------------------------
# format_description()
# ----------------------------------------------------------------------

def test_format_description_of_a_first_generation_table(synthetic_nfet_path):
    lines = database.format_description(
        database.describe(synthetic_nfet_path)
    )

    assert lines[0] == str(synthetic_nfet_path)
    assert lines[1] == "  nfet synthetic_nfet in synthetic at corner typical"
    assert re.fullmatch(r"  schema 1, [0-9.]+ MB, stored as float64", lines[2])

    assert lines[3:] == [
        "  W = 2 um drawn, 1.98 um effective, nf = 1",
        "",
        "Grid: 4 x 3 x 5 x 41 = 2,460 points",
        "  L      4   300 nm to 1.75 um",
        "  VSB    3   0 V to 1 V",
        "  VDS    5   200 mV to 3 V",
        "  VGS   41   0 V to 3.3 V",
        "",
        "Carries 28 quantities",
        "  id gm gds gmb vth vov cgd cgs cgb cgg cdg cds cdb cdd csg csd csb css",
        "  cbg cbd cbs cbb qg qd qs qb l_eff cgbo",
    ]


def test_format_description_of_a_schema_2_table(tmp_path):
    path = _write(
        tmp_path / "recorded.npz",
        keep=MINIMAL_ARRAYS,
        meta={
            "device": "3.3 V NMOS",
            "model": "nfet_03v3",
            "technology": "gf180mcu",
            "corner": "tt",
            "nf": 2.0,
            "vdd": 3.3,
            "temperature": 27.0,
            "avt": 5e-9,
            "abeta": 7e-9,
            "mismatch_dl": 1.5e-7,
            "mismatch_dw": -1e-7,
            "simulator": "ngspice-45",
            "created": "2026-12-01",
            "generator": "a test",
        },
        dtype="float32",
    )

    path = _rewrite(path, tmp_path / "extra.npz", GAIN=np.ones(3))

    lines = database.format_description(database.describe(path))

    assert lines[1] == (
        "  nfet 3.3 V NMOS (model nfet_03v3) in gf180mcu at corner tt"
    )
    assert re.fullmatch(r"  schema 2, [0-9.]+ MB, stored as float32", lines[2])

    assert lines[3:10] == [
        "  W = 2 um drawn, 1.98 um effective, nf = 2",
        "  VDD = 3.3 V, T = 27 C, avt = 5e-09 V*m, abeta = 7e-09 m, "
        "mismatch_dl = 1.5e-07 m, mismatch_dw = -1e-07 m",
        "  simulator: ngspice-45",
        "  created: 2026-12-01",
        "  generator: a test",
        "",
        "Grid: 4 x 3 x 5 x 41 = 2,460 points",
    ]

    assert lines[-5:] == [
        "",
        "Carries 3 quantities",
        "  id gm gds",
        "",
        "Not read by moslut: GAIN",
    ]


def test_format_description_of_a_table_without_a_name(tmp_path):
    axes = _axes(n_vsb=1)

    # A PFET's VGS axis starts at -0.0 once it is negated, and we print
    # that as 0 V.
    axes["VGS"][0] = -0.0

    path = database.write(
        tmp_path / "anonymous.npz",
        axes=axes,
        arrays={
            name: values
            for name, values in reduced_arrays(**axes).items()
            if name in MINIMAL_ARRAYS
        },
        meta={"device_type": "pfet", "W": W_CHAR},
    )

    lines = database.format_description(database.describe(path))

    assert lines[1] == "  pfet unnamed device at corner unspecified"
    assert lines[3] == "  W = 2 um"
    assert "  VSB    1   0 V" in lines
    assert "  VGS   41   0 V to 3.3 V" in lines


# ----------------------------------------------------------------------
# check(): what a table offers
# ----------------------------------------------------------------------

FEATURES = (
    "sizing by gm/ID, gain, output resistance, current density",
    "body effect (gmb), for the source follower, the cascode and the "
    "telescopic OTA",
    "threshold voltage, for common-mode range limits",
    "saturation mask (use_valid)",
    "terminal capacitances, for Miller effect, poles and bandwidth",
    "transit frequency fT",
    "mismatch (Pelgrom coefficients)",
    "supply voltage",
)

NO_PELGROM = (False, "none recorded, but they can be given to DesignKit")

OFFERS = {
    "synthetic_nfet_path": (
        (True, ""),
        (True, ""),
        (True, ""),
        (True, "from the model's overdrive vov, as there is no vdsat"),
        (False, "only the intrinsic matrix without the overlap or junction "
                "terms, so bandwidths come out optimistic"),
        (False, "only ft_est, from the intrinsic gate capacitance"),
        NO_PELGROM,
        (False, "none recorded"),
    ),
    "extended_nfet_path": (
        (True, ""),
        (True, ""),
        (True, ""),
        (True, "from the model's vdsat"),
        (True, "assembled from the intrinsic matrix, the overlaps and the "
               "junctions"),
        (True, "gm over the total gate capacitance"),
        NO_PELGROM,
        (False, "none recorded"),
    ),
    "minimal_nfet_path": (
        (True, ""),
        (False, "no gmb"),
        (False, "no vth"),
        (True, "from V* = 2 ID/gm, as there is neither vdsat nor vov"),
        (False, "no cgs_tot, cgd_tot, cdb_tot or csb_tot"),
        (False, "no gate capacitance"),
        NO_PELGROM,
        (True, "3.3 V"),
    ),
    "totals_nfet_path": (
        (True, ""),
        (True, ""),
        (True, ""),
        (True, "from V* = 2 ID/gm, as there is neither vdsat nor vov"),
        (True, "stored as totals"),
        (True, "gm over the total gate capacitance"),
        NO_PELGROM,
        (True, "3.3 V"),
    ),
}


@pytest.mark.parametrize("fixture", sorted(OFFERS))
def test_check_says_what_each_table_offers(request, fixture):
    report = database.check(request.getfixturevalue(fixture))

    assert report.offers == [
        (feature, *offer) for feature, offer in zip(FEATURES, OFFERS[fixture])
    ]


def test_check_offers_mismatch_only_with_both_pelgrom_coefficients(tmp_path):
    def mismatch(meta):
        path = _write(tmp_path / "table.npz", keep=MINIMAL_ARRAYS, meta=meta)

        offers = {
            feature: (available, detail)
            for feature, available, detail in database.check(path).offers
        }

        return offers["mismatch (Pelgrom coefficients)"]

    assert mismatch({"avt": 5e-9, "abeta": 7e-9}) == (
        True, "recorded in the table",
    )
    assert mismatch({"avt": 5e-9}) == NO_PELGROM


# What ngspice gives for a device of plain BSIM3 cards: the rows of the
# gate, the drain and the bulk against the gate, the drain and the
# source, and no cgb, cdb, csb, source row, overlaps or junctions.
BSIM3_ARRAYS = (
    "ID", "VTH", "VDSAT", "GM", "GDS", "GMB",
    "CGG", "CGD", "CGS", "CDG", "CDD", "CDS", "CBG", "CBD", "CBS",
    "QG", "QD", "QB",
)


def test_check_says_that_the_blocks_leave_out_what_a_partial_matrix_lacks(
    tmp_path,
):
    from moslut import blocks
    from moslut.design import DesignKit

    path = _write(tmp_path / "bsim3.npz", keep=BSIM3_ARRAYS)

    offers = {
        feature: (available, detail)
        for feature, available, detail in database.check(path).offers
    }

    assert offers[FEATURES[4]] == (
        False,
        "only the intrinsic matrix without the overlap or junction terms, "
        "so bandwidths come out optimistic, and there is no cdb_tot or "
        "csb_tot, so the blocks leave out those that need them",
    )

    # The blocks do leave them out, where check() used to say only that
    # they come out optimistic.
    lut = MOSLUT(path)
    kit = DesignKit(nmos=lut, pmos=lut, VDD=3.3)

    result = blocks.common_source(
        kit, load="current_source", ID=50e-6, gm_id=12.0, L=1e-6,
        CL=1e-12, V_out_dc=1.5, gm_id_load=10.0, L_load=1e-6,
    )

    assert not {"C_out", "f_3db", "GBW"} & set(result)
    assert any("lacks cdb_tot" in warning for warning in result["warnings"])


# ----------------------------------------------------------------------
# check(): numbers that look wrong
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "fixture",
    [
        "synthetic_nfet_path",
        "synthetic_pfet_path",
        "extended_nfet_path",
        "extended_pfet_path",
        "minimal_nfet_path",
        "minimal_pfet_path",
        "totals_nfet_path",
        "totals_pfet_path",
    ],
)
def test_check_finds_nothing_wrong_with_a_good_table(request, fixture):
    report = database.check(request.getfixturevalue(fixture))

    assert report.ok
    assert report.errors == []
    assert report.warnings == []
    assert str(report).endswith("Nothing looks wrong.\n")


def test_check_finds_nothing_wrong_with_a_float32_table(tmp_path):
    report = database.check(_write(tmp_path / "f32.npz", dtype="float32"))

    assert report.warnings == []


def _shortest_negated(arrays):
    current = np.array(arrays["ID"])
    current[0] = -current[0]

    return current


WARNINGS = [
    pytest.param(
        _scaled(-1.0, "ID"), {}, {},
        ["ID is negative at 100 % of the grid. Both polarities are stored "
         "as positive magnitudes, so this looks like the signed current of "
         "a PFET."],
        id="signed pfet current",
    ),
    pytest.param(
        _replaced("ID", _shortest_negated), {}, {},
        ["ID is negative at 25 % of the grid, while it is stored as a "
         "positive magnitude."],
        id="current negative at one length",
    ),
    pytest.param(
        _scaled(-1.0, "GM"), {}, {},
        ["gm is zero or negative at 100 % of the points that carry "
         "current, while it is expected to be positive for either "
         "polarity."],
        id="gm negative",
    ),
    pytest.param(
        _scaled(-1.0, "GDS"), {}, {},
        ["gds is zero or negative at 100 % of the points that carry "
         "current, while it is expected to be positive for either "
         "polarity."],
        id="gds negative",
    ),
    pytest.param(
        _scaled(1e6, "ID", "GM", "GDS"), {}, {},
        ["mA per um of width, which is more than a MOSFET carries. ID may "
         "not be in amperes, or W may not be in metres."],
        id="current in microamperes",
    ),
    pytest.param(
        _scaled(2.0, "GM"), {}, {},
        ["which is above the 49.8 1/V that q/kT allows even at -40 C. gm "
         "and ID are in different units, or they are not from the same "
         "sweep."],
        id="gm over id above q/kT",
    ),
    pytest.param(
        _scaled(1.5, "GM"), {"temperature": 27.0}, {},
        ["which is above the 38.7 1/V that q/kT allows at 27 C."],
        id="gm over id above q/kT at 27 C",
    ),
    pytest.param(
        lambda arrays: {
            name: np.swapaxes(values, 1, 2) for name, values in arrays.items()
        },
        {}, {"n_vsb": 5, "n_vds": 5},
        ["ID does not rise with the drain voltage at 100 % of the "
         "neighbouring grid points along VDS. The arrays may be indexed in "
         "another order than [L, VSB, VDS, VGS], or the VDS axis may be "
         "reversed.",
         "ID does not fall as the body bias grows at 100 % of the "
         "neighbouring grid points along VSB."],
        id="transposed",
    ),
    pytest.param(
        lambda arrays: {
            name: values[..., ::-1] for name, values in arrays.items()
        },
        {}, {},
        ["ID does not rise with the gate voltage at 100 % of the "
         "neighbouring grid points along VGS. The arrays may be indexed in "
         "another order than [L, VSB, VDS, VGS], or the VGS axis may be "
         "reversed."],
        id="reversed VGS",
    ),
    pytest.param(
        _scaled(1.01, "CGS"), {}, {},
        ["The gate row of the capacitance matrix does not sum to zero",
         "so charge is not conserved. The intrinsic matrix is stored with "
         "the model's own signs."],
        id="row does not sum to zero",
    ),
    pytest.param(
        _replaced("CGD", lambda arrays: arrays["CGD_TOT"]), {}, {},
        ["cgd is positive almost everywhere, while in the intrinsic matrix "
         "dQ/dV it is negative. If these are positive terminal "
         "capacitances that already include the overlap, store them as "
         "the _TOT arrays instead.",
         "The gate row of the capacitance matrix does not sum to zero"],
        id="positive cgd",
    ),
    pytest.param(
        _scaled(-1.0, "CGD_TOT"), {}, {},
        ["cgd_tot is negative at 100 % of the grid, while it is a physical "
         "capacitance and is stored as a positive value."],
        id="negative total",
    ),
    pytest.param(
        _scaled(-1.0, "CGDO"), {}, {},
        ["cgdo is negative at 100 % of the grid, while it is a physical "
         "capacitance and is stored as a positive value."],
        id="negative overlap",
    ),
    pytest.param(
        _replaced("GM", lambda arrays: _set(arrays["GM"], (0, 0, 0, 5),
                                            np.nan)),
        {}, {},
        ["gm is NaN or infinite at 0.0407 % of the grid, and so is "
         "anything interpolated near those points."],
        id="nan in gm",
    ),
    pytest.param(
        _replaced("VTH", lambda arrays: _set(arrays["VTH"], 1, np.inf)),
        {}, {},
        ["vth is NaN or infinite at 25 % of the grid, and so is anything "
         "interpolated near those points."],
        id="infinity in vth",
    ),
    pytest.param(
        _scaled(-1.0, "GMB"), {}, {},
        ["gmb is negative at most of the points that carry current, while "
         "both polarities are stored as positive magnitudes."],
        id="negative gmb",
    ),
    pytest.param(
        _scaled(-1.0, "VTH"), {}, {},
        ["The threshold is negative at most of the points that carry "
         "current, while both polarities are stored as positive "
         "magnitudes."],
        id="signed pfet threshold",
    ),
]


@pytest.mark.parametrize("arrays, meta, grid, expected", WARNINGS)
def test_check_warns_about_numbers_that_look_wrong(
    tmp_path, arrays, meta, grid, expected
):
    """
    Each table carries every array and differs from a good one in one
    way. We check that the warning for it appears, that it is the only
    thing check() objects to, and that the good table on the same grid
    raises no warning at all.
    """

    good = database.check(_write(tmp_path / "good.npz", meta=meta, **grid))

    broken = database.check(
        _write(tmp_path / "broken.npz", arrays=arrays, meta=meta, **grid)
    )

    assert good.warnings == []

    # Numbers that look wrong still leave a table that can be used.
    assert broken.ok

    for text in expected:
        assert any(text in warning for warning in broken.warnings), text

    for warning in broken.warnings:
        assert any(text in warning for text in expected), warning


def test_check_warns_about_a_width_in_micrometres(tmp_path):
    """
    write() refuses a width in micrometres, so we make the file without
    it, as a table brought from elsewhere might be.
    """

    good = _write(tmp_path / "good.npz")
    path = _rewrite(good, tmp_path / "micrometres.npz", W=2.0, W_EFF=1.98)

    report = database.check(path)

    assert database.check(good).warnings == []

    assert len(report.warnings) == 1
    assert report.warnings[0].endswith(
        "nA per um of width, which is far below what a device biased up "
        "to its supply carries. ID may not be in amperes, or W may not be "
        "in metres."
    )


def test_check_notes_what_limits_the_table(tmp_path):
    report = database.check(
        _write(tmp_path / "coarse.npz", meta={"corner": None}, n_vsb=1)
    )

    assert report.ok
    assert report.warnings == []

    assert report.notes == [
        "VSB has the single value 0 V, so every query must be made at "
        "exactly that value.",
        "The VGS grid steps by up to 82.5 mV. ID is interpolated linearly "
        "between grid points, which is coarse in weak inversion (where ID "
        "is exponential) for steps above about 25 mV.",
        "No process corner is recorded.",
    ]


def test_check_says_nothing_about_a_fine_grid(tmp_path):
    report = database.check(_write(tmp_path / "fine.npz", n_vgs=133))

    assert report.problems == []
    assert str(report).endswith("Nothing looks wrong.\n")


def test_check_notes_the_members_moslut_does_not_read(tmp_path):
    path = _rewrite(
        _write(tmp_path / "table.npz", keep=MINIMAL_ARRAYS),
        tmp_path / "extra.npz",
        GAIN=np.ones(3),
        comment="measured on Tuesday",
    )

    report = database.check(path)

    assert report.ok
    assert (
        "These members are not read by moslut: GAIN, comment."
        in report.notes
    )


# ----------------------------------------------------------------------
# check(): tables that can't be used
# ----------------------------------------------------------------------

def test_check_reports_a_defect_as_an_error(tmp_path, synthetic_nfet_path):
    path = _rewrite(synthetic_nfet_path, tmp_path / "defective.npz",
                    GM=np.zeros((4, 3, 5, 40)))

    report = database.check(path)

    assert not report.ok
    assert report.errors == [
        "defective.npz: GM has shape (4, 3, 5, 40), but the axes make the "
        "grid (4, 3, 5, 41)."
    ]

    # The table is not loaded, so there is nothing to offer.
    assert report.offers == []

    text = str(report)

    assert text.startswith(str(path))
    assert "\nErrors\n  - defective.npz: GM has shape" in text
    assert "Nothing looks wrong." not in text


@pytest.mark.parametrize(
    "changes, error",
    [
        ({"VGS": np.linspace(3.3, 0.0, 41)},
         "refused.npz: the VGS axis is not strictly increasing."),
        ({"VSB": np.array([0.0, np.nan, 1.0])},
         "refused.npz: the VSB axis holds NaN or infinity."),
        ({"L": np.zeros(0)},
         "refused.npz: the L axis is empty."),
        ({"W": 0.0},
         "refused.npz: W is 0, but a width must be positive."),
    ],
    ids=["decreasing axis", "nan in an axis", "empty axis", "zero width"],
)
def test_check_reports_what_the_loader_refuses(
    tmp_path, synthetic_nfet_path, changes, error
):
    # describe() finds what MOSLUT would refuse, so check() and
    # `moslut info` name the file along with the defect.
    path = _rewrite(synthetic_nfet_path, tmp_path / "refused.npz", **changes)

    report = database.check(path)

    assert not report.ok
    # An empty axis also makes every grid array the wrong shape.
    assert report.errors[0] == error
    assert report.offers == []


def test_check_reports_a_missing_file(tmp_path):
    report = database.check(tmp_path / "absent.npz")

    assert report.info is None
    assert report.errors == [f"No file at {tmp_path / 'absent.npz'}."]
    assert str(report) == f"Errors\n  - No file at {tmp_path / 'absent.npz'}.\n"


def test_check_reports_a_file_that_is_not_an_archive(tmp_path):
    path = tmp_path / "notes.npz"
    path.write_text("these are not the numbers you are looking for")

    report = database.check(path)

    assert report.info is None
    assert report.errors == [
        f"{path} is not a moslut table: it is not an .npz archive."
    ]


# ----------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------

def test_report_sorts_its_problems_by_severity():
    report = database.Report(
        path=Path("table.npz"),
        problems=[
            ("note", "a note"),
            ("error", "an error"),
            ("warning", "a warning"),
            ("note", "another note"),
        ],
    )

    assert report.errors == ["an error"]
    assert report.warnings == ["a warning"]
    assert report.notes == ["a note", "another note"]
    assert not report.ok


def test_report_with_warnings_but_no_errors_is_ok():
    report = database.Report(
        path=Path("table.npz"),
        problems=[("warning", "a warning"), ("note", "a note")],
    )

    assert report.ok


def test_report_text_lists_offers_then_problems():
    report = database.Report(
        path=Path("table.npz"),
        offers=[
            ("sizing by gm/ID", True, ""),
            ("body effect (gmb)", False, "no gmb"),
        ],
        problems=[
            ("note", "No process corner is recorded."),
            ("warning", "gm is zero or negative."),
            ("error", "The file is truncated."),
        ],
    )

    assert str(report) == report.format()

    assert str(report) == (
        "What it offers\n"
        "  yes  sizing by gm/ID\n"
        "  no   body effect (gmb): no gmb\n"
        "\n"
        "Errors\n"
        "  - The file is truncated.\n"
        "\n"
        "Looks wrong\n"
        "  - gm is zero or negative.\n"
        "\n"
        "Notes\n"
        "  - No process corner is recorded.\n"
    )


def test_report_text_says_when_nothing_looks_wrong():
    assert str(database.Report(path=Path("table.npz"))) == (
        "Nothing looks wrong.\n"
    )

    report = database.Report(
        path=Path("table.npz"),
        problems=[("note", "No process corner is recorded.")],
    )

    assert str(report) == (
        "Notes\n"
        "  - No process corner is recorded.\n"
        "\n"
        "Nothing looks wrong.\n"
    )


# ----------------------------------------------------------------------
# check_capacitance_rows()
# ----------------------------------------------------------------------

def _matrix(*, W=W_CHAR, dtype="float64"):
    arrays = build_arrays(**_axes(), W=W)

    return {
        name: values.astype(dtype)
        for name, values in arrays.items()
        if database.BY_ARRAY[name].group == "matrix"
    }


@pytest.mark.parametrize("dtype", ["float64", "float32"])
def test_rows_of_a_conserving_matrix_pass(dtype):
    rows = database.check_capacitance_rows(_matrix(dtype=dtype))

    assert list(rows) == ["Gate", "Drain", "Source", "Bulk"]

    for name, row in rows.items():
        assert set(row) == {"absolute", "relative", "ok"}
        assert row["ok"], name

        # A row sums to zero to the round-off of the storage type.
        assert row["relative"] < 10 * np.finfo(dtype).eps, name


def test_float32_rows_are_judged_against_float32_round_off():
    """
    On a wide device the residual of a float32 row is well above the
    absolute floor, so only the tolerance decides, and the float64
    tolerance would call every row of a good float32 matrix broken.
    """

    matrix = _matrix(W=1e-3, dtype="float32")

    rows = database.check_capacitance_rows(matrix)

    for name, row in rows.items():
        assert row["absolute"] > 1e-21, name
        assert row["ok"], name

    strict = database.check_capacitance_rows(
        matrix,
        tolerance=1e4 * np.finfo(np.float64).eps,
    )

    for name, row in strict.items():
        assert not row["ok"], name


def test_a_row_that_does_not_sum_to_zero_is_flagged():
    matrix = _matrix()
    matrix["CGS"] = 1.01 * matrix["CGS"]

    rows = database.check_capacitance_rows(matrix)

    assert not rows["Gate"]["ok"]
    assert rows["Gate"]["relative"] == pytest.approx(0.01, rel=0.05)

    for name in ("Drain", "Source", "Bulk"):
        assert rows[name]["ok"], name


def test_a_row_with_a_missing_entry_is_skipped():
    matrix = _matrix()
    del matrix["CDB"]

    assert list(database.check_capacitance_rows(matrix)) == [
        "Gate", "Source", "Bulk",
    ]


def test_residuals_below_the_absolute_floor_are_not_flagged():
    """
    A residual below 1e-21 F is round-off rather than capacitance, so a
    row of terms of tens of attofarads that misses zero by a part in
    1e5 still passes, while it would fail on the relative test alone.
    """

    matrix = {name: 4e-3 * values for name, values in _matrix().items()}
    matrix["CGS"] = (1.0 + 1e-5) * matrix["CGS"]

    rows = database.check_capacitance_rows(matrix)

    assert rows["Gate"]["relative"] > 1e4 * np.finfo(np.float64).eps
    assert rows["Gate"]["absolute"] < 1e-21
    assert rows["Gate"]["ok"]

    rows = database.check_capacitance_rows(matrix, absolute_floor=0.0)

    assert not rows["Gate"]["ok"]


# ----------------------------------------------------------------------
# One value per name, whatever its case
# ----------------------------------------------------------------------

def test_write_refuses_an_axis_given_twice_in_two_cases(tmp_path):
    table = _table()
    table["axes"]["vgs"] = table["axes"]["VGS"]

    with pytest.raises(ValueError, match="The VGS axis was given twice."):
        database.write(tmp_path / "twice.npz", **table)

    assert not list(tmp_path.iterdir())


def test_write_refuses_a_meta_key_given_twice_in_two_cases(tmp_path):
    table = _table()
    table["meta"].update({"vdd": 3.3, "VDD": 5.0})

    with pytest.raises(ValueError, match="'VDD' was given twice in meta."):
        database.write(tmp_path / "twice.npz", **table)

    assert not list(tmp_path.iterdir())


def test_capacitance_rows_report_plain_booleans(extended_lut):
    import json

    matrix = {
        name.upper(): extended_lut.get(name)
        for name in extended_lut.primitives
        if database.BY_KEY[name].group == "matrix"
    }

    report = database.check_capacitance_rows(matrix)

    assert all(type(row["ok"]) is bool for row in report.values())

    json.dumps(report)


def test_check_says_when_the_totals_are_partly_stored(tmp_path):
    path = _write(
        tmp_path / "mixed.npz",
        keep=(
            "ID", "GM", "GDS", "CGD_TOT", "CGS", "CGSO", "CDB", "CAPBD",
            "CSB", "CAPBS",
        ),
    )

    offers = {feature: (available, detail)
              for feature, available, detail in database.check(path).offers}

    available, detail = offers[
        "terminal capacitances, for Miller effect, poles and bandwidth"
    ]

    assert available
    assert detail.startswith("partly stored as totals")


def test_check_reports_damaged_data_as_an_error(tmp_path):
    path = _write(tmp_path / "damaged.npz")

    # We spoil the compressed bytes of one array while its header, which
    # describe() reads, stays intact.
    import zipfile

    with zipfile.ZipFile(path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
        infos = {info.filename: info for info in archive.infolist()}

    damaged = tmp_path / "damaged_copy.npz"

    with zipfile.ZipFile(damaged, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(infos[name], data)

    raw = bytearray(damaged.read_bytes())
    start = raw.find(b"GM.npy")
    raw[start + 400:start + 420] = bytes(20)
    damaged.write_bytes(bytes(raw))

    report = database.check(damaged)

    assert not report.ok
    assert report.errors


# ----------------------------------------------------------------------
# A damaged or unreadable file, and what MOSLUT would refuse
# ----------------------------------------------------------------------

def _damage_member(source, target, member):
    """
    Copy `source` to `target` with one byte of the compressed data of
    `member` flipped, and return `target`.
    """

    import zipfile

    with zipfile.ZipFile(source) as archive:
        entry = archive.getinfo(member)

    raw = bytearray(Path(source).read_bytes())
    start = (
        entry.header_offset + 30 + len(entry.filename) + len(entry.extra)
    )
    raw[start + min(20, entry.compress_size - 1)] ^= 0xFF
    target.write_bytes(bytes(raw))

    return target


@pytest.mark.parametrize("member", ["L.npy", "device_type.npy", "VGS.npy"])
def test_check_reports_a_damaged_small_member_with_the_file(
    tmp_path, minimal_nfet_path, member
):
    path = _damage_member(minimal_nfet_path, tmp_path / "damaged.npz",
                          member)

    with pytest.raises(ValueError, match=re.escape(str(path))):
        database.describe(path)

    report = database.check(path)

    assert not report.ok
    (error,) = report.errors
    assert error.startswith(f"{path} is not a moslut table: its member")


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="root can read any file",
)
def test_check_reports_a_file_it_may_not_read_and_goes_on(
    tmp_path, minimal_nfet_path
):
    path = tmp_path / "locked.npz"
    path.write_bytes(Path(minimal_nfet_path).read_bytes())
    path.chmod(0)

    try:
        report = database.check(path)
    finally:
        path.chmod(0o600)

    (error,) = report.errors
    assert error.startswith(f"{path} cannot be read: ")


def test_describe_says_a_directory_is_not_a_table(tmp_path):
    folder = tmp_path / "tables.npz"
    folder.mkdir()

    with pytest.raises(ValueError) as caught:
        database.describe(folder)

    assert str(caught.value) == (
        f"{folder} is not a moslut table: it is a directory, not a table "
        f"file."
    )


def test_check_refuses_a_table_without_current(tmp_path):
    # A sweep that failed can leave zeros behind, and nothing can be
    # sized from them, so --strict must not pass it.
    path = _write(
        tmp_path / "zeros.npz",
        keep=MINIMAL_ARRAYS,
        arrays=lambda arrays: {
            **arrays,
            "ID": np.zeros_like(arrays["ID"]),
            "GM": np.zeros_like(arrays["GM"]),
        },
    )

    report = database.check(path)

    assert not report.ok
    assert report.errors == [
        "ID is zero or not finite at every point of the grid, so nothing "
        "can be sized from this table."
    ]


def _signed_pfet(source, target):
    """A PFET table stored with its signed VGS and VDS sweeps."""

    with np.load(source) as data:
        members = {name: data[name] for name in data.files}

    changes = {
        "device_type": np.array("pfet"),
        "VGS": -members["VGS"][::-1],
        "VDS": -members["VDS"][::-1],
    }

    for name, value in members.items():
        if value.ndim == 4:
            changes[name] = value[:, :, ::-1, ::-1]

    return _rewrite(source, target, **changes)


def test_check_says_a_signed_pfet_sweep_breaks_the_convention(
    tmp_path, synthetic_nfet_path
):
    path = _signed_pfet(synthetic_nfet_path, tmp_path / "signed.npz")

    report = database.check(path)

    assert report.warnings[:2] == [
        "The VGS axis runs from -3.3 V to 0 V. Voltages are stored as "
        "magnitudes for either polarity, so a PFET's signed sweep must be "
        "negated, and the axis and the arrays along it reversed.",
        "The VDS axis runs from -3 V to -200 mV. Voltages are stored as "
        "magnitudes for either polarity, so a PFET's signed sweep must be "
        "negated, and the axis and the arrays along it reversed.",
    ]
    # The axes aren't in the wrong order, so we don't say they may be.
    assert not any("may be reversed" in text for text in report.warnings)


def test_write_refuses_a_drain_sweep_that_never_rises_above_zero(tmp_path):
    table = _table(keep=MINIMAL_ARRAYS)
    table["axes"]["VDS"] = -table["axes"]["VDS"][::-1]

    with pytest.raises(ValueError) as caught:
        database.write(tmp_path / "signed.npz", **table)

    assert str(caught.value) == (
        "The VDS axis runs from -3 V to -200 mV. Voltages are stored as "
        "magnitudes for either polarity, so a PFET's signed sweep must be "
        "negated, and the axis and the arrays along it reversed."
    )


# ----------------------------------------------------------------------
# check(): a table with only some of the capacitance parts
# ----------------------------------------------------------------------

_MATRIX = ("CGG", "CGD", "CGS", "CGB", "CDG", "CDD", "CDS", "CDB",
           "CSG", "CSD", "CSS", "CSB", "CBG", "CBD", "CBS", "CBB")


@pytest.mark.parametrize(
    "extra, detail",
    [
        (("CGDO", "CGSO"),
         "cgs_tot and cgd_tot, while cdb and csb are intrinsic only, so "
         "the bandwidths that use them come out optimistic"),
        (("CAPBD", "CAPBS"),
         "cdb_tot and csb_tot, while cgs and cgd are intrinsic only, so "
         "the bandwidths that use them come out optimistic"),
        (("CGD_TOT",),
         "cgd_tot, while cgs, cdb and csb are intrinsic only, so the "
         "bandwidths that use them come out optimistic"),
    ],
    ids=["overlaps only", "junctions only", "cgd_tot only"],
)
def test_check_names_the_capacitances_without_their_partners(
    tmp_path, extra, detail
):
    # lut.capacitance_form() is the judge, so check() says what the
    # blocks and the interface say about the same table.
    path = _write(tmp_path / "partial.npz",
                  keep=MINIMAL_ARRAYS + _MATRIX + extra)

    offers = {feature: (available, text)
              for feature, available, text in database.check(path).offers}

    assert offers[
        "terminal capacitances, for Miller effect, poles and bandwidth"
    ] == (False, detail)
