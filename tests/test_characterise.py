"""
The RAW-to-database builder and the ngspice runner around it.

ngspice records the node voltages of every point but not the parameter
that the deck's loop stepped, so the builder can't read the length out
of a plot's data. A deck written by moslut puts the length and the body
bias in the title of each plot, which is how the builder places it, and
for a RAW file from an older deck without such titles the builder takes
the grid from its options. The tests here cover both, and the way the
runner turns what ngspice does silently into errors.
"""

import inspect
import os
import re

import numpy as np
import pytest

from moslut import MOSLUT, __version__, characterise, database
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


W_DRAWN = 2.8e-6
W_EFFECTIVE = 2.82e-6


# ----------------------------------------------------------------------
# A fabricated sweep
# ----------------------------------------------------------------------

def _vector_names(path="m.xm1.m0"):
    """
    LUT array name -> RAW vector name, for everything a deck saves, for
    the device at `path`.
    """

    names = dict(DEVICE_VECTORS)
    names.update(OPTIONAL_DEVICE_VECTORS)

    for group in (INSTANCE_PARAMETERS, OPTIONAL_INSTANCE_PARAMETERS):
        for name, parameter in group.items():
            names[name] = f"@m.xm1.m0[{parameter}]"

    return {
        name: vector.replace("m.xm1.m0", path) for name, vector in names.items()
    }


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
    titled=False,
    plot_order=None,
    flagged=(),
    zeros=(),
    device_path="m.xm1.m0",
):
    """
    Write a binary RAW file shaped like a characterisation sweep: body
    bias in the outer loop, length in the inner, one plot for each
    pair, the gate swept inside the drain, for the device at
    `device_path`.

    The header has a Command line only when `command` is given, as we
    use it to check that the builder records the simulator only when
    the file names it.
    """

    sign = -1.0 if device_type == "pfet" else 1.0

    VGS = np.asarray(VGS, dtype=float)
    VDS = np.asarray(VDS, dtype=float)

    n_vds, n_vgs = len(VDS), len(VGS)

    names = _vector_names(device_path)

    if plot_order is None:
        plot_order = [
            (vsb_idx, l_idx)
            for vsb_idx in range(len(vsb_values))
            for l_idx in range(len(lengths))
        ]

    with open(path, "wb") as handle:
        for vsb_idx, l_idx in plot_order:
            vsb = vsb_values[vsb_idx]
            length = lengths[l_idx]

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
                ).ravel() * (name not in zeros)

            geometry = {
                GEOMETRY_VECTORS["W_EFF"]: W_EFFECTIVE,
                GEOMETRY_VECTORS["NF"]: 1.0,
                LENGTH_VECTORS["L_EFF"]: length - 10e-9,
                LENGTH_VECTORS["CGBO"]: 1e-18 * (l_idx + 1),
            }

            for vector, value in geometry.items():
                columns[vector.replace("m.xm1.m0", device_path)] = np.full(
                    n_points, value
                )

            header = [
                f"Title: moslut l={float(length)!r} vsb={vsb:.12g}"
                if titled
                else f"Title: {title}",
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
                flag = " dims=0" if vector in flagged else ""
                header.append(f"\t{index}\t{vector}\tvoltage{flag}")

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


# Three lengths (1.0, 1.5 and 2.25 um) at two body biases.
SMALL = dict(L_min=1e-6, L_max=2.5e-6, L_multiplier=1.5)
SMALL_LENGTHS = make_geometric_axis(1e-6, 2.5e-6, 1.5)
SMALL_VSB = (0.0, 0.3)


# ----------------------------------------------------------------------
# The builder's options describe the gf180mcu profile's grid
# ----------------------------------------------------------------------

def _profile_grid(device):
    """The grid of the gf180mcu profile, which the old decks swept."""

    from moslut import pdk

    spec = pdk.load("gf180mcu").device(f"{device}_03v3")

    return {
        "width": spec.W,
        "lengths": np.asarray(spec.L),
        "vsb": np.asarray(spec.VSB),
    }


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_builder_defaults_are_the_grid_of_the_profile(device):
    grid = _profile_grid(device)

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


def test_deck_saves_every_vector_the_builder_reads():
    from moslut.ngspice_deck import QUANTITIES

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

    assert wanted <= set(QUANTITIES), sorted(wanted - set(QUANTITIES))


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_cli_defaults_convert_a_sweep_on_the_profile_grid(tmp_path, device):
    grid = _profile_grid(device)

    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=grid["lengths"],
        vsb_values=grid["vsb"],
        device_type=device,
    )

    out = tmp_path / "lut.npz"

    # The grid comes from the defaults, while the description has to be
    # given, as the RAW file doesn't record it.
    assert main([
        device, "--raw", str(raw), "--out", str(out), "--quiet",
        "--model", f"{device}_03v3", "--technology", "gf180mcu",
        "--width", "2.8e-6",
    ]) == 0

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
    # whatever the ladder, so the count is the remaining evidence.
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


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_axes_are_stored_without_the_rounding_noise_of_the_sweep(
    tmp_path, device
):
    # ngspice adds up the steps of a DC sweep, so 1.7 V comes back as
    # 1.7000000000000002 V, and a gate voltage of 0 V read with the
    # sign turned is -0.0 V.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        VGS=(-0.0, 0.1 + 0.2, 0.6),
        VDS=(0.1, 1.7000000000000002),
        device_type=device,
    )

    built = _build(
        tmp_path, raw, device_type=device, VSB_values=SMALL_VSB, **SMALL
    )

    VGS, VDS = built["axes"]["VGS"], built["axes"]["VDS"]

    assert list(VGS) == [0.0, 0.3, 0.6] and not np.signbit(VGS[0])
    assert list(VDS) == [0.1, 1.7]

    with np.load(built["output_file"]) as data:
        assert list(data["VGS"]) == [0.0, 0.3, 0.6]
        assert not np.signbit(data["VGS"][0])


