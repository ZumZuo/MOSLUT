"""
The Spectre path: the deck, the run script and reading the results into
a table. We have no Spectre, so the results are nutbin files we make
from the analytic fixture with the names and signs that BSIM4 in Spectre
uses, and the run script runs a fake "spectre" that copies them.
"""

import gzip
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import types
import warnings

import numpy as np
import pytest

from moslut import cli, database, nutbin, pdk, spectre

from conftest import W_CHAR, build_arrays, reduced_arrays


L = [0.3e-6, 0.54e-6, 0.972e-6]
VSB = [0.0, 0.5]
VDS = [0.2, 1.6, 3.0]
VGS = [round(0.3 * i, 6) for i in range(12)]


def _profile_text(library='include "{pdk_root}/models/design.scs" section={section}'):
    grid = (
        f"W = {W_CHAR!r}\nL = {L!r}\nVSB = {VSB!r}\nVDS = {VDS!r}\n"
        f"VGS = {VGS!r}\nvdd = 3.3\n"
    )

    return f"""
[pdk]
name = "demo"

[defaults]
corners = ["typical", "ff"]

[devices.nfet_03v3]
type = "nfet"
{grid}

[devices.pfet_03v3]
type = "pfet"
nf = 2
{grid}

[spectre]
library = ['{library}']
corners = {{ typical = "tt", ff = "ff" }}
instance = "M1 (d g s b) {{model}} l={{L}} w={{W}} nf={{nf}}"
device = "M1"
scale = 1e-6
models = {{ nfet_03v3 = "nch_33", pfet_03v3 = "pch_33" }}
"""


@pytest.fixture
def profile(tmp_path):
    path = tmp_path / "demo.toml"
    path.write_text(_profile_text())

    return pdk.load(path)


def _spectre_values(device_type, overlap=True):
    """
    The fixture as BSIM4 in Spectre reports it, and the table we expect
    from it, both on the (L, VSB, VDS, VGS) grid.
    """

    grid = dict(L=np.array(L), VSB=np.array(VSB), VDS=np.array(VDS), VGS=np.array(VGS))
    a = build_arrays(**grid, W=W_CHAR, extended=True)
    s = 1.0 if device_type == "nfet" else -1.0
    cgdo = a["CGDO"] if overlap else 0.0 * a["CGDO"]
    cgso = a["CGSO"] if overlap else 0.0 * a["CGSO"]

    values = {
        "ids": s * a["ID"],
        "gm": a["GM"],
        "gds": a["GDS"],
        "gmbs": a["GMB"],
        "vth": s * a["VTH"],
        "vdsat": s * a["VDSAT"],
        # The gate row includes the overlap and still sums to zero.
        "cgg": a["CGG"] + cgso + cgdo,
        "cgd": a["CGD"] - cgdo,
        "cgs": a["CGS"] - cgso,
        "cgb": a["CGB"],
        "cdb": a["CDB"],
        "csb": a["CSB"],
        "cjd": a["CAPBD"],
        "cjs": a["CAPBS"],
        "cggbo": a["CGG"],
        "cgdbo": -a["CGD"],
        "cgsbo": -a["CGS"],
    }

    r = reduced_arrays(**grid, W=W_CHAR)
    expected = {
        "ID": a["ID"], "GM": a["GM"], "GDS": a["GDS"], "GMB": a["GMB"],
        "VTH": a["VTH"], "VDSAT": a["VDSAT"],
        **{k: r[k] for k in ("CGG_TOT", "CGD_TOT", "CGS_TOT", "CGB_TOT", "CDB_TOT", "CSB_TOT")},
    }

    return values, expected


def _length_plots(values, index, device_type, order=None):
    """The plots of one length, as Spectre writes them."""

    s = 1.0 if device_type == "nfet" else -1.0
    names = order or list(spectre.SAVED)
    plots = []

    for j, vsb in enumerate(VSB):
        for k, vds in enumerate(VDS):
            columns = [
                np.array(VGS),
                np.full(len(VGS), s * vds),
                np.full(len(VGS), -s * vsb),
            ] + [values[name][index, j, k] for name in names]
            plots.append(
                (
                    f"DC Analysis `swsb-{j:03d}_swds-{k:03d}_swgs': "
                    f"moslut_gs = ({VGS[0]} -> {VGS[-1]})",
                    ["moslut_gs", "d", "b"] + [f"M1:{n}" for n in names],
                    ["sweep", "V", "V"] + [""] * len(names),
                    np.column_stack(columns),
                )
            )

    return plots


def _title(device_type, index, corner="typical"):
    """The title Spectre takes from the first line of a length's netlist."""

    return f"// moslut demo {device_type}_03v3 {corner} L={L[index]:.12g} index={index}"


def _fabricate(folder, values, device_type, *, suffix=".raw.gz", byte_order=">",
               order=None):
    results = folder / spectre.RESULTS
    results.mkdir(parents=True, exist_ok=True)

    for index in range(len(L)):
        nutbin.write(
            results / f"L{index:03d}{suffix}",
            _length_plots(values, index, device_type, order),
            title=_title(device_type, index),
            byte_order=byte_order,
        )

    # The deck's hash, as run.sh writes it, when there is a deck.
    info = folder / spectre.DECK_INFO
    deck = f"deck_sha256={json.loads(info.read_text())['deck_sha256']}\n" if info.is_file() else ""

    (folder / spectre.MANIFEST).write_text(
        f"moslut_deck=1\n{deck}spectre=@(#)$CDS: spectre version 23.1.0 64bit\n"
    )


def _deck(profile, folder, device="nfet_03v3", corner="typical"):
    return spectre.save_deck(
        spectre.write_deck(profile, device, corner, pdk_root="/pdk"), folder
    )


def _assert_table(path, expected, device_type):
    with np.load(path) as table:
        assert str(table["device_type"]) == device_type
        np.testing.assert_allclose(table["L"], L)
        np.testing.assert_allclose(table["VGS"], VGS)

        for name, wanted in expected.items():
            np.testing.assert_allclose(
                table[name], wanted, rtol=1e-12, atol=1e-30, err_msg=name
            )


# ----------------------------------------------------------------------
# Reading results into a table
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device_type", ["nfet", "pfet"])
def test_the_table_equals_the_fixture(profile, tmp_path, device_type):
    device = f"{device_type}_03v3"
    folder = _deck(profile, tmp_path / "deck", device)
    values, expected = _spectre_values(device_type)
    _fabricate(folder, values, device_type)

    with warnings.catch_warnings():
        warnings.simplefilter("error", spectre.SpectreWarning)
        path = spectre.read(folder, profile, device, "typical", dtype="float64")

    assert path.name == "demo_" + device + "_typical.npz"
    _assert_table(path, expected, device_type)

    with np.load(path) as table:
        assert str(table["simulator"]).startswith("@(#)$CDS: spectre version 23.1")
        assert str(table["profile_sha256"]) == profile.sha256
        assert str(table["corner"]) == "typical"

    assert database.check(path).ok


