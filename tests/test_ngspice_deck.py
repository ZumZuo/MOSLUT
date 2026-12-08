"""
The ngspice deck that moslut writes from a PDK profile.

The GF180MCU tables in data/ were built from two decks written by hand,
which moslut no longer ships. We keep the lines of those decks that say
what they swept here, and check that the deck written from the
gf180mcu profile sweeps the same thing: the same library, the same
instance line and sources, the same lengths, body biases and DC sweep,
and the same saved vectors. We compare what the lines say rather than
their text.
"""

import os
import re
import shutil
from pathlib import Path

import numpy as np
import pytest

from moslut import MOSLUT, database, pdk
from moslut.characterise import characterise
from moslut.ngspice_deck import QUANTITIES, write_deck


# The lines of decks/gf180mcu_{nfet,pfet}_03v3.spice that set what was
# swept, as they were when the tables in data/ were built.
OLD_NFET = """
XM1 D G 0 B nfet_03v3 L=L_val W=W_val nf=1
+ ad='int((nf+1)/2) * W/nf * 0.18u' as='int((nf+2)/2) * W/nf * 0.18u'
+ pd='2*int((nf+1)/2) * (W/nf + 0.18u)' ps='2*int((nf+2)/2) * (W/nf + 0.18u)'
+ nrd='0.18u / W' nrs='0.18u / W' sa=0 sb=0 sd=0
VGS G 0 0
VSB 0 B bulk
VDS D 0 3.3

.include "@PDK_ROOT@/gf180mcuD/libs.tech/ngspice/design.ngspice"
.lib "@PDK_ROOT@/gf180mcuD/libs.tech/ngspice/sm141064.ngspice" @CORNER@

.param W_val=2.8u
.param L_val=280n
.param bulk=0

.control
set filetype=binary
set num_threads=1
let vsb_val = 0
let vsb_step = 0.2
let vsb_stop = 1.2
let L_mul = 1.05
let L_stop = 10u
while vsb_val le vsb_stop
	let L = 280n
	while L le L_stop
		alterparam bulk = $&vsb_val
		alterparam L_val = $&L
		reset
		save all
		+ @m.xm1.m0[id] @m.xm1.m0[gm]
		+ @m.xm1.m0[gds] @m.xm1.m0[gmbs]
		+ @m.xm1.m0[vth] @m.xm1.m0[vgsteff]
		+ @m.xm1.m0[vdsat] @m.xm1.m0[vdseff]
		+ @m.xm1.m0[cgg] @m.xm1.m0[cgd]
		+ @m.xm1.m0[cgs] @m.xm1.m0[cgb]
		+ @m.xm1.m0[cdg] @m.xm1.m0[cdd]
		+ @m.xm1.m0[cds] @m.xm1.m0[cdb]
		+ @m.xm1.m0[csg] @m.xm1.m0[csd]
		+ @m.xm1.m0[css] @m.xm1.m0[csb]
		+ @m.xm1.m0[cbg] @m.xm1.m0[cbd]
		+ @m.xm1.m0[cbs] @m.xm1.m0[cbb]
		+ @m.xm1.m0[cgdo] @m.xm1.m0[cgso] @m.xm1.m0[cgbo]
		+ @m.xm1.m0[capbd] @m.xm1.m0[capbs]
		+ @m.xm1.m0[qg] @m.xm1.m0[qd]
		+ @m.xm1.m0[qs] @m.xm1.m0[qb]
		+ @m.xm1.m0[qinv] @m.xm1.m0[isub]
		+ @m.xm1.m0[nf] @m.xm1.m0[weff] @m.xm1.m0[leff]
		dc vgs 0 3.3 0.01 vds 0.1 3.3 0.1
		write @OUT@
		set appendwrite
		let L = L * L_mul
	end
	let vsb_val = vsb_val + vsb_step
end
.endc
"""

# The PFET deck was the mirror image, with these changes.
OLD_PFET = (
    OLD_NFET.replace("nfet_03v3", "pfet_03v3")
    .replace("VGS G 0 0\nVSB 0 B bulk\nVDS D 0 3.3", "VBS B 0 bulk\nVSG 0 G 0\nVSD 0 D 3.3")
    .replace("vsb_", "vbs_")
    .replace("dc vgs 0 3.3 0.01 vds 0.1 3.3 0.1", "dc vsg 0 3.3 0.01 vsd 0.1 3.3 0.1")
)

OLD = {"nfet_03v3": OLD_NFET, "pfet_03v3": OLD_PFET}

