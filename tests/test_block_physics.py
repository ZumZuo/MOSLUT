"""
The circuit blocks on tables that carry some of the capacitances and
not others, the notes they give, and the formulas checked by hand.

A block computes each capacitance metric from only the capacitances it
reads, so a table that lacks one of them costs only the metrics that
need it, and the warning names only those. The tables here are written
from the same analytic law as the extended fixture, so a metric a block
keeps can be compared with the extended table's number.
"""

import numpy as np
import pytest

import conftest
from conftest import TOTALS_ARRAYS, write_reduced_lut

from moslut import MOSLUT, blocks
from moslut.blocks import TWO_PI
from moslut.design import (
    BOLTZMANN,
    DesignKit,
    cap,
    node_capacitance,
    node_coupling,
    scale_to_width,
    sigma_id_rel,
)

from test_design_layer import GF180_NFET, GF180_PFET, with_pelgrom
from test_reduced_blocks import CASES, _cs, _mirror, _ota


def _without(*arrays):
    return tuple(name for name in TOTALS_ARRAYS if name not in arrays)


def _kit(tmp_path, keep, keep_p=None):
    # The tables carry the Pelgrom coefficients, as tables built by
    # "moslut characterise" do, so that the only warnings are those
    # about the capacitances.
    nmos = write_reduced_lut(tmp_path / "n.npz", keep=keep, meta=GF180_NFET)
    pmos = write_reduced_lut(
        tmp_path / "p.npz", keep=keep_p or keep, device_type="pfet",
        meta=GF180_PFET,
    )

    return DesignKit(
        nmos=MOSLUT.load(nmos), pmos=MOSLUT.load(pmos), VDD=3.3,
    )


def _left_out(result):
    return [w for w in result["warnings"] if "left out, as" in w]


# ----------------------------------------------------------------------
# Each capacitance metric needs only its own capacitances
# ----------------------------------------------------------------------

@pytest.mark.parametrize("load", ["resistive", "current_source", "diode"])
def test_common_source_keeps_c_in_without_cdb(load, tmp_path, extended_kit):
    kit = _kit(tmp_path, _without("CDB_TOT"))

    result = _cs(load)(kit, "n")
    full = _cs(load)(extended_kit, "n")

    # C_in reads only the driver's gate capacitances, which this table
    # has, so it is the extended table's number.
    assert result["C_in"] == pytest.approx(full["C_in"], rel=1e-12, abs=0)

    for metric in ("C_out", "f_3db", "GBW"):
        assert metric not in result

    (warning,) = _left_out(result)

    assert warning.startswith("C_out, f_3db and GBW are left out, as")
    assert "C_in" not in warning
    assert "cdb_tot" in warning


@pytest.mark.parametrize("missing", ["CGB_TOT", "CGS_TOT"])
def test_common_source_keeps_c_out_without_the_gate_capacitances(
    missing, tmp_path, totals_kit,
):
    kit = _kit(tmp_path, _without(missing))

    # Neither table has the matrix, so the output node is the sum of
    # the terminal totals on both, which this one still has.
    result = _cs("current_source")(kit, "n")
    full = _cs("current_source")(totals_kit, "n")

    for metric in ("C_out", "f_3db", "GBW"):
        assert result[metric] == pytest.approx(full[metric], rel=1e-12, abs=0)

    assert "C_in" not in result

    (warning,) = _left_out(result)

    assert warning == (
        f"C_in is left out, as the synthetic_nfet (typical) table lacks "
        f"{missing.lower()}, with no intrinsic terms to stand in for them"
    )

    # What was kept still has its notes.
    assert any("Miller effect is modelled" in a for a in result["assumptions"])
    assert any("single dominant pole" in a for a in result["assumptions"])


@pytest.mark.parametrize(
    "name", ["source_follower", "source_follower_bulk_to_source"],
)
def test_follower_keeps_c_out_without_cgs(name, tmp_path, totals_kit):
    kit = _kit(tmp_path, _without("CGS_TOT"))

    result = CASES[name][0](kit, "n")
    full = CASES[name][0](totals_kit, "n")

    # Only f_3db needs the gate's coupling to the output.
    assert result["C_out"] == pytest.approx(full["C_out"], rel=1e-12, abs=0)
    assert "f_3db" not in result

    (warning,) = _left_out(result)

    assert warning == (
        "f_3db is left out, as the synthetic_nfet (typical) table lacks "
        "cgs_tot, with no intrinsic terms to stand in for them"
    )


def test_common_source_keeps_c_in_when_only_the_load_table_is_minimal(
    extended_nfet_path, minimal_pfet_path, extended_kit,
):
    kit = DesignKit(
        nmos=MOSLUT.load(extended_nfet_path),
        pmos=MOSLUT.load(minimal_pfet_path),
        VDD=3.3,
    )

    result = _cs("current_source")(kit, "n")
    full = _cs("current_source")(extended_kit, "n")

    assert result["C_in"] == full["C_in"]
    assert "C_out" not in result

    (warning,) = _left_out(result)

    assert warning.startswith("C_out, f_3db and GBW are left out")
    assert "synthetic_nfet" not in warning


def test_ota_without_the_load_cgs_keeps_the_output_node(
    tmp_path, totals_kit,
):
    kit = _kit(tmp_path, TOTALS_ARRAYS, keep_p=_without("CGS_TOT"))

    result = _ota(kit, "n")
    full = _ota(totals_kit, "n")

    for metric in ("C_out", "GBW", "f_3db", "SR"):
        assert result[metric] == pytest.approx(full[metric], rel=1e-12, abs=0)

    for metric in ("C_mirror", "f_p_mirror", "PM_est"):
        assert metric not in result

    (warning,) = _left_out(result)

    assert warning == (
        "C_mirror, f_p_mirror and PM_est are left out, as the "
        "synthetic_pfet (typical) table lacks cgs_tot, with no intrinsic "
        "terms to stand in for them"
    )

    # Without PM_est there is nothing for its note to describe.
    assert not any("PM_est" in a for a in result["assumptions"])