def test_uncompressed_little_endian_results_and_another_variable_order(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, expected = _spectre_values("nfet")
    _fabricate(
        folder, values, "nfet", suffix=".raw", byte_order="<",
        order=list(reversed(spectre.SAVED)),
    )

    path = spectre.read(folder, profile, "nfet_03v3", dtype="float64", warn=print)
    _assert_table(path, expected, "nfet")


def test_a_truncated_result_is_refused(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")

    path = folder / spectre.RESULTS / "L001.raw.gz"
    content = gzip.decompress(path.read_bytes())
    path.write_bytes(gzip.compress(content[: len(content) - 100]))

    with pytest.raises(ValueError, match="truncated"):
        spectre.read(folder, profile, "nfet_03v3")


def test_a_result_cut_short_by_the_copy_is_reported_plainly(profile, tmp_path, capsys):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")

    # This is what an interrupted scp leaves, the gzip stream cut short.
    path = folder / spectre.RESULTS / "L001.raw.gz"
    packed = path.read_bytes()
    path.write_bytes(packed[: len(packed) // 2])

    status = cli.main(
        ["spectre", "read", str(folder), "--profile", str(profile.path),
         "--device", "nfet_03v3"]
    )

    assert status == 1
    assert "L001.raw.gz: the gzip file is truncated" in capsys.readouterr().err


@pytest.mark.parametrize(
    "quantity, where",
    [("vdsat", (1, 1, 2, 0)), ("ids", (0, 0, 0, 5)), ("cgd", (2, 1, 1, 7))],
)
def test_a_nan_in_the_results_is_reported_as_such(profile, tmp_path, quantity, where):
    folder = _deck(profile, tmp_path / "deck")
    values, expected = _spectre_values("nfet")
    values[quantity] = values[quantity].copy()
    values[quantity][where] = np.nan
    _fabricate(folder, values, "nfet")
    seen = []

    path = spectre.read(folder, profile, "nfet_03v3", dtype="float64", warn=seen.append)

    i, j, k, m = where
    assert any(
        text.startswith(f"{quantity} is NaN or infinite at 1 of the 216 points")
        and f"L = {L[i]:g} m, VSB = {VSB[j]:g} V, VDS = {VDS[k]:g} V and VGS = {VGS[m]:g} V" in text
        for text in seen
    ), seen

    # Apart from that point, nothing has moved, and nothing else is
    # warned about.
    assert not [text for text in seen if not text.startswith(quantity) and "check:" not in text]

    with np.load(path) as table:
        for name, wanted in expected.items():
            got = table[name]
            stored = np.isfinite(got)
            np.testing.assert_allclose(got[stored], wanted[stored], rtol=1e-12, atol=1e-30, err_msg=name)
            assert np.count_nonzero(~stored) <= 1, name


def test_a_missing_length_says_to_run_again(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")
    (folder / spectre.RESULTS / "L002.raw.gz").unlink()

    with pytest.raises(ValueError, match="L002.*run.sh again"):
        spectre.read(folder, profile, "nfet_03v3")


def test_an_uncompressed_result_is_read_when_nothing_says_it_failed(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, expected = _spectre_values("nfet")
    _fabricate(folder, values, "nfet", suffix=".raw")
    manifest = folder / spectre.MANIFEST
    manifest.write_text(manifest.read_text() + "L001 failed Mon Dec  7\nL001 done Tue Dec  8\n")

    _assert_table(spectre.read(folder, profile, "nfet_03v3", dtype="float64"), expected, "nfet")


def test_plots_out_of_order_are_refused(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")

    plots = _length_plots(values, 0, "nfet")
    plots[0], plots[1] = plots[1], plots[0]
    nutbin.write(folder / spectre.RESULTS / "L000.raw.gz", plots)

    with pytest.raises(ValueError, match="sweep indices"):
        spectre.read(folder, profile, "nfet_03v3")


def test_a_wrong_device_path_lists_what_is_there(profile, tmp_path):
    folder = tmp_path / "deck"
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")
    text = _profile_text().replace('device = "M1"', 'device = "X1.M0"')
    other = tmp_path / "other.toml"
    other.write_text(text)

    with pytest.raises(ValueError, match="X1.M0:ids.*M1:ids") as refused:
        spectre.read(folder, pdk.load(other), "nfet_03v3")

    # There is no deck.json, so the name came from the profile.
    assert "We looked for X1.M0, which the profile's [spectre] device gives" in str(refused.value)
    assert "inline subcircuit" in str(refused.value)


def _renamed(folder, prefix):
    """Give the results in `folder` the device name `prefix` in place of M1."""

    for path in sorted(folder.glob("L*.raw*")):
        plots = nutbin.read(path)
        nutbin.write(
            path,
            [
                (plot.name, [v.replace("M1:", f"{prefix}:") for v in plot.variables],
                 plot.units, plot.data)
                for plot in plots
            ],
            title=plots[0].title,
            compress=path.suffix == ".gz",
        )


def test_a_device_path_from_the_deck_is_named_with_what_to_do(profile, tmp_path):
    wrong = _edited(tmp_path, 'device = "M1"', 'device = "X1.M0"')
    folder = _deck(wrong, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")

    with pytest.raises(ValueError, match="X1.M0:ids") as refused:
        spectre.read(folder, wrong, "nfet_03v3")

    assert "the name deck.json says the deck saved them under" in str(refused.value)
    assert "write the deck again with moslut spectre deck and run it again" in str(refused.value)

    # Correcting the profile doesn't help until the deck is written and
    # run again, as the deck saved the quantities under the old name, and
    # the message says so.
    with pytest.raises(ValueError, match="X1.M0:ids") as refused:
        spectre.read(folder, profile, "nfet_03v3", warn=lambda text: None)

    assert "The profile now gives M1, which takes effect only once the deck is written again" in str(refused.value)


@pytest.mark.parametrize("written", ["XM1/m0", "xm1.M0", "XM1/M0"])
def test_a_device_name_that_differs_in_delimiter_or_case_is_read(profile, tmp_path, written):
    saved = _edited(tmp_path, 'device = "M1"', 'device = "XM1.m0"')
    folder = _deck(saved, tmp_path / "deck")
    values, expected = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")
    _renamed(folder / spectre.RESULTS, written)
    seen = []

    path = spectre.read(folder, saved, "nfet_03v3", dtype="float64", warn=seen.append)

    assert seen == [
        f"Spectre wrote the device's quantities under {written}, where the "
        f"deck saved them under XM1.m0, so we read them under that name."
    ]
    _assert_table(path, expected, "nfet")


def test_the_title_of_each_result_must_name_its_length(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")

    # The results of L001 filed under L002, which have the same grid.
    results = folder / spectre.RESULTS
    nutbin.write(
        results / "L002.raw.gz", _length_plots(values, 2, "nfet"),
        title=_title("nfet", 1),
    )

    with pytest.raises(ValueError, match=r"L002.raw.gz says it holds .*index=1', where this deck's L002 is .*L=9.72e-07 index=2'"):
        spectre.read(folder, profile, "nfet_03v3")

    # And a length run at another corner.
    nutbin.write(
        results / "L002.raw.gz", _length_plots(values, 2, "nfet"),
        title=_title("nfet", 2, "ff"),
    )

    with pytest.raises(ValueError, match="another deck or length"):
        spectre.read(folder, profile, "nfet_03v3")

    # A title that isn't ours is passed over.
    nutbin.write(
        results / "L002.raw.gz", _length_plots(values, 2, "nfet"),
        title="spectre wrote this",
    )
    spectre.read(folder, profile, "nfet_03v3")


def test_a_deck_for_another_device_is_refused(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck", "pfet_03v3")

    with pytest.raises(ValueError, match="device 'pfet_03v3'"):
        spectre.read(folder, profile, "nfet_03v3")


def test_totals_without_the_overlap_are_warned_about(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet", overlap=False)
    _fabricate(folder, values, "nfet")
    seen = []

    spectre.read(folder, profile, "nfet_03v3", warn=seen.append)

    assert any("does not seem to be included" in text for text in seen)


def test_parts_that_do_not_add_up_are_warned_about(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    values["cggbo"] = 0.5 * values["cggbo"]
    _fabricate(folder, values, "nfet")
    seen = []

    spectre.read(folder, profile, "nfet_03v3", warn=seen.append)

    assert any("don't agree" in text for text in seen)


def test_positive_gate_terms_are_taken_as_they_are(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, expected = _spectre_values("nfet")

    for name in ("cgd", "cgs", "cgb", "cdb", "csb"):
        values[name] = -values[name]

    _fabricate(folder, values, "nfet")
    seen = []

    path = spectre.read(folder, profile, "nfet_03v3", dtype="float64", warn=seen.append)

    assert any("positive values" in text for text in seen)
    _assert_table(path, expected, "nfet")


def test_a_psp_style_result_is_warned_about_plainly(profile, tmp_path):
    # PSP reports positive gate terms without the overlap, gmb in place
    # of gmbs and no cggbo, cgdbo or cgsbo.
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    grid = dict(L=np.array(L), VSB=np.array(VSB), VDS=np.array(VDS), VGS=np.array(VGS))
    a = build_arrays(**grid, W=W_CHAR, extended=True)
    values.update(
        cgg=a["CGG"], cgd=-a["CGD"], cgs=-a["CGS"], cgb=-a["CGB"],
        cdb=-a["CDB"], csb=-a["CSB"],
    )
    names = [n for n in spectre.SAVED if n not in ("gmbs", "cggbo", "cgdbo", "cgsbo")]
    _fabricate(folder, values, "nfet", order=names)
    seen = []

    path = spectre.read(folder, profile, "nfet_03v3", warn=seen.append)

    assert any(
        text.startswith("L000.raw.gz has no M1:gmbs, M1:cggbo, M1:cgdbo, M1:cgsbo, so")
        and "Its variables are: moslut_gs, d, b, M1:ids" in text
        for text in seen
    ), seen
    assert any("positive values" in text for text in seen)
    assert any(
        "Without cggbo, cgdbo, cgsbo" in text and "only the intrinsic part" in text
        for text in seen
    )

    with np.load(path) as table:
        assert "GMB" not in table.files


def test_a_quantity_that_is_not_there_is_named(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet", order=[n for n in spectre.SAVED if n != "vth"])
    seen = []

    path = spectre.read(folder, profile, "nfet_03v3", warn=seen.append)

    assert [text for text in seen if "has no" in text] == [
        "L000.raw.gz has no M1:vth, so the table leaves out what needs it. "
        "Its variables are: moslut_gs, d, b, "
        + ", ".join(f"M1:{n}" for n in spectre.SAVED if n != "vth") + "."
    ]

    with np.load(path) as table:
        assert "VTH" not in table.files


def test_cgb_that_takes_the_other_sign_at_some_points_gives_a_positive_total(profile, tmp_path):
    # On a real Spectre file cgb was positive at about 6 % of the points,
    # which we copy here with the gate row still closed.
    folder = _deck(profile, tmp_path / "deck")
    values, expected = _spectre_values("nfet")
    flip = np.zeros(values["cgb"].shape, dtype=bool)
    flip[..., -1] = True
    shift = -2.0 * values["cgb"][flip]
    values["cgb"] = values["cgb"].copy()
    values["cgb"][flip] += shift
    values["cgs"] = values["cgs"].copy()
    values["cgs"][flip] -= shift
    expected["CGS_TOT"] = -values["cgs"]
    _fabricate(folder, values, "nfet")
    seen = []

    path = spectre.read(folder, profile, "nfet_03v3", dtype="float64", warn=seen.append)

    assert np.all(values["cgb"][flip] > 0)
    assert not [text for text in seen if "cgb_tot" in text], seen
    _assert_table(path, expected, "nfet")


def test_a_gate_row_that_does_not_close_is_refused(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    values["cgb"] = 3.0 * values["cgb"] + 0.2 * values["cgg"]
    _fabricate(folder, values, "nfet")

    with pytest.raises(ValueError, match="doesn't close"):
        spectre.read(folder, profile, "nfet_03v3")


def test_a_pfet_whose_current_is_positive_is_warned_about(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck", "pfet_03v3")
    values, expected = _spectre_values("pfet")
    values["ids"] = -values["ids"]
    values["vth"] = -values["vth"]
    _fabricate(folder, values, "pfet")
    seen = []

    path = spectre.read(folder, profile, "pfet_03v3", dtype="float64", warn=seen.append)

    assert any("ids is positive" in text for text in seen)
    _assert_table(path, expected, "pfet")


# ----------------------------------------------------------------------
# The deck
# ----------------------------------------------------------------------

def _numbers(text, name):
    match = re.search(name + r"[^\n]*?values=\[(.*?)\]", text, re.S)

    return [float(v) for v in match.group(1).replace("\\", " ").split()]


@pytest.mark.parametrize("device_type", ["nfet", "pfet"])
def test_the_netlist_sweeps_the_grid_and_saves_the_quantities(profile, device_type):
    files = spectre.write_deck(profile, f"{device_type}_03v3", "ff", pdk_root="/pdk")
    body = files["device.scs"]

    assert sorted(files) == sorted(
        ["device.scs", "L000.scs", "L001.scs", "L002.scs", "run.sh", "README.txt", "deck.json"]
    )
    assert 'include "/pdk/models/design.scs" section=ff' in body
    assert body.startswith("// moslut characterisation: demo")
    assert "simulator lang=spectre" in body
    assert "rawfmt=nutbin" in body

    model = "nch_33" if device_type == "nfet" else "pch_33"
    nf = 1 if device_type == "nfet" else 2
    assert f"M1 (d g s b) {model} l=moslut_l w=2 nf={nf}" in body

    assert _numbers(body, "swsb sweep param=moslut_sb") == VSB
    assert _numbers(body, "swds sweep param=moslut_ds") == VDS
    assert _numbers(body, "swgs dc param=moslut_gs") == VGS

    saved = re.findall(r"M1:(\w+)", body)
    assert saved == list(spectre.SAVED)

    if device_type == "nfet":
        assert "vsource dc=moslut_gs" in body
        assert "(b 0) vsource dc=-moslut_sb" in body
    else:
        assert "vsource dc=-moslut_gs" in body
        assert "vsource dc=-moslut_ds" in body
        assert "(b 0) vsource dc=moslut_sb" in body

    for index, length in enumerate(L):
        netlist = files[f"L{index:03d}.scs"]
        assert netlist.startswith("// moslut demo")
        assert f"parameters moslut_l={length / 1e-6:.12g}" in netlist
        assert 'include "device.scs"' in netlist


def test_the_deck_has_unix_line_endings_when_written_on_windows(profile, tmp_path, monkeypatch):
    # On Windows, write_text() turns each "\n" into "\r\n", which we copy
    # here, so the deck must be written in a way that doesn't use it.
    def windows_write_text(self, data, encoding=None, errors=None, newline=None):
        with open(self, "w", encoding=encoding, errors=errors, newline="\r\n") as handle:
            return handle.write(data)

    monkeypatch.setattr(pathlib.Path, "write_text", windows_write_text)
    folder = _deck(profile, tmp_path / "deck")

    for path in folder.iterdir():
        assert b"\r" not in path.read_bytes(), path.name

    shell = shutil.which("sh")

    if shell:
        subprocess.run([shell, "-n", str(folder / "run.sh")], check=True)


@pytest.mark.parametrize("root", ["~/pdks", "$HOME/pdks", "/srv/my pdks", "pdks"])
def test_the_pdk_root_goes_into_the_deck_as_it_is_given(profile, root, monkeypatch):
    # It is a path on the machine that runs Spectre, which expands "~"
    # and "$HOME" itself, so nothing here may expand or resolve it.
    monkeypatch.setenv("PDK_ROOT", "/somewhere/else")
    files = spectre.write_deck(profile, "nfet_03v3", "typical", pdk_root=root)

    assert f'include "{root}/models/design.scs" section=tt' in files["device.scs"]
    assert f'include "{root}/models/design.scs" section=tt' in files["README.txt"]


def test_the_pdk_root_is_not_written_as_a_windows_path(profile, monkeypatch):
    # On Windows a Path of "/srv/pdks" is written "\\srv\\pdks", which the
    # server can't use, so the root must stay a string.
    monkeypatch.setattr(pdk, "Path", pathlib.PureWindowsPath)
    files = spectre.write_deck(profile, "nfet_03v3", "typical", pdk_root="/srv/pdks")

    assert 'include "/srv/pdks/models/design.scs" section=tt' in files["device.scs"]


def test_the_pdk_root_comes_from_the_profile_then_from_pdk_root(tmp_path, monkeypatch, capsys):
    text = _profile_text().replace('name = "demo"', 'name = "demo"\npdk_root = "~/kits"')
    (tmp_path / "rooted.toml").write_text(text)
    (tmp_path / "plain.toml").write_text(_profile_text())
    monkeypatch.setenv("PDK_ROOT", "/local/pdks")

    def deck(name):
        status = cli.main(
            ["spectre", "deck", str(tmp_path / f"{name}.toml"), "--device",
             "nfet_03v3", "-o", str(tmp_path / name)]
        )
        assert status == 0

        return (tmp_path / name / "device.scs").read_text(), capsys.readouterr().err

    body, err = deck("rooted")
    assert 'include "~/kits/models/design.scs"' in body
    assert "PDK_ROOT" not in err

    # PDK_ROOT is this machine's, so the deck warns that it took it.
    body, err = deck("plain")
    assert 'include "/local/pdks/models/design.scs"' in body
    assert "warning: The deck takes the PDK folder from this machine's PDK_ROOT, /local/pdks" in err

    monkeypatch.delenv("PDK_ROOT")

    with pytest.raises(ValueError, match="Pass --pdk-root"):
        spectre.write_deck(tmp_path / "plain.toml", "nfet_03v3")


def test_a_sweep_of_more_than_999_values_is_refused(tmp_path):
    many = [round(0.001 * i, 6) for i in range(1000)]
    path = tmp_path / "many.toml"
    path.write_text(_profile_text().replace(f"VGS = {VGS!r}", f"VGS = {many!r}"))

    with pytest.raises(ValueError, match="1000 values of VGS, and the Spectre deck takes at most 999"):
        spectre.write_deck(path, "nfet_03v3", pdk_root="/pdk")


def test_a_corner_the_spectre_setup_lacks_is_refused(profile):
    with pytest.raises(ValueError, match="corner"):
        spectre.write_deck(profile, "nfet_03v3", "ss", pdk_root="/pdk")


# ----------------------------------------------------------------------
# The run script, with a fake spectre
# ----------------------------------------------------------------------

FAKE_SPECTRE = r"""#!/bin/sh
echo "$*" >> "$FAKE_LOG"

if [ "$1" = "-version" ]; then
    echo "@(#)\$CDS: spectre version 23.1.0 64bit (fake)"
    exit 0
fi

while [ $# -gt 0 ]; do
    case "$1" in
        -raw) raw=$2; shift 2 ;;
        =log) log=$2; shift 2 ;;
        -format) shift 2 ;;
        *) netlist=$1; shift ;;
    esac
done

name=$(basename "$netlist" .scs)

if [ "$name" = "$FAKE_FAIL" ]; then
    echo "spectre completes with 1 error" > "$log"
    exit 1
fi

cp "$FAKE_STASH/$name.raw" "$raw"
echo "spectre completes with 0 errors, 0 warnings, and 0 notices." > "$log"
"""


@pytest.fixture
def fake_spectre(tmp_path):
    """A fake spectre on PATH that copies results made from the fixture."""

    # The fake is a shell script that run.sh runs, and Spectre and its run
    # script live on Linux, so on another system these tests are skipped,
    # while writing the deck and reading results are tested everywhere.
    if os.name != "posix":
        pytest.skip("run.sh and the fake Spectre need a POSIX system")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    command = bin_dir / "spectre"
    command.write_text(FAKE_SPECTRE)
    command.chmod(0o755)

    stash = tmp_path / "stash"
    stash.mkdir()
    values, expected = _spectre_values("nfet")

    for index in range(len(L)):
        nutbin.write(
            stash / f"L{index:03d}.raw", _length_plots(values, index, "nfet"),
            title=_title("nfet", index),
        )

    environment = dict(
        os.environ,
        PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        FAKE_LOG=str(tmp_path / "calls.log"),
        FAKE_STASH=str(stash),
        FAKE_FAIL="",
    )

    return environment, expected, tmp_path / "calls.log"


# Each shell is run by its full path, as Windows looks for a program in
# its own folders before those on PATH, and the bash.exe there, where
# there is one, is the bash of WSL rather than the one from Git for
# Windows that shutil.which() finds.
SHELLS = {
    " ".join(shell): [shutil.which(shell[0]), *shell[1:]]
    for shell in (["sh"], ["dash"], ["bash", "--posix"], ["busybox", "sh"])
    if shutil.which(shell[0])
}


@pytest.mark.parametrize("shell", list(SHELLS.values()), ids=list(SHELLS))
def test_the_run_script_is_valid_sh(profile, tmp_path, shell):
    folder = _deck(profile, tmp_path / "deck")

    subprocess.run([*shell, "-n", str(folder / "run.sh")], check=True)


@pytest.mark.parametrize("shell", list(SHELLS.values()), ids=list(SHELLS))
def test_the_run_script_stops_when_the_first_result_lacks_the_device(profile, tmp_path, fake_spectre, shell):
    environment, _, calls = fake_spectre
    wrong = _edited(tmp_path, 'device = "M1"', 'device = "X1.M0"')
    folder = _deck(wrong, tmp_path / "deck")

    def run():
        return subprocess.run(
            [*shell, "run.sh"], cwd=folder, capture_output=True, text=True,
            env=environment,
        )

    first = run()

    assert first.returncode == 1
    assert "L000: the results have no X1.M0:ids" in first.stderr
    assert "gzip -dc results/L000.raw.gz | head -c 4000" in first.stderr
    assert "L001" not in first.stdout

    # Running it again doesn't get past the check either.
    second = run()

    assert second.returncode == 1
    assert "L000: done before, skipped" in second.stdout
    assert "L000: the results have no X1.M0:ids" in second.stderr

    runs = [line for line in calls.read_text().splitlines() if "-raw" in line]
    assert len(runs) == 1


@pytest.mark.parametrize("shell", list(SHELLS.values()), ids=list(SHELLS))
@pytest.mark.parametrize("device, written", [("M1", "M1"), ("XM1.m0", "XM1/m0"), ("XM1.m0", "xm1.M0")])
def test_the_run_script_finds_the_device_in_either_spelling(tmp_path, fake_spectre, shell, device, written):
    environment, _, _ = fake_spectre
    _renamed(tmp_path / "stash", written)
    folder = _deck(_edited(tmp_path, 'device = "M1"', f'device = "{device}"'), tmp_path / "deck")

    run = subprocess.run(
        [*shell, "run.sh"], cwd=folder, capture_output=True, text=True, env=environment
    )

    assert run.returncode == 0, run.stderr
    assert "Every length is done" in run.stdout
    assert "Copy results/ and manifest.txt back to where moslut is." in run.stdout


@pytest.mark.skipif(shutil.which("grep") is None, reason="needs grep")
def test_the_name_check_matches_a_whole_name():
    # M1 must not be found inside XM1:ids, and the dots of a path are
    # not "any character".
    pattern = spectre._pattern("M1")
    variables = "\t\t3\tXM1:ids\tI\n\t\t4\tM1x:ids\tI\n\t\t5\tMa1:ids\n"

    assert pattern == "[[:space:]]M1"
    assert spectre._pattern("X1.m0/a") == "[[:space:]]X1[./]m0[./]a"

    found = subprocess.run(
        [shutil.which("grep"), "-qi", "-e", pattern + ":ids"], input=variables, text=True
    )
    assert found.returncode == 1


def test_the_version_comes_from_a_log_without_a_manifest(tmp_path):
    results = tmp_path / spectre.RESULTS
    results.mkdir()
    (results / "L000.log").write_text(
        "Cadence (R) Virtuoso (R) Spectre (R) Circuit Simulator\n"
        "Version 21.1.0.389.isr8 64bit -- 23 Feb 2022\n"
    )

    assert spectre.spectre_version(tmp_path) == "spectre Version 21.1.0.389.isr8 64bit -- 23 Feb 2022"
    assert spectre.spectre_version(tmp_path / "nothing") == "spectre"


@pytest.mark.parametrize("shell", list(SHELLS.values()), ids=list(SHELLS))
def test_the_run_script_resumes_and_compresses(profile, tmp_path, fake_spectre, shell):
    environment, expected, calls = fake_spectre
    folder = _deck(profile, tmp_path / "deck")
    results = folder / spectre.RESULTS

    first = subprocess.run(
        [*shell, "run.sh"], cwd=folder, capture_output=True, text=True,
        env=dict(environment, FAKE_FAIL="L001"),
    )

    assert first.returncode == 1
    assert "L001: spectre failed" in first.stderr
    assert (results / "L000.raw.gz").is_file()
    assert not (results / "L001.raw.gz").exists()
    assert (results / "L002.raw.gz").is_file()

    second = subprocess.run(
        [*shell, "run.sh"], cwd=folder, capture_output=True, text=True, env=environment
    )

    assert second.returncode == 0, second.stderr
    assert "L000: done before, skipped" in second.stdout
    assert "L001: done" in second.stdout

    runs = [line for line in calls.read_text().splitlines() if "-raw" in line]
    assert len(runs) == 4  # L000, L001 (failed), L002, then L001 again

    for index in range(3):
        name = f"L{index:03d}"
        assert gzip.decompress((results / f"{name}.raw.gz").read_bytes())[:6] == b"Title:"
        assert not (results / f"{name}.raw").exists()

    manifest = (folder / spectre.MANIFEST).read_text()
    assert f"profile_sha256={profile.sha256}" in manifest
    assert "spectre=@(#)$CDS: spectre version 23.1.0" in manifest
    assert "L001 failed" in manifest

    path = spectre.read(folder, profile, "nfet_03v3", dtype="float64")
    _assert_table(path, expected, "nfet")


@pytest.mark.parametrize("shell", list(SHELLS.values()), ids=list(SHELLS))
def test_the_run_script_says_how_many_lengths_are_done(profile, tmp_path, fake_spectre, shell):
    environment, _, _ = fake_spectre
    folder = _deck(profile, tmp_path / "deck")

    def run(*names):
        return subprocess.run(
            [*shell, "run.sh", *names], cwd=folder, capture_output=True,
            text=True, env=environment,
        )

    first = run("L000")

    assert first.returncode == 0, first.stderr
    assert "1 of the 3 lengths are done" in first.stdout
    assert "Every length is done" not in first.stdout

    second = run("L002", "L001")

    assert second.returncode == 0, second.stderr
    assert "Every length is done" in second.stdout


@pytest.mark.parametrize("shell", list(SHELLS.values()), ids=list(SHELLS))
def test_a_length_that_run_sh_says_failed_is_not_read(profile, tmp_path, fake_spectre, shell):
    environment, expected, _ = fake_spectre
    folder = _deck(profile, tmp_path / "deck")

    # Spectre writes the whole file but reports an error, so run.sh
    # leaves results/L001.raw and says that L001 failed.
    fake = (tmp_path / "bin" / "spectre").read_text().replace(
        'echo "spectre completes with 1 error" > "$log"',
        'cp "$FAKE_STASH/$name.raw" "$raw"; echo "spectre completes with 1 error" > "$log"',
    )
    (tmp_path / "bin" / "spectre").write_text(fake)

    run = subprocess.run(
        [*shell, "run.sh"], cwd=folder, capture_output=True, text=True,
        env=dict(environment, FAKE_FAIL="L001"),
    )

    assert run.returncode == 1
    assert (folder / spectre.RESULTS / "L001.raw").is_file()

    with pytest.raises(ValueError, match=r"\(L001\), where run.sh says that L001 failed \(see results/L001.log\)"):
        spectre.read(folder, profile, "nfet_03v3")

    # Once it is run again and done, it is read.
    subprocess.run([*shell, "run.sh"], cwd=folder, env=environment, check=True, capture_output=True)
    _assert_table(spectre.read(folder, profile, "nfet_03v3", dtype="float64"), expected, "nfet")


def test_a_length_that_gzip_fails_on_is_not_done(profile, tmp_path, fake_spectre):
    environment, expected, _ = fake_spectre
    folder = _deck(profile, tmp_path / "deck")
    results = folder / spectre.RESULTS

    # A gzip that fails as it does on a full disk, while gzip -t works.
    real = shutil.which("gzip")
    full = tmp_path / "full"
    full.mkdir()
    (full / "gzip").write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-c" ]; then\n'
        '    echo "gzip: stdout: No space left on device" >&2\n'
        "    exit 1\n"
        "fi\n"
        f'exec "{real}" "$@"\n'
    )
    (full / "gzip").chmod(0o755)

    first = subprocess.run(
        ["sh", "run.sh"], cwd=folder, capture_output=True, text=True,
        env=dict(environment, PATH=f"{full}{os.pathsep}{environment['PATH']}"),
    )

    assert first.returncode == 1
    assert "L000: compressing results/L000.raw failed" in first.stderr
    assert "L000: done" not in first.stdout
    assert "Every length is done" not in first.stdout
    assert (results / "L000.raw").is_file()
    assert not list(results.glob("*.part"))

    manifest = (folder / spectre.MANIFEST).read_text()
    assert "L000 failed" in manifest
    assert "L000 done" not in manifest

    # Once there is room, the run finishes.
    second = subprocess.run(
        ["sh", "run.sh"], cwd=folder, capture_output=True, text=True, env=environment
    )

    assert second.returncode == 0, second.stderr
    assert sorted(p.name for p in results.glob("*.raw*")) == [
        "L000.raw.gz", "L001.raw.gz", "L002.raw.gz",
    ]


def _edited(tmp_path, old="nf={nf}", new="nf={nf} ad=1p as=1p pd=4u ps=4u"):
    """The demo profile with its instance line (or another part) edited."""

    path = tmp_path / "demo.toml"
    path.write_text(_profile_text().replace(old, new))

    return pdk.load(path)


@pytest.mark.skipif(os.name != "posix", reason="runs run.sh, which needs a POSIX system")
def test_a_deck_is_not_written_over_results_of_other_netlists(profile, tmp_path, capsys):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")

    # The same deck again is fine, so that a run can carry on.
    _deck(profile, folder)

    edited = _edited(tmp_path)

    with pytest.raises(ValueError, match="holds the results of another deck"):
        _deck(edited, folder)

    status = cli.main(
        ["spectre", "deck", str(edited.path), "--device", "nfet_03v3",
         "--pdk-root", "/pdk", "-o", str(folder)]
    )

    assert status == 1
    assert "holds the results of another deck" in capsys.readouterr().err
    assert "ad=1p" not in (folder / "device.scs").read_text()

    # A deck with another length list, whose first netlist differs.
    shorter = _edited(tmp_path, "L = [3e-07, ", "L = [2e-07, ")

    with pytest.raises(ValueError, match="holds the results of another deck"):
        _deck(shorter, folder)

    # A manifest without the hash of the netlists can't be told apart,
    # and run.sh refuses it as well.
    (folder / spectre.MANIFEST).write_text("moslut_deck=1\nprofile=demo\n")

    with pytest.raises(ValueError, match="holds the results of another deck"):
        _deck(profile, folder)

    run = subprocess.run(
        ["sh", "run.sh"], cwd=folder, capture_output=True, text=True,
        env=dict(os.environ, SPECTRE="true"),
    )

    assert run.returncode == 1
    assert "are from another deck" in run.stderr


@pytest.mark.parametrize("shell", list(SHELLS.values()), ids=list(SHELLS))
def test_the_run_script_stops_on_results_of_another_deck(profile, tmp_path, fake_spectre, shell):
    environment, _, calls = fake_spectre
    old = _deck(profile, tmp_path / "old")
    subprocess.run([*shell, "run.sh"], cwd=old, env=environment, check=True, capture_output=True)
    calls.unlink()

    # On the server, the new deck is copied over the folder of the old
    # one, which keeps its results and manifest.
    new = _deck(_edited(tmp_path), tmp_path / "new")
    shutil.copytree(old / spectre.RESULTS, new / spectre.RESULTS)
    shutil.copy(old / spectre.MANIFEST, new / spectre.MANIFEST)

    run = subprocess.run(
        [*shell, "run.sh"], cwd=new, capture_output=True, text=True, env=environment
    )

    assert run.returncode == 1
    assert "are from another deck" in run.stderr
    assert "skipped" not in run.stdout
    assert not calls.exists()

    # moslut spectre read refuses them as well.
    with pytest.raises(ValueError, match="run from other netlists"):
        spectre.read(new, _edited(tmp_path), "nfet_03v3")


def test_the_results_of_another_corner_are_refused(profile, tmp_path, fake_spectre):
    environment, _, _ = fake_spectre
    typical = _deck(profile, tmp_path / "typical")
    subprocess.run(["sh", "run.sh"], cwd=typical, env=environment, check=True, capture_output=True)

    assert "deck_sha256=" in (typical / spectre.MANIFEST).read_text()

    ff = _deck(profile, tmp_path / "ff", corner="ff")
    shutil.copytree(typical / spectre.RESULTS, ff / spectre.RESULTS)
    shutil.copy(typical / spectre.MANIFEST, ff / spectre.MANIFEST)

    with pytest.raises(ValueError, match="from a run for corner 'typical'.*not 'ff'"):
        spectre.read(ff, profile, "nfet_03v3", "ff")


def test_a_manifest_without_the_deck_hash_is_checked_by_the_profile_hash(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, _ = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")
    (folder / spectre.MANIFEST).write_text(
        "moslut_deck=1\nprofile=demo\nprofile_sha256=0123456789abcdef\n"
        "device=nfet_03v3\ncorner=typical\n"
    )

    with pytest.raises(ValueError, match="profile_sha256 0123456789ab"):
        spectre.read(folder, profile, "nfet_03v3")


def test_characterise_runs_the_deck_and_writes_the_table(profile, tmp_path, fake_spectre, monkeypatch):
    environment, expected, _ = fake_spectre

    for key in ("PATH", "FAKE_LOG", "FAKE_STASH", "FAKE_FAIL"):
        monkeypatch.setenv(key, environment[key])

    path = spectre.characterise(
        profile, "nfet_03v3", "typical", pdk_root="/pdk", out_dir=tmp_path / "out",
        keep_raw=True, dtype="float64",
    )

    assert path == tmp_path / "out" / "demo_nfet_03v3_typical.npz"
    assert (tmp_path / "out" / "demo_nfet_03v3_typical_spectre" / "results").is_dir()
    _assert_table(path, expected, "nfet")

    other = spectre.characterise(
        profile, "nfet_03v3", "typical", pdk_root="/pdk", out_dir=tmp_path / "again",
    )

    with np.load(other) as table:
        assert "characterise from" in str(table["source"])

    assert sorted(p.name for p in (tmp_path / "again").iterdir()) == [other.name]


def test_characterise_doesnt_ask_for_the_results_to_be_copied_back(
    profile, tmp_path, fake_spectre, monkeypatch, capfd,
):
    # moslut runs run.sh on its own machine here, so the results are
    # already where they are read.
    environment, _, _ = fake_spectre

    for key in ("PATH", "FAKE_LOG", "FAKE_STASH", "FAKE_FAIL"):
        monkeypatch.setenv(key, environment[key])

    spectre.characterise(
        profile, "nfet_03v3", "typical", pdk_root="/pdk", out_dir=tmp_path / "out",
    )

    printed = capfd.readouterr().out

    assert "Every length is done." in printed
    assert "Copy" not in printed


def test_characterise_starts_a_kept_deck_again_once_it_has_changed(profile, tmp_path, fake_spectre, monkeypatch):
    environment, expected, calls = fake_spectre

    for key in ("PATH", "FAKE_LOG", "FAKE_STASH", "FAKE_FAIL"):
        monkeypatch.setenv(key, environment[key])

    def runs():
        return len([line for line in calls.read_text().splitlines() if "-raw" in line])

    def characterise(prof):
        seen = []
        path = spectre.characterise(
            prof, "nfet_03v3", "typical", pdk_root="/pdk", out_dir=tmp_path / "out",
            keep_raw=True, dtype="float64", warn=seen.append,
        )
        return path, seen

    characterise(profile)
    assert runs() == 3

    # The same deck again carries on from the results there.
    _, seen = characterise(profile)
    assert runs() == 3
    assert not [text for text in seen if "deleted" in text]

    # An edited instance line is run again, and the table records the
    # profile it was run with.
    edited = _edited(tmp_path)
    path, seen = characterise(edited)
    assert runs() == 6
    assert any("The deck has changed since" in text for text in seen)

    kept = tmp_path / "out" / "demo_nfet_03v3_typical_spectre"
    assert "ad=1p" in (kept / "device.scs").read_text()
    assert f"profile_sha256={edited.sha256}" in (kept / spectre.MANIFEST).read_text()

    with np.load(path) as table:
        assert str(table["profile_sha256"]) == edited.sha256

    _assert_table(path, expected, "nfet")


def test_characterise_takes_the_command_that_spectre_names(profile, tmp_path, fake_spectre, monkeypatch):
    environment, expected, calls = fake_spectre

    for key in ("FAKE_LOG", "FAKE_STASH", "FAKE_FAIL"):
        monkeypatch.setenv(key, environment[key])

    # SPECTRE names the fake, which is not on PATH, while the spectre on
    # PATH is another one that fails, and SPECTRE wins as it does for
    # run.sh.
    other = tmp_path / "other"
    other.mkdir()
    (other / "spectre").write_text("#!/bin/sh\necho 'the wrong spectre' >&2\nexit 3\n")
    (other / "spectre").chmod(0o755)
    monkeypatch.setenv("PATH", f"{other}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SPECTRE", str(tmp_path / "bin" / "spectre"))

    path = spectre.characterise(
        profile, "nfet_03v3", "typical", pdk_root="/pdk", out_dir=tmp_path / "out",
        keep_raw=True, dtype="float64",
    )

    _assert_table(path, expected, "nfet")
    assert calls.read_text().count("-raw") == 3

    # A SPECTRE that names nothing is reported as such.
    monkeypatch.setenv("SPECTRE", str(tmp_path / "nothing"))

    with pytest.raises(RuntimeError, match="SPECTRE names .*nothing', which is not a command here"):
        spectre.characterise(profile, "nfet_03v3", pdk_root="/pdk", out_dir=tmp_path)


def test_characterise_keeps_the_deck_in_a_relative_folder(profile, tmp_path, fake_spectre, monkeypatch):
    environment, expected, _ = fake_spectre

    for key in ("PATH", "FAKE_LOG", "FAKE_STASH", "FAKE_FAIL"):
        monkeypatch.setenv(key, environment[key])

    monkeypatch.chdir(tmp_path)

    for out_dir in (".", "tables"):
        path = spectre.characterise(
            profile, "nfet_03v3", "typical", pdk_root="/pdk", out_dir=out_dir,
            keep_raw=True, dtype="float64",
        )

        _assert_table(path, expected, "nfet")
        assert (tmp_path / out_dir / "demo_nfet_03v3_typical_spectre" / "results" / "L002.raw.gz").is_file()


@pytest.mark.parametrize("given", ["option", "PDK_ROOT", "profile"])
def test_characterise_takes_a_relative_pdk_root_from_here_or_the_profile(
    tmp_path, fake_spectre, monkeypatch, given,
):
    # Spectre runs in the deck's own folder, so a root written as it is
    # given would be looked for in there, while the ngspice path takes
    # it from the current folder, or from the profile's folder.
    environment, expected, _ = fake_spectre

    for key in ("PATH", "FAKE_LOG", "FAKE_STASH", "FAKE_FAIL"):
        monkeypatch.setenv(key, environment[key])

    monkeypatch.delenv("PDK_ROOT", raising=False)

    (tmp_path / "work").mkdir()
    (tmp_path / "profiles").mkdir()
    monkeypatch.chdir(tmp_path / "work")

    text = _profile_text()
    pdk_root = None

    if given == "option":
        pdk_root = "mypdks"
        root = tmp_path / "work" / "mypdks"
    elif given == "PDK_ROOT":
        monkeypatch.setenv("PDK_ROOT", "mypdks")
        root = tmp_path / "work" / "mypdks"
    else:
        text = text.replace('name = "demo"', 'name = "demo"\npdk_root = "kits"')
        root = tmp_path / "profiles" / "kits"

    (tmp_path / "profiles" / "demo.toml").write_text(text)

    path = spectre.characterise(
        tmp_path / "profiles" / "demo.toml", "nfet_03v3", "typical",
        pdk_root=pdk_root, out_dir="rel", keep_raw=True, dtype="float64",
    )

    deck = (tmp_path / "work" / "rel" / "demo_nfet_03v3_typical_spectre"
            / "device.scs").read_text()

    assert f'include "{root.as_posix()}/models/design.scs" section=tt' in deck
    _assert_table(path, expected, "nfet")


def test_the_characterise_command_prints_the_warnings_plainly(tmp_path, fake_spectre, monkeypatch, capsys):
    from moslut import characterise

    environment, _, _ = fake_spectre

    for key in ("PATH", "FAKE_LOG", "FAKE_STASH", "FAKE_FAIL"):
        monkeypatch.setenv(key, environment[key])

    # Results without vth, which the reader warns about.
    values, _ = _spectre_values("nfet")

    for index in range(len(L)):
        nutbin.write(
            tmp_path / "stash" / f"L{index:03d}.raw",
            _length_plots(values, index, "nfet", [n for n in spectre.SAVED if n != "vth"]),
            title=_title("nfet", index),
        )

    (tmp_path / "demo.toml").write_text(_profile_text())

    with warnings.catch_warnings():
        warnings.simplefilter("error", spectre.SpectreWarning)
        status = characterise.main(
            [str(tmp_path / "demo.toml"), "--simulator", "spectre", "--device",
             "nfet_03v3", "--corner", "typical", "--pdk-root", "/pdk",
             "--out", str(tmp_path / "out")]
        )

    assert status == 0
    assert "warning: L000.raw.gz has no M1:vth" in capsys.readouterr().err


def test_characterise_without_spectre_points_at_the_split_path(profile, tmp_path):
    with pytest.raises(RuntimeError, match="moslut spectre deck.*moslut spectre read"):
        spectre.characterise(
            profile, "nfet_03v3", pdk_root="/pdk", out_dir=tmp_path,
            spectre="no-such-spectre-here",
        )


# ----------------------------------------------------------------------
# The command line
# ----------------------------------------------------------------------

def test_the_commands_write_a_deck_and_read_it(profile, tmp_path, capsys):
    folder = tmp_path / "deck"

    status = cli.main(
        ["spectre", "deck", str(profile.path), "--device", "nfet_03v3",
         "--pdk-root", "/pdk", "-o", str(folder)]
    )

    assert status == 0
    assert (folder / "run.sh").is_file()

    values, expected = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")
    table = tmp_path / "t.npz"

    status = cli.main(
        ["spectre", "read", str(folder), "--profile", str(profile.path),
         "--device", "nfet_03v3", "-o", str(table), "--dtype", "float64"]
    )

    assert status == 0
    assert "Wrote" in capsys.readouterr().out
    _assert_table(table, expected, "nfet")


def test_the_read_command_in_the_readme_works_from_the_deck(tmp_path, monkeypatch, capsys):
    # The layout of the README's recipe, where the profile is next to the
    # deck's folder, and the folder has a space in its name.
    (tmp_path / "my pdks").mkdir()
    (tmp_path / "my pdks" / "mypdk.toml").write_text(_profile_text())
    monkeypatch.chdir(tmp_path / "my pdks")

    assert cli.main(
        ["spectre", "deck", "mypdk.toml", "--device", "nfet_03v3", "--pdk-root",
         "/pdk", "-o", "deck"]
    ) == 0

    folder = tmp_path / "my pdks" / "deck"
    values, expected = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")

    readme = (folder / "README.txt").read_text()
    command = next(
        line.strip() for line in readme.splitlines()
        if line.strip().startswith("moslut spectre read")
    )
    arguments = shlex.split(command)

    assert arguments[arguments.index("--profile") + 1] == str(tmp_path / "my pdks" / "mypdk.toml")

    monkeypatch.chdir(folder)
    capsys.readouterr()

    assert cli.main(arguments[1:] + ["--dtype", "float64"]) == 0, capsys.readouterr().err
    _assert_table(folder / "demo_nfet_03v3_typical.npz", expected, "nfet")


def test_the_read_command_names_the_profile_as_the_shell_takes_it(monkeypatch):
    # On Windows the command is typed into cmd, which doesn't take single
    # quotes, or PowerShell, and the backslashes of the path are a part
    # of it, so there it is put in double quotes.
    path = r"C:\Users\Jane Doe\pdks\mypdk.toml"

    monkeypatch.setattr(spectre, "os", types.SimpleNamespace(name="nt"))

    assert spectre._quoted(path) == f'"{path}"'
    assert shlex.split(spectre._quoted(path)) == [path]

    monkeypatch.setattr(spectre, "os", types.SimpleNamespace(name="posix"))

    assert spectre._quoted("/srv/my pdks/mypdk.toml") == "'/srv/my pdks/mypdk.toml'"


def test_the_read_command_reports_a_problem_plainly(profile, tmp_path, capsys):
    folder = _deck(profile, tmp_path / "deck")

    status = cli.main(
        ["spectre", "read", str(folder), "--profile", str(profile.path),
         "--device", "nfet_03v3"]
    )

    assert status == 1
    assert "moslut spectre read:" in capsys.readouterr().err


def test_a_plot_that_is_not_ours_is_passed_over(profile, tmp_path):
    folder = _deck(profile, tmp_path / "deck")
    values, expected = _spectre_values("nfet")
    _fabricate(folder, values, "nfet")

    plots = _length_plots(values, 1, "nfet")
    extra = ("DC Analysis `dcOp'", ["dummy", "d"], ["dummy", "V"], np.zeros((1, 2)))
    nutbin.write(folder / spectre.RESULTS / "L001.raw.gz", [extra] + plots)

    path = spectre.read(folder, profile, "nfet_03v3", dtype="float64")
    _assert_table(path, expected, "nfet")
