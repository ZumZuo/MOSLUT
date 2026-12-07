"""
The RAW-to-database builder, and the decks it is paired with.

The builder cannot read the length ladder out of a RAW file -- ngspice
records the node voltages of every point but not the parameter the
deck's loop stepped -- so the deck and the builder each carry a copy of
the grid. These tests are what keeps the two copies the same.
"""

import inspect
import re
from pathlib import Path

import numpy as np
import pytest

from moslut import MOSLUT, __version__, database
from moslut.characterise import (
    DEFAULT_VSB_VALUES,
    DEVICE_VECTORS,
    GEOMETRY_VECTORS,
    INSTANCE_PARAMETERS,
    LENGTH_VECTORS,
    OPTIONAL_DEVICE_VECTORS,
    OPTIONAL_INSTANCE_PARAMETERS,
    build_lut,
    main,
    make_geometric_axis,
)


DECK_DIR = Path(__file__).resolve().parents[1] / "decks"

DECKS = {
    "nfet": DECK_DIR / "gf180mcu_nfet_03v3.spice",
    "pfet": DECK_DIR / "gf180mcu_pfet_03v3.spice",
}

W_DRAWN = 2.8e-6
W_EFFECTIVE = 2.82e-6


# ----------------------------------------------------------------------
# A fabricated sweep
# ----------------------------------------------------------------------

def _vector_names():
    """LUT array name -> RAW vector name, for everything a deck saves."""

    names = dict(DEVICE_VECTORS)
    names.update(OPTIONAL_DEVICE_VECTORS)

    for group in (INSTANCE_PARAMETERS, OPTIONAL_INSTANCE_PARAMETERS):
        for name, parameter in group.items():
            names[name] = f"@m.xm1.m0[{parameter}]"

    return names


def _marker(order, l_idx, vsb_idx, n_vds, n_vgs):
    """
    A value that says where it belongs: which quantity, which length,
    which body bias, which drain step and which gate step.
    """

    vds_idx, vgs_idx = np.meshgrid(
        np.arange(n_vds),
        np.arange(n_vgs),
        indexing="ij",
    )

    return (
        1.0e4 * (order + 1)
        + 1.0e2 * l_idx
        + 1.0e1 * vsb_idx
        + 1.0e-1 * vds_idx
        + 1.0e-3 * vgs_idx
    )


def write_sweep(
    path,
    *,
    lengths,
    vsb_values,
    VGS=(0.0, 0.5, 1.0),
    VDS=(0.1, 0.2),
    device_type="nfet",
    gate_inner=True,
    body_offset=0.0,
    title="fabricated sweep",
    command=None,
):
    """
    Write a binary RAW file shaped like a characterisation sweep: body
    bias in the outer loop, length in the inner, one plot for each
    pair, the gate swept inside the drain.

    The header has a Command line only when `command` is given, as we
    use it to check that the builder records the simulator only when
    the file names it.
    """

    sign = -1.0 if device_type == "pfet" else 1.0

    VGS = np.asarray(VGS, dtype=float)
    VDS = np.asarray(VDS, dtype=float)

    n_vds, n_vgs = len(VDS), len(VGS)

    names = _vector_names()

    with open(path, "wb") as handle:
        for vsb_idx, vsb in enumerate(vsb_values):
            for l_idx, length in enumerate(lengths):
                if gate_inner:
                    gate = np.tile(VGS, n_vds)
                    drain = np.repeat(VDS, n_vgs)
                else:
                    gate = np.repeat(VGS, n_vds)
                    drain = np.tile(VDS, n_vgs)

                n_points = n_vds * n_vgs

                columns = {
                    "v(g)": sign * gate,
                    "v(d)": sign * drain,
                    "v(b)": np.full(n_points, -sign * vsb + body_offset),
                }

                for order, (name, vector) in enumerate(names.items()):
                    columns[vector] = _marker(
                        order, l_idx, vsb_idx, n_vds, n_vgs
                    ).ravel()

                geometry = {
                    GEOMETRY_VECTORS["W_EFF"]: W_EFFECTIVE,
                    GEOMETRY_VECTORS["NF"]: 1.0,
                    LENGTH_VECTORS["L_EFF"]: length - 10e-9,
                    LENGTH_VECTORS["CGBO"]: 1e-18 * (l_idx + 1),
                }

                for vector, value in geometry.items():
                    columns[vector] = np.full(n_points, value)

                header = [
                    f"Title: {title}",
                    "Date: Thu Jan  1 00:00:00 1970",
                ]

                if command is not None:
                    header.append(f"Command: {command}")

                header += [
                    "Plotname: DC transfer characteristic",
                    "Flags: real",
                    f"No. Variables: {len(columns)}",
                    f"No. Points: {n_points}",
                    "Variables:",
                ]

                for index, vector in enumerate(columns):
                    header.append(f"\t{index}\t{vector}\tvoltage")

                header.append("Binary:")

                handle.write(
                    ("\n".join(header) + "\n").encode("latin-1")
                )

                table = np.column_stack(list(columns.values()))

                handle.write(table.astype("<f8").tobytes(order="C"))

    return path


