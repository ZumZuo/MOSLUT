"""
The moslut command, run in-process through cli.main() against the
synthetic tables, so these need no simulation data. We run it once as
`python -m moslut` as well, to show that the package runs that way.

The first-generation fixture, the minimal table and the totals table
are all on the same grid, so what `moslut info` says about the grid is
the same for all three, and only what they carry differs.
"""

import re
import socket
import subprocess
import sys
import tracemalloc
import zipfile
from pathlib import Path

import numpy as np
import pytest

from conftest import (
    MINIMAL_ARRAYS,
    REAL_LUTS,
    W_CHAR,
    real_luts_available,
    reduced_arrays,
    write_reduced_lut,
)
from test_characterise import SMALL_LENGTHS, SMALL_VSB, write_sweep

from moslut import MOSLUT, __version__, database
from moslut.cli import main


ROOT = Path(__file__).resolve().parents[1]

GRID = {
    "L": 0.3e-6 * 1.8 ** np.arange(4),
    "VSB": np.linspace(0.0, 1.0, 3),
    "VDS": np.linspace(0.2, 3.0, 5),
    "VGS": np.linspace(0.0, 3.3, 41),
}

GRID_LINES = [
    "Grid: 4 x 3 x 5 x 41 = 2,460 points",
    "  L      4   300 nm to 1.75 um",
    "  VSB    3   0 V to 1 V",
    "  VDS    5   200 mV to 3 V",
    "  VGS   41   0 V to 3.3 V",
]


# ----------------------------------------------------------------------
# Tables with something wrong with them
# ----------------------------------------------------------------------

def _write_changed(path, change):
    """
    Write a table with ID, GM and GDS through database.write(), after
    `change(name, values)` has been applied to each of them.
    """

    arrays = reduced_arrays(**GRID)

    return database.write(
        path,
        axes=GRID,
        arrays={name: change(name, arrays[name]) for name in MINIMAL_ARRAYS},
        meta={
            "device_type": "nfet",
            "W": W_CHAR,
            "model": "broken",
            "corner": "typical",
        },
        dtype="float64",
    )


def _signed_current(path):
    """ID stored with its sign, as a PFET's comes out of a simulator."""

    return _write_changed(
        path,
        lambda name, values: -values if name == "ID" else values,
    )


def _reversed_gate(path):
    """Arrays stored in the opposite order to the VGS axis."""

    return _write_changed(
        path,
        lambda name, values: np.flip(values, axis=3),
    )


def _wrong_shape(path):
    """
    A GM with only part of the gate axis, which database.write()
    refuses, so we write it with numpy as another tool might.
    """

    arrays = reduced_arrays(**GRID)

    np.savez_compressed(
        path,
        device_type="nfet",
        W=W_CHAR,
        **GRID,
        ID=arrays["ID"],
        GM=arrays["GM"][..., :10],
        GDS=arrays["GDS"],
    )

    return path


def _damaged(path, source):
    """
    A copy of `source` whose GM data no longer matches the checksum the
    archive records for it, where the headers and the data themselves are
    intact, so the damage only shows once the whole of GM is read.

    We change the checksum rather than the compressed data, as where a
    change to the compressed data shows depends on how zlib laid the
    stream out, and on GitHub's runners the oldest supported zlib met it
    already in the header, which info reads.
    """

    data = bytearray(Path(source).read_bytes())
    name = b"GM.npy"
    at = data.find(b"PK\x01\x02")

    # Each entry of the central directory is its signature, then 42 bytes
    # with the checksum at 16 and the length of the name at 28, then the
    # name, the extra field and the comment.
    while at >= 0:
        size = int.from_bytes(data[at + 28:at + 30], "little")
        extra = int.from_bytes(data[at + 30:at + 32], "little")
        comment = int.from_bytes(data[at + 32:at + 34], "little")

        if data[at + 46:at + 46 + size] == name:
            for index in range(at + 16, at + 20):
                data[index] ^= 0xFF
            break

        at = data.find(b"PK\x01\x02", at + 46 + size + extra + comment)

    else:
        raise AssertionError("GM.npy is not in the archive")

    path.write_bytes(bytes(data))

    return path


def _not_a_table(path):
    path.write_text("L, VGS, ID\n")

    return path