# ----------------------------------------------------------------------
# Which way an intrinsic-only table moves each metric
# ----------------------------------------------------------------------

def test_intrinsic_ota_says_the_phase_margin_can_move_either_way(kit):
    result = _ota(kit, "n")

    (warning,) = [w for w in result["warnings"] if "are optimistic" in w]

    assert warning.endswith(
        "so C_out, GBW, f_3db, SR, C_mirror and f_p_mirror are optimistic, "
        "and PM_est can come out either way"
    )


@pytest.mark.parametrize("cl", [0.0, 10e-15])
def test_intrinsic_phase_margin_moves_both_ways(cl, kit, extended_kit):
    # GBW / f_p_mirror is (Gm / gm3)(C_mirror / C_out), and leaving out
    # the overlap and junction terms shrinks C_out more than C_mirror
    # when CL is small, so PM_est falls, while with a larger CL it rises.
    def margin(design_kit):
        lut = design_kit.device("n")
        other = design_kit.complement("n")

        return blocks.ota_5t(
            design_kit, input_device="n", ID_tail=20e-6, CL=cl,
            gm_id_in=15.0, L_in=lut.L[1], gm_id_load=10.0,
            L_load=other.L[1], gm_id_tail=10.0, L_tail=lut.L[2],
            V_tail=0.30,
        )["PM_est"]

    if cl == 0.0:
        assert margin(kit) < margin(extended_kit)
    else:
        assert margin(kit) > margin(extended_kit)


# ----------------------------------------------------------------------
# What the mirror leaves out
# ----------------------------------------------------------------------

def test_mirror_says_it_leaves_out_vov(minimal_kit):
    result = _mirror(with_pelgrom(minimal_kit), "n")

    assert "vov" not in result
    assert result["warnings"] == [
        "vov is left out, as the synthetic_nfet (typical) table carries "
        "no vov",
    ]


@pytest.mark.parametrize("device", ["n", "p"])
def test_telescopic_warns_when_it_clips_the_load_cascode_body_bias(
    device, extended_kit,
):
    lut = extended_kit.device(device)
    other = extended_kit.complement(device)

    def telescopic(gm_id_load):
        return blocks.telescopic_ota(
            extended_kit, input_device=device, ID_tail=20e-6, CL=2e-12,
            gm_id_in=15.0, L_in=lut.L[1], gm_id_cas=12.0, L_cas=lut.L[1],
            gm_id_load=gm_id_load, L_load=other.L[1], gm_id_load_cas=10.0,
            L_load_cas=other.L[1], gm_id_tail=10.0, L_tail=lut.L[2],
            V_tail=0.30,
        )

    # At gm/ID = 1.8 the load is given 1.161 V, which is above the 1 V
    # that the table's VSB axis reaches, and that is the load cascode's
    # body bias.
    clipped = telescopic(1.8)

    assert (
        f"the load cascode source sits 1.161 V from its rail, above the "
        f"characterised VSB ceiling of {other.VSB[-1]:.3f} V, so its body "
        f"effect is held constant above the ceiling"
    ) in clipped["warnings"]

    assert not any(
        "load cascode source" in w for w in telescopic(10.0)["warnings"]
    )


# ----------------------------------------------------------------------
# The mirror's copy error adds its two devices' spreads in power
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize("ratio", [0.5, 1.0, 2.0])
def test_mirror_spread_is_that_of_both_devices(ratio, device, extended_kit):
    kit = with_pelgrom(extended_kit)
    L = kit.device(device).L[1]

    result = blocks.current_mirror(
        kit, device=device, ID_in=20e-6, gm_id=10.0, L=L, ratio=ratio,
    )

    def spread(W):
        return sigma_id_rel(kit, device=device, gm_id=10.0, W=W, L=L)

    one = spread(result["W_in"])

    assert result["sigma_id_rel"] == pytest.approx(
        np.hypot(one, spread(result["W_out"])), rel=1e-12, abs=0,
    )

    # Only at a ratio of one is the pair sqrt(2) worse than one device,
    # and a wider output matches better, while a narrower one matches
    # worse.
    pair = np.sqrt(2.0) * one

    if ratio == 1.0:
        assert result["sigma_id_rel"] == pytest.approx(pair, rel=1e-9)
    elif ratio > 1.0:
        assert result["sigma_id_rel"] < 0.9 * pair
    else:
        assert result["sigma_id_rel"] > 1.1 * pair


# ----------------------------------------------------------------------
# A stored total wins over its parts
# ----------------------------------------------------------------------

@pytest.fixture
def doubled_cgd_kit(tmp_path, monkeypatch):
    """
    A table that stores CGD_TOT at twice the sum of the parts it also
    carries, so that we can tell which of the two a result took.
    """

    original = conftest.reduced_arrays

    def doubled(**grid):
        arrays = original(**grid)
        arrays["CGD_TOT"] = 2.0 * arrays["CGD_TOT"]

        return arrays

    monkeypatch.setattr(conftest, "reduced_arrays", doubled)

    return _kit(tmp_path, TOTALS_ARRAYS + ("CGD", "CGDO"))