PDK_ROOT = "/pdk"

_SCALE = {"n": 1e-9, "u": 1e-6, "": 1.0}


# ----------------------------------------------------------------------
# Reading a deck
# ----------------------------------------------------------------------

def _number(text):
    match = re.fullmatch(r"([0-9.eE+-]+?)([nu]?)", text.strip())

    assert match, f"not a number this test understands: {text!r}"

    return float(match.group(1)) * _SCALE[match.group(2)]


def _joined(deck):
    """The lines of a deck with the + continuation lines joined on."""

    lines = []

    for line in deck.splitlines():
        stripped = line.strip()

        if stripped.startswith("+") and lines:
            lines[-1] += " " + stripped[1:].strip()

        elif stripped and not stripped.startswith("*"):
            lines.append(stripped)

    return lines


def _netlist(deck):
    """The instance, the sources and the library lines, lowercased."""

    lines = _joined(deck.split(".control", 1)[0])

    return {
        "instance": [
            " ".join(line.lower().split())
            for line in lines
            if line.lower().startswith("xm1")
        ],
        "sources": sorted(
            " ".join(line.lower().split())
            for line in lines
            if line.lower().startswith("v")
        ),
        "library": [
            line
            for line in lines
            if line.lower().startswith((".include", ".lib"))
        ],
        "W": [
            _number(line.split("=", 1)[1])
            for line in lines
            if line.lower().startswith(".param w_val")
        ],
    }


def _saved(deck):
    names = set()

    for line in _joined(deck):
        if line.lower().startswith("save"):
            names |= set(re.findall(r"@m\.xm1\.m0\[(\w+)\]", line))

    return names


def _dc(deck):
    return [line.split() for line in _joined(deck) if line.startswith("dc ")]


def _dc_points(deck):
    """
    The values each source of the deck's DC sweep goes through, as
    ngspice 46 steps them (dctrcurv.c): it adds the step to the value
    and stops once the value is more than 1000 times the machine epsilon
    past the stop.
    """

    (tokens,) = _dc(deck)
    sweeps = {}

    for index in range(1, len(tokens), 4):
        source = tokens[index]
        start, stop, step = (_number(v) for v in tokens[index + 1:index + 4])

        values = []
        value = start

        while value - stop <= 1e3 * np.finfo(float).eps:
            values.append(value)
            value += step

        sweeps[source] = values

    return sweeps


def _old_sweep(deck):
    """
    The lengths and body biases the old deck's while loops went
    through. ngspice wrote each length into alterparam through $&L,
    which gives six significant digits, so we round them as it did.
    """

    def setting(name):
        found = re.findall(rf"^\s*let {name} = (\S+)$", deck, flags=re.MULTILINE)

        assert len(found) >= 1, name

        return _number(found[0])

    body = "vsb" if "vsb_val" in deck else "vbs"

    lengths = []
    length = setting("L")

    while length <= setting("L_stop"):
        lengths.append(float("%G" % length))
        length *= setting("L_mul")

    biases = []
    bias = setting(f"{body}_val")

    while bias <= setting(f"{body}_stop"):
        biases.append(float("%G" % bias))
        bias += setting(f"{body}_step")

    return np.array(lengths), np.array(biases)


def _new_sweep(deck):
    lengths = re.findall(r"^\s*foreach lval (.+)$", deck, flags=re.MULTILINE)
    biases = re.findall(r"^\s*foreach vsb (.+)$", deck, flags=re.MULTILINE)

    assert len(lengths) == 1 and len(biases) == 1

    return (
        np.array([float(v) for v in lengths[0].split()]),
        np.array([float(v) for v in biases[0].split()]),
    )


@pytest.fixture(scope="module")
def gf180():
    return pdk.load("gf180mcu")


def _deck(profile, device, corner="typical", **options):
    return write_deck(profile, device, corner, PDK_ROOT, "out.raw", **options)


# ----------------------------------------------------------------------
# The GF180MCU deck sweeps what the old decks swept
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["nfet_03v3", "pfet_03v3"])
@pytest.mark.parametrize("corner", ["typical", "ff", "ss", "fs", "sf"])
def test_netlist_is_the_old_one(gf180, device, corner):
    old = _netlist(
        OLD[device].replace("@PDK_ROOT@", PDK_ROOT).replace("@CORNER@", corner)
    )
    new = _netlist(_deck(gf180, device, corner))

    assert new["instance"] == old["instance"]
    assert new["sources"] == old["sources"]
    assert new["library"] == old["library"]
    assert new["W"] == pytest.approx(old["W"], rel=1e-12)