def test_source_of_a_moslut_deck_leaves_out_the_title_of_a_plot(tmp_path):
    # Each plot of a moslut deck is titled with its length and body
    # bias, which says nothing about the RAW file as a whole.
    raw = write_sweep(
        tmp_path / "part1.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
    )

    built = _build(tmp_path, raw, L=None, VSB_values=None)

    assert MOSLUT(built["output_file"]).provenance["source"] == "part1.raw"


def test_the_grid_of_the_profile_is_checked_and_stored(tmp_path):
    # A grid given by its number of points has steps such as 1/3 V,
    # which ngspice adds up with a rounding error of its own, so the
    # table stores the profile's grid once the RAW file's matches it.
    VGS = np.linspace(0.0, 1.0, 4)
    noisy = VGS + np.array([0.0, 1e-12, -2e-12, 3e-12])

    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        VGS=noisy,
    )

    built = _build(
        tmp_path, raw, VSB_values=SMALL_VSB, VGS=VGS, VDS=(0.1, 0.2), **SMALL
    )

    assert np.array_equal(built["axes"]["VGS"], VGS)

    with np.load(built["output_file"]) as data:
        assert np.array_equal(data["VGS"], VGS)

    # A RAW file that lost the last gate voltage is refused before any
    # table is written.
    raw = write_sweep(
        tmp_path / "short.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        VGS=noisy[:-1],
    )
    out = tmp_path / "short.npz"

    with pytest.raises(ValueError, match=r"VGS grid in the RAW file \(3 values\)"):
        build_lut(
            raw_file=raw, output_file=out, device_type="nfet",
            VSB_values=SMALL_VSB, VGS=VGS, verbose=False, **SMALL,
        )

    assert not out.exists()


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


# ----------------------------------------------------------------------
# Plots placed by their titles
# ----------------------------------------------------------------------

def test_titled_plots_land_on_their_grid_point_in_any_order(tmp_path):
    order = [(1, 2), (0, 0), (1, 0), (0, 2), (0, 1), (1, 1)]

    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        plot_order=order,
    )

    # With no grid given, it comes from the titles.
    built = _build(tmp_path, raw, L=None, VSB_values=None)

    assert np.allclose(built["axes"]["L"], SMALL_LENGTHS, rtol=1e-12)
    assert np.allclose(built["axes"]["VSB"], SMALL_VSB)

    names = list(_vector_names())

    for l_idx in range(3):
        for vsb_idx in range(2):
            expected = _marker(names.index("GM"), l_idx, vsb_idx, 2, 3)

            assert np.allclose(built["arrays"]["GM"][l_idx, vsb_idx], expected)