def test_cap_takes_a_stored_total_over_its_parts(doubled_cgd_kit):
    lut = doubled_cgd_kit.device("n")
    sized = lut.size(ID=50e-6, gm_id=12.0, L=lut.L[1], VDS=lut.VDS[2])

    parts = (
        abs(scale_to_width(sized, "cgd")) + scale_to_width(sized, "cgdo")
    )

    assert cap(sized, "cgd") == scale_to_width(sized, "cgd_tot")
    assert cap(sized, "cgd") == pytest.approx(2.0 * parts, rel=1e-12, abs=0)


def test_block_takes_a_stored_total_over_its_parts(doubled_cgd_kit):
    result = _cs("resistive")(doubled_cgd_kit, "n")

    m1 = result["devices"]["M1"]
    gain = -result["Av"]

    assert result["C_in"] == pytest.approx(
        scale_to_width(m1, "cgs_tot")
        + scale_to_width(m1, "cgb_tot")
        + scale_to_width(m1, "cgd_tot") * (1.0 + gain),
        rel=1e-12, abs=0,
    )


# ----------------------------------------------------------------------
# The body effect on a table with capacitances but no gmb
# ----------------------------------------------------------------------

# What each block says when the table has every capacitance but no gmb,
# with {own} the device's table and {other} its complement's.
BODY_WARNINGS = {
    "current_mirror": [],
    "diode_load": [],
    "common_source_resistive": [],
    "common_source_current_source": [],
    "common_source_diode": [],
    "source_follower": [
        "the follower's body effect is left out, as the {own} table "
        "carries no gmb, so Av and Rout come out high and f_3db low, and "
        "gmb, gmb_gm and body_effect_loss are not given",
    ],
    "source_follower_bulk_to_source": [],
    "source_follower_mos_tail": [
        "the follower's body effect is left out, as the {own} table "
        "carries no gmb, so Av and Rout come out high and f_3db low, and "
        "gmb, gmb_gm and body_effect_loss are not given",
    ],
    "differential_pair": [],
    "cascode_stage": [
        "the cascode's body effect is left out, as the {own} table "
        "carries no gmb, so gain_boost, Rout, |Av_ideal_load| and f_p2 "
        "come out low and f_3db high, and gmb_cas is not given",
    ],
    "ota_5t": [],
    "telescopic_ota": [
        "the input cascode's body effect is left out, as the {own} table "
        "carries no gmb, so R_down, Rout and Av come out low and f_3db "
        "high",
        "the load cascode's body effect is left out, as the {other} table "
        "carries no gmb, so R_up, Rout and Av come out low and f_3db high",
    ],
}


@pytest.fixture(scope="module")
def no_gmb_kit(tmp_path_factory):
    directory = tmp_path_factory.mktemp("no_gmb")

    return _kit(directory, _without("GMB"))


@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize("name", sorted(CASES))
def test_body_effect_warnings_on_a_table_with_capacitances(
    name, device, no_gmb_kit,
):
    result = CASES[name][0](no_gmb_kit, device)

    labels = {
        "own": no_gmb_kit.device(device).label,
        "other": no_gmb_kit.complement(device).label,
    }

    assert [w for w in result["warnings"] if "body effect" in w] == [
        warning.format(**labels) for warning in BODY_WARNINGS[name]
    ]


# ----------------------------------------------------------------------
# The telescopic OTA's noise counts its load pair
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["n", "p"])
def test_telescopic_noise_counts_the_load_pair(device, extended_kit):
    # The load's gamma differs from the input's, so that the test sees
    # which device each one is taken for.
    kit = DesignKit(
        nmos=extended_kit.nmos, pmos=extended_kit.pmos, VDD=3.3,
        gamma_n=2.0 / 3.0, gamma_p=1.0,
    )

    result = CASES["telescopic_ota"][0](kit, device)

    gm_in = result["devices"]["M1"]["gm"]
    gm_load = result["devices"]["M4"]["gm"]

    gamma_in = kit.constants(device)["gamma"]
    gamma_load = kit.constants(
        "p" if device == "n" else "n"
    )["gamma"]

    kT4 = 4.0 * BOLTZMANN * kit.T

    # The load pair's channel noise reaches the output as a current and
    # refers to the input through gm_in squared, as in ota_5t().
    pair = 2.0 * kT4 * gamma_in / gm_in
    load = 2.0 * kT4 * gamma_load * gm_load / gm_in ** 2

    assert result["vn_in"] == pytest.approx(
        (pair + load) ** 0.5, rel=1e-12, abs=0,
    )
    assert result["vn_in"] > pair ** 0.5

    assert (
        "vn_in counts the input pair and the load pair, and leaves out the "
        "cascodes, whose noise their degeneration keeps from the output, "
        "and the tail, whose noise is common mode"
    ) in result["assumptions"]


def test_telescopic_and_5t_noise_agree_for_the_same_pair(extended_kit):
    # With the same input pair and load pair, the two OTAs refer the
    # same noise to the input.
    telescopic = CASES["telescopic_ota"][0](extended_kit, "n")
    five = _ota(extended_kit, "n")

    for result, load in ((telescopic, "M4"), (five, "M3")):
        m_in = result["devices"]["M1"]
        m_load = result["devices"][load]

        assert result["vn_in"] ** 2 / (
            1.0 + m_load["gm"] / m_in["gm"]
        ) == pytest.approx(
            2.0 * 4.0 * BOLTZMANN * extended_kit.T * extended_kit.gamma_n
            / m_in["gm"],
            rel=1e-12, abs=0,
        )


# ----------------------------------------------------------------------
# A diode with its source on the rail is gm + gds, with no gmb
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["n", "p"])
def test_diode_load_by_hand(device, extended_kit):
    result = CASES["diode_load"][0](extended_kit, device)

    m = result["devices"]["M"]

    # The table has gmb, which we leave out on purpose.
    assert m["gmb"] > 0.0
    assert "gmb" not in result

    assert result["g_out"] == m["gm"] + m["gds"]
    assert result["r_out"] == 1.0 / (m["gm"] + m["gds"])