@pytest.mark.parametrize("device", ["nfet_03v3", "pfet_03v3"])
def test_sweep_is_the_old_one(gf180, device):
    old_lengths, old_biases = _old_sweep(OLD[device])
    new_lengths, new_biases = _new_sweep(_deck(gf180, device))

    # The old decks gave ngspice the lengths to six significant digits,
    # and the new deck writes them in full, which is the one difference.
    assert len(new_lengths) == len(old_lengths) == 74
    assert np.allclose(new_lengths, old_lengths, rtol=5e-6, atol=0)
    assert np.array_equal(new_lengths, np.asarray(gf180.device(device).L))

    assert np.array_equal(new_biases, old_biases)

    # The deck writes the stops half a step past the last value, so we
    # compare the voltages ngspice goes through, which come from the
    # start and the step alone, rather than the text.
    new, old = _dc_points(_deck(gf180, device)), _dc_points(OLD[device])

    assert list(new) == list(old)
    assert new == old
    assert [len(values) for values in new.values()] == [331, 33]


@pytest.mark.parametrize("device", ["nfet_03v3", "pfet_03v3"])
def test_saves_what_the_old_deck_saved(gf180, device):
    assert _saved(_deck(gf180, device)) == _saved(OLD[device])
    assert _saved(_deck(gf180, device)) == set(QUANTITIES)


def test_lengths_match_the_tables_in_data(gf180):
    # These are the lengths of data/gf180_{nfet,pfet}_3v3_typical.npz,
    # which the old builder computed as 280 nm times 1.05 to the power k.
    expected = []
    length = 280e-9

    while length <= 10e-6:
        expected.append(length)
        length *= 1.05

    for name in ("nfet_03v3", "pfet_03v3"):
        assert np.allclose(gf180.device(name).L, expected, rtol=1e-12, atol=0)


def test_mismatch_constants_are_those_moslut_has_always_used(gf180):
    # These were the defaults of DesignKit until the constants moved
    # into the profile: the pair coefficients of the PDK's statistical
    # section, times 0.7071 for one device.
    from conftest import PELGROM

    for device, kind in (("nfet_03v3", "nfet"), ("pfet_03v3", "pfet")):
        constants = gf180.device(device).constants

        for key, value in PELGROM[kind].items():
            assert constants[key] == pytest.approx(value, rel=1e-12), key


# ----------------------------------------------------------------------
# What the deck does to fail closed and to describe itself
# ----------------------------------------------------------------------

def test_deck_quits_with_3_when_the_length_is_not_the_one_asked_for(gf180):
    control = _deck(gf180, "nfet_03v3").split(".control", 1)[1]

    assert "let lchk = 0\n" in control
    assert "let lchk = @m.xm1.m0[l]" in control
    assert "if abs(lchk - $lval) > 1e-6 * $lval" in control
    assert "quit 3" in control

    # The guard runs after the sweep and before the plot is written.
    assert control.index("dc vgs") < control.index("quit 3") < control.index("write ")


def test_each_plot_is_titled_with_its_length_and_body_bias(gf180):
    control = _deck(gf180, "pfet_03v3").split(".control", 1)[1]

    assert 'set curplottitle = "moslut l=$lval vsb=$vsb"' in control
    assert control.index("set curplottitle") < control.index("write ")


def test_each_plot_is_let_go_of_once_it_is_written(gf180):
    # ngspice would otherwise hold all 518 plots, about 2 GB, until the
    # end of the run.
    control = _deck(gf180, "nfet_03v3").split(".control", 1)[1]

    assert re.search(
        r"write out\.raw\n\s*set appendwrite\n\s*destroy all\n\s*end", control
    )


def test_deck_runs_ngspice_on_one_thread_before_the_loops(gf180):
    control = _deck(gf180, "nfet_03v3").split(".control", 1)[1]

    assert "\nset num_threads=1\n" in control
    assert control.index("set num_threads=1") < control.index("foreach ")


def test_a_part_of_the_lengths_can_be_swept(gf180):
    lengths = gf180.device("nfet_03v3").L[10:20]

    deck = _deck(gf180, "nfet_03v3", lengths=lengths)

    assert np.array_equal(_new_sweep(deck)[0], lengths)
    assert f".param L_val={lengths[0]!r}" in deck


# ----------------------------------------------------------------------
# Other profiles
# ----------------------------------------------------------------------