def test_titled_plots_can_come_from_several_files(tmp_path):
    first = write_sweep(
        tmp_path / "a.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        plot_order=[(0, 0), (1, 0)],
    )
    second = write_sweep(
        tmp_path / "b.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        plot_order=[(0, 1), (1, 1), (0, 2), (1, 2)],
    )

    built = _build(
        tmp_path, [first, second], L=SMALL_LENGTHS, VSB_values=SMALL_VSB
    )

    assert built["arrays"]["GM"].shape == (3, 2, 2, 3)


def test_a_plot_written_twice_is_refused(tmp_path):
    # This is what ngspice writes when a step of its loop fails, which
    # is the previous plot again, under the next title. Here we write the same
    # point twice, which the deck's guard would have stopped.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        plot_order=[(0, 0), (0, 1), (0, 1), (1, 0), (1, 1), (1, 2)],
    )

    with pytest.raises(ValueError, match="twice"):
        _build(tmp_path, raw, L=SMALL_LENGTHS, VSB_values=SMALL_VSB)


def test_raw_files_of_two_runs_are_named_as_such(tmp_path):
    # A run with three jobs left _3.raw behind, and a later run with two
    # wrote _1.raw and _2.raw, which hold the lengths of _3.raw too.
    first = write_sweep(
        tmp_path / "t_1.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        plot_order=[(0, 0), (1, 0), (0, 1), (1, 1)],
    )
    second = write_sweep(
        tmp_path / "t_2.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        plot_order=[(0, 2), (1, 2)],
    )
    stale = write_sweep(
        tmp_path / "t_3.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        plot_order=[(0, 2), (1, 2)],
    )

    with pytest.raises(ValueError, match="in both t_2.raw and t_3.raw, so the"):
        _build(
            tmp_path, [first, second, stale], L=SMALL_LENGTHS,
            VSB_values=SMALL_VSB,
        )


def test_a_point_without_a_plot_is_refused(tmp_path):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        plot_order=[(0, 0), (0, 1), (0, 2), (1, 0), (1, 1)],
    )

    with pytest.raises(ValueError, match="no plot for 1 of the 6 points"):
        _build(tmp_path, raw, L=SMALL_LENGTHS, VSB_values=SMALL_VSB)


def test_a_title_off_the_grid_is_refused(tmp_path):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
    )

    with pytest.raises(ValueError, match="not a point of the grid"):
        _build(tmp_path, raw, L=SMALL_LENGTHS * 1.01, VSB_values=SMALL_VSB)


def test_vectors_ngspice_could_not_find_are_not_data(tmp_path):
    # ngspice writes zeros, flagged dims=0, for a name the device does
    # not have. An optional one is then left out, a required one is an
    # error.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        flagged={"@m.xm1.m0[qinv]"},
    )

    built = _build(tmp_path, raw, VSB_values=SMALL_VSB, **SMALL)

    assert "QINV" not in built["arrays"]
    assert "GM" in built["arrays"]

    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        flagged={"@m.xm1.m0[gm]"},
    )

    with pytest.raises(ValueError, match="has no GM"):
        _build(tmp_path, raw, VSB_values=SMALL_VSB, **SMALL)