def _build(tmp_path, raw, **options):
    options.setdefault("device_type", "nfet")
    options.setdefault("model", "nfet_test")
    options.setdefault("verbose", False)

    return build_lut(
        raw_file=raw,
        output_file=tmp_path / "out.npz",
        **options,
    )


# Three lengths -- 1.0, 1.5 and 2.25 um -- at two body biases.
SMALL = dict(L_min=1e-6, L_max=2.5e-6, L_multiplier=1.5)
SMALL_LENGTHS = make_geometric_axis(1e-6, 2.5e-6, 1.5)
SMALL_VSB = (0.0, 0.3)


# ----------------------------------------------------------------------
# The decks and the builder describe the same grid
# ----------------------------------------------------------------------

_SPICE_SCALE = {"n": 1e-9, "u": 1e-6, "m": 1e-3, "": 1.0}


def _spice_number(text):
    match = re.fullmatch(r"([0-9.]+)([num]?)", text.strip())

    assert match, f"not a number this test understands: {text!r}"

    return float(match.group(1)) * _SPICE_SCALE[match.group(2)]


def _deck_setting(deck, pattern):
    found = re.findall(pattern, deck, flags=re.MULTILINE)

    assert len(found) == 1, f"{pattern!r} matched {len(found)} times"

    return _spice_number(found[0])


def _deck_grid(device):
    deck = DECKS[device].read_text()

    body = "vsb" if device == "nfet" else "vbs"

    lengths = make_geometric_axis(
        _deck_setting(deck, r"^\s*let L = (\S+)$"),
        _deck_setting(deck, r"^\s*let L_stop = (\S+)$"),
        _deck_setting(deck, r"^\s*let L_mul = (\S+)$"),
    )

    start = _deck_setting(deck, rf"^\s*let {body}_val = (\S+)$")
    step = _deck_setting(deck, rf"^\s*let {body}_step = (\S+)$")
    stop = _deck_setting(deck, rf"^\s*let {body}_stop = (\S+)$")

    count = int(round((stop - start) / step)) + 1

    return {
        "width": _deck_setting(deck, r"^\.param W_val=(\S+)$"),
        "lengths": lengths,
        "vsb": start + step * np.arange(count),
    }


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_builder_defaults_are_the_grid_the_deck_sweeps(device):
    grid = _deck_grid(device)

    defaults = {
        name: parameter.default
        for name, parameter in inspect.signature(
            build_lut
        ).parameters.items()
    }

    assert defaults["W_char"] == pytest.approx(grid["width"])

    assert np.allclose(
        make_geometric_axis(
            defaults["L_min"],
            defaults["L_max"],
            defaults["L_multiplier"],
        ),
        grid["lengths"],
        rtol=1e-12,
    )

    assert np.allclose(DEFAULT_VSB_VALUES, grid["vsb"])

    # 280 nm to 10 um in steps of x1.05, at seven body biases.
    assert len(grid["lengths"]) == 74
    assert len(grid["vsb"]) == 7


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_deck_saves_every_vector_the_builder_reads(device):
    deck = DECKS[device].read_text()

    saved = set(re.findall(r"@m\.xm1\.m0\[(\w+)\]", deck))

    wanted = set(INSTANCE_PARAMETERS.values()) | set(
        OPTIONAL_INSTANCE_PARAMETERS.values()
    )

    for group in (
        DEVICE_VECTORS,
        OPTIONAL_DEVICE_VECTORS,
        GEOMETRY_VECTORS,
        LENGTH_VECTORS,
    ):
        for vector in group.values():
            wanted.update(re.findall(r"\[(\w+)\]", vector))

    assert wanted <= saved, sorted(wanted - saved)


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_deck_runs_ngspice_on_one_thread(device):
    """
    With one transistor, ngspice's OpenMP threads have nothing to share
    and spend the run waking each other. Measured on four plots of this
    sweep, the default took 18 s and one thread 1 s, for the same
    numbers -- so a deck that loses this line still works, only many
    times slower, and nothing else would notice.
    """

    control = DECKS[device].read_text().split(".control", 1)[1]

    assert "\nset num_threads=1\n" in control

    # Set before the sweeps begin, which is the arrangement measured.
    assert control.index("set num_threads=1") < control.index("while ")


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_cli_defaults_convert_a_sweep_on_the_deck_grid(tmp_path, device):
    grid = _deck_grid(device)

    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=grid["lengths"],
        vsb_values=grid["vsb"],
        device_type=device,
    )

    out = tmp_path / "lut.npz"

    assert main(
        [device, "--raw", str(raw), "--out", str(out), "--quiet"]
    ) == 0

    with np.load(out) as data:
        assert np.allclose(data["L"], grid["lengths"], rtol=1e-12)
        assert np.allclose(data["VSB"], grid["vsb"])
        assert float(data["W"]) == pytest.approx(grid["width"])
        assert data["GM"].shape == (74, 7, 2, 3)
        assert str(data["model"]) == f"{device}_03v3"