@pytest.mark.parametrize("device", ["n", "p"])
def test_diode_loaded_common_source_by_hand(device, extended_kit):
    result = _cs("diode")(extended_kit, device)

    m1 = result["devices"]["M1"]
    load = result["devices"]["MLOAD"]

    G_out = load["gm"] + m1["gds"] + load["gds"]

    assert result["G_out"] == G_out
    assert result["Av"] == pytest.approx(-m1["gm"] / G_out, rel=1e-9, abs=0)


@pytest.mark.parametrize("device", ["n", "p"])
def test_mirror_pole_by_hand(device, extended_kit):
    result = _ota(extended_kit, device)

    m3 = result["devices"]["M3"]

    assert result["f_p_mirror"] == m3["gm"] / (TWO_PI * result["C_mirror"])


# ----------------------------------------------------------------------
# A node is its own entries of the charge matrix, with the overlaps and
# junctions to the other nodes
# ----------------------------------------------------------------------

def _scaled(m, *names):
    return sum(scale_to_width(m, name) for name in names)


def _cgbo(m):
    # cgbo is CGBO * L_eff, so it is read at the length, not scaled.
    return float(np.interp(m["L"], m.table.L, m.table.CGBO_L))


def _held_drain(m):
    """A drain whose gate is held."""

    return _scaled(m, "cdd", "cgdo", "capbd")


def _diode_node(m):
    """A diode, with its gate and drain on the node."""

    return _scaled(m, "cgg", "cgd", "cdg", "cdd", "cgso", "capbd") + _cgbo(m)


def _held_source(m):
    """A source whose gate is held, with the bulk at the rail."""

    return _scaled(m, "css", "cgso", "capbs")


def _gate_node(m):
    """A gate whose drain is held."""

    return _scaled(m, "cgg", "cgso", "cgdo") + _cgbo(m)


@pytest.mark.parametrize("device", ["n", "p"])
def test_node_capacitance_is_the_node_rows_of_the_matrix(device, extended_kit):
    lut = extended_kit.device(device)
    m = lut.size(ID=50e-6, gm_id=12.0, L=lut.L[1], VDS=1.5)

    expected = {
        ("d", ""): _held_drain(m),
        ("gd", ""): _diode_node(m),
        ("s", ""): _held_source(m),
        ("g", ""): _gate_node(m),
        # The source and the bulk of a follower in its own well, whose
        # gate follows them, so its columns join the node and only the
        # drain junction reaches the held drain.
        ("sb", "g"): _scaled(
            m, "csg", "css", "csb", "cbg", "cbs", "cbb", "capbd",
        ),
    }

    for (node, follows), value in expected.items():
        given, lacking = node_capacitance(
            m, node, fallback=("cdb",), follows=follows,
        )

        assert lacking == ()
        assert given == pytest.approx(value, rel=1e-12, abs=0), node

    # Each row sums to zero, so a held drain is the drain's own row less
    # its transcapacitances, which the sum of terminal totals adds.
    assert _held_drain(m) == pytest.approx(
        -_scaled(m, "cdg", "cds", "cdb") + _scaled(m, "cgdo", "capbd"),
        rel=1e-12,
    )


@pytest.mark.parametrize("device", ["n", "p"])
def test_node_coupling_is_the_gate_column_of_the_node(device, extended_kit):
    lut = extended_kit.device(device)
    m = lut.size(ID=50e-6, gm_id=12.0, L=lut.L[1], VDS=1.5)

    # A gate that moves carries its voltage onto a held node through the
    # node rows' gate column, with the overlaps between the two, and the
    # source row's C_sg is not the gate row's C_gs.
    expected = {
        "s": -_scaled(m, "csg") + _scaled(m, "cgso"),
        "sb": -_scaled(m, "csg", "cbg") + _scaled(m, "cgso") + _cgbo(m),
        "d": -_scaled(m, "cdg") + _scaled(m, "cgdo"),
    }

    for node, value in expected.items():
        given, lacking = node_coupling(m, node, "g", fallback=("cgs",))

        assert lacking == ()
        assert given == pytest.approx(value, rel=1e-12, abs=0), node

        # It is what the node loses when the gate follows it.
        held, _ = node_capacitance(m, node, fallback=("cgs",))
        follows, _ = node_capacitance(
            m, node, fallback=("cgs",), follows="g",
        )

        assert given == pytest.approx(held - follows, rel=1e-12), node

    assert expected["s"] != pytest.approx(cap(m, "cgs"), rel=1e-3, abs=0)


def test_node_coupling_on_a_table_of_totals(totals_kit):
    lut = totals_kit.device("n")
    m = lut.size(ID=50e-6, gm_id=12.0, L=lut.L[1], VDS=1.5)

    given, lacking = node_coupling(m, "sb", "g", fallback=("cgs", "cgb"))

    assert given == pytest.approx(
        scale_to_width(m, "cgs_tot") + scale_to_width(m, "cgb_tot"),
        rel=1e-12, abs=0,
    )
    assert lacking == ("csg", "cbg", "cgso")


