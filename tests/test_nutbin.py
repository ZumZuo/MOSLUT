"""
The nutbin reader, on files we write in the layout Spectre uses: several
plots, either byte order, gzip, nutascii and the files it must refuse.
"""

import gzip

import numpy as np
import pytest

from moslut import nutbin


def _plots(count=3, points=7):
    plots = []

    for index in range(count):
        sweep = np.linspace(0.0, 1.2, points)
        data = np.column_stack(
            [sweep, 1e-6 * (index + 1) * sweep**2, -sweep, np.full(points, 0.1 * index)]
        )
        plots.append(
            (
                f"DC Analysis `swds-{index:03d}_swgs': moslut_gs = (0 -> 1.2)",
                ["moslut_gs", "M1:ids", "g", "d"],
                ["sweep", "A", "V", "V"],
                data,
            )
        )

    return plots


@pytest.mark.parametrize("order", [">", "<"])
def test_several_plots_read_back_in_either_byte_order(tmp_path, order):
    plots = _plots()
    path = nutbin.write(tmp_path / "x.raw", plots, title="// a title", byte_order=order)

    read = nutbin.read(path)

    assert len(read) == 3
    assert read[0].title == "// a title"
    assert read[2].byte_order == order

    for plot, (name, variables, _units, data) in zip(read, plots):
        assert plot.name == name
        assert plot.variables == variables
        np.testing.assert_array_equal(plot.data, data)
        np.testing.assert_array_equal(plot.get("M1:ids"), data[:, 1])


def test_a_gzip_file_reads_as_the_plain_one(tmp_path):
    plots = _plots()
    plain = nutbin.read(nutbin.write(tmp_path / "x.raw", plots))
    packed = nutbin.read(nutbin.write(tmp_path / "x.raw.gz", plots))

    assert (tmp_path / "x.raw.gz").read_bytes()[:2] == b"\x1f\x8b"

    for a, b in zip(plain, packed):
        np.testing.assert_array_equal(a.data, b.data)


def test_nutascii_reads_as_nutbin(tmp_path):
    plots = _plots()
    binary = nutbin.read(nutbin.write(tmp_path / "b.raw", plots))
    text = nutbin.read(nutbin.write(tmp_path / "a.raw", plots, ascii=True))

    assert text[0].byte_order == "ascii"

    for a, b in zip(binary, text):
        np.testing.assert_array_equal(a.data, b.data)


