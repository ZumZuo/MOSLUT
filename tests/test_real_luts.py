"""
Checks against the characterised GF180MCU databases.

These are skipped when the tables are not in data/, which is the normal
case, as the files are about 550 MB each and are not tracked. We build
them with

    moslut characterise gf180mcu --corner typical --out data

which writes gf180mcu_nfet_03v3_typical.npz and
gf180mcu_pfet_03v3_typical.npz, and when these are not there the tests
take the first-generation tables, gf180_nfet_3v3_typical.npz and
gf180_pfet_3v3_typical.npz, instead (REAL_LUTS in conftest.py).

Every expected value below was measured from the real databases, where
the two generations give the same numbers to within a few parts per
million.
"""

import time

import numpy as np
import pytest

from conftest import REAL_LUTS, real_luts_available

from moslut import MOSLUT, database
from moslut.blocks import (
    cascode_stage,
    common_source,
    ota_5t,
    source_follower,
)
from moslut.compare import complementary_width_ratio
from moslut.design import DesignKit, diode_bias


pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not real_luts_available(),
        reason="data/*.npz not present",
    ),
]


@pytest.fixture(scope="module")
def real_kit():
    return DesignKit(
        nmos=MOSLUT.load(REAL_LUTS["nfet"]),
        pmos=MOSLUT.load(REAL_LUTS["pfet"]),
        VDD=3.3,
        name="gf180mcu 3.3 V, TT, 27 C",
    )


# ----------------------------------------------------------------------
# Data integrity
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_stored_quantities_are_positive_magnitudes(device):
    """
    Both devices store magnitudes, which is what lets one API serve
    them. The PFET deck sweeps VSG/VSD/VBS with the source at the top
    rail, so its axes are negated during characterisation.
    """

    lut = MOSLUT.load(REAL_LUTS[device])

    for quantity in ("id", "gm", "gds", "gmb", "vth", "vov"):
        values = lut.get(quantity)

        assert np.all(values >= 0.0), (
            f"{device} {quantity} has negative entries"
        )


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_capacitance_rows_conserve_charge(device):
    lut = MOSLUT.load(REAL_LUTS[device])

    # A float32 database cannot cancel better than its own epsilon,
    # so the threshold follows the storage precision rather than a
    # fixed float64 figure.
    scale = np.max(np.abs(lut.get("cgg")))
    tolerance = 1e4 * np.finfo(lut.dtype).eps * scale

    for row in ("g", "d", "s", "b"):
        total = sum(
            lut.get(f"c{row}{column}")
            for column in ("g", "d", "s", "b")
        )

        assert np.max(np.abs(total)) < tolerance


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_axes_match_the_characterisation_deck(device):
    lut = MOSLUT.load(REAL_LUTS[device])

    assert lut.L.shape == (74,)
    assert lut.VSB.shape == (7,)
    assert lut.VDS.shape == (33,)
    assert lut.VGS.shape == (331,)

    assert lut.W == pytest.approx(2.8e-6)
    assert lut.technology == "gf180mcu"

    # A geometric ladder at 1.05x per step, from the drawn minimum to
    # the last rung that still fits under 10 um.
    assert lut.L[0] == pytest.approx(280e-9)
    assert lut.L[-1] == pytest.approx(9.8623e-6, rel=1e-4)

    ratios = lut.L[1:] / lut.L[:-1]

    assert np.allclose(ratios, 1.05)


# ----------------------------------------------------------------------
# The table format
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_check_finds_nothing_wrong_with_the_real_tables(device):
    """
    The thresholds in database.check() were set against these two
    tables, so any warning on them is a false alarm.
    """

    report = database.check(REAL_LUTS[device])

    assert report.errors == []
    assert report.warnings == []


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_describe_reads_a_real_table_without_loading_it(device):
    """
    describe() reads only the headers and the small members, which is
    what lets `moslut info` describe a directory of 550 MB tables at
    once. It takes a few milliseconds, so a second means that it has
    started to read the grid arrays.
    """

    start = time.perf_counter()
    info = database.describe(REAL_LUTS[device])
    elapsed = time.perf_counter() - start

    assert elapsed < 1.0

    assert info["defects"] == []
    assert info["device_type"] == device
    # The grid and the arrays are pinned only as far as they stay true
    # when the deck is rebuilt with more arrays or another grid.
    assert len(info["shape"]) == 4 and min(info["shape"]) > 1
    assert info["dtype"] == "float32"
    assert len(info["arrays"]) >= 34
    assert {"L_EFF", "CGBO"} <= set(info["per_length"])


