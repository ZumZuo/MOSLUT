"""
The tools behind "moslut pdk": listing and showing the profiles, the
template, and the probe, whose checks we try on canned ngspice output
so that they need no ngspice, and then on a real ngspice when there is
one.
"""

import os
import re
import shutil
from pathlib import Path

import pytest

from moslut import cli, pdk, pdk_tools


# A copy of the GF180MCU setup of decks/gf180mcu_*.spice, with a short
# grid, for the probe.
GF180 = '''
[pdk]
name = "gf180mcu"
description = "GF180MCU for the tests"

[defaults]
corners = ["typical", "ff"]

[devices.nfet_03v3]
type = "nfet"
vdd = 3.3
W = 2.8e-6
L = { start = 280e-9, stop = 10e-6, points = 5, spacing = "geometric" }
VGS = { start = 0.0, stop = 3.3, step = 0.1 }
VDS = { start = 0.1, stop = 3.3, step = 0.1 }

[devices.pfet_03v3]
type = "pfet"
vdd = 3.3
W = 2.8e-6
L = { start = 280e-9, stop = 10e-6, points = 5, spacing = "geometric" }
VGS = { start = 0.0, stop = 3.3, step = 0.1 }
VDS = { start = 0.1, stop = 3.3, step = 0.1 }

[ngspice]
library = [
    '.include "{pdk_root}/gf180mcuD/libs.tech/ngspice/design.ngspice"',
    '.lib "{pdk_root}/gf180mcuD/libs.tech/ngspice/sm141064.ngspice" {section}',
]
corners = { typical = "typical", ff = "ff" }
instance = "XM1 d g s b {model} L={L} W={W} nf={nf} ad='int((nf+1)/2) * W/nf * 0.18u' as='int((nf+2)/2) * W/nf * 0.18u' pd='2*int((nf+1)/2) * (W/nf + 0.18u)' ps='2*int((nf+2)/2) * (W/nf + 0.18u)' nrd='0.18u / W' nrs='0.18u / W' sa=0 sb=0 sd=0"
device = "m.xm1.m0"
'''


def _gf180(tmp_path, text=GF180):
    path = tmp_path / "gf180mcu.toml"
    path.write_text(text)

    return pdk.load(path)


def _show_block(values):
    """What ngspice prints for "show <device> : names"."""

    lines = [
        " BSIM4v5: Berkeley Short Channel IGFET Model-4",
        "     device              m.xm1.m0",
        "      model           nfet_03v3.8",
    ]
    lines += [f"{name:>11} {value:>21}" for name, value in values.items()]

    return "\n".join(lines) + "\n"


def _canned(shortest, longest=1e-5, path="m.xm1.m0", scale_line=""):
    """
    The stdout of the probe deck, modelled on a real GF180 run, with
    `shortest` the values shown at the shortest length.
    """

    listing = (
        "   308 : m.xm1.m0 d g s b nfet_03v3 ad=    5.04e-13     "
        "l=    2.800000000000000e-07     w=    2.800000000000000e-06\n"
        "    48 : vg g 0 1.98\n"
        "    49 : vd d 0 1.65\n"
        "   137 : .model nfet_03v3.0 nmos a0=0.11197377\n"
        "+ a1=0 a2=1\n"
    ).replace("m.xm1.m0", path)

    return (
        "Circuit: * moslut pdk probe\n"
        "moslut-probe-listing\n"
        + listing
        + scale_line
        + "No. of Data Rows : 1\n"
        "moslut-probe-shortest\n"
        + _show_block(shortest)
        + "moslut-probe-longest\n"
        + _show_block({"l": f"{longest:g}", "w": "2.8e-06", "id": "4.8e-06"})
        + "moslut-probe-end\n"
    )


def _all_names(**changes):
    values = {name: "1e-15" for name in pdk_tools.NEEDED + pdk_tools.OPTIONAL}
    values.update({"id": "0.000605", "gm": "0.000563", "l": "2.8e-07", "w": "2.8e-06"})
    values.update(changes)

    return values


# ----------------------------------------------------------------------
# list, show and the SKY130 profile
# ----------------------------------------------------------------------

def test_list_names_the_shipped_profiles_and_their_devices(capsys):
    assert cli.main(["pdk", "list"]) == 0

    out = capsys.readouterr().out

    assert "sky130" in out
    assert "nfet_01v8 (nfet), pfet_01v8 (pfet)" in out