def test_a_device_with_only_the_current_and_conductances_gives_a_table(
    tmp_path, capsys
):
    # The table format needs only ID, GM and GDS, and a BSIM3 device,
    # for example, has no vgsteff and lacks several capacitances, which
    # ngspice writes as columns flagged dims=0.
    names = _vector_names()
    others = {
        vector for name, vector in names.items()
        if name not in ("ID", "GM", "GDS")
    }

    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        flagged=others,
    )

    built = _build(
        tmp_path, raw, VSB_values=SMALL_VSB, W_char=W_DRAWN, verbose=True,
        **SMALL,
    )

    assert set(built["arrays"]) == {"ID", "GM", "GDS"}

    printed = capsys.readouterr().out
    recorded = re.search(r"Not recorded by this deck: (.*)", printed)

    # With no full row of the matrix, the check says that it has nothing
    # to check rather than print its heading alone, and the table's path
    # is left to the caller.
    assert (
        "Capacitance-matrix charge conservation: no row of the matrix is "
        "complete, so none is checked" in printed
    )
    assert "conservation\n------" not in printed
    assert "Saved LUT" not in printed

    assert recorded and set(recorded.group(1).split(", ")) == (
        set(names) - {"ID", "GM", "GDS"}
    )

    report = database.check(built["output_file"])

    assert not report.errors
    assert MOSLUT(built["output_file"]).lookup(
        "GM", L=SMALL_LENGTHS[1], VSB=0.0, VDS=0.2, VGS=0.5
    ) == pytest.approx(_marker(list(names).index("GM"), 1, 0, 2, 3)[1, 1])


def test_an_optional_array_that_is_0_everywhere_is_left_out(tmp_path, capsys):
    # SKY130 reports qinv as 0 at every point, as its models run with
    # tnoimod=1, where it isn't computed. A required array is kept, as
    # it is, and CGBO, which is a constant of the model and is 0 for a
    # device without a gate-bulk overlap, is kept too.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        zeros={"QINV", "CGB", "GDS"},
    )

    built = _build(tmp_path, raw, VSB_values=SMALL_VSB, verbose=True, **SMALL)

    assert "QINV" not in built["arrays"] and "CGB" not in built["arrays"]
    assert not np.any(built["arrays"]["GDS"])
    assert "Left out as 0 at every point: CGB, QINV" in capsys.readouterr().out

    with np.load(built["output_file"]) as data:
        assert "QINV" not in data.files and "CGBO" in data.files


def test_another_device_path_is_read(tmp_path):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
    )

    # The same file read for a device it doesn't hold.
    with pytest.raises(ValueError, match="for the device m.xm1.mx"):
        _build(
            tmp_path, raw, VSB_values=SMALL_VSB, device_path="m.xm1.mx", **SMALL
        )


def test_profile_description_goes_into_the_table(tmp_path):
    from moslut import pdk

    profile = pdk.load("gf180mcu")
    meta = profile.table_meta("nfet_03v3", "ss", "ngspice")

    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        command="ngspice-46, Build Mon Jul  6 13:00:06 UTC 2026",
    )

    built = _build(
        tmp_path,
        raw,
        L=SMALL_LENGTHS,
        VSB_values=SMALL_VSB,
        meta=meta,
        source="a test",
    )

    lut = MOSLUT(built["output_file"])

    assert lut.device == "nfet_03v3"
    assert lut.corner == "ss"
    assert lut.constants["avt"] == meta["avt"]
    assert lut.provenance["profile"] == "gf180mcu"
    assert lut.provenance["source"] == "a test"
    assert lut.provenance["simulator"].startswith("ngspice-46")


def test_from_raw_with_a_profile(tmp_path, capsys):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        device_type="pfet",
    )

    out = tmp_path / "t.npz"

    # The profile's grid is not the one in this file, so the file is
    # refused, with a message rather than a traceback.
    assert main([
        "--from-raw", str(raw), "--profile", "gf180mcu",
        "--device", "pfet_03v3", "--corner", "typical", "--out", str(out),
        "--quiet",
    ], prog="moslut characterise") == 1

    err = capsys.readouterr().err

    assert err.startswith("moslut characterise")
    assert (
        ": The VGS grid in the RAW file (3 values) is not the one the "
        "profile gives (331 values)." in err
    )
    assert "Traceback" not in err and not out.exists()