SCALED = """
[pdk]
name = "scaled"

[devices.n1]
type = "nfet"
vdd = 1.8
W = 1e-6
L = [0.15e-6, 0.5e-6]
VGS = { start = 0.0, stop = 1.8, step = 0.1 }
VDS = { start = 0.1, stop = 1.8, step = 0.1 }
VSB = [0.0, 0.3]
corners = ["tt"]

[ngspice]
library = '.lib "{pdk_root}/x.lib.spice" {section}'
corners = { tt = "tt" }
instance = "XM1 d g s b x__{model} L={L} W={W} nf={nf}"
device = "m.xm1.mx"
scale = 1e-6
"""


def _profile(tmp_path, text):
    path = tmp_path / "p.toml"
    path.write_text(text)

    return pdk.load(path)


def test_scaled_library_gets_lengths_in_its_own_unit(tmp_path):
    profile = _profile(tmp_path, SCALED)
    deck = _deck(profile, "n1", "tt")

    assert np.allclose(_new_sweep(deck)[0], [0.15, 0.5])
    assert ".param W_val=1.0" in deck
    assert "if abs(lchk - $lval * 1e-06) > 1e-6 * $lval * 1e-06" in deck
    assert 'set curplottitle = "moslut l=$lval scale=1e-06 vsb=$vsb"' in deck
    assert "@m.xm1.mx[gm]" in deck
    assert "dc vgs 0 1.85 0.1 vds 0.1 1.85 0.1" in deck
    assert "XM1 d g 0 b x__n1 L=L_val W=W_val nf=1" in deck


@pytest.mark.parametrize("stop", [1.8, 3.3, 5.0])
def test_a_grid_of_points_keeps_its_last_point(tmp_path, stop):
    # A step such as 1.8 / 27 is rounded when it is written, and when it
    # was rounded up, the last value went just past a stop written as
    # the last value, and ngspice left that point out.
    lost = []

    for points in range(2, 202):
        profile = _profile(
            tmp_path,
            SCALED.replace(
                "VGS = { start = 0.0, stop = 1.8, step = 0.1 }",
                f"VGS = {{ start = 0.0, stop = {stop}, points = {points} }}",
            ).replace(
                "VDS = { start = 0.1, stop = 1.8, step = 0.1 }",
                f"VDS = {{ start = 0.05, stop = {stop}, points = {points} }}",
            ),
        )

        swept = _dc_points(_deck(profile, "n1", "tt"))

        if [len(values) for values in swept.values()] != [points, points]:
            lost.append(points)

    assert lost == []


def test_instance_line_without_the_nodes_is_refused(tmp_path):
    profile = _profile(
        tmp_path,
        SCALED.replace("XM1 d g s b x__", "XM1 d g b s x__"),
    )

    with pytest.raises(ValueError, match="nodes d g s b"):
        _deck(profile, "n1", "tt")


def test_uneven_gate_grid_is_refused(tmp_path):
    profile = _profile(
        tmp_path,
        SCALED.replace(
            "VGS = { start = 0.0, stop = 1.8, step = 0.1 }",
            "VGS = [0.0, 0.1, 0.5]",
        ),
    )

    with pytest.raises(ValueError, match="evenly spaced"):
        _deck(profile, "n1", "tt")


def test_corner_the_device_lacks_is_refused(gf180):
    with pytest.raises(ValueError, match="not 'tt'"):
        _deck(gf180, "nfet_03v3", "tt")


def test_raw_name_with_a_space_is_refused(gf180):
    with pytest.raises(ValueError, match="spaces"):
        write_deck(gf180, "nfet_03v3", "typical", PDK_ROOT, "my run.raw")


def test_a_pdk_folder_with_a_space_is_refused(gf180):
    # ngspice reads '.lib "/home/me/my pdks/..."' only up to the space,
    # and then can't find the library.
    with pytest.raises(ValueError, match="PDK folder can't have spaces"):
        write_deck(gf180, "nfet_03v3", "typical", "/home/me/my pdks", "out.raw")


# ----------------------------------------------------------------------
# End to end through ngspice
# ----------------------------------------------------------------------

def _gf180_root():
    root = os.environ.get("PDK_ROOT")

    if root and (Path(root) / "gf180mcuD").is_dir():
        return Path(root)

    return None


needs_ngspice = pytest.mark.skipif(
    shutil.which(os.environ.get("MOSLUT_NGSPICE", "ngspice")) is None
    or _gf180_root() is None,
    reason="needs ngspice and the GF180MCU PDK under $PDK_ROOT",
)