# ----------------------------------------------------------------------
# moslut info
# ----------------------------------------------------------------------

def test_info_describes_a_first_generation_table(synthetic_nfet_path, capsys):
    assert main(["info", str(synthetic_nfet_path)]) == 0

    captured = capsys.readouterr()
    lines = captured.out.splitlines()

    assert lines[0] == str(synthetic_nfet_path)
    assert lines[1] == "  nfet synthetic_nfet in synthetic at corner typical"
    assert lines[2].startswith("  schema 1, ")
    assert lines[2].endswith(", stored as float64")
    assert lines[3] == "  W = 2 um drawn, 1.98 um effective, nf = 1"

    for line in GRID_LINES:
        assert line in lines

    # The 26 arrays of a first-generation table, and L_EFF and CGBO.
    assert "Carries 28 quantities" in lines
    assert captured.err == ""


@pytest.mark.parametrize(
    "fixture, carried",
    [
        ("minimal_nfet_path", "id gm gds"),
        (
            "totals_nfet_path",
            "id gm gds gmb vth cgg_tot cgd_tot cgs_tot cgb_tot cdb_tot "
            "csb_tot",
        ),
    ],
    ids=["minimal", "totals"],
)
def test_info_lists_only_what_a_reduced_table_carries(
    request, fixture, carried, capsys
):
    path = request.getfixturevalue(fixture)

    assert main(["info", str(path)]) == 0

    lines = capsys.readouterr().out.splitlines()

    assert lines[2].startswith("  schema 2, ")
    assert "  VDD = 3.3 V" in lines
    assert f"  generator: moslut {__version__}" in lines

    heading = lines.index(f"Carries {len(carried.split())} quantities")

    assert lines[heading + 1:] == [f"  {carried}"]

    # The same grid as the first-generation fixture, line for line.
    start = lines.index(GRID_LINES[0])

    assert lines[start:start + len(GRID_LINES)] == GRID_LINES


def test_info_shows_what_a_table_records_about_itself(tmp_path, capsys):
    path = write_reduced_lut(
        tmp_path / "recorded.npz",
        keep=MINIMAL_ARRAYS,
        meta={
            "simulator": "ngspice-46",
            "source": "nfet_all.raw",
            "temperature": 27.0,
            "avt": 5.0e-9,
        },
    )

    assert main(["info", str(path)]) == 0

    lines = capsys.readouterr().out.splitlines()

    assert "  VDD = 3.3 V, T = 27 C, avt = 5e-09 V*m" in lines
    assert "  simulator: ngspice-46" in lines
    assert "  source: nfet_all.raw" in lines


def test_info_describes_each_file_in_turn(
    minimal_nfet_path, totals_nfet_path, capsys
):
    assert main(["info", str(minimal_nfet_path), str(totals_nfet_path)]) == 0

    out = capsys.readouterr().out

    first, second = out.split(f"\n\n{totals_nfet_path}\n")

    assert first.startswith(str(minimal_nfet_path))
    assert "Carries 3 quantities" in first
    assert "Carries 11 quantities" in second


def test_info_on_a_missing_file_says_so_and_goes_on(
    tmp_path, minimal_nfet_path, capsys
):
    absent = tmp_path / "absent.npz"

    assert main(["info", str(absent), str(minimal_nfet_path)]) == 1

    captured = capsys.readouterr()

    assert captured.err == f"moslut info: No file at {absent}.\n"
    assert captured.out.startswith(str(minimal_nfet_path))
    assert "Traceback" not in captured.err


def test_info_on_a_file_that_is_not_a_table_says_so(tmp_path, capsys):
    path = _not_a_table(tmp_path / "sweep.csv")

    assert main(["info", str(path)]) == 1

    captured = capsys.readouterr()

    assert captured.out == ""
    assert captured.err == (
        f"moslut info: {path} is not a moslut table: it is not an .npz "
        f"archive.\n"
    )