@pytest.mark.parametrize("device", ["n", "p"])
def test_common_source_output_capacitance_by_hand(device, extended_kit):
    # The driver's gate is held by the input and a current source's gate
    # by its bias, so each puts its held drain on the output, while a
    # diode puts its gate and drain there together.
    current = _cs("current_source")(extended_kit, device)
    diode = _cs("diode")(extended_kit, device)
    resistive = _cs("resistive")(extended_kit, device)

    for result, load in (
        (current, _held_drain),
        (diode, _diode_node),
        (resistive, None),
    ):
        m1 = result["devices"]["M1"]

        expected = 1e-12 + _held_drain(m1)

        if load:
            expected += load(result["devices"]["MLOAD"])

        assert result["C_out"] == pytest.approx(expected, rel=1e-12, abs=0)
        assert result["GBW"] == pytest.approx(
            m1["gm"] / (TWO_PI * expected), rel=1e-12, abs=0,
        )
        assert not any("upper estimate" in w for w in result["warnings"])

    # The diode's gate is a large part of the node, about the size of
    # the driver's own drain.
    load = diode["devices"]["MLOAD"]

    assert _diode_node(load) - _held_drain(load) > 0.5 * _held_drain(
        diode["devices"]["M1"],
    )


@pytest.mark.parametrize("device", ["n", "p"])
def test_ota_nodes_by_hand(device, extended_kit):
    result = _ota(extended_kit, device)

    m1 = result["devices"]["M1"]
    m3 = result["devices"]["M3"]

    # The output carries the drains of M2 and M4, and the mirror node
    # the diode M3, the gate of M4 and the drain of M1, where M2 and M4
    # are M1 and M3 at the same bias.
    assert result["C_out"] == pytest.approx(
        2e-12 + _held_drain(m1) + _held_drain(m3), rel=1e-12, abs=0,
    )
    assert result["C_mirror"] == pytest.approx(
        _diode_node(m3) + _gate_node(m3) + _held_drain(m1), rel=1e-12, abs=0,
    )
    assert result["SR"] == pytest.approx(
        20e-6 / result["C_out"], rel=1e-12, abs=0,
    )


@pytest.mark.parametrize("device", ["n", "p"])
def test_cascode_nodes_by_hand(device, extended_kit):
    result = CASES["cascode_stage"][0](extended_kit, device)

    m_in = result["devices"]["M1"]
    m_cas = result["devices"]["M2"]

    assert result["C_x"] == pytest.approx(
        _held_drain(m_in) + _held_source(m_cas), rel=1e-12, abs=0,
    )

    # The output carries the cascode's own drain as well as C_L.
    assert result["C_out"] == pytest.approx(
        1e-12 + _held_drain(m_cas), rel=1e-12, abs=0,
    )
    assert result["f_3db"] == pytest.approx(
        1.0 / (TWO_PI * result["Rout"] * result["C_out"]), rel=1e-12, abs=0,
    )


def test_cascode_without_a_load_has_no_output_node(extended_kit):
    lut = extended_kit.device("n")

    result = blocks.cascode_stage(
        extended_kit, device="n", ID=20e-6, gm_id_in=12.0, L_in=lut.L[1],
        gm_id_cas=12.0, L_cas=lut.L[1], VDS_in=0.4, VDS_cas=1.0,
    )

    for metric in ("CL", "C_out", "f_3db"):
        assert metric not in result


@pytest.mark.parametrize("device", ["n", "p"])
def test_telescopic_output_by_hand(device, extended_kit):
    result = CASES["telescopic_ota"][0](extended_kit, device)

    assert result["C_out"] == pytest.approx(
        2e-12
        + _held_drain(result["devices"]["M2"])
        + _held_drain(result["devices"]["M3"]),
        rel=1e-12, abs=0,
    )


def _follows(m, tied):
    """The source of a follower, with the bulk on it when `tied`, whose
    gate follows it."""

    if tied:
        return _scaled(m, "csg", "css", "csb", "cbg", "cbs", "cbb", "capbd")

    return _scaled(m, "csg", "css", "capbs")


def _gate_coupling(m, tied):
    """What the gate of a follower carries onto its source."""

    if tied:
        return -_scaled(m, "csg", "cbg") + _scaled(m, "cgso") + _cgbo(m)

    return -_scaled(m, "csg") + _scaled(m, "cgso")


@pytest.mark.parametrize("device", ["n", "p"])
def test_follower_tail_puts_its_held_drain_on_the_output(device, extended_kit):
    result = CASES["source_follower_mos_tail"][0](extended_kit, device)

    m1 = result["devices"]["M1"]
    tail = result["devices"]["MTAIL"]

    # The tail's gate is held by its bias, so its gate-drain overlap
    # loads the output, as a current-source load's does.
    assert result["C_out"] == pytest.approx(
        1e-12 + _follows(m1, False) + _held_drain(tail), rel=1e-12, abs=0,
    )


def _follower_gain(result, coupling, f):
    """|v_out / v_in| of a follower at f, with its pole and zero."""

    s = 1j * TWO_PI * f

    return abs(
        (result["gm"] + s * coupling)
        / (result["G_out"] + s * (result["C_out"] + coupling))
    )


@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize(
    "name",
    [
        "source_follower",
        "source_follower_bulk_to_source",
        "source_follower_mos_tail",
    ],
)
def test_follower_f_3db_has_the_pole_and_zero_of_its_gate(
    name, device, extended_kit,
):
    result = CASES[name][0](extended_kit, device)

    m1 = result["devices"]["M1"]
    tied = name.endswith("bulk_to_source")
    coupling = _gate_coupling(m1, tied)

    # C_out takes the gate as following the output, and with the gate
    # held the node is C_out with the coupling added.
    expected = 1e-12 + _follows(m1, tied)

    if "MTAIL" in result["devices"]:
        expected += _held_drain(result["devices"]["MTAIL"])

    assert result["C_out"] == pytest.approx(expected, rel=1e-12, abs=0)

    held, _ = node_capacitance(m1, "sb" if tied else "s", fallback=("csb",))

    assert result["C_out"] + coupling == pytest.approx(
        expected - _follows(m1, tied) + held, rel=1e-12,
    )

    # The gain is 3 dB below its DC value at f_3db, which is below the
    # pole that C_out alone would give.
    dc = result["gm"] / result["G_out"]

    assert _follower_gain(result, coupling, result["f_3db"]) == pytest.approx(
        dc / np.sqrt(2.0), rel=1e-9,
    )
    assert result["f_3db"] < result["G_out"] / (TWO_PI * result["C_out"])

    assert any("gate-source zero" in a for a in result["assumptions"])
    assert not any("single dominant pole" in a for a in result["assumptions"])