def test_show_gives_the_grids_and_the_table_size(capsys):
    assert cli.main(["pdk", "show", "sky130"]) == 0

    out = capsys.readouterr().out

    assert "40 values from 0.15 um to 10 um, geometric" in out
    assert "40 x 7 x 36 x 181 = 1,824,480 points per array" in out
    assert "about 248 MB per corner" in out
    assert "operating point at m.xm1.msky130_fd_pr__pfet_01v8" in out


def test_show_refuses_a_profile_that_does_not_exist(capsys):
    assert cli.main(["pdk", "show", "no_such_pdk"]) == 1
    assert "no shipped profile" in capsys.readouterr().err


def test_the_sky130_profile_keeps_inside_the_model_bins():
    profile = pdk.load("sky130")
    setup = profile.simulator("ngspice")

    assert setup.scale == 1e-6
    assert set(setup.corners) == {"tt", "ff", "ss", "fs", "sf"}

    for device in profile.devices.values():
        # The bins of both devices run from 0.15 um to 100 um in L, and
        # both have a bin from 3 um to 5 um in W.
        assert device.L[0] == pytest.approx(0.15e-6)
        assert device.L[-1] <= 100e-6
        assert 3e-6 < device.W < 5e-6
        assert device.vdd == 1.8
        assert device.VGS[-1] == 1.8 and device.VDS[-1] == 1.8
        assert device.constants == {}

        model = setup.model(device)

        assert model == f"sky130_fd_pr__{device.name}"
        assert pdk_tools.device_path(setup, device) == f"m.xm1.m{model}"

        meta = profile.table_meta(device, "tt", "ngspice")

        assert meta["model"] == model
        assert profile.table_name(device, "ff") == f"sky130_{device.name}_ff.npz"


def test_the_probe_deck_writes_lengths_in_the_unit_of_the_library():
    profile = pdk.load("sky130")
    deck = pdk_tools.probe_deck(profile, "pfet_01v8", "ss", "/pdks")

    assert "sky130_fd_pr__pfet_01v8 L=L_val W=4 nf=1" in deck
    assert ".param L_val=0.15\n" in deck
    assert "alterparam L_val = 10\n" in deck
    assert '.lib "/pdks/sky130A/libs.tech/ngspice/sky130.lib.spice" ss' in deck
    assert "VG g 0 -1.08" in deck
    assert "show m.xm1.msky130_fd_pr__pfet_01v8 : id gm gds" in deck


# ----------------------------------------------------------------------
# template
# ----------------------------------------------------------------------

FILLED = {
    "<short name, which goes into the table file names>": "mypdk",
    "<one line about the PDK>": "a PDK of my own",
    "<nfet name>": "nch",
    "<pfet name>": "pch",
    "<supply in volts>": "1.2",
    "<width in metres>": "1e-6",
    "<shortest length in metres>": "60e-9",
    "<longest length in metres>": "5e-6",
    "<largest body bias in volts>": "0.4",
    "<path of the model library inside the PDK folder>": "mypdk/models.lib",
    "<path of the model file inside the PDK folder>": "mypdk/models.scs",
    "<section for typical>": "tt",
    "<model name>": "nch_mac",
}


@pytest.mark.parametrize("simulator", ["ngspice", "spectre"])
def test_the_template_names_only_the_checks_its_profile_passes(
    tmp_path, simulator, capsys,
):
    text = pdk_tools.template(simulator)
    named = re.findall(r"(?m)^#\s+moslut pdk (\w+) mypdk\.toml$", text)

    for placeholder, value in FILLED.items():
        text = text.replace(placeholder, value)

    filled = tmp_path / "mypdk.toml"
    filled.write_text(text)

    assert cli.main(["pdk", "show", str(filled)]) == 0

    if simulator == "ngspice":
        assert named == ["show", "probe"]
        return

    # probe runs ngspice, so it refuses a profile with only [spectre],
    # and the Spectre template used to tell us to run it all the same.
    assert named == ["show"]
    assert cli.main(["pdk", "probe", str(filled)]) == 1
    assert "has no setup for ngspice" in capsys.readouterr().err