@pytest.mark.parametrize(
    "arguments, message",
    [
        (
            ["nfet", "--model", "n", "--technology", "t", "--width", "1e-6"],
            "Read as nfet, ",
        ),
        (
            ["pfet", "--model", "p", "--technology", "t", "--width", "1e-6",
             "--device-path", "m.xm1.m1"],
            "for the device m.xm1.m1",
        ),
        (
            ["--profile", "gf180mcu", "--device", "nope", "--corner", "ss"],
            "no device 'nope'",
        ),
        (
            ["--profile", "nowhere.toml", "--device", "x", "--corner", "ss"],
            "No profile file",
        ),
        (
            ["--profile", "gf180mcu", "--device", "pfet_03v3", "--corner", "tt"],
            "not 'tt'",
        ),
    ],
)
def test_from_raw_reports_an_error_in_one_line(
    tmp_path, capsys, arguments, message
):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        device_type="pfet",
    )

    assert main(
        ["--from-raw", str(raw), "--out", str(tmp_path / "t.npz"), *arguments],
        prog="moslut characterise",
    ) == 1

    err = capsys.readouterr().err

    assert err.startswith("moslut characterise")
    assert message in err and "Traceback" not in err


def test_from_raw_with_a_profile_needs_the_corner(tmp_path, capsys):
    # The RAW file doesn't say which corner it was simulated at, so an
    # ss sweep would otherwise become a table of the device's first
    # corner.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        device_path="m.xm1.msmall__nch",
    )

    out = tmp_path / "t.npz"
    profile = str(_small_profile(tmp_path))

    with pytest.raises(SystemExit) as caught:
        main([
            "--from-raw", str(raw), "--profile", profile, "--device", "nch",
            "--out", str(out), "--quiet",
        ])

    assert caught.value.code == 2
    assert "--profile needs --device and --corner" in capsys.readouterr().err
    assert not out.exists()

    assert main([
        "--from-raw", str(raw), "--profile", profile, "--device", "nch",
        "--corner", "ss", "--out", str(out), "--quiet",
    ]) == 0

    assert MOSLUT(out).corner == "ss"


def test_from_raw_without_a_profile_needs_the_description(tmp_path, capsys):
    # Nothing in a RAW file says which PDK, model or width it was
    # simulated with, so a table of another PDK can't be labelled as a
    # GF180MCU one at 2.8 um.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        device_path="m.xm1.msmall__nch",
    )

    out = tmp_path / "t.npz"

    with pytest.raises(SystemExit) as caught:
        main(["nfet", "--from-raw", str(raw), "--out", str(out), "--quiet"])

    assert caught.value.code == 2
    assert (
        "without --profile, give --model, --technology, --width"
        in capsys.readouterr().err
    )

    assert main([
        "nfet", "--from-raw", str(raw), "--out", str(out), "--quiet",
        "--model", "small__nch", "--technology", "small", "--width", "10e-6",
        "--device-path", "m.xm1.msmall__nch",
    ]) == 0

    lut = MOSLUT(out)

    assert (lut.technology, lut.model, lut.corner) == (
        "small", "small__nch", "unspecified",
    )
    assert lut.W == 10e-6
    assert lut.W_eff == pytest.approx(W_EFFECTIVE)


def test_from_raw_says_where_it_saved_the_table(tmp_path, capsys):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
    )

    out = tmp_path / "t"

    assert main([
        "nfet", "--from-raw", str(raw), "--out", str(out),
        "--model", "m", "--technology", "t", "--width", "10e-6",
    ]) == 0

    printed = capsys.readouterr().out

    # The rows of the matrix are all there, so the check gives them.
    assert "Capacitance-matrix charge conservation\n------" in printed
    assert printed.rstrip().endswith(f"Saved LUT: {out}.npz")


def _small_profile(tmp_path, device="m.xm1.m{model}", instance=None):
    """
    A profile whose grid is the one write_sweep() gives, with the
    device's operating point under a name that holds the model's, as on
    SKY130.
    """

    lengths = ", ".join(repr(float(v)) for v in SMALL_LENGTHS)
    instance = instance or "XM1 d g s b {model} L={L} W={W} nf={nf}"

    path = tmp_path / "small.toml"
    path.write_text(
        f"""
[pdk]
name = "small"

[devices.nch]
type = "nfet"
vdd = 1.0
W = 2.8e-6
L = [{lengths}]
VGS = [0.0, 0.5, 1.0]
VDS = [0.1, 0.2]
VSB = [0.0, 0.3]
corners = ["tt", "ss"]

[ngspice]
library = '.lib "{{pdk_root}}/small.lib" {{section}}'
corners = {{ tt = "tt", ss = "ss" }}
instance = "{instance}"
device = "{device}"
models = {{ nch = "SMALL__nch" }}
"""
    )

    return path