# ----------------------------------------------------------------------
# Placement
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_every_plot_lands_on_its_grid_point(tmp_path, device):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        device_type=device,
    )

    built = _build(
        tmp_path,
        raw,
        device_type=device,
        VSB_values=SMALL_VSB,
        **SMALL,
    )

    axes = built["axes"]

    # Both devices are stored as positive, ascending magnitudes.
    assert np.allclose(axes["VGS"], [0.0, 0.5, 1.0])
    assert np.allclose(axes["VDS"], [0.1, 0.2])
    assert np.allclose(axes["VSB"], SMALL_VSB)
    assert np.allclose(axes["L"], SMALL_LENGTHS)

    n_l, n_vsb = len(SMALL_LENGTHS), len(SMALL_VSB)

    names = list(_vector_names())

    assert set(built["arrays"]) == set(names)

    for order, name in enumerate(names):
        array = built["arrays"][name]

        assert array.shape == (n_l, n_vsb, 2, 3)

        for l_idx in range(n_l):
            for vsb_idx in range(n_vsb):
                assert np.allclose(
                    array[l_idx, vsb_idx],
                    _marker(order, l_idx, vsb_idx, 2, 3),
                    rtol=1e-12,
                ), (name, l_idx, vsb_idx)


def test_geometry_is_stored_once_and_the_database_loads(tmp_path):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
    )

    built = _build(
        tmp_path,
        raw,
        W_char=W_DRAWN,
        VSB_values=SMALL_VSB,
        corner="ff",
        dtype="float32",
        **SMALL,
    )

    geometry = built["geometry"]

    assert geometry["W_EFF"] == pytest.approx(W_EFFECTIVE)
    assert geometry["NF"] == 1.0
    assert np.allclose(geometry["L_EFF"], SMALL_LENGTHS - 10e-9)
    assert np.allclose(geometry["CGBO"], [1e-18, 2e-18, 3e-18])

    lut = MOSLUT.load(built["output_file"])

    assert lut.device_type == "nfet"
    assert lut.model == "nfet_test"
    assert lut.corner == "ff"
    assert lut.W == pytest.approx(W_DRAWN)
    assert lut.W_eff == pytest.approx(W_EFFECTIVE)
    assert str(lut.dtype) == "float32"
    assert np.allclose(lut.L, SMALL_LENGTHS)


# ----------------------------------------------------------------------
# A file that is not what the options describe is refused
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "L_max, first_wrong_plot",
    [
        # A ladder of four lengths: plot 3 is taken for the fourth
        # length at the first body bias, and is the first at the second.
        (4e-6, 3),
        # A ladder of two: plot 2 is taken for the first length at the
        # second body bias, and is the third at the first.
        (2e-6, 2),
    ],
)
def test_ladder_of_the_wrong_size_is_caught_by_the_body_bias(
    tmp_path, L_max, first_wrong_plot
):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
    )

    with pytest.raises(ValueError) as caught:
        _build(
            tmp_path,
            raw,
            VSB_values=SMALL_VSB,
            L_min=1e-6,
            L_max=L_max,
            L_multiplier=1.5,
        )

    message = str(caught.value)

    assert f"Body-bias mismatch in plot {first_wrong_plot}" in message
    assert "length ladder" in message