@pytest.mark.parametrize("simulator", ["ngspice", "spectre"])
def test_the_template_loads_once_it_is_filled_in(tmp_path, simulator, capsys):
    assert cli.main(["pdk", "template", "--simulator", simulator]) == 0

    text = capsys.readouterr().out

    assert text == pdk_tools.template(simulator)

    # As printed it doesn't load, so nobody uses it by mistake.
    unfilled = tmp_path / "unfilled.toml"
    unfilled.write_text(text)

    with pytest.raises(ValueError):
        pdk.load(unfilled)

    for placeholder, value in FILLED.items():
        text = text.replace(placeholder, value)

    # Everything outside the comments is filled in.
    code = "\n".join(line.split("#")[0] for line in text.splitlines())

    assert not re.search(r"<[^>]*>", code)

    filled = tmp_path / "mypdk.toml"
    filled.write_text(text)

    profile = pdk.load(filled)

    assert set(profile.devices) == {"nch", "pch"}
    assert list(profile.simulators) == [simulator]
    assert profile.device("nch").shape == (40, 3, 24, 121)
    assert profile.table_name("pch", "ss") == "mypdk_pch_ss.npz"

    setup = profile.simulator(simulator)

    assert setup.section("typical") == "tt"
    assert setup.library_lines("ff", "/pdks")[0].count("/pdks/mypdk/models.") == 1


# ----------------------------------------------------------------------
# Reading what ngspice prints
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, value",
    [("1.0u", 1e-6), ("2.8e-07", 2.8e-7), ("10MEG", 1e7), ("3m", 3e-3),
     ("0.000231259", 0.000231259), ("-4.4203e-16", -4.4203e-16),
     ("?????????", None), ("---------", None)],
)
def test_spice_numbers_are_read_with_their_suffix(text, value):
    result = pdk_tools.spice_number(text)

    assert result == (None if value is None else pytest.approx(value))


def test_the_listing_gives_the_elements_and_the_scale():
    text = (
        "\t* moslut pdk probe: sky130 nfet_01v8 at tt\n"
        " 11907 : m.xm1.msky130_fd_pr__nfet_01v8 d g s b "
        "xm1:sky130_fd_pr__nfet_01v8__model l=    1.5e-01     w=    4.0e+00\n"
        "    48 : vg g 0 1.08\n"
        " 12001 : .model xm1:sky130_fd_pr__nfet_01v8__model.0 nmos\n"
        "+ lmin = 1.5e-07 lmax = 1.8e-07\n"
        "    m.this.is.a.wrapped.line d g s b\n"
        " 14362 : .option scale=1.0u\n"
    )

    elements, scale = pdk_tools.parse_listing(text)

    assert [name for name, _ in elements] == [
        "m.xm1.msky130_fd_pr__nfet_01v8",
        "vg",
    ]
    assert elements[0][1][4] == "xm1:sky130_fd_pr__nfet_01v8__model"
    assert scale == pytest.approx(1e-6)


def test_show_marks_a_name_the_device_does_not_have():
    values = pdk_tools.parse_show(
        _show_block({"id": "9.88657e-05", "foo": "?????????", "qinv": "0"})
    )

    assert values == {"id": pytest.approx(9.88657e-05), "foo": None, "qinv": 0.0}


# ----------------------------------------------------------------------
# The checks, on canned output
# ----------------------------------------------------------------------

def _statuses(result):
    return [status for status, _ in result.checks]


def test_a_right_profile_passes_every_check(tmp_path):
    profile = _gf180(tmp_path)
    result = pdk_tools.assess(profile, "nfet_03v3", _canned(_all_names()), "", 0)

    assert result.ok, result.lines()
    assert "problem" not in _statuses(result)
    assert any("as the profile says" in message for _, message in result.checks)
    assert any("all 38 operating-point names" in message for _, message in result.checks)


def test_a_device_that_answers_is_there_even_if_the_listing_is_cut(tmp_path):
    stdout = _canned(_all_names()).replace("   308 : m.xm1.m0 d g s b", "+ cut")
    result = pdk_tools.assess(_gf180(tmp_path), "nfet_03v3", stdout, "", 0)

    assert result.ok, result.lines()
    assert ("ok", "the device is at m.xm1.m0, as the profile says") in result.checks


def test_a_wrong_device_path_is_found_from_the_listing(tmp_path):
    profile = _gf180(tmp_path, GF180.replace('device = "m.xm1.m0"', 'device = "m.xm1.m1"'))

    # ngspice can't show a device that isn't there, so it prints nothing.
    stdout = _canned({}, path="m.xm1.m0")
    result = pdk_tools.assess(
        profile, "nfet_03v3", stdout,
        "Error: no such device or model name m.xm1.m1\n", 0,
    )

    assert not result.ok
    assert result.found_path == "m.xm1.m0"
    assert any('should be "m.xm1.m0"' in message for _, message in result.checks)


