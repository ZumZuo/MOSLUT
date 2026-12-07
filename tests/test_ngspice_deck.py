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
    assert _dc(_deck(gf180, device)) == _dc(OLD[device])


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


def test_mismatch_constants_are_those_of_the_design_module(gf180):
    from moslut import design

    nfet = gf180.device("nfet_03v3").constants
    pfet = gf180.device("pfet_03v3").constants

    assert nfet["avt"] == pytest.approx(design.AVT_NFET_03V3, rel=1e-12)
    assert pfet["avt"] == pytest.approx(design.AVT_PFET_03V3, rel=1e-12)
    assert nfet["abeta"] == pytest.approx(design.ABETA_NFET_03V3, rel=1e-12)
    assert pfet["abeta"] == pytest.approx(design.ABETA_PFET_03V3, rel=1e-12)

    for constants in (nfet, pfet):
        assert constants["mismatch_dl"] == design.MISMATCH_DL
        assert constants["mismatch_dw"] == design.MISMATCH_DW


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
    assert "dc vgs 0 1.8 0.1 vds 0.1 1.8 0.1" in deck
    assert "XM1 d g 0 b x__n1 L=L_val W=W_val nf=1" in deck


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