def test_a_truncated_file_is_refused(tmp_path):
    path = nutbin.write(tmp_path / "x.raw", _plots())
    content = path.read_bytes()
    path.write_bytes(content[:-20])

    with pytest.raises(ValueError, match="truncated"):
        nutbin.read(path)

    # A complete gzip stream of a cut file.
    packed = tmp_path / "x.raw.gz"
    packed.write_bytes(gzip.compress(content[: len(content) // 2]))

    with pytest.raises(ValueError, match="truncated"):
        nutbin.read(packed)


@pytest.mark.parametrize("keep", [0.5, 0.9, 20, 10])
def test_a_gzip_file_cut_short_is_refused_by_name(tmp_path, keep):
    # The gzip stream itself is cut, as a copy that didn't finish leaves
    # it, at a share of its length or after a number of bytes.
    whole = gzip.compress(nutbin.write(tmp_path / "x.raw", _plots(50)).read_bytes())
    size = int(keep * len(whole)) if keep < 1 else keep
    packed = tmp_path / "L007.raw.gz"
    packed.write_bytes(whole[:size])

    with pytest.raises(ValueError, match=r"L007.raw.gz: the gzip file is truncated"):
        nutbin.read(packed)


def test_a_damaged_gzip_file_is_refused_by_name(tmp_path):
    whole = bytearray(gzip.compress(nutbin.write(tmp_path / "x.raw", _plots()).read_bytes()))
    whole[-6] ^= 0xFF  # the stored CRC, so only the check at the end fails
    packed = tmp_path / "L003.raw.gz"
    packed.write_bytes(bytes(whole))

    with pytest.raises(ValueError, match=r"L003.raw.gz: .*damaged"):
        nutbin.read(packed)


def test_a_file_cut_inside_a_header_is_refused(tmp_path):
    path = nutbin.write(tmp_path / "x.raw", _plots())
    content = path.read_bytes()
    cut = content.rindex(b"Plotname") + 30
    path.write_bytes(content[:cut])

    with pytest.raises(ValueError, match="truncated"):
        nutbin.read(path)


def test_values_that_are_garbage_in_both_orders_are_refused(tmp_path):
    name, variables, units, data = _plots(1)[0]
    path = nutbin.write(tmp_path / "x.raw", [(name, variables, units, data)])
    content = bytearray(path.read_bytes())
    start = content.index(b"Binary:\n") + len(b"Binary:\n")
    content[start:] = b"\x7f\xf8" * ((len(content) - start) // 2)
    path.write_bytes(bytes(content))

    with pytest.raises(ValueError, match="either byte order"):
        nutbin.read(path)


@pytest.mark.parametrize("order", [">", "<"])
def test_a_nan_in_the_first_plot_is_read_as_it_is(tmp_path, order):
    # A simulator may write NaN at a point that didn't converge, which
    # must not make the byte order look wrong.
    plots = _plots()
    name, variables, units, data = plots[0]
    data = data.copy()
    data[3, 1] = np.nan
    data[4, 3] = np.inf
    plots[0] = (name, variables, units, data)
    path = nutbin.write(tmp_path / "x.raw", plots, byte_order=order)

    read = nutbin.read(path)

    assert read[0].byte_order == order
    np.testing.assert_array_equal(read[0].data, data)


def test_a_sweep_that_does_not_start_where_the_name_says_is_refused(tmp_path):
    name, variables, units, data = _plots(1)[0]
    name = name.replace("(0 ->", "(0.5 ->")
    path = nutbin.write(tmp_path / "x.raw", [(name, variables, units, data)])

    with pytest.raises(ValueError, match="plot name says 0.5"):
        nutbin.read(path)


@pytest.mark.parametrize(
    "start", ["200m", "200 mV", "0.2", "0.2 V", "200e-3", "2e-1 V"]
)
@pytest.mark.parametrize("order", [">", "<"])
def test_a_plot_name_may_give_its_start_with_a_scale_factor(tmp_path, start, order):
    name, variables, units, data = _plots(1)[0]
    data = data.copy()
    data[:, 0] = np.linspace(0.2, 1.8, len(data))
    name = name.replace("(0 -> 1.2)", f"({start} -> 1.8)")
    path = nutbin.write(tmp_path / "x.raw", [(name, variables, units, data)], byte_order=order)

    plot = nutbin.read(path)[0]

    assert plot.byte_order == order
    np.testing.assert_array_equal(plot.data, data)


def test_a_scaled_start_that_does_not_match_is_still_refused(tmp_path):
    name, variables, units, data = _plots(1)[0]
    name = name.replace("(0 ->", "(500m ->")
    path = nutbin.write(tmp_path / "x.raw", [(name, variables, units, data)])

    with pytest.raises(ValueError, match="plot name says 500 or 0.5"):
        nutbin.read(path)


def test_a_repeated_name_must_hold_the_same_values(tmp_path):
    name, variables, units, data = _plots(1)[0]
    variables = ["moslut_gs", "M1:ids", "M1:ids", "d"]
    path = nutbin.write(tmp_path / "x.raw", [(name, variables, units, data)])
    plot = nutbin.read(path)[0]

    with pytest.raises(ValueError, match="more than once"):
        plot.get("M1:ids")

    with pytest.raises(KeyError, match="no variable"):
        plot.get("M1:gm")


def test_the_spectre_header_as_published_is_read(tmp_path):
    # The header lines of a real Spectre file, as the research quotes
    # them, with an empty unit and attributes after it.
    header = (
        "Title: // technology : PTM\n"
        "Date: 2:03:25 PM, Thur Oct 14, 2021\n"
        "Plotname: DC Analysis `width-000_dc': Vg = (0 -> 1.2)\n"
        "Flags: real\n"
        "No. Variables:       3\n"
        "No. Points:       2\n"
        "Variables:\t0\tVg\tsweep\n"
        "\t\t1\tW\t plot=0 grid=0\n"
        "\t\t2\tM0:vgs\tV plot=0 grid=0\n"
        "Binary:\n"
    ).encode("latin-1")
    values = np.array([[0.0, 1e-6, 0.0], [1.2, 1e-6, 1.2]]).astype(">f8").tobytes()
    path = tmp_path / "x.raw"
    path.write_bytes(header + values)

    plot = nutbin.read(path)[0]

    assert plot.variables == ["Vg", "W", "M0:vgs"]
    assert plot.date.startswith("2:03:25")
    np.testing.assert_array_equal(plot.get("M0:vgs"), [0.0, 1.2])