def _coarse(tmp_path, lengths):
    text = pdk.load("gf180mcu").path.read_text()

    text = re.sub(r"(?m)^L = .*$", f"L = {lengths!r}", text)
    text = re.sub(r"(?m)^VSB = .*$", "VSB = [0.0, 0.6]", text)
    text = re.sub(r"(?m)^VDS = .*$", "VDS = { start = 0.1, stop = 3.3, step = 0.4 }", text)
    text = re.sub(r"(?m)^VGS = .*$", "VGS = { start = 0.0, stop = 3.3, step = 0.1 }", text)

    path = tmp_path / "gf180mcu.toml"
    path.write_text(text)

    return pdk.load(path)


@pytest.mark.slow
@needs_ngspice
@pytest.mark.parametrize("device", ["nfet_03v3", "pfet_03v3"])
def test_coarse_gf180_table_is_built_through_ngspice(tmp_path, device):
    profile = _coarse(tmp_path, [280e-9, 1e-6, 5e-6])

    table = characterise(
        profile,
        device,
        "typical",
        pdk_root=_gf180_root(),
        out_dir=tmp_path / "out",
        jobs=2,
        verbose=False,
    )

    assert table == tmp_path / "out" / f"gf180mcu_{device}_typical.npz"
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [table.name]

    report = database.check(table)
    assert not report.errors

    lut = MOSLUT(table)

    assert lut.device == device
    assert lut.corner == "typical"
    assert lut.provenance["simulator"].startswith("ngspice")
    assert lut.constants["avt"] == profile.device(device).constants["avt"]
    assert np.allclose(lut.L, [280e-9, 1e-6, 5e-6], rtol=1e-12)

    with np.load(table) as data:
        assert data["GM"].shape == (3, 2, 9, 34)

        # ID rises with the gate voltage and falls with the length.
        current = data["ID"][:, 0, -1, -1]
        assert np.all(current > 0) and np.all(np.diff(current) < 0)


@pytest.mark.slow
@needs_ngspice
def test_length_outside_the_bins_stops_the_run(tmp_path):
    # GF180MCU's bins end at 50 um, so 60 um has no model, which ngspice
    # would otherwise pass over silently inside the loop.
    profile = _coarse(tmp_path, [280e-9, 60e-6])

    with pytest.raises(RuntimeError, match="did not simulate the length"):
        characterise(
            profile,
            "nfet_03v3",
            "typical",
            pdk_root=_gf180_root(),
            out_dir=tmp_path / "out",
            verbose=False,
        )

    assert not (tmp_path / "out" / "gf180mcu_nfet_03v3_typical.npz").exists()


# ----------------------------------------------------------------------
# End to end through ngspice, on a toy PDK of plain model cards
# ----------------------------------------------------------------------

# A PDK of the kind someone may write a profile for, with plain .model
# cards rather than subcircuits, so the device is M1 and ngspice reports
# it as m1. The cards are BSIM3 (level 8), which has no vgsteff and
# lacks several of BSIM4's capacitances, and a BSIM4 (level 14) pair is
# in the section b4.
TOY_LIBRARY = """\
* A toy PDK of plain model cards, with a section per corner.
.lib tt
.model nch nmos level=8 version=3.3.0 tox=4e-9 vth0=0.45 u0=400
.model pch pmos level=8 version=3.3.0 tox=4e-9 vth0=-0.45 u0=150
.endl tt
.lib b4
.model nch nmos level=14 version=4.8 toxe=4e-9 vth0=0.45 u0=0.04
.model pch pmos level=14 version=4.8 toxe=4e-9 vth0=-0.45 u0=0.015
.endl b4
"""

TOY_PROFILE = """
[pdk]
name = "toy"

[defaults]
corners = ["tt", "b4"]

[devices.nch]
type = "nfet"
vdd = 1.8
W = 2e-6
L = [0.5e-6, 2e-6]
VGS = { start = 0.0, stop = 1.8, step = 0.3 }
VDS = { start = 0.1, stop = 1.8, step = 0.85 }
VSB = [0.0, 0.4]

[devices.pch]
type = "pfet"
vdd = 1.8
W = 2e-6
L = [0.5e-6, 2e-6]
VGS = { start = 0.0, stop = 1.8, step = 0.3 }
VDS = { start = 0.1, stop = 1.8, step = 0.85 }
VSB = [0.0, 0.4]

[ngspice]
library = '.lib "{pdk_root}/toy.lib" {section}'
corners = { tt = "tt", b4 = "b4" }
instance = "M1 d g s b {model} L={L} W={W}"
device = "m1"
"""