def test_from_raw_reads_the_device_path_of_the_profile(tmp_path):
    # The profile's device path holds the model's name, which ngspice
    # writes in lower case, so the RAW file has m.xm1.msmall__nch.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        device_path="m.xm1.msmall__nch",
    )

    out = tmp_path / "t.npz"

    assert main([
        "--from-raw", str(raw), "--profile", str(_small_profile(tmp_path)),
        "--device", "nch", "--corner", "tt", "--out", str(out), "--quiet",
    ]) == 0

    lut = MOSLUT(out)
    names = list(_vector_names())

    assert lut.device == "nch" and lut.model == "SMALL__nch"
    assert np.allclose(
        lut.get("GM")[2, 1], _marker(names.index("GM"), 2, 1, 2, 3)
    )


# ----------------------------------------------------------------------
# What ngspice does silently becomes an error
# ----------------------------------------------------------------------

def _run_files(tmp_path, log, raw=b"data"):
    log_file = tmp_path / "part1.log"
    log_file.write_text(log)

    raw_file = tmp_path / "part1.raw"

    if raw is not None:
        raw_file.write_bytes(raw)

    return log_file, raw_file


def test_guard_exit_status_names_the_length(tmp_path):
    from moslut.characterise import _check_run

    log, raw = _run_files(
        tmp_path, "MOSLUT-FAIL requested l=6e-05 simulated l=0\n"
    )

    with pytest.raises(RuntimeError, match="requested l=6e-05 simulated l=0"):
        _check_run(3, log, raw)


def test_a_wrong_device_path_is_not_taken_for_a_length_outside_the_bins(
    tmp_path,
):
    from moslut.characterise import _check_run

    # What ngspice 46 prints for the GF180MCU profile with the device
    # path m.xm1.m1, where the guard can't read a length from it.
    log, raw = _run_files(
        tmp_path,
        "Error: no such device or model name m.xm1.m1\n"
        "Warning from checkvalid: vector @m.xm1.m1[l] is not available or "
        "has zero length.\n"
        'Error: RHS "@m.xm1.m1[l]" invalid\n'
        "No. of Data Rows : 12\n"
        "MOSLUT-FAIL requested l=2.8e-07 simulated l=0\n",
    )

    with pytest.raises(RuntimeError, match="no device m.xm1.m1, so the device path"):
        _check_run(3, log, raw)

    # And for a length of 60 um, which no bin takes, where the device
    # is gone as well once the circuit didn't parse.
    log, raw = _run_files(
        tmp_path,
        "Error on line 1576 or its substitute:\n"
        "could not find a valid modelname\n"
        "Error: circuit not parsed.\n"
        "Error: no such device or model name m.xm1.m0\n"
        "MOSLUT-FAIL requested l=6e-05 simulated l=0\n",
    )

    with pytest.raises(RuntimeError, match="outside every bin"):
        _check_run(3, log, raw)


@pytest.mark.parametrize(
    "line",
    [
        "Error: circuit not parsed.",
        "could not find a valid modelname",
        "Error during 'write': no writable vector found.",
        "    command 'alterparam' skipped",
        "Error: parameter 'l_val' not found,",
        "Warning from checkvalid: vector @m.xm1.m0[foo] is not available",
        "out.raw: No such file or directory",
    ],
)
def test_silent_failures_with_exit_status_0_are_errors(tmp_path, line):
    from moslut.characterise import _check_run

    log, raw = _run_files(tmp_path, f"Circuit: deck\n{line}\nngspice done\n")

    with pytest.raises(RuntimeError, match="went wrong"):
        _check_run(0, log, raw)