@pytest.mark.parametrize("device", ["n", "p"])
def test_follower_without_a_load_can_have_no_f_3db(device, extended_kit):
    lut = extended_kit.device(device)

    # In strong inversion and with no load, the gate carries so much of
    # the input onto the output that the gain at high frequency stays
    # within 3 dB of its DC value.
    result = blocks.source_follower(
        extended_kit, device=device, ID=50e-6, gm_id=5.0, L=lut.L[1],
        VDS=1.5, CL=0.0, VSB=0.3,
    )

    m1 = result["devices"]["M1"]
    coupling = _gate_coupling(m1, False)

    assert coupling / (result["C_out"] + coupling) > result["Av"] / np.sqrt(2)

    assert "C_out" in result
    assert "f_3db" not in result
    assert (
        "f_3db is left out, as the gate-source capacitance carries so much "
        "of the input onto the output that the gain never falls 3 dB below "
        "its DC value"
    ) in result["warnings"]
    assert not any("gate-source zero" in a for a in result["assumptions"])


@pytest.mark.parametrize("device", ["n", "p"])
def test_follower_leaves_out_an_f_3db_above_its_ft(device, extended_kit):
    lut = extended_kit.device(device)

    # With a few femtofarads of load the gain at high frequency is just
    # below Av / sqrt(2), so the crossing lies far out, above the
    # device's ft, where the quasi-static capacitances don't hold.
    result = blocks.source_follower(
        extended_kit, device=device, ID=50e-6, gm_id=15.0, L=lut.L[1],
        VDS=1.5, CL=10e-15, VSB=0.3,
    )

    m1 = result["devices"]["M1"]
    coupling = _gate_coupling(m1, False)

    C_out = result["C_out"]
    G_out = result["G_out"]
    gm = result["gm"]

    f_3db = gm * G_out / (
        TWO_PI
        * np.sqrt((gm * (C_out + coupling)) ** 2 - 2 * (G_out * coupling) ** 2)
    )

    assert f_3db > m1["ft"]
    assert _follower_gain(result, coupling, f_3db) == pytest.approx(
        result["Av"] / np.sqrt(2.0), rel=1e-9,
    )

    assert "f_3db" not in result

    (warning,) = [w for w in result["warnings"] if w.startswith("f_3db")]

    assert warning == (
        f"f_3db is left out, as it would lie at {f_3db / 1e9:.4g} GHz, "
        f"above the follower's f_T of {m1['ft'] / 1e9:.4g} GHz, where the "
        f"quasi-static model of its capacitances does not hold"
    )
    assert not any("gate-source zero" in a for a in result["assumptions"])

    # With a load that brings it below ft, it is given.
    loaded = blocks.source_follower(
        extended_kit, device=device, ID=50e-6, gm_id=15.0, L=lut.L[1],
        VDS=1.5, CL=30e-15, VSB=0.3,
    )

    assert loaded["f_3db"] < loaded["devices"]["M1"]["ft"]


@pytest.mark.parametrize("device", ["n", "p"])
def test_follower_with_its_bulk_tied_carries_the_drain_junction(
    device, extended_kit,
):
    result = CASES["source_follower_bulk_to_source"][0](extended_kit, device)
    m1 = result["devices"]["M1"]

    # The source and the bulk are one node, whose gate follows it, so
    # csb has no voltage across it and the drain junction loads the
    # output instead, with what the source and bulk rows add.
    own = _scaled(m1, "csg", "css", "csb", "cbg", "cbs", "cbb", "capbd")

    assert result["C_out"] == pytest.approx(1e-12 + own, rel=1e-12, abs=0)
    assert own == pytest.approx(
        scale_to_width(m1, "capbd") - _scaled(m1, "csd", "cbd"), rel=1e-12,
    )

    assert any(
        "own well" in a and "not modelled" in a for a in result["assumptions"]
    )


def test_follower_with_its_bulk_tied_on_a_table_of_totals(totals_kit):
    result = CASES["source_follower_bulk_to_source"][0](totals_kit, "n")
    m1 = result["devices"]["M1"]

    # A total can't separate the drain junction from the transcapacitance
    # to the bulk, so the output takes cdb_tot and says so, and the gate
    # carries the input onto it through cgs_tot and cgb_tot.
    assert result["C_out"] == pytest.approx(
        1e-12 + scale_to_width(m1, "cdb_tot"), rel=1e-12, abs=0,
    )

    coupling = scale_to_width(m1, "cgs_tot") + scale_to_width(m1, "cgb_tot")

    assert _follower_gain(result, coupling, result["f_3db"]) == pytest.approx(
        result["gm"] / result["G_out"] / np.sqrt(2.0), rel=1e-9,
    )

    (warning,) = [w for w in result["warnings"] if "upper estimate" in w]

    assert warning.startswith(
        "C_out and f_3db rest on an upper estimate of the capacitance, as "
        "the synthetic_nfet (typical) table lacks csg, css, csb, cbg, cbs, "
        "cbb, cgso and capbd,"
    )