def test_a_wrong_scale_is_reported_against_the_library(tmp_path):
    # The library sets .option scale=1.0u, and the profile says nothing.
    stdout = _canned(
        _all_names(l="2.8e-13", w="2.8e-12"),
        scale_line="   900 : .option scale=1.0u\n",
    )
    result = pdk_tools.assess(_gf180(tmp_path), "nfet_03v3", stdout, "", 0)

    messages = [message for status, message in result.checks if status == "problem"]

    assert any("scale should be 1e-06, not 1" in message for message in messages)
    assert any("ngspice gives l = 2.8e-13 m" in message for message in messages)


def test_missing_names_and_a_failed_longest_length_are_reported(tmp_path):
    shortest = _all_names(gds="?????????", cgbo="?????????", qinv="0")
    stdout = _canned(shortest, longest=2.8e-7)
    result = pdk_tools.assess(_gf180(tmp_path), "nfet_03v3", stdout, "", 0)

    checks = dict((message.split(",")[0], status) for status, message in result.checks)

    assert not result.ok
    assert checks["the device has no gds"] == "problem"
    assert checks["the device has no cgbo"] == "note"
    assert ("note", "qinv is exactly 0 at this bias, which the model may give everywhere") in result.checks
    assert any(
        status == "problem" and message.startswith("the longest length, 10 um")
        for status, message in result.checks
    )


def test_the_probe_reports_what_characterise_would_stop_at(tmp_path):
    # moslut characterise refuses a run whose log has such a line, so
    # the probe has to say so too, while a model parameter that ngspice
    # doesn't know and ignores is fine for both.
    profile = _gf180(tmp_path)
    stdout = _canned(_all_names())

    result = pdk_tools.assess(
        profile, "nfet_03v3", stdout,
        "unrecognized parameter (hspicever) - ignored\n", 0,
    )

    assert result.ok, result.lines()

    result = pdk_tools.assess(
        profile, "nfet_03v3", stdout,
        "Error: parameter 'l_val' not found,\n   command 'alterparam' skipped\n",
        0,
    )

    assert not result.ok
    assert ("", "command 'alterparam' skipped") in result.checks


def test_a_library_that_does_not_load_says_why(tmp_path):
    stderr = (
        "Error on line 1576 or its substitute:\n"
        "  m.xm1.m0 d g s b nfet_03v3 l= 2.8e-13\n"
        "could not find a valid modelname\n"
        "    Simulation interrupted due to error!\n"
    )
    result = pdk_tools.assess(_gf180(tmp_path), "nfet_03v3", "Circuit: x\n", stderr, 1)

    assert not result.ok
    assert result.checks[0] == ("problem", "the netlist doesn't load (ngspice exit status 1)")
    assert ("", "m.xm1.m0 d g s b nfet_03v3 l= 2.8e-13") in result.checks
    assert any("the scale is wrong" in message for _, message in result.checks)


@pytest.mark.parametrize(
    "stderr, kept, hint",
    [
        # The template's instance line, for a PDK of plain .model cards.
        (
            "Error: unknown subckt: xm1 d g s b nch l={l_val} w=2e-06 nf=1\n"
            "    Simulation interrupted due to error!\n",
            "Error: unknown subckt: xm1 d g s b nch l={l_val} w=2e-06 nf=1",
            'for a PDK of plain .model cards it is "M1 d g s b {model} '
            'L={L} W={W}" with the device "m1"',
        ),
        # nf on a BSIM3 model, which doesn't take it.
        (
            "Error on line 2 or its substitute:\n"
            "  m1 d g s b nch l=    5.000000000000000e-07     w=2e-06 nf=1\n"
            "  unknown parameter (nf) \n"
            "    Simulation interrupted due to error!\n",
            "unknown parameter (nf)",
            "the instance line gives a parameter that the model doesn't take",
        ),
    ],
    ids=["subcircuit", "parameter"],
)
def test_an_instance_line_that_does_not_load_says_why(
    tmp_path, stderr, kept, hint
):
    result = pdk_tools.assess(_gf180(tmp_path), "nfet_03v3", "Circuit: x\n", stderr, 1)
    messages = [message for _, message in result.checks]

    assert messages[0] == "the netlist doesn't load (ngspice exit status 1)"
    assert kept in messages
    assert any(hint in message for message in messages)