# ----------------------------------------------------------------------
# gm/ID behaviour
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_gmid_decreases_monotonically_with_gate_voltage(device):
    lut = MOSLUT.load(REAL_LUTS[device])

    curve = lut.get("gm_id")[14, 0, 11, :]

    finite = curve[np.isfinite(curve)]

    assert np.all(np.diff(finite) < 0.0)


def test_reachable_gmid_matches_the_measured_range(real_kit):
    low_n, high_n = real_kit.nmos.gmid_range(L=1e-6, VDS=1.2)
    low_p, high_p = real_kit.pmos.gmid_range(L=1e-6, VDS=1.2)

    assert high_n == pytest.approx(27.9, rel=0.02)
    assert high_p == pytest.approx(27.1, rel=0.05)

    assert low_n < 1.0
    assert low_p < 1.0


def test_validity_mask_narrows_the_reachable_range(real_kit):
    lut = real_kit.nmos

    wide = lut.gmid_range(L=1e-6, VDS=1.2)
    narrow = lut.gmid_range(L=1e-6, VDS=1.2, use_valid=True)

    assert narrow[0] > wide[0]
    assert narrow[1] < wide[1]

    # About 62% of the grid survives. The boundary is the model's own
    # vdsat, which sits below vgsteff in moderate inversion and so
    # admits more points than the square-law proxy did (56%).
    assert lut.valid_criteria["saturation_from"] == "vdsat"
    assert 0.55 < lut.valid.mean() < 0.70


# ----------------------------------------------------------------------
# Design layer
# ----------------------------------------------------------------------

def test_pmos_diode_drop(real_kit):
    assert diode_bias(
        real_kit.pmos,
        gm_id=10.0,
        L=1e-6,
    ) == pytest.approx(0.9402, abs=1e-3)


def test_pmos_must_be_wider_for_the_same_current(real_kit):
    """
    Normalised by EFFECTIVE width, which is not the drawn width and
    not even the same offset for the two devices: the PDK gives the
    NFET wint = +10 nm and the PFET wint = -10 nm, so at a drawn
    2.8 um the NFET is 2.78 um wide and the PFET 2.82 um. Using drawn
    width for both hides a 1.4% error in the ratio.
    """

    assert complementary_width_ratio(
        real_kit,
        gm_id=10.0,
        L=1e-6,
        VDS=1.2,
    ) == pytest.approx(4.298, rel=0.01)


def test_effective_width_offsets_have_opposite_signs(real_kit):
    assert real_kit.nmos.W_eff < real_kit.nmos.W
    assert real_kit.pmos.W_eff > real_kit.pmos.W

    for lut in (real_kit.nmos, real_kit.pmos):
        assert abs(abs(lut.dW) - 20e-9) < 1e-12
        assert lut.nf == 1.0

        # L_eff matches the drawn ladder to round-off on this bin.
        assert np.allclose(lut.L_eff, lut.L, rtol=1e-5)

        # cgbo is CGBO * L_eff, so it scales with length, not width.
        assert np.allclose(
            lut.CGBO_L / lut.L_eff,
            1e-13,
            rtol=1e-4,
        )


@pytest.mark.parametrize("device", ["nfet", "pfet"])
def test_extended_database_carries_overlap_and_junction_terms(device):
    lut = MOSLUT.load(REAL_LUTS[device])

    for quantity in ("cgdo", "cgso", "capbd", "capbs", "vdsat"):
        assert lut.has(quantity)

    # In saturation the intrinsic gate-drain term is numerically zero
    # while the overlap term is not, so the physical Cgd is
    # overwhelmingly overlap, and omitting it removes Miller entirely.
    op = lut.lookup_by_gmid(15.0, L=1e-6, VDS=1.5)

    assert abs(op["cgd"]) < 1e-17
    assert op["cgdo"] > 1e-16
    assert op["cgdo"] > 100.0 * abs(op["cgd"])