needs_only_ngspice = pytest.mark.skipif(
    shutil.which(os.environ.get("MOSLUT_NGSPICE", "ngspice")) is None,
    reason="needs ngspice",
)


def _toy(tmp_path, library=TOY_LIBRARY, **changes):
    """
    The toy PDK in tmp_path/pdk and its profile, with each of `changes`
    replacing a line of the profile that starts with its key.
    """

    (tmp_path / "pdk").mkdir(exist_ok=True)
    (tmp_path / "pdk" / "toy.lib").write_text(library)

    text = TOY_PROFILE

    for key, line in changes.items():
        text = re.sub(rf"(?m)^{key} = .*$", line, text)

    path = tmp_path / "toy.toml"
    path.write_text(text)

    return pdk.load(path)


@needs_only_ngspice
@pytest.mark.parametrize("device", ["nch", "pch"])
def test_a_bsim3_device_gives_a_table_without_what_it_lacks(tmp_path, device):
    # The probe calls everything apart from id, gm and gds optional, and
    # so does the table format, so a BSIM3 device gives a table too.
    profile = _toy(tmp_path)

    table = characterise(
        profile, device, "tt", pdk_root=tmp_path / "pdk",
        out_dir=tmp_path / "out", verbose=False,
    )

    report = database.check(table)

    assert not report.errors

    lut = MOSLUT(table)

    assert {"id", "gm", "gds", "vth", "cgg"} <= set(lut.primitives)
    assert not {"vov", "cgb", "qs"} & set(lut.primitives)

    # Only part of the matrix, so check() says that the blocks leave out
    # the bandwidths that need the rest.
    (capacitance,) = [
        detail for feature, _, detail in report.offers
        if feature.startswith("terminal capacitances")
    ]

    assert capacitance.endswith(
        "there is no cdb_tot or csb_tot, so the blocks leave out those "
        "that need them"
    )

    with np.load(table) as data:
        assert np.all(data["ID"][:, 0, -1, -1] > 0)


@needs_only_ngspice
def test_characterise_names_only_the_table_it_keeps(tmp_path, capsys):
    # The table is built in a hidden work folder and then moved, so the
    # log names only where it ends up, and a BSIM3 device, which has no
    # full row of the matrix, has nothing for the charge check.
    profile = _toy(tmp_path)

    table = characterise(
        profile, "nch", "tt", pdk_root=tmp_path / "pdk",
        out_dir=tmp_path / "out", verbose=True,
    )

    printed = capsys.readouterr().out

    assert "Saved LUT" not in printed
    assert (
        "Capacitance-matrix charge conservation: no row of the matrix is "
        "complete, so none is checked" in printed
    )
    assert table.is_file()


@needs_only_ngspice
def test_a_model_parameter_ngspice_ignores_does_not_stop_the_run(tmp_path):
    # ngspice prints "unrecognized parameter (hspicever) - ignored" for
    # this card, which the probe and characterise both let through.
    from moslut import pdk_tools

    profile = _toy(
        tmp_path,
        library=TOY_LIBRARY.replace("u0=0.04", "u0=0.04 hspicever=2016"),
    )

    probed, = pdk_tools.probe(
        profile, "nch", pdk_root=tmp_path / "pdk", corner="b4"
    )

    assert probed.ok, probed.lines()

    table = characterise(
        profile, "nch", "b4", pdk_root=tmp_path / "pdk",
        out_dir=tmp_path / "out", verbose=False,
    )

    assert not database.check(table).errors


@needs_only_ngspice
def test_a_wrong_device_path_is_named_as_such(tmp_path):
    profile = _toy(tmp_path, device='device = "m9"')

    with pytest.raises(RuntimeError, match="no device m9, so the device path"):
        characterise(
            profile, "nch", "tt", pdk_root=tmp_path / "pdk",
            out_dir=tmp_path / "out", verbose=False,
        )


