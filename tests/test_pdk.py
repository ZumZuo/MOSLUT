"""
The PDK profile: reading it, the grids it describes and its refusals.
"""

import hashlib
from pathlib import Path

import pytest

from moslut import pdk


PROFILE = '''
[pdk]
name = "demo"
description = "a profile for the tests"

[defaults]
temperature = 27.0
corners = ["typical", "ff"]

[devices.nfet_03v3]
type = "nfet"
vdd = 3.3
W = 2.8e-6
L = { start = 280e-9, stop = 10e-6, points = 5, spacing = "geometric" }
VGS = { start = 0.0, stop = 3.3, step = 0.1 }
VDS = { start = 0.1, stop = 3.3, step = 0.1 }
VSB = [0.0, 0.2, 0.4]
avt = 5.06e-9

[devices.pfet_03v3]
type = "pfet"
vdd = 3.3
W = 2.8e-6
nf = 2
L = [280e-9, 1e-6]
VGS = { start = 0.0, stop = 3.3, points = 34 }
VDS = { start = 0.1, stop = 3.3, step = 0.1 }
temperature = 85.0

[ngspice]
library = '.lib "{pdk_root}/gf180mcuD/libs.tech/ngspice/sm141064.ngspice" {section}'
corners = { typical = "typical", ff = "ff" }
instance = "XM1 d g s b {model} L={L} W={W} nf={nf}"
device = "m.xm1.m0"

[spectre]
library = ['include "{pdk_root}/models/design.scs" section={section}']
corners = { typical = "tt", ff = "ff" }
instance = "M1 (d g s b) {model} l={L} w={W} nf={nf}"
device = "M1"
scale = 1e-6
models = { nfet_03v3 = "nch_33" }
'''


def _write(tmp_path, text=PROFILE, name="demo.toml"):
    path = tmp_path / name
    path.write_text(text)

    return path


def test_a_profile_reads_its_devices_and_simulators(tmp_path):
    profile = pdk.load(_write(tmp_path))

    assert profile.name == "demo"
    assert set(profile.devices) == {"nfet_03v3", "pfet_03v3"}
    assert set(profile.simulators) == {"ngspice", "spectre"}
    assert len(profile.sha256) == 64

    nfet = profile.device("nfet_03v3")

    assert nfet.type == "nfet"
    assert nfet.shape == (5, 3, 33, 34)
    assert nfet.VGS[-1] == 3.3
    assert nfet.L[0] == pytest.approx(280e-9)
    assert nfet.L[-1] == pytest.approx(10e-6)
    assert nfet.constants == {"avt": 5.06e-9}
    assert nfet.corners == ("typical", "ff")
    assert nfet.temperature == 27.0

    pfet = profile.device("pfet_03v3")

    assert pfet.nf == 2
    assert pfet.VSB == (0.0,)
    assert pfet.temperature == 85.0
    assert len(pfet.VGS) == 34


def test_a_profile_has_the_same_hash_with_the_line_endings_of_windows(tmp_path):
    # Git on Windows checks a profile out with "\r\n" at the end of each
    # line, as the editors there save it, and its hash has to be the one
    # that a table built from it on Linux records.
    unix = tmp_path / "unix.toml"
    unix.write_bytes(PROFILE.encode("utf-8"))
    windows = tmp_path / "windows.toml"
    windows.write_bytes(PROFILE.replace("\n", "\r\n").encode("utf-8"))

    assert pdk.load(windows).sha256 == pdk.load(unix).sha256
    assert pdk.load(unix).sha256 == hashlib.sha256(unix.read_bytes()).hexdigest()


def test_a_simulator_fills_in_the_library_and_names_the_model(tmp_path):
    profile = pdk.load(_write(tmp_path))
    nfet = profile.device("nfet_03v3")

    ngspice = profile.simulator("ngspice")

    assert ngspice.library_lines("ff", "/pdks") == [
        '.lib "/pdks/gf180mcuD/libs.tech/ngspice/sm141064.ngspice" ff'
    ]
    assert ngspice.model(nfet) == "nfet_03v3"
    assert ngspice.length(0.5e-6) == 0.5e-6

    spectre = profile.simulator("spectre")

    assert spectre.library_lines("typical", "/pdks") == [
        'include "/pdks/models/design.scs" section=tt'
    ]
    assert spectre.model(nfet) == "nch_33"
    assert spectre.length(0.5e-6) == pytest.approx(0.5)

    with pytest.raises(ValueError, match="has no corner 'ss'"):
        spectre.section("ss")


def test_the_pdk_root_comes_from_the_option_the_profile_or_the_environment(
    tmp_path, monkeypatch
):
    profile = pdk.load(_write(tmp_path))

    monkeypatch.delenv("PDK_ROOT", raising=False)

    with pytest.raises(ValueError, match="Set PDK_ROOT"):
        profile.root()

    monkeypatch.setenv("PDK_ROOT", "/from/env")

    # Paths rather than strings, as Windows writes the separators the
    # other way round.
    assert profile.root() == Path("/from/env")
    assert profile.root("/given") == Path("/given")