def test_reference_ota_matches_its_measured_operating_point(real_kit):
    """
    The worked example in examples/ota_5t.py, pinned so a change in
    the device layer that moves these numbers is caught.
    """

    ota = ota_5t(
        real_kit,
        input_device="n",
        ID_tail=20e-6,
        CL=2e-12,
        gm_id_in=15.0,
        L_in=1.0e-6,
        gm_id_load=10.0,
        L_load=1.0e-6,
        gm_id_tail=10.0,
        L_tail=2.0e-6,
        V_tail=0.30,
    )

    # Measured against the extended database, with current density
    # normalised by effective width and the input pair carrying its
    # real body bias of V_tail. That last one is why V_icm sits at
    # 1.14 V rather than 1.04 V, as the pair's source is 0.3 V above a
    # grounded bulk, and the threshold shift is a tenth of a volt.
    # C_out and therefore GBW, SR and PM_est all sit a little below the
    # intrinsic-only figures, which is expected, as those were
    # optimistic.
    #
    # We measured these with the code at 3f44cf9 on both generations of
    # tables, which differ by 2e-6 at most (in W_tail), so the tolerance
    # is only a little wider than that. The values pinned before (Av =
    # 247.533, W_in = 14.8694 um and so on) came from an earlier build
    # of the tables than either generation we have now, and were up to
    # 0.2 % away from what both give, which a tolerance of 2e-3 had
    # hidden. The capacitances and what follows from them were measured
    # again on both generations once each node was taken from its own
    # rows of the charge matrix, which moved C_out from 2041.56 fF to
    # 2028.49 fF and C_mirror from 144.86 fF to 140.42 fF, where ngspice
    # gives 2028.0 fF and 140.5 fF for the same nodes.
    expected = {
        "V_drop_load": 0.940229,
        "V_out_dc": 2.35977,
        "V_bias_tail": 0.817632,
        "Gm": 150.0e-6,
        "Rout": 1.65348e6,
        "Av": 248.022,
        "GBW": 11.76896e6,
        "SR": 9.85954e6,
        # 85.875 before the mirror pole stopped counting gmb, as the
        # diode's source and bulk are both on the rail, and 83.9246
        # before the nodes were taken from the charge matrix.
        "PM_est": 84.0717,
        "power": 66.0e-6,
        "W_in": 14.8892e-6,
        "W_load": 20.0072e-6,
        "W_tail": 20.2027e-6,
        "C_out": 2.02849e-12,
        "C_mirror": 140.424e-15,
        "V_icm": 1.141635,
        "ICMR_min": 1.041635,
    }

    for key, value in expected.items():
        assert ota[key] == pytest.approx(value, rel=1e-5), key

    # The ratio form and the absolute form are the same algebra.
    assert ota["Av"] == pytest.approx(
        ota["Gm"] * ota["Rout"],
        rel=1e-9,
    )


# The capacitance of nodes of the blocks at the interface's default
# forms, in fF, which we measured in ngspice 46 on the gf180mcuD PDK at
# the typical corner, at the widths and bias the blocks give, by driving
# an AC current of 1 A into the node at 1 MHz with every other node held
# at its DC voltage (the load capacitance included). Summing the
# terminal totals instead, as the blocks did before, gave 1426.5,
# 2783.7, 1279.9, 1553.4, 66.6, 335.6, 2041.6, 144.9 and 92.0 fF for
# the first nine.
NGSPICE_NODES = {
    ("cs_current_source", "n", "C_out"): 1196.86,
    ("cs_diode", "n", "C_out"): 2126.29,
    ("cs_current_source", "p", "C_out"): 1162.80,
    ("cs_diode", "p", "C_out"): 1345.81,
    ("cascode", "n", "C_x"): 53.19,
    ("cascode", "p", "C_x"): 251.07,
    ("ota", "n", "C_out"): 2027.99,
    ("ota", "n", "C_mirror"): 140.48,
    ("ota", "p", "C_mirror"): 74.00,
    # The output of a follower with its bulk tied to its source, with
    # the gate made to follow the output exactly and an ideal tail, which
    # was 1052.6 and 1247.6 fF with csb_tot on it.
    ("follower_bts", "n", "C_out"): 1025.41,
    ("follower_bts", "p", "C_out"): 1101.26,
}