@pytest.mark.parametrize(
    "line",
    [
        # ngspice prints this for each parameter of a model card that it
        # doesn't know, which is common in cards written for HSPICE or
        # Spectre, and the run is fine.
        "unrecognized parameter (hspicever) - ignored",
        "Warning: Pd = 0 is less than W.",
        "Note: Simulation executed from .control section",
    ],
)
def test_what_a_good_run_may_print_is_not_an_error(tmp_path, line):
    from moslut.characterise import _check_run

    log, raw = _run_files(tmp_path, f"Circuit: deck\n{line}\nngspice done\n")

    _check_run(0, log, raw)


@pytest.mark.skipif(os.name != "posix", reason="SIGXFSZ and SIGKILL are POSIX signals")
def test_ngspice_stopped_by_a_signal_is_named(tmp_path):
    from moslut.characterise import _check_run

    # A RAW file larger than ulimit -f allows, where ngspice prints
    # nothing about it.
    log, raw = _run_files(tmp_path, "")

    with pytest.raises(RuntimeError, match="stopped by SIGXFSZ, which is the limit"):
        _check_run(-25, log, raw)

    with pytest.raises(RuntimeError, match="stopped by SIGKILL. The end"):
        _check_run(-9, log, raw)


def test_a_run_without_a_raw_file_is_an_error(tmp_path):
    from moslut.characterise import _check_run

    log, raw = _run_files(tmp_path, "Circuit: deck\n", raw=None)

    with pytest.raises(RuntimeError, match="without writing part1.raw"):
        _check_run(0, log, raw)

    with pytest.raises(RuntimeError, match="exit status 1"):
        _check_run(1, log, raw)


def test_a_clean_run_passes(tmp_path):
    from moslut.characterise import _check_run

    log, raw = _run_files(
        tmp_path,
        "Circuit: deck\nNo. of Data Rows : 10923\nbinary raw file \"part1.raw\"\n",
    )

    _check_run(0, log, raw)


# ----------------------------------------------------------------------
# moslut characterise PROFILE
# ----------------------------------------------------------------------

def test_every_device_and_corner_is_characterised(tmp_path, monkeypatch, capsys):
    from moslut import characterise as module

    calls = []

    def fake(profile, device, corner, **options):
        calls.append((device.name, corner, options))

        return tmp_path / f"{device.name}_{corner}.npz"

    monkeypatch.setattr(module, "characterise", fake)

    assert main([
        "gf180mcu", "--corner", "typical", "--corner", "ss",
        "--out", str(tmp_path), "--jobs", "3", "--keep-raw", "--pdk-root", "/x",
        "--ngspice", "/opt/ngspice/bin/ngspice",
    ]) == 0

    assert [(name, corner) for name, corner, _ in calls] == [
        ("nfet_03v3", "typical"),
        ("nfet_03v3", "ss"),
        ("pfet_03v3", "typical"),
        ("pfet_03v3", "ss"),
    ]

    options = calls[0][2]

    assert options["jobs"] == 3
    assert options["ngspice"] == "/opt/ngspice/bin/ngspice"
    assert options["keep_raw"] is True
    assert options["pdk_root"] == "/x"
    assert options["out_dir"] == str(tmp_path)

    assert "Wrote" in capsys.readouterr().out


def test_an_error_of_the_file_system_is_reported_in_one_line(
    tmp_path, monkeypatch, capsys
):
    from moslut import characterise as module

    def full(*args, **options):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(module, "characterise", full)

    assert main([
        "gf180mcu", "--device", "nfet_03v3", "--corner", "typical",
        "--out", str(tmp_path),
    ], prog="moslut characterise") == 1

    assert capsys.readouterr().err == (
        "moslut characterise: [Errno 28] No space left on device\n"
    )