def test_follower_on_a_table_of_totals(totals_kit):
    result = CASES["source_follower"][0](totals_kit, "n")
    m1 = result["devices"]["M1"]

    # With the bulk at the rail, csb_tot is the follower's own node, so
    # C_out is not an upper estimate, while the gate's coupling to the
    # output is cgs_tot, which is.
    assert result["C_out"] == pytest.approx(
        1e-12 + scale_to_width(m1, "csb_tot"), rel=1e-12, abs=0,
    )

    coupling = scale_to_width(m1, "cgs_tot")

    assert _follower_gain(result, coupling, result["f_3db"]) == pytest.approx(
        result["gm"] / result["G_out"] / np.sqrt(2.0), rel=1e-9,
    )

    (warning,) = [w for w in result["warnings"] if "upper estimate" in w]

    assert warning == (
        "f_3db rests on an upper estimate of the capacitance, as the "
        "synthetic_nfet (typical) table lacks csg and cgso, so the gate "
        "carries the input onto the output through cgs_tot, which is the "
        "gate row's C_gs rather than the smaller C_sg of the source row"
    )


def test_a_table_of_totals_falls_back_on_the_terminal_totals(totals_kit):
    result = _cs("current_source")(totals_kit, "n")

    m1 = result["devices"]["M1"]
    load = result["devices"]["MLOAD"]

    def total(m, *pairs):
        return sum(scale_to_width(m, f"{pair}_tot") for pair in pairs)

    assert result["C_out"] == pytest.approx(
        1e-12 + total(m1, "cdb", "cgd") + total(load, "cdb", "cgd"),
        rel=1e-12, abs=0,
    )

    (warning,) = [w for w in result["warnings"] if "upper estimate" in w]

    assert warning == (
        "C_out, f_3db and GBW rest on an upper estimate of the "
        "capacitance, as the synthetic_nfet (typical) and synthetic_pfet "
        "(typical) tables lack cdd, cgdo and capbd, so the nodes add up "
        "terminal totals, which can't separate a drain's own capacitance "
        "from its transcapacitance to the bulk"
    )

    # The input node doesn't change, so the warning doesn't name C_in.
    assert "C_in" in result


def test_the_totals_warning_names_what_each_table_lacks(totals_kit):
    result = _ota(totals_kit, "n")

    (warning,) = [w for w in result["warnings"] if "upper estimate" in w]

    assert warning.startswith(
        "C_out, GBW, f_3db, SR, C_mirror, f_p_mirror and PM_est rest on an "
        "upper estimate of the capacitance, as the synthetic_nfet (typical) "
        "table lacks cdd, cgdo and capbd, and the synthetic_pfet (typical) "
        "table lacks cgg, cgd, cdg, cdd, cgdo, cgso and capbd, so"
    )


def test_the_mirror_node_of_a_table_of_totals_takes_whole_rows(totals_kit):
    # M4's gate is its whole gate row, cgg_tot, and the diode and M1's
    # drain take the totals that common_source() takes for them, so that
    # each bounds its node from above.
    result = _ota(totals_kit, "n")

    m1 = result["devices"]["M1"]
    m3 = result["devices"]["M3"]

    def total(m, *pairs):
        return sum(cap(m, pair) for pair in pairs)

    assert total(m3, "cgs", "cgd", "cgb") == pytest.approx(
        scale_to_width(m3, "cgg_tot"), rel=1e-12, abs=0,
    )

    assert result["C_mirror"] == pytest.approx(
        total(m3, "cgs", "cdb", "cgb")
        + total(m3, "cgs", "cgd", "cgb")
        + total(m1, "cdb", "cgd"),
        rel=1e-12, abs=0,
    )


@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize(
    "name", sorted(name for name in CASES if CASES[name][1]),
)
def test_a_table_of_totals_bounds_every_node_from_above(
    name, device, totals_kit, extended_kit,
):
    # The totals fixture and the extended one come from the same law, so
    # a node that adds up terminal totals, which the warning calls an
    # upper estimate, has to come out at or above the matrix's value.
    run = CASES[name][0]

    totals = run(totals_kit, device)
    matrix = run(extended_kit, device)

    for metric in ("C_out", "C_x", "C_mirror"):
        if metric in matrix:
            assert totals[metric] >= matrix[metric], metric


def test_an_intrinsic_table_takes_the_matrix_and_the_kit_overlap(
    synthetic_nfet_path, synthetic_pfet_path,
):
    # A first-generation table carries the matrix without the overlap
    # and junction terms, so a held drain is its own C_dd with the kit's
    # cgdo in place of the overlap, and nothing for the junction, which
    # the assumptions say.
    kit = DesignKit(
        nmos=MOSLUT.load(synthetic_nfet_path),
        pmos=MOSLUT.load(synthetic_pfet_path),
        VDD=3.3,
        cgdo_n=1.9e-10,
        cgdo_p=1.9e-10,
    )

    result = _cs("current_source")(kit, "n")

    m1 = result["devices"]["M1"]
    load = result["devices"]["MLOAD"]

    assert result["C_out"] == pytest.approx(
        1e-12
        + scale_to_width(m1, "cdd") + 1.9e-10 * m1["W"]
        + scale_to_width(load, "cdd") + 1.9e-10 * load["W"],
        rel=1e-12, abs=0,
    )

    assert not any("upper estimate" in w for w in result["warnings"])
    assert (
        "intrinsic LUT capacitance only: no junction or overlap capacitance "
        "unless supplied via C_*_extra, or kit.cgdo_* for the gate-drain "
        "overlap"
    ) in result["assumptions"]

    # The kit's cgdo stands in for the gate-drain overlap alone, and the
    # drain junction, which is most of a drain whose gate is held, is
    # still missing, so the result is still optimistic, as it was when
    # the node added up the terminal totals.
    (warning,) = [
        w for w in result["warnings"]
        if "optimistic" in w and not w.startswith("ft_in")
    ]

    assert warning == (
        "the overlap term of cgs and the junction term of cdb are missing "
        "from the synthetic_nfet (typical) table and the junction term of "
        "cdb from the synthetic_pfet (typical) table, so C_out, C_in, f_3db "
        "and GBW are optimistic"
    )