@pytest.mark.parametrize("case", sorted(NGSPICE_NODES), ids="-".join)
def test_node_capacitances_match_ngspice(case, real_kit):
    block, device, metric = case

    if block.startswith("cs_"):
        load = block[3:]

        result = common_source(
            real_kit, device=device, load=load, ID=50e-6, gm_id=12.0,
            L=1e-6, CL=1e-12, gm_id_load=10.0, L_load=2e-6,
            **({"V_out_dc": 1.65} if load == "current_source" else {}),
        )

    elif block == "follower_bts":
        result = source_follower(
            real_kit, device=device, ID=50e-6, gm_id=12.0, L=1e-6, VDS=1.5,
            CL=1e-12, bulk_to_source=True,
        )

    elif block == "cascode":
        result = cascode_stage(
            real_kit, device=device, ID=20e-6, gm_id_in=12.0, L_in=1e-6,
            gm_id_cas=12.0, L_cas=1e-6, VDS_in=0.4, VDS_cas=1.0,
        )

    else:
        result = ota_5t(
            real_kit, input_device=device, ID_tail=20e-6, CL=2e-12,
            gm_id_in=15.0, L_in=1e-6, gm_id_load=10.0, L_load=1e-6,
            gm_id_tail=10.0, L_tail=2e-6, V_tail=0.30,
        )

    # The matrix gives each node to within 2 % of the simulation.
    assert result[metric] * 1e15 == pytest.approx(
        NGSPICE_NODES[case], rel=0.02,
    )


# The f_3db of the source follower at the interface's defaults, in MHz,
# which we simulated in ngspice 46 in the same way, from an ideal source
# on the gate, with its bulk at the rail (VSB = 0.4 V) or tied to its
# source, and with an ideal tail or a MOS tail of gm/ID 10 1/V at 2 um
# with VDS 0.4 V. The pole and the zero of the gate's coupling to the
# output give each to within 3.5 %, where the pole of C_out alone gave
# them up to 22 % high once the node was right.
NGSPICE_FOLLOWER_F3DB = {
    ("n", "rail", "ideal"): 119.23,
    ("n", "rail", "mos"): 114.01,
    ("n", "tied", "ideal"): 90.65,
    ("n", "tied", "mos"): 86.74,
    ("p", "rail", "ideal"): 98.49,
    ("p", "rail", "mos"): 85.34,
    ("p", "tied", "ideal"): 71.12,
    ("p", "tied", "mos"): 61.63,
}


def _follower(kit, device, bulk, tail, CL=1e-12):
    return source_follower(
        kit, device=device, ID=50e-6, gm_id=12.0, L=1e-6, VDS=1.5, CL=CL,
        bulk_to_source=bulk == "tied", VSB=0.0 if bulk == "tied" else 0.4,
        **(
            dict(gm_id_tail=10.0, L_tail=2e-6, VDS_tail=0.4)
            if tail == "mos" else {}
        ),
    )


@pytest.mark.parametrize(
    "case", sorted(NGSPICE_FOLLOWER_F3DB), ids="-".join,
)
def test_follower_f_3db_matches_ngspice(case, real_kit):
    result = _follower(real_kit, *case)

    assert result["f_3db"] / 1e6 == pytest.approx(
        NGSPICE_FOLLOWER_F3DB[case], rel=0.035,
    )


def test_follower_without_a_load_on_gf180_has_no_f_3db(real_kit):
    # The 158 um pfet carries 263 fF from its gate onto a node of 211 fF,
    # so with no load the gain stays within 3 dB of its DC value.
    result = _follower(real_kit, "p", "rail", "ideal", CL=0.0)

    assert "C_out" in result
    assert "f_3db" not in result
    assert any(w.startswith("f_3db is left out") for w in result["warnings"])