def test_info_lists_what_stops_a_table_from_loading(tmp_path, capsys):
    path = _wrong_shape(tmp_path / "wrong_shape.npz")

    assert main(["info", str(path)]) == 1

    lines = capsys.readouterr().out.splitlines()

    assert lines[-2:] == [
        "Errors",
        "  - GM has shape (4, 3, 5, 10), but the axes make the grid "
        "(4, 3, 5, 41).",
    ]

    # What info calls an error is what MOSLUT refuses the table for.
    with pytest.raises(ValueError, match=r"GM has shape \(4, 3, 5, 10\)"):
        MOSLUT.load(path)


# ----------------------------------------------------------------------
# moslut check
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "fixture, offers",
    [
        (
            "synthetic_nfet_path",
            [
                "  yes  body effect (gmb), for the source follower, the "
                "cascode and the telescopic OTA",
                "  no   terminal capacitances, for Miller effect, poles "
                "and bandwidth: only the intrinsic matrix without the "
                "overlap or junction terms, so bandwidths come out "
                "optimistic",
            ],
        ),
        (
            "extended_nfet_path",
            [
                "  yes  saturation mask (use_valid): from the model's vdsat",
                "  yes  terminal capacitances, for Miller effect, poles "
                "and bandwidth: assembled from the intrinsic matrix, the "
                "overlaps and the junctions",
                "  yes  transit frequency fT: gm over the total gate "
                "capacitance",
            ],
        ),
        (
            "minimal_nfet_path",
            [
                "  no   body effect (gmb), for the source follower, the "
                "cascode and the telescopic OTA: no gmb",
                "  no   threshold voltage, for common-mode range limits: "
                "no vth",
                "  yes  saturation mask (use_valid): from V* = 2 ID/gm, "
                "as there is neither vdsat nor vov",
                "  no   terminal capacitances, for Miller effect, poles "
                "and bandwidth: no cgs_tot, cgd_tot, cdb_tot or csb_tot",
                "  no   transit frequency fT: no gate capacitance",
            ],
        ),
        (
            "totals_nfet_path",
            [
                "  yes  body effect (gmb), for the source follower, the "
                "cascode and the telescopic OTA",
                "  yes  terminal capacitances, for Miller effect, poles "
                "and bandwidth: stored as totals",
                "  yes  transit frequency fT: gm over the total gate "
                "capacitance",
            ],
        ),
    ],
    ids=["first-generation", "extended", "minimal", "totals"],
)
@pytest.mark.parametrize("strict", [False, True], ids=["plain", "strict"])
def test_check_passes_a_good_table_and_says_what_it_offers(
    request, fixture, offers, strict, capsys
):
    path = request.getfixturevalue(fixture)

    argv = ["check", str(path)] + (["--strict"] if strict else [])

    # Notes, such as the coarse gate grid, don't fail even --strict.
    assert main(argv) == 0

    lines = capsys.readouterr().out.splitlines()

    assert lines[0] == str(path)

    for line in offers:
        assert line in lines

    assert "Notes" in lines
    assert "Looks wrong" not in lines
    assert lines[-1] == "Nothing looks wrong."


@pytest.mark.parametrize(
    "write, warning",
    [
        (
            _signed_current,
            "  - ID is negative at 100 % of the grid. Both polarities are "
            "stored as positive magnitudes, so this looks like the signed "
            "current of a PFET.",
        ),
        (
            _reversed_gate,
            "  - ID does not rise with the gate voltage at 100 % of the "
            "neighbouring grid points along VGS. The arrays may be indexed "
            "in another order than [L, VSB, VDS, VGS], or the VGS axis may "
            "be reversed.",
        ),
    ],
    ids=["signed current", "reversed gate axis"],
)
def test_check_fails_on_a_warning_only_with_strict(
    tmp_path, write, warning, capsys
):
    path = write(tmp_path / "broken.npz")

    assert main(["check", str(path)]) == 0

    lines = capsys.readouterr().out.splitlines()

    assert "Looks wrong" in lines
    assert warning in lines
    assert "Errors" not in lines

    assert main(["check", "--strict", str(path)]) == 1
    assert warning in capsys.readouterr().out.splitlines()