@pytest.mark.parametrize(
    "name", [
        "common_source_current_source", "common_source_diode", "ota_5t",
        "telescopic_ota", "cascode_stage", "source_follower_mos_tail",
    ],
)
def test_the_kit_overlap_does_not_hide_the_missing_junctions(
    name, synthetic_nfet_path, synthetic_pfet_path,
):
    # On a table with only the intrinsic matrix, every node that carries
    # a drain lacks its junction, so the kit's cgdo, which stands in for
    # the gate-drain overlap alone, leaves each bandwidth optimistic, and
    # the warning names the junctions without the overlap it supplies.
    kit = DesignKit(
        nmos=MOSLUT.load(synthetic_nfet_path),
        pmos=MOSLUT.load(synthetic_pfet_path),
        VDD=3.3,
        cgdo_n=1.9e-10,
        cgdo_p=1.9e-10,
    )

    run, capacitance, *_ = CASES[name]

    result = run(kit, "n")

    (warning,) = [
        w for w in result["warnings"]
        if "optimistic" in w and not w.startswith("ft_in")
    ]

    assert "junction term" in warning
    assert "of cgd" not in warning and "and cgd" not in warning
    assert "kit.cgdo" not in warning

    for metric in capacitance:
        if metric != "PM_est":
            assert metric in warning, metric


@pytest.mark.parametrize("cgdo", [1.9e-10, 0.0])
def test_cascode_middle_node_stays_optimistic_with_the_kit_overlap(
    cgdo, synthetic_nfet_path, synthetic_pfet_path,
):
    kit = DesignKit(
        nmos=MOSLUT.load(synthetic_nfet_path),
        pmos=MOSLUT.load(synthetic_pfet_path),
        VDD=3.3,
        cgdo_n=cgdo,
        cgdo_p=cgdo,
    )

    result = CASES["cascode_stage"][0](kit, "n")

    m_in = result["devices"]["M1"]
    m_cas = result["devices"]["M2"]

    # The kit's cgdo stands in for the input device's overlap, while the
    # cascode's cgso and the two junctions, which are most of the middle
    # node, have nothing in their place, nor has the junction of the
    # cascode's drain on the output.
    assert result["C_x"] == pytest.approx(
        _scaled(m_in, "cdd") + cgdo * m_in["W"] + _scaled(m_cas, "css"),
        rel=1e-12, abs=0,
    )

    if cgdo:
        expected = (
            "the overlap term of cgs and the junction terms of cdb and csb "
            "are missing from the synthetic_nfet (typical) table, so C_x, "
            "f_p2, C_out and f_3db are optimistic"
        )
    else:
        expected = (
            "the overlap terms of cgs and cgd and the junction terms of cdb "
            "and csb are missing from the synthetic_nfet (typical) table "
            "and kit.cgdo_n is zero, so C_x, f_p2, C_out and f_3db are "
            "optimistic"
        )

    assert [w for w in result["warnings"] if "optimistic" in w] == [expected]


def test_common_source_names_the_load_capacitance_it_lacks(tmp_path):
    kit = _kit(tmp_path, TOTALS_ARRAYS, keep_p=_without("CGS_TOT"))

    diode = _cs("diode")(kit, "n")
    current = _cs("current_source")(kit, "n")

    # Only the diode reads the load's cgs.
    assert "C_out" not in diode
    assert "C_out" in current

    (warning,) = _left_out(diode)

    assert warning == (
        "C_out, f_3db and GBW are left out, as the synthetic_pfet (typical) "
        "table lacks cgs_tot, with no intrinsic terms to stand in for them"
    )


# ----------------------------------------------------------------------
# ft_in is the total-capacitance fT on every table that can give it
# ----------------------------------------------------------------------

FT_BLOCKS = (
    "common_source_resistive",
    "common_source_current_source",
    "common_source_diode",
    "ota_5t",
    "telescopic_ota",
)


@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize("name", FT_BLOCKS)
def test_ft_in_is_the_total_capacitance_ft(name, device, extended_kit):
    result = CASES[name][0](extended_kit, device)

    m1 = result["devices"]["M1"]

    assert result["ft_in"] == m1["ft"]
    assert result["ft_in"] == pytest.approx(
        m1["gm"] / (TWO_PI * scale_to_width(m1, "cgg_tot")), rel=1e-12, abs=0,
    )

    # The overlaps make it lower than the intrinsic estimate.
    assert result["ft_in"] < m1["ft_est"]
    assert not any("ft_in" in w for w in result["warnings"])


@pytest.mark.parametrize("name", FT_BLOCKS)
def test_ft_in_on_an_intrinsic_table_warns_that_it_is_optimistic(name, kit):
    result = CASES[name][0](kit, "n")

    m1 = result["devices"]["M1"]

    assert "ft" not in m1
    assert result["ft_in"] == m1["ft_est"]
    assert (
        "ft_in divides gm by the intrinsic cgg, as the synthetic_nfet "
        "(typical) table can't give cgg_tot, so it leaves out the overlaps "
        "and is optimistic"
    ) in result["warnings"]