@needs_only_ngspice
def test_a_refused_table_neither_replaces_a_good_one_nor_is_left_beside_it(
    tmp_path, monkeypatch
):
    profile = _toy(tmp_path)
    out = tmp_path / "out"

    def run():
        return characterise(
            profile, "nch", "tt", pdk_root=tmp_path / "pdk", out_dir=out,
            verbose=False,
        )

    table = run()
    good = table.read_bytes()

    class Refused:
        errors = ["a made-up error"]
        warnings = []

        def format(self):
            return "error  a made-up error\n"

    monkeypatch.setattr(database, "check", lambda path: Refused())

    with pytest.raises(RuntimeError) as caught:
        run()

    # The table that was there is untouched, and the refused one stays
    # in the work folder, which the error names, with the deck, the log
    # and the RAW file, so it can be built again with --from-raw.
    assert table.read_bytes() == good

    work, = [path for path in out.iterdir() if path.is_dir()]

    assert work.name.startswith(".toy_nch_tt-")
    assert str(caught.value).endswith(
        f"The deck, the log and the RAW files are in {work}."
    )
    # (BSIM3 also leaves its b3v33check.log in the folder ngspice ran in.)
    assert {"part1.log", "part1.raw", "part1.spice", table.name} <= {
        path.name for path in work.iterdir()
    }


@needs_only_ngspice
def test_a_failure_to_build_the_table_names_the_work_folder(
    tmp_path, monkeypatch
):
    from moslut import characterise as module

    def refuse(**options):
        raise ValueError("The RAW file has no GM.")

    monkeypatch.setattr(module, "build_lut", refuse)

    with pytest.raises(ValueError, match=r"has no GM\. The deck, the log") as caught:
        characterise(
            _toy(tmp_path), "nch", "tt", pdk_root=tmp_path / "pdk",
            out_dir=tmp_path / "out", verbose=False,
        )

    work, = (tmp_path / "out").iterdir()

    assert str(work) in str(caught.value)
    assert (work / "part1.raw").stat().st_size > 0


@needs_only_ngspice
def test_kept_raw_files_of_an_earlier_run_are_replaced(tmp_path):
    profile = _toy(tmp_path)
    out = tmp_path / "out"
    out.mkdir()

    # Another table's RAW file, and a file that only starts like ours.
    (out / "toy_pch_tt_1.raw").write_bytes(b"x")
    (out / "toy_nch_tt_notes.raw").write_bytes(b"x")

    for jobs in (2, 1):
        characterise(
            profile, "nch", "tt", pdk_root=tmp_path / "pdk", out_dir=out,
            jobs=jobs, keep_raw=True, verbose=False,
        )

    assert sorted(path.name for path in out.iterdir()) == [
        "toy_nch_tt.npz", "toy_nch_tt.raw", "toy_nch_tt_notes.raw",
        "toy_pch_tt_1.raw",
    ]


@needs_only_ngspice
def test_a_folder_without_the_space_for_the_run_is_warned_of(
    tmp_path, monkeypatch, capsys
):
    from collections import namedtuple

    from moslut import characterise as module

    usage = namedtuple("usage", "total used free")

    monkeypatch.setattr(
        module.shutil, "disk_usage", lambda path: usage(10**9, 10**9, 10**4)
    )

    characterise(
        _toy(tmp_path), "nch", "tt", pdk_root=tmp_path / "pdk",
        out_dir=tmp_path / "out", verbose=False,
    )

    err = capsys.readouterr().err

    assert err.startswith("warning: the RAW files and the table need about")
    assert "has 0 MB free, so the run may fail for lack of space" in err


# ----------------------------------------------------------------------
# A run stopped from outside leaves nothing behind
# ----------------------------------------------------------------------

# An ngspice that writes its process number and waits, so that the run
# is still going when the signal comes.
FAKE_NGSPICE = """\
#!/bin/sh
echo $$ > "$2.pid"
exec sleep 60
"""