def test_plot_count_is_checked_when_the_body_bias_cannot_tell(tmp_path):
    # One body bias only, so every plot carries the bias it should
    # whatever the ladder; the count is the remaining evidence.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=(0.0,),
    )

    with pytest.raises(ValueError, match="implies 3 lengths"):
        _build(
            tmp_path,
            raw,
            VSB_values=(0.0,),
            L_min=1e-6,
            L_max=4e-6,
            L_multiplier=1.5,
        )

    with pytest.raises(ValueError, match="more than the expected 2 plots"):
        _build(
            tmp_path,
            raw,
            VSB_values=(0.0,),
            L_min=1e-6,
            L_max=2e-6,
            L_multiplier=1.5,
        )


def test_sweep_that_stopped_early_is_refused(tmp_path):
    # The second body bias has only two of its three lengths.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
    )

    plots = raw.read_bytes().split(b"Title:")[1:]

    assert len(plots) == 6

    raw.write_bytes(b"".join(b"Title:" + plot for plot in plots[:5]))

    with pytest.raises(ValueError, match="RAW file contains 5"):
        _build(tmp_path, raw, VSB_values=SMALL_VSB, **SMALL)


def test_body_bias_that_disagrees_with_the_options_is_refused(tmp_path):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
    )

    with pytest.raises(ValueError, match="Body-bias mismatch in plot 3"):
        _build(tmp_path, raw, VSB_values=(0.0, 0.2), **SMALL)


def test_drain_swept_inside_the_gate_is_refused(tmp_path):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        gate_inner=False,
    )

    with pytest.raises(ValueError, match="drain inside the gate"):
        _build(tmp_path, raw, VSB_values=SMALL_VSB, **SMALL)


@pytest.mark.parametrize(
    "written, read, named",
    [
        ("nfet", "pfet", "an NFET sweep"),
        ("pfet", "nfet", "a PFET sweep"),
    ],
)
def test_sweep_of_the_other_polarity_is_named(
    tmp_path, written, read, named
):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        device_type=written,
    )

    with pytest.raises(ValueError, match=named):
        _build(
            tmp_path,
            raw,
            device_type=read,
            VSB_values=SMALL_VSB,
            **SMALL,
        )


def test_empty_file_is_refused(tmp_path):
    raw = tmp_path / "empty.raw"
    raw.write_bytes(b"")

    with pytest.raises(ValueError, match="contains no plots"):
        _build(tmp_path, raw, VSB_values=SMALL_VSB, **SMALL)


def test_body_bias_out_of_order_is_refused_before_the_file_is_read(
    tmp_path,
):
    # An empty file would be refused for having no plots, so this
    # message can only come from a check made before the file is read.
    raw = tmp_path / "empty.raw"
    raw.write_bytes(b"")

    with pytest.raises(ValueError, match="strictly increasing, got 0.3, 0 V"):
        _build(tmp_path, raw, VSB_values=(0.3, 0.0), **SMALL)


# ----------------------------------------------------------------------
# The table is written in the format of moslut/database.py
# ----------------------------------------------------------------------

def _write_as_before(built, path, *, device_type, model, corner):
    """
    Write a built table with the single np.savez_compressed call the
    builder made before it wrote through database.write(), so that we
    can compare the two files.
    """

    axes = built["axes"]

    np.savez_compressed(
        path,
        device_type=device_type,
        technology="gf180mcu",
        model=model,
        corner=corner,
        L=axes["L"],
        VSB=axes["VSB"],
        VDS=axes["VDS"],
        VGS=axes["VGS"],
        W=W_DRAWN,
        **built["geometry"],
        **built["arrays"],
    )

    return path