def test_a_corner_without_a_library_section_is_found_before_ngspice(tmp_path):
    library = tmp_path / "models.lib"
    library.write_text(".lib tt\n.endl tt\n.lib ff\n.endl ff\n")

    text = (
        GF180.replace(
            "'.include \"{pdk_root}/gf180mcuD/libs.tech/ngspice/design.ngspice\"',\n", ""
        )
        .replace("gf180mcuD/libs.tech/ngspice/sm141064.ngspice", "models.lib")
        .replace('corners = { typical = "typical", ff = "ff" }',
                 'corners = { typical = "tt", ff = "fast" }')
    )
    profile = _gf180(tmp_path, text)
    result = pdk_tools.ProbeResult("gf180mcu", "nfet_03v3", "typical")

    usable = pdk_tools.check_library(profile, profile.device("nfet_03v3"), tmp_path, result)

    assert not usable
    assert result.checks == [
        ("problem", "models.lib has no section fast, which [ngspice] corners asks for")
    ]


def test_a_missing_library_file_is_found_before_ngspice(tmp_path):
    profile = _gf180(tmp_path)
    result = pdk_tools.ProbeResult("gf180mcu", "nfet_03v3", "typical")

    assert not pdk_tools.check_library(profile, profile.device("nfet_03v3"), tmp_path, result)
    assert "doesn't exist" in result.checks[0][1]


@pytest.mark.parametrize("given", ["option", "environment"])
def test_the_probe_finds_ngspice_as_characterise_does(
    tmp_path, monkeypatch, capsys, given
):
    # The option comes first, then MOSLUT_NGSPICE, then PATH, for both.
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("MOSLUT_NGSPICE", raising=False)

    arguments = ["pdk", "probe", "gf180mcu", "--pdk-root", str(tmp_path)]

    if given == "option":
        arguments += ["--ngspice", "/nowhere/ngspice"]
    else:
        monkeypatch.setenv("MOSLUT_NGSPICE", "/nowhere/ngspice")

    assert cli.main(arguments) == 1

    assert capsys.readouterr().err == (
        "moslut pdk: Can't find ngspice ('/nowhere/ngspice'). Install it and "
        "put it on PATH, or give the program with --ngspice or "
        "MOSLUT_NGSPICE.\n"
    )


def test_the_probe_refuses_a_pdk_folder_with_a_space(tmp_path, capsys):
    # The library files are there, but ngspice can't read their path.
    folder = tmp_path / "my pdks"
    (folder / "gf180mcuD").mkdir(parents=True)

    assert cli.main(["pdk", "probe", "gf180mcu", "--pdk-root", str(folder)]) == 1
    assert "The PDK folder can't have spaces" in capsys.readouterr().err


# ----------------------------------------------------------------------
# The probe with a real ngspice
# ----------------------------------------------------------------------

NGSPICE = shutil.which("ngspice")
PDK_ROOT = os.environ.get("PDK_ROOT")


def _needs(folder):
    return pytest.mark.skipif(
        NGSPICE is None or not PDK_ROOT or not (Path(PDK_ROOT) / folder).is_dir(),
        reason=f"needs ngspice and {folder} under PDK_ROOT",
    )


@pytest.mark.slow
@_needs("gf180mcuD")
def test_the_probe_passes_gf180_with_ngspice(tmp_path, capsys):
    path = tmp_path / "gf180mcu.toml"
    path.write_text(GF180)

    assert cli.main(["pdk", "probe", str(path)]) == 0

    out = capsys.readouterr().out

    assert out.count("all 38 operating-point names the table uses exist") == 2
    assert "The ngspice setup of the profile works." in out


@pytest.mark.slow
@_needs("gf180mcuD")
def test_the_probe_finds_the_device_with_ngspice(tmp_path, capsys):
    path = tmp_path / "gf180mcu.toml"
    path.write_text(GF180.replace('device = "m.xm1.m0"', 'device = "m.xm1.m1"'))

    assert cli.main(["pdk", "probe", str(path), "--device", "pfet_03v3"]) == 1

    out = capsys.readouterr().out

    assert 'should be "m.xm1.m0"' in out
    assert "all 38 operating-point names the table uses exist" in out


@pytest.mark.slow
@_needs("sky130A")
def test_the_probe_passes_sky130_with_ngspice(capsys):
    # The SKY130 library takes about 34 s to load, so we probe one device.
    assert cli.main(["pdk", "probe", "sky130", "--device", "nfet_01v8"]) == 0

    out = capsys.readouterr().out

    assert "the device is at m.xm1.msky130_fd_pr__nfet_01v8" in out
    assert "the scale is 1e-06" in out