@pytest.mark.parametrize(
    "write, error",
    [
        (
            _wrong_shape,
            "  - {name}: GM has shape (4, 3, 5, 10), but the axes make the "
            "grid (4, 3, 5, 41).",
        ),
        (
            _not_a_table,
            "  - {path} is not a moslut table: it is not an .npz archive.",
        ),
        (
            lambda path: path,
            "  - No file at {path}.",
        ),
    ],
    ids=["wrong shape", "not a table", "missing"],
)
def test_check_fails_on_an_error(tmp_path, write, error, capsys):
    path = write(tmp_path / "broken.npz")

    assert main(["check", str(path)]) == 1

    lines = capsys.readouterr().out.splitlines()

    assert "Errors" in lines
    assert error.format(name=path.name, path=path) in lines


def test_check_on_damaged_data_is_an_error_rather_than_a_traceback(
    tmp_path, minimal_nfet_path, capsys
):
    """
    The headers of a damaged file can still be read, so info describes
    it, and the damage only shows when check loads the arrays.
    """

    path = _damaged(tmp_path / "damaged.npz", minimal_nfet_path)

    assert main(["info", str(path)]) == 0

    capsys.readouterr()

    assert main(["check", str(path)]) == 1

    captured = capsys.readouterr()

    # The description still holds, as the headers are intact.
    assert captured.out.startswith(f"{path}\n")
    assert captured.out.endswith(
        f"Errors\n  - {path} cannot be read: Bad CRC-32 for file "
        f"'GM.npy'.\n"
    )
    assert captured.err == ""


def test_check_fails_when_any_of_its_files_does(
    tmp_path, minimal_nfet_path, capsys
):
    broken = _wrong_shape(tmp_path / "wrong_shape.npz")

    assert main(["check", str(minimal_nfet_path), str(broken)]) == 1

    out = capsys.readouterr().out

    # Both reports are printed, the good one first, with a blank line
    # between them.
    good, bad = out.split(f"\n\n{broken}\n")

    assert good.startswith(str(minimal_nfet_path))
    assert good.endswith("Nothing looks wrong.")
    assert "Errors" in bad


# ----------------------------------------------------------------------
# moslut ui and moslut characterise hand their options on
# ----------------------------------------------------------------------

def test_ui_takes_the_options_of_moslut_ui(capsys):
    with pytest.raises(SystemExit) as caught:
        main(["ui", "--help"])

    assert caught.value.code == 0

    out = capsys.readouterr().out

    assert "Browser interface of MOSLUT." in out
    assert "--no-browser" in out
    assert out.startswith("usage: moslut ui")


def test_ui_returns_the_status_of_moslut_ui(tmp_path, capsys):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()

        port = taken.getsockname()[1]

        code = main(
            [
                "ui",
                "--port", str(port),
                "--data", str(tmp_path),
                "--no-browser",
            ]
        )

    assert code == 1
    assert f"Port {port} is already in use" in capsys.readouterr().err


def test_characterise_takes_the_options_of_moslut_characterise(
    tmp_path, capsys
):
    raw = write_sweep(
        tmp_path / "sweep.raw",
        lengths=SMALL_LENGTHS,
        vsb_values=SMALL_VSB,
    )

    out = tmp_path / "table.npz"

    assert main(
        [
            "characterise", "nfet",
            "--raw", str(raw),
            "--out", str(out),
            "--l-min", "1e-6",
            "--l-max", "2.5e-6",
            "--l-multiplier", "1.5",
            "--vsb", ",".join(str(value) for value in SMALL_VSB),
            "--corner", "ff",
            "--model", "nfet_03v3",
            "--technology", "gf180mcu",
            "--width", "2.8e-6",
            "--quiet",
        ]
    ) == 0

    assert capsys.readouterr().out == ""

    lut = MOSLUT.load(out)

    assert lut.schema == 2
    assert lut.model == "nfet_03v3"
    assert lut.corner == "ff"
    assert np.allclose(lut.L, SMALL_LENGTHS, rtol=1e-12)
    assert np.allclose(lut.VSB, SMALL_VSB)

    with pytest.raises(SystemExit) as caught:
        main(["characterise", "--help"])

    assert caught.value.code == 0
    assert capsys.readouterr().out.startswith("usage: moslut characterise ")


# ----------------------------------------------------------------------
# The command itself
# ----------------------------------------------------------------------

def test_version_is_the_package_version(capsys):
    with pytest.raises(SystemExit) as caught:
        main(["--version"])

    assert caught.value.code == 0
    assert capsys.readouterr().out == f"moslut {__version__}\n"