def test_the_local_pdk_root_is_absolute_wherever_ngspice_runs(
    tmp_path, monkeypatch
):
    # ngspice runs in a folder of its own, so a relative path in a deck
    # points nowhere. A relative --pdk-root or PDK_ROOT is taken from
    # the current folder, and a relative pdk_root in the profile from
    # the profile's own folder, while root() keeps the path as it is
    # written, for a Spectre deck that may run on another machine.
    (tmp_path / "work").mkdir()
    (tmp_path / "profiles").mkdir()

    monkeypatch.chdir(tmp_path / "work")
    monkeypatch.setenv("PDK_ROOT", "env_pdks")

    profile = pdk.load(_write(tmp_path / "profiles"))

    assert profile.local_root() == tmp_path / "work" / "env_pdks"
    assert profile.local_root("../pdks") == tmp_path / "pdks"
    assert profile.local_root(str(tmp_path / "abs")) == tmp_path / "abs"
    assert profile.root() == Path("env_pdks")

    text = PROFILE.replace(
        'description = "a profile for the tests"',
        'description = "a profile for the tests"\npdk_root = "../pdks"',
    )
    profile = pdk.load(_write(tmp_path / "profiles", text))

    assert profile.local_root() == tmp_path / "pdks"
    assert profile.local_root("given") == tmp_path / "work" / "given"
    assert profile.root() == Path("../pdks")


@pytest.mark.parametrize(
    "change, message",
    [
        # The example is the width given, in micrometres.
        (("vdd = 3.3\nW = 2.8e-6\nL = { start", "vdd = 3.3\nW = 2.8\nL = { start"),
         r"W = 2\.8 is not a width in metres, so 2\.8 um is 2\.8e-6\."),
        (("L = [280e-9, 1e-6]", "L = [1e-6, 280e-9]"), "strictly increasing"),
        (("L = [280e-9, 1e-6]", "L = [0.28, 1.0]"),
         r"not a length in metres, so 0\.28 um is 0\.28e-6\."),
        (('type = "pfet"', 'type = "pmos"'), "must be 'nfet' or 'pfet'"),
        (("VSB = [0.0, 0.2, 0.4]", "VSB = { start = 0.0, stop = 0.4 }"),
         "needs either step or points"),
        (('device = "M1"', ""), r"\[spectre\] needs device"),
        (("{model} l={L}", "nch l={L}"), "must contain {model}"),
        (("nf = 2", "nf = 0"), "nf must be a whole number"),
        (("avt = 5.06e-9", "avt = 5.06e-9\ncolour = 1"), "which a device"),
        (('name = "demo"', 'name = "demo"\npdk_rot = "/pdks"'),
         r"\[pdk\] has pdk_rot, which it doesn't take"),
        (('models = { nfet_03v3 = "nch_33" }', 'models = { nfet_3v3 = "nch_33" }'),
         r"\[spectre\] models has nfet_3v3, which is not a device"),
        # The PFET has nf = 2, which the table would record for a device
        # simulated with one finger.
        (("{model} L={L} W={W} nf={nf}", "{model} L={L} W={W}"),
         r"\[devices.pfet_03v3\] has nf = 2, but the \[ngspice\] instance"),
    ],
)
def test_a_broken_profile_is_refused_with_a_message(tmp_path, change, message):
    old, new = change

    assert old in PROFILE

    with pytest.raises(ValueError, match=message):
        pdk.load(_write(tmp_path, PROFILE.replace(old, new, 1)))


def test_a_name_that_is_neither_a_file_nor_a_shipped_profile_is_refused():
    with pytest.raises(ValueError, match="No profile file at nothing_here"):
        pdk.load("nothing_here")


def test_a_file_that_is_not_toml_is_refused(tmp_path):
    with pytest.raises(ValueError, match="is not valid TOML"):
        pdk.load(_write(tmp_path, "[pdk\nname = "))


def test_a_table_built_from_a_profile_describes_itself(tmp_path):
    profile = pdk.load(_write(tmp_path))

    meta = profile.table_meta("nfet_03v3", "ff", "spectre")

    assert meta["device_type"] == "nfet"
    assert meta["technology"] == "demo"
    assert meta["model"] == "nch_33"
    assert meta["corner"] == "ff"
    assert meta["vdd"] == 3.3
    assert meta["avt"] == 5.06e-9
    assert meta["profile_sha256"] == profile.sha256
    assert profile.table_name("nfet_03v3", "ff") == "demo_nfet_03v3_ff.npz"

    with pytest.raises(ValueError, match="not 'ss'"):
        profile.table_meta("nfet_03v3", "ss", "ngspice")


def test_the_device_path_takes_the_model_and_ngspice_s_lower_case(tmp_path):
    text = PROFILE.replace('device = "m.xm1.m0"', 'device = "M.XM1.M{model}"')
    text = text.replace('device = "M1"', 'device = "I0.M{model}"')
    profile = pdk.load(_write(tmp_path, text))
    nfet = profile.device("nfet_03v3")

    assert profile.simulator("ngspice").device_path(nfet) == "m.xm1.mnfet_03v3"
    assert profile.simulator("spectre").device_path(nfet) == "I0.Mnch_33"