def test_reference_ota_offset_with_the_gf180_coefficients(real_kit):
    """
    The rebuilt tables record the Pelgrom coefficients of the gf180mcu
    profile, which the kit takes from them, while the first-generation
    tables carry none, so there the OTA leaves its offset out until they
    are given. With the GF180 ones given it has the offset it always
    had, and the rebuilt tables give the same offset by themselves.
    """

    from test_design_layer import GF180_PELGROM

    common = dict(
        input_device="n",
        ID_tail=20e-6,
        CL=2e-12,
        gm_id_in=15.0,
        L_in=1.0e-6,
        gm_id_load=10.0,
        L_load=1.0e-6,
        gm_id_tail=10.0,
        L_tail=2.0e-6,
        V_tail=0.30,
    )

    own = ota_5t(real_kit, **common)

    kit = DesignKit(
        nmos=real_kit.nmos,
        pmos=real_kit.pmos,
        VDD=3.3,
        **GF180_PELGROM,
    )

    full = ota_5t(kit, **common)

    # Measured with the code at 113833c, when the kit held the GF180
    # coefficients as its defaults.
    assert full["sigma_offset"] == pytest.approx(2.27235e-3, rel=1e-5)

    if real_kit.nmos.constants or real_kit.pmos.constants:
        # The table stores the profile's coefficients in float32.
        assert own["sigma_offset"] == pytest.approx(
            full["sigma_offset"], rel=1e-6
        )
    else:
        assert real_kit.avt_n is None and real_kit.abeta_p is None
        assert set(full) - set(own) == {"sigma_offset"}

    for key in ("Av", "GBW", "PM_est", "W_in", "W_load"):
        assert own[key] == full[key], key


def test_ota_is_sizeable_for_both_input_polarities(real_kit):
    common = dict(
        ID_tail=20e-6,
        CL=2e-12,
        gm_id_in=15.0,
        L_in=1.0e-6,
        gm_id_load=10.0,
        L_load=1.0e-6,
        gm_id_tail=10.0,
        L_tail=2.0e-6,
        V_tail=0.30,
    )

    n_input = ota_5t(real_kit, input_device="n", **common)
    p_input = ota_5t(real_kit, input_device="p", **common)

    # Each output node sits one diode drop in from its load's rail.
    # The two are not mirror images about the supply midpoint, as the
    # NMOS and PMOS diode drops differ (measured 0.833 V and 0.940 V
    # at gm/ID = 10, L = 1 um), so the complementary stages are not
    # symmetric.
    assert n_input["V_out_dc"] == pytest.approx(
        real_kit.VDD - n_input["V_drop_load"],
        rel=1e-9,
    )

    assert p_input["V_out_dc"] == pytest.approx(
        real_kit.VSS + p_input["V_drop_load"],
        rel=1e-9,
    )

    assert n_input["V_drop_load"] > p_input["V_drop_load"]

    for ota in (n_input, p_input):
        assert ota["Av"] > 1.0
        assert ota["GBW"] > 0.0
        assert 0.0 < ota["V_out_min"] < ota["V_out_max"] < real_kit.VDD


# ----------------------------------------------------------------------
# What a full table offers
# ----------------------------------------------------------------------

# We computed this with the code at 68983a4, before the table format
# changed. The real tables carry everything they carried then, so they
# must offer all of it in the same order. A rebuilt table may carry
# more, which may come in between, so we pin the order of these alone.
AVAILABLE_AT_68983A4 = (
    "id", "gm", "gds", "gmb", "vth", "vov",
    "cgg", "cgd", "cgs", "cgb", "cdg", "cdd", "cds", "cdb",
    "csg", "csd", "css", "csb", "cbg", "cbd", "cbs", "cbb",
    "qg", "qd", "qs", "qb",
    "cgdo", "cgso", "capbd", "capbs", "qinv", "isub", "vdsat", "vdseff",
    "cgg_w", "ft_est", "gds_id", "gds_w", "gm_gds", "gm_id", "gm_w",
    "gmb_gm", "id_w", "ro", "vstar",
    "cdb_tot", "cgd_tot", "cgg_tot", "cgs_tot", "csb_tot", "ft",
)


def test_real_tables_offer_what_they_always_offered(real_kit):
    for lut in (real_kit.nmos, real_kit.pmos):
        available = lut.available_quantities

        assert [
            quantity for quantity in available
            if quantity in AVAILABLE_AT_68983A4
        ] == list(AVAILABLE_AT_68983A4)

        # cgb_tot has no parts rule, so it is offered only when stored.
        assert ("cgb_tot" in available) == ("cgb_tot" in lut.primitives)