@pytest.mark.parametrize("dtype", ["float64", "float32"])
@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_table_holds_what_it_held_before_the_format_writer(
    tmp_path, device, dtype
):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        device_type=device,
        command="ngspice-46",
    )

    built = _build(
        tmp_path,
        raw,
        device_type=device,
        W_char=W_DRAWN,
        VSB_values=SMALL_VSB,
        corner="ff",
        dtype=dtype,
        **SMALL,
    )

    before = _write_as_before(
        built,
        tmp_path / "before.npz",
        device_type=device,
        model="nfet_test",
        corner="ff",
    )

    # Every member is still there with the same values and dtype, and
    # the writer adds only what the format records about the table.
    with np.load(before) as old, np.load(built["output_file"]) as new:
        assert set(new.files) - set(old.files) == {
            "schema", "created", "generator", "simulator", "source",
        }
        assert set(old.files) <= set(new.files)

        for name in old.files:
            assert new[name].dtype == old[name].dtype, name
            assert np.array_equal(new[name], old[name]), name

    old_lut = MOSLUT.load(before)
    new_lut = MOSLUT.load(built["output_file"])

    assert (old_lut.schema, new_lut.schema) == (1, 2)

    assert list(new_lut.primitives) == list(old_lut.primitives)

    for key in old_lut.primitives:
        assert new_lut.get(key).dtype == old_lut.get(key).dtype, key
        assert np.array_equal(new_lut.get(key), old_lut.get(key)), key

    for name in ("L", "VSB", "VDS", "VGS", "L_eff", "CGBO_L"):
        assert np.array_equal(getattr(new_lut, name), getattr(old_lut, name))

    for name in (
        "device_type", "technology", "model", "corner", "label",
        "W", "W_eff", "nf", "dW",
    ):
        assert getattr(new_lut, name) == getattr(old_lut, name), name


def test_table_records_the_simulator_and_the_raw_file(tmp_path):
    raw = write_sweep(
        tmp_path / "nfet_sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        title="** moslut characterisation deck: GF180MCU nfet_03v3",
        command="ngspice-46, Build Mon Jul  6 13:00:06 UTC 2026",
    )

    built = _build(tmp_path, raw, VSB_values=SMALL_VSB, **SMALL)

    provenance = MOSLUT.load(built["output_file"]).provenance

    assert provenance["simulator"] == (
        "ngspice-46, Build Mon Jul 6 13:00:06 UTC 2026"
    )

    # The name of the RAW file without the directory it was in, and the
    # first line of the deck without its comment marks.
    assert provenance["source"] == (
        "nfet_sweep.raw (title: moslut characterisation deck: GF180MCU "
        "nfet_03v3)"
    )

    assert provenance["generator"] == f"moslut {__version__}"
    assert "created" in provenance

    assert database.describe(built["output_file"])["provenance"] == provenance


def test_simulator_is_left_out_when_the_raw_file_does_not_name_it(tmp_path):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
    )

    built = _build(tmp_path, raw, VSB_values=SMALL_VSB, **SMALL)

    provenance = MOSLUT.load(built["output_file"]).provenance

    assert "simulator" not in provenance
    assert provenance["source"] == "sweep.raw (title: fabricated sweep)"


def test_output_name_without_npz_is_given_it(tmp_path):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
    )

    built = build_lut(
        raw_file=raw,
        output_file=tmp_path / "table",
        device_type="nfet",
        model="nfet_test",
        VSB_values=SMALL_VSB,
        verbose=False,
        **SMALL,
    )

    assert built["output_file"] == tmp_path / "table.npz"
    assert not (tmp_path / "table").exists()

    assert MOSLUT.load(built["output_file"]).schema == 2


def test_capacitance_check_is_the_one_in_the_format_module(tmp_path):
    from moslut import characterise

    assert characterise.check_capacitance_rows is (
        database.check_capacitance_rows
    )
    assert characterise.CAPACITANCE_ROWS is database.CAPACITANCE_ROWS

    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
    )

    built = _build(tmp_path, raw, VSB_values=SMALL_VSB, **SMALL)

    # The fabricated values are markers rather than a capacitance
    # matrix, so no row sums to zero and every one of them is flagged.
    report = built["capacitance_report"]

    assert list(report) == ["Gate", "Drain", "Source", "Bulk"]
    assert not any(entry["ok"] for entry in report.values())


def test_source_keeps_only_the_file_name_of_a_path_in_the_title(tmp_path):
    # An Xschem netlist starts with the schematic's full path, which
    # has no place in a table that may be shared.
    raw = write_sweep(
        tmp_path / "nfet_sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        title="** sch_path: /home/someone/designs/lab02/nfet_gm.sch",
    )

    built = _build(tmp_path, raw, VSB_values=SMALL_VSB, **SMALL)

    source = MOSLUT.load(built["output_file"]).provenance["source"]

    assert source == "nfet_sweep.raw (title: sch_path: nfet_gm.sch)"
    assert "/home" not in source