def test_without_a_command_it_lists_the_commands(capsys):
    assert main([]) == 0

    out = capsys.readouterr().out

    assert out.startswith("usage: moslut ")

    # Python 3.11's argparse puts a long name on a line of its own, so
    # we look for each name at the start of a line, followed by space.
    for command in ("info", "check", "ui", "characterise"):
        assert re.search(rf"^    {command}\s", out, re.MULTILINE), command


def test_unknown_command_is_refused(capsys):
    with pytest.raises(SystemExit) as caught:
        main(["inspect", "table.npz"])

    assert caught.value.code == 2
    assert "invalid choice: 'inspect'" in capsys.readouterr().err


def test_python_m_moslut_runs_the_command(minimal_nfet_path):
    result = subprocess.run(
        [sys.executable, "-m", "moslut", "info", str(minimal_nfet_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(f"{minimal_nfet_path}\n")
    assert "Carries 3 quantities" in result.stdout
    assert result.stderr == ""


# ----------------------------------------------------------------------
# The real tables
# ----------------------------------------------------------------------

@pytest.mark.slow
@pytest.mark.skipif(not real_luts_available(), reason="data/*.npz not present")
def test_info_reads_a_real_table_without_loading_its_data(capsys):
    """
    Each table is about 550 MB, and a check that loads one takes
    seconds and a gigabyte. Info reads the headers only, which we can
    see in how little memory it takes.
    """

    paths = [str(path) for path in REAL_LUTS.values()]

    tracemalloc.start()

    try:
        status = main(["info", *paths])
        _, peak = tracemalloc.get_traced_memory()

    finally:
        tracemalloc.stop()

    assert status == 0
    assert peak < 10e6

    out = capsys.readouterr().out

    # A rebuilt table may have another grid and more arrays, so we pin
    # only what stays true then.
    assert out.count("Grid: ") == 2

    carried = [
        int(count) for count in re.findall(r"Carries (\d+) quantities", out)
    ]

    assert len(carried) == 2 and min(carried) >= 36


@pytest.mark.slow
@pytest.mark.skipif(not real_luts_available(), reason="data/*.npz not present")
def test_check_passes_the_real_tables(capsys):
    paths = [str(path) for path in REAL_LUTS.values()]

    assert main(["check", "--strict", *paths]) == 0

    out = capsys.readouterr().out

    assert out.count("Nothing looks wrong.") == 2
    # Stored or assembled, the totals are what a rebuilt table gives.
    assert out.count(
        "  yes  terminal capacitances, for Miller effect, poles and "
        "bandwidth: "
    ) == 2


def test_info_and_check_name_a_file_whose_small_member_is_damaged(
    tmp_path, minimal_nfet_path, capsys
):
    path = tmp_path / "damaged.npz"
    raw = bytearray(minimal_nfet_path.read_bytes())

    with zipfile.ZipFile(minimal_nfet_path) as archive:
        entry = archive.getinfo("L.npy")

    raw[entry.header_offset + 30 + len(entry.filename) + len(entry.extra)
        + 20] ^= 0xFF
    path.write_bytes(bytes(raw))

    assert main(["info", str(minimal_nfet_path), str(path)]) == 1
    assert capsys.readouterr().err.startswith(
        f"moslut info: {path} is not a moslut table: its member 'L' "
        f"cannot be read ("
    )

    # check goes on to the next file rather than stopping on a traceback.
    assert main(["check", str(path), str(minimal_nfet_path)]) == 1

    out = capsys.readouterr().out
    assert f"  - {path} is not a moslut table: its member 'L'" in out
    assert out.count("Nothing looks wrong.") == 1


def test_info_names_a_file_with_an_axis_that_moslut_refuses(
    tmp_path, minimal_nfet_path, capsys
):
    with np.load(minimal_nfet_path) as data:
        members = {name: data[name] for name in data.files}

    members["VGS"] = members["VGS"][::-1]
    path = tmp_path / "reversed.npz"
    np.savez_compressed(path, **members)

    assert main(["info", str(path)]) == 1
    assert capsys.readouterr().out.endswith(
        "Errors\n  - the VGS axis is not strictly increasing.\n"
    )