def test_spectre_is_handed_to_its_own_module(tmp_path, monkeypatch):
    import sys
    import types

    from moslut import pdk

    calls = []

    spectre = types.ModuleType("moslut.spectre")
    spectre.characterise = (
        lambda *args, **options: calls.append((args, options)) or "t.npz"
    )
    spectre._print_warning = print

    monkeypatch.setitem(sys.modules, "moslut.spectre", spectre)

    # Once the real module has been imported, "from . import spectre"
    # finds it as an attribute of the package, so we replace that too.
    import moslut

    monkeypatch.setattr(moslut, "spectre", spectre, raising=False)

    profile = tmp_path / "with_spectre.toml"
    profile.write_text(
        pdk.load("gf180mcu").path.read_text()
        + """
[spectre]
library = ['include "{pdk_root}/models/design.scs" section={section}']
corners = { typical = "tt" }
instance = "M1 (d g s b) {model} l={L} w={W}"
device = "M1"
"""
    )

    assert main([
        str(profile), "--device", "nfet_03v3", "--corner", "typical",
        "--simulator", "spectre", "--out", str(tmp_path), "--pdk-root", "/x",
    ]) == 0

    (args, options), = calls

    assert args[1].name == "nfet_03v3" and args[2] == "typical"
    assert options == {
        "pdk_root": "/x", "out_dir": str(tmp_path), "keep_raw": False,
        "warn": print,
    }

    # gf180mcu itself has no Spectre setup, which is refused before
    # anything is handed on.
    assert main([
        "gf180mcu", "--device", "nfet_03v3", "--corner", "typical",
        "--simulator", "spectre",
    ]) == 1


@pytest.mark.parametrize(
    "arguments, message",
    [
        (["gf180mcu", "--device", "nope"], "no device 'nope'"),
        (["gf180mcu", "--corner", "tt"], "not 'tt'"),
        (["no_such_profile"], "No profile file"),
    ],
)
def test_wrong_names_are_reported_before_anything_runs(
    arguments, message, capsys
):
    assert main(arguments) == 1
    assert message in capsys.readouterr().err

@pytest.mark.parametrize(
    "title, kept",
    [
        ("** sch_path: /home/jane/My Designs/lab 02/nfet_gm.sch",
         "sch_path: nfet_gm.sch"),
        (r"** sch_path: C:\Users\Jane Doe\designs\nfet_gm.sch",
         "sch_path: nfet_gm.sch"),
        ("** sch_path: ~/designs/lab02/nfet_gm.sch",
         "sch_path: nfet_gm.sch"),
        ("nfet gm/id sweep VDS 0/3.3", "nfet gm/id sweep VDS 0/3.3"),
    ],
    ids=["space in a directory", "windows", "home", "no path"],
)
def test_source_leaves_out_every_directory_of_a_path(tmp_path, title, kept):
    # A directory whose name has a space in it, such as a Windows
    # profile folder, must not leave the rest of the path behind.
    raw = tmp_path / "nfet_sweep.raw"
    raw.write_bytes(b"")

    source = characterise._raw_provenance(raw, title)["source"]

    assert source == f"nfet_sweep.raw (title: {kept})"


def test_from_raw_help_is_reached_before_its_missing_file(capsys):
    from moslut.characterise import main as characterise_main

    with pytest.raises(SystemExit) as caught:
        characterise_main(["--from-raw", "--help"])

    assert caught.value.code == 0
    assert "--from-raw RAW" in capsys.readouterr().out


def test_from_raw_names_a_raw_file_that_is_not_there(tmp_path, capsys):
    from moslut.characterise import main as characterise_main

    missing = tmp_path / "nope.raw"

    with pytest.raises(SystemExit) as caught:
        characterise_main(
            ["--from-raw", str(missing), "--out", str(tmp_path / "t.npz"),
             "nfet"]
        )

    assert caught.value.code == 2
    assert f"no RAW file at {missing}" in capsys.readouterr().err


def test_from_raw_takes_the_device_type_after_the_raw_files(tmp_path, capsys):
    # The usage line puts the device type last, where --from-raw would
    # take it for one more RAW file.
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
        titled=True,
        device_type="pfet",
    )

    out = tmp_path / "t.npz"

    assert characterise.main([
        "--from-raw", str(raw), "pfet", "--out", str(out), "--quiet",
        "--model", "p", "--technology", "t", "--width", "1e-6",
    ]) == 0

    assert MOSLUT(out).device_type == "pfet"

    with pytest.raises(SystemExit):
        characterise.main(["--from-raw", "--help"], prog="moslut characterise")

    usage = capsys.readouterr().out.split("\n\n", 1)[0]

    assert usage.startswith("usage: moslut characterise [-h] --from-raw RAW")
    assert usage.count("--from-raw") == 1