@pytest.mark.skipif(os.name != "posix", reason="needs a POSIX shell and signals")
@pytest.mark.parametrize("name, status, keep", [
    ("SIGTERM", 143, False), ("SIGHUP", 129, False), ("SIGINT", 130, False),
    ("SIGTERM", 143, True),
])
def test_a_run_stopped_by_a_signal_leaves_no_ngspice_behind(
    tmp_path, name, status, keep
):
    import signal
    import subprocess
    import sys
    import time

    import moslut

    fake = tmp_path / "ngspice"
    fake.write_text(FAKE_NGSPICE)
    fake.chmod(0o755)

    _toy(tmp_path)
    out = tmp_path / "out"

    environment = dict(
        os.environ,
        MOSLUT_NGSPICE=str(fake),
        PYTHONPATH=str(Path(moslut.__file__).parents[1]),
    )

    # The signal goes to moslut alone, as kill or a job manager sends
    # it, and not to the ngspice processes it started.
    run = subprocess.Popen(
        [sys.executable, "-m", "moslut", "characterise", str(tmp_path / "toy.toml"),
         "--device", "nch", "--corner", "tt", "--pdk-root", str(tmp_path / "pdk"),
         "--out", str(out), "--jobs", "2", "--quiet",
         *(["--keep-raw"] if keep else [])],
        env=environment,
        cwd=tmp_path,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )

    pids = []

    try:
        for _ in range(200):
            found = sorted(out.glob(".*/*.pid"))

            if len(found) == 2 and all(path.read_text().strip() for path in found):
                pids = [int(path.read_text()) for path in found]
                break

            time.sleep(0.05)

        assert len(pids) == 2, "the fake ngspice never started"

        run.send_signal(getattr(signal, name))
        _, err = run.communicate(timeout=30)

        assert run.returncode == status, err
        assert "Traceback" not in err

        for pid in pids:
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)

        # The work folder goes too, unless the RAW files are to be kept,
        # and then the folder is named.
        if keep:
            work, = out.iterdir()

            assert f"of the interrupted run are in {work}." in err

        else:
            assert list(out.iterdir()) == []

    finally:
        if run.poll() is None:
            run.kill()

        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)

            except ProcessLookupError:
                pass


@needs_only_ngspice
def test_a_relative_pdk_folder_is_found_from_where_it_was_given(
    tmp_path, monkeypatch
):
    from moslut import pdk_tools

    profile = _toy(tmp_path)
    monkeypatch.chdir(tmp_path)

    probed, = pdk_tools.probe(profile, "nch", pdk_root="pdk")

    assert probed.ok, probed.lines()

    table = characterise(
        profile, "nch", "tt", pdk_root="pdk", out_dir="out", verbose=False,
    )

    assert MOSLUT(table).device == "nch"


@needs_only_ngspice
def test_a_grid_of_points_is_swept_in_full_by_ngspice(tmp_path):
    # 28 points from 0 to 1.8 V is a step of 0.0666... V, which is
    # rounded up when it is written.
    profile = _toy(
        tmp_path,
        VGS="VGS = { start = 0.0, stop = 1.8, points = 28 }",
    )

    table = characterise(
        profile, "nch", "b4", pdk_root=tmp_path / "pdk",
        out_dir=tmp_path / "out", verbose=False,
    )

    # The table stores the profile's grid rather than the node voltages
    # with the rounding of ngspice's steps.
    assert np.array_equal(MOSLUT(table).VGS, profile.device("nch").VGS)


@needs_only_ngspice
@pytest.mark.parametrize(
    "instance, device, hint",
    [
        ("XM1 d g s b {model} L={L} W={W} nf={nf}", "m.xm1.m0", "subcircuit"),
        ("M1 d g s b {model} L={L} W={W} nf={nf}", "m1", "parameter"),
    ],
)
def test_the_probe_says_why_an_instance_line_of_the_template_does_not_load(
    tmp_path, instance, device, hint
):
    # The template places a subcircuit and gives nf, neither of which a
    # PDK of plain BSIM3 cards takes.
    from moslut import pdk_tools

    profile = _toy(
        tmp_path,
        instance=f'instance = "{instance}"',
        device=f'device = "{device}"',
    )

    probed, = pdk_tools.probe(profile, "nch", pdk_root=tmp_path / "pdk")
    messages = [message for _, message in probed.checks]

    assert not probed.ok
    assert "the netlist doesn't load (ngspice exit status 1)" in messages
    assert any(f"the instance line places a {hint}" in message
               or f"gives a {hint}" in message for message in messages)


@needs_only_ngspice
def test_the_probe_keeps_the_deck_and_log_of_its_retry_apart(tmp_path):
    # At a wrong device path the probe runs again at the path ngspice
    # gave the device, and the first deck and log are the ones that show
    # the problem.
    from moslut import pdk_tools

    profile = _toy(tmp_path, device='device = "m9"')

    probed, = pdk_tools.probe(
        profile, "nch", pdk_root=tmp_path / "pdk", keep=tmp_path / "kept"
    )

    assert probed.found_path == "m1"

    folder = tmp_path / "kept" / "toy_nch"

    assert "show m9 :" in (folder / "probe.spice").read_text()
    assert "show m1 :" in (folder / "probe-retry.spice").read_text()
    assert (folder / "probe.log").is_file()
    assert (folder / "probe-retry.log").is_file()
