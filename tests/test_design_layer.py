"""
DesignKit, blocks, search and compare, against the synthetic LUT.
"""

import numpy as np
import pytest

from moslut import blocks, compare, search, design
from moslut.design import (
    DesignKit,
    cap,
    diode_bias,
    min_area_for_matching,
    mismatch_area,
    new_result,
    scale_to_width,
    sigma_id_rel,
    sigma_vth,
    thermal_noise_density,
)


# ----------------------------------------------------------------------
# DesignKit
# ----------------------------------------------------------------------

def test_device_selection_accepts_aliases(kit):
    for alias in ("n", "nmos", "nfet"):
        assert kit.device(alias) is kit.nmos

    for alias in ("p", "pmos", "pfet"):
        assert kit.device(alias) is kit.pmos

    assert kit.complement("n") is kit.pmos
    assert kit.complement("p") is kit.nmos


def test_unknown_device_is_rejected(kit):
    with pytest.raises(ValueError, match="Unknown device"):
        kit.device("bipolar")


def test_rail_polarity(kit):
    assert kit.rail("n") == (kit.VSS, 1.0)
    assert kit.rail("p") == (kit.VDD, -1.0)
    assert kit.supply == pytest.approx(kit.VDD - kit.VSS)


def test_kit_rejects_inverted_supply(synthetic_nfet_path):
    from moslut import MOSLUT

    lut = MOSLUT.load(synthetic_nfet_path)

    with pytest.raises(ValueError, match="must be above"):
        DesignKit(nmos=lut, pmos=lut, VDD=0.0, VSS=1.0)


# ----------------------------------------------------------------------
# diode_bias
# ----------------------------------------------------------------------

def test_diode_bias_is_self_consistent(kit):
    for gm_id in (8.0, 14.0, 20.0):
        v = diode_bias(kit.nmos, gm_id=gm_id, L=kit.nmos.L[1])

        op = kit.nmos.lookup_by_gmid(
            gm_id,
            L=kit.nmos.L[1],
            VDS=v,
        )

        # The fixed point: the gate voltage the LUT reports at this
        # drain voltage IS this drain voltage.
        assert op["VGS"] == pytest.approx(v, abs=1e-6)


def test_diode_bias_rejects_an_unreachable_target(kit):
    with pytest.raises(ValueError, match="No diode-connected bias"):
        diode_bias(kit.nmos, gm_id=1e-3, L=kit.nmos.L[1])


# ----------------------------------------------------------------------
# Mismatch and noise
# ----------------------------------------------------------------------

def test_pelgrom_scales_with_inverse_root_mismatch_area(kit):
    """
    sigma falls as 1/sqrt(area), but the area is the PDK's effective
    one, so quadrupling the DRAWN width does not exactly halve sigma.
    """

    small = sigma_vth(kit, device="n", W=1e-6, L=1e-6)
    large = sigma_vth(kit, device="n", W=4e-6, L=1e-6)

    ratio = np.sqrt(
        mismatch_area(kit, W=4e-6, L=1e-6)
        / mismatch_area(kit, W=1e-6, L=1e-6)
    )

    assert large == pytest.approx(small / ratio, rel=1e-12, abs=0)

    # The offsets matter: the naive drawn-area answer would be 2.0.
    assert 1.9 < ratio < 1.99


def test_mismatch_area_uses_the_pdk_offsets(kit):
    W, L = 5e-6, 1e-6

    assert mismatch_area(kit, W=W, L=L) == pytest.approx(
        (L - kit.mismatch_dl) * (W - kit.mismatch_dw),
        rel=1e-12, abs=0,
    )

    # Drawn area overstates the effective area at short L.
    assert mismatch_area(kit, W=W, L=L) < W * L


def test_short_devices_match_worse_than_drawn_area_suggests(kit):
    """
    At L = 280 nm the PDK leaves only 130 nm of mismatch length, so a
    minimum-length device is markedly worse than naive Pelgrom.
    """

    W = 10e-6
    L = 280e-9

    actual = sigma_vth(kit, device="n", W=W, L=L)
    naive = kit.avt_n / np.sqrt(W * L)

    assert actual > naive
    assert actual / naive == pytest.approx(1.4, abs=0.15)


def test_mismatch_area_rejects_length_below_the_offset(kit):
    with pytest.raises(ValueError, match="mismatch length offset"):
        sigma_vth(kit, device="n", W=5e-6, L=kit.mismatch_dl)


def test_pdk_constants_are_the_extracted_values(kit):
    # A_VT = 0.7071 * par_vth * 1e-6, straight from the fets_mm section.
    assert kit.avt_n == pytest.approx(0.7071 * 0.007148e-6, rel=1e-12, abs=0)
    assert kit.avt_p == pytest.approx(0.7071 * 0.006660e-6, rel=1e-12, abs=0)
    assert kit.abeta_n == pytest.approx(0.7071 * 0.007008e-6, rel=1e-12, abs=0)
    assert kit.abeta_p == pytest.approx(0.7071 * 0.002833e-6, rel=1e-12, abs=0)

    assert kit.mismatch_dl == pytest.approx(1.5e-7)
    assert kit.mismatch_dw == pytest.approx(-1.0e-7)


def test_multiplicity_improves_matching(kit):
    single = sigma_vth(kit, device="n", W=2e-6, L=1e-6, m=1)
    quad = sigma_vth(kit, device="n", W=2e-6, L=1e-6, m=4)

    assert quad == pytest.approx(single / 2.0, rel=1e-12, abs=0)


def test_sigma_id_grows_with_inversion_level(kit):
    weak = sigma_id_rel(kit, device="n", gm_id=25.0, W=5e-6, L=1e-6)
    strong = sigma_id_rel(kit, device="n", gm_id=5.0, W=5e-6, L=1e-6)

    assert weak > strong


def test_min_area_inverts_sigma_id(kit):
    target = 0.01

    required = min_area_for_matching(
        kit,
        device="n",
        gm_id=10.0,
        sigma_id_rel_target=target,
    )

    # The square drawn device it reports must hit the target exactly.
    side = np.sqrt(required["drawn_WL_square"])

    assert mismatch_area(kit, W=side, L=side) == pytest.approx(
        required["mismatch_area"],
        rel=1e-9,
    )

    assert sigma_id_rel(
        kit,
        device="n",
        gm_id=10.0,
        W=side,
        L=side,
    ) == pytest.approx(target, rel=1e-9)


def test_noise_falls_with_transconductance(kit):
    low = thermal_noise_density(kit, device="n", gm=1e-4)
    high = thermal_noise_density(kit, device="n", gm=2e-4)

    assert high == pytest.approx(low / 2.0, rel=1e-12, abs=0)

    with pytest.raises(ValueError, match="must be positive"):
        thermal_noise_density(kit, device="n", gm=0.0)


def test_sigma_rejects_non_positive_geometry(kit):
    with pytest.raises(ValueError):
        sigma_vth(kit, device="n", W=0.0, L=1e-6)


# ----------------------------------------------------------------------
# Result convention
# ----------------------------------------------------------------------

def test_new_result_shape():
    result = new_result("demo")

    assert result["topology"] == "demo"
    assert result["devices"] == {}
    assert result["warnings"] == []
    assert result["assumptions"] == []


# ----------------------------------------------------------------------
# Blocks
# ----------------------------------------------------------------------

def test_current_mirror_is_exact_at_the_diode_drop(kit):
    mirror = blocks.current_mirror(
        kit,
        device="n",
        ID_in=20e-6,
        gm_id=12.0,
        L=kit.nmos.L[1],
        ratio=2.0,
    )

    # VDS_out defaults to the diode drop, so there is no systematic
    # error and the ratio is exactly as requested.
    assert mirror["mirror_error"] == pytest.approx(0.0, abs=1e-6)
    assert mirror["ID_out"] == pytest.approx(
        2.0 * mirror["ID_in"],
        rel=1e-6,
    )
    # The ratio applies to EFFECTIVE width; the drawn width carries
    # one process offset regardless of the ratio.
    assert mirror["W_out_eff"] == pytest.approx(
        2.0 * mirror["W_in_eff"]
    )
    assert mirror["W_out"] < 2.0 * mirror["W_in"]
    assert mirror["m_out"] == 2


def test_current_mirror_error_grows_with_output_voltage(kit):
    errors = []

    for VDS_out in (0.5, 1.5, 2.5):
        errors.append(
            blocks.current_mirror(
                kit,
                device="n",
                ID_in=20e-6,
                gm_id=12.0,
                L=kit.nmos.L[1],
                VDS_out=VDS_out,
            )["mirror_error"]
        )

    assert errors == sorted(errors)


def test_current_mirror_warns_on_fractional_ratio(kit):
    mirror = blocks.current_mirror(
        kit,
        device="n",
        ID_in=20e-6,
        gm_id=12.0,
        L=kit.nmos.L[1],
        ratio=2.5,
    )

    assert mirror["m_out"] is None
    assert any("unit devices" in w for w in mirror["warnings"])


@pytest.mark.parametrize(
    "load, extra",
    [
        ("resistive", {"V_out_dc": 1.65}),
        (
            "current_source",
            {"gm_id_load": 10.0, "L_load": 1e-6, "V_out_dc": 1.65},
        ),
        ("diode", {"gm_id_load": 10.0, "L_load": 1e-6}),
    ],
)
def test_common_source_gain_matches_gm_times_rout(kit, load, extra):
    """
    The LUT-native ratio form and the absolute form must agree
    exactly; they are the same algebra with the current cancelled.
    """

    stage = blocks.common_source(
        kit,
        device="n",
        load=load,
        ID=50e-6,
        gm_id=12.0,
        L=kit.nmos.L[1],
        CL=1e-12,
        **extra,
    )

    assert abs(stage["Av"]) == pytest.approx(
        stage["Gm"] * stage["Rout"],
        rel=1e-9,
    )

    assert stage["Av"] < 0.0
    assert stage["GBW"] > 0.0
    assert stage["f_3db"] > 0.0


def test_common_source_resistive_needs_exactly_one_of_r_or_vout(kit):
    common = dict(
        device="n",
        load="resistive",
        ID=50e-6,
        gm_id=12.0,
        L=kit.nmos.L[1],
        CL=1e-12,
    )

    with pytest.raises(ValueError, match="exactly one"):
        blocks.common_source(kit, **common)

    with pytest.raises(ValueError, match="exactly one"):
        blocks.common_source(kit, R=50e3, V_out_dc=1.65, **common)


def test_common_source_refers_load_noise_through_the_driver(kit):
    """
    An active load injects 4kT*gamma*gm_load of noise current at the
    output, and a current at the output is referred to the input by
    the DRIVER's gm squared. Dividing by the load's own gm instead is
    wrong by (gm_load/gm1)^2, which is what this pins down: at a fixed
    driver, a load with a quarter of the gm must add a quarter of the
    noise, not four times it.
    """

    common = dict(
        device="n",
        load="current_source",
        ID=50e-6,
        gm_id=12.0,
        L=kit.nmos.L[1],
        CL=1e-12,
        L_load=kit.pmos.L[1],
        V_out_dc=1.65,
    )

    strong = blocks.common_source(kit, gm_id_load=12.0, **common)
    weak = blocks.common_source(kit, gm_id_load=6.0, **common)

    m1 = strong["devices"]["M1"]
    kT4 = 4.0 * design.BOLTZMANN * kit.T

    def expected(stage):
        load = stage["devices"]["MLOAD"]

        return (
            kT4 * kit.gamma_n / m1["gm"]
            + kT4 * kit.gamma_p * load["gm"] / m1["gm"] ** 2
        ) ** 0.5

    assert strong["vn_in"] == pytest.approx(expected(strong), rel=1e-9)
    assert weak["vn_in"] == pytest.approx(expected(weak), rel=1e-9)

    # Halving the load's gm/ID halves its gm, so its contribution
    # falls; the buggy referral would have made it rise.
    assert weak["vn_in"] < strong["vn_in"]


def test_common_source_rejects_unknown_load(kit):
    with pytest.raises(ValueError, match="Unknown load"):
        blocks.common_source(
            kit,
            device="n",
            load="magic",
            ID=50e-6,
            gm_id=12.0,
            L=kit.nmos.L[1],
            CL=1e-12,
        )


def test_source_follower_body_effect_costs_gain(kit):
    common = dict(
        device="n",
        ID=50e-6,
        gm_id=12.0,
        L=kit.nmos.L[1],
        VDS=1.5,
        CL=1e-12,
        VSB=0.5,
    )

    tied = blocks.source_follower(kit, bulk_to_source=True, **common)
    grounded = blocks.source_follower(kit, bulk_to_source=False, **common)

    assert tied["Av"] > grounded["Av"]
    assert tied["body_effect_loss"] == 0.0
    assert grounded["body_effect_loss"] > 0.0
    assert grounded["Av"] < 1.0


def test_differential_pair_splits_the_tail(kit):
    pair = blocks.differential_pair(
        kit,
        device="n",
        ID_tail=40e-6,
        gm_id=15.0,
        L=kit.nmos.L[1],
        VDS=1.2,
    )

    assert pair["ID_branch"] == pytest.approx(20e-6)
    assert pair["Gm"] == pytest.approx(15.0 * 20e-6, rel=1e-9)
    assert pair["V_diff_linear"] == pytest.approx(
        np.sqrt(2.0) * pair["vstar"]
    )


def test_cascode_boosts_output_resistance(kit):
    stage = blocks.cascode_stage(
        kit,
        device="n",
        ID=20e-6,
        gm_id_in=12.0,
        L_in=kit.nmos.L[1],
        gm_id_cas=12.0,
        L_cas=kit.nmos.L[1],
        VDS_in=0.4,
        VDS_cas=1.0,
    )

    assert stage["Rout"] > stage["ro_in"] * stage["gain_boost"]
    assert stage["gain_boost"] > 1.0

    # The cascode's source is the input device's drain.
    assert stage["VSB_cas"] == pytest.approx(0.4)


def test_cascode_clips_body_bias_above_the_lut_ceiling(kit):
    ceiling = kit.nmos.VSB[-1]

    stage = blocks.cascode_stage(
        kit,
        device="n",
        ID=20e-6,
        gm_id_in=12.0,
        L_in=kit.nmos.L[1],
        gm_id_cas=12.0,
        L_cas=kit.nmos.L[1],
        VDS_in=ceiling + 0.5,
        VDS_cas=1.0,
    )

    assert stage["VSB_cas"] == pytest.approx(ceiling)
    assert any("ceiling" in w for w in stage["warnings"])


def test_ota_5t_gain_and_bias_are_consistent(kit):
    ota = blocks.ota_5t(
        kit,
        input_device="n",
        ID_tail=20e-6,
        CL=2e-12,
        gm_id_in=15.0,
        L_in=kit.nmos.L[1],
        gm_id_load=10.0,
        L_load=kit.pmos.L[1],
        gm_id_tail=10.0,
        L_tail=kit.nmos.L[2],
        V_tail=0.30,
    )

    assert ota["Av"] == pytest.approx(
        ota["Gm"] * ota["Rout"],
        rel=1e-9,
    )

    assert ota["Gm"] == pytest.approx(15.0 * 10e-6, rel=1e-9)
    assert ota["SR"] == pytest.approx(20e-6 / ota["C_out"], rel=1e-12, abs=0)
    assert ota["f_3db"] == pytest.approx(ota["GBW"] / ota["Av"])

    # The output node sits one diode drop below the load rail.
    assert ota["V_out_dc"] == pytest.approx(
        kit.VDD - ota["V_drop_load"]
    )

    assert 0.0 < ota["V_out_min"] < ota["V_out_max"] <= kit.VDD


def test_ota_5t_rejects_an_impossible_tail_voltage(kit):
    with pytest.raises(ValueError, match="V_tail=3.2 V is outside"):
        blocks.ota_5t(
            kit,
            input_device="n",
            ID_tail=20e-6,
            CL=2e-12,
            gm_id_in=15.0,
            L_in=kit.nmos.L[1],
            gm_id_load=10.0,
            L_load=kit.pmos.L[1],
            gm_id_tail=10.0,
            L_tail=kit.nmos.L[2],
            V_tail=3.2,
        )


def test_telescopic_beats_the_5t_on_gain(kit):
    common = dict(
        input_device="n",
        ID_tail=20e-6,
        CL=2e-12,
        gm_id_in=15.0,
        L_in=kit.nmos.L[1],
        gm_id_tail=10.0,
        L_tail=kit.nmos.L[2],
        V_tail=0.30,
    )

    simple = blocks.ota_5t(
        kit,
        gm_id_load=10.0,
        L_load=kit.pmos.L[1],
        **common,
    )

    telescopic = blocks.telescopic_ota(
        kit,
        gm_id_cas=12.0,
        L_cas=kit.nmos.L[1],
        gm_id_load=10.0,
        L_load=kit.pmos.L[1],
        gm_id_load_cas=10.0,
        L_load_cas=kit.pmos.L[1],
        **common,
    )

    assert telescopic["Av"] > simple["Av"]

    # Cascoding costs swing.
    assert telescopic["output_swing"] < simple["output_swing"]


def test_telescopic_rejects_an_impossible_stack(kit):
    with pytest.raises(ValueError, match="headroom"):
        blocks.telescopic_ota(
            kit,
            input_device="n",
            ID_tail=20e-6,
            CL=2e-12,
            gm_id_in=1.0,
            L_in=kit.nmos.L[1],
            gm_id_cas=1.0,
            L_cas=kit.nmos.L[1],
            gm_id_load=1.0,
            L_load=kit.pmos.L[1],
            gm_id_load_cas=1.0,
            L_load_cas=kit.pmos.L[1],
            gm_id_tail=1.0,
            L_tail=kit.nmos.L[2],
            V_tail=0.5,
        )


def test_every_block_records_its_assumptions(kit):
    stage = blocks.common_source(
        kit,
        device="n",
        load="current_source",
        ID=50e-6,
        gm_id=12.0,
        L=kit.nmos.L[1],
        CL=1e-12,
        gm_id_load=10.0,
        L_load=kit.pmos.L[1],
        V_out_dc=1.65,
    )

    assert stage["assumptions"]
    assert any("overlap" in text for text in stage["assumptions"])


# ----------------------------------------------------------------------
# Search
# ----------------------------------------------------------------------

def _square(**point):
    """A trivial evaluate() with a known optimum, for the search tests."""

    x = point["x"]
    y = point["y"]

    if x > 4.5:
        raise ValueError("x out of range")

    return {
        "cost": (x - 2.0) ** 2 + y,
        "x_out": x,
        "y_out": y,
    }


def test_sweep_keeps_failed_rows_by_default():
    table = search.sweep_design(
        _square,
        variables={
            "x": np.arange(0.0, 6.0),
            "y": np.arange(0.0, 3.0),
        },
    )

    assert len(table) == 18
    assert table.n_evaluated == 15

    costs = table.column("cost")

    assert np.isnan(costs).sum() == 3


def test_sweep_skip_drops_rows():
    table = search.sweep_design(
        _square,
        variables={"x": np.arange(0.0, 6.0), "y": np.array([0.0])},
        on_error="skip",
    )

    assert len(table) == 5


def test_sweep_raise_propagates():
    with pytest.raises(ValueError, match="x out of range"):
        search.sweep_design(
            _square,
            variables={
                "x": np.arange(0.0, 6.0),
                "y": np.array([0.0]),
            },
            on_error="raise",
        )


def test_grid_reshapes_and_marks_holes():
    table = search.sweep_design(
        _square,
        variables={
            "x": np.arange(0.0, 6.0),
            "y": np.arange(0.0, 3.0),
        },
    )

    X, Y, Z = table.grid("cost", x="x", y="y")

    assert X.shape == Y.shape == Z.shape == (3, 6)

    # Z[j, i] belongs at x[i], y[j].
    assert Z[1, 2] == pytest.approx(_square(x=2.0, y=1.0)["cost"])

    assert np.isnan(Z[:, 5]).all()


def test_grid_needs_exactly_two_variables():
    table = search.sweep_design(
        _square,
        variables={
            "x": np.array([1.0]),
            "y": np.array([1.0]),
        },
    )

    with pytest.raises(ValueError, match="not a swept variable"):
        table.grid("cost", x="x", y="nope")


def test_optimise_finds_the_constrained_minimum():
    outcome = search.optimise(
        _square,
        variables={
            "x": np.arange(0.0, 6.0),
            "y": np.arange(0.0, 3.0),
        },
        objective="cost",
        sense="min",
        constraints={"y_out": (1.0, None)},
    )

    assert outcome["point"]["x"] == pytest.approx(2.0)
    assert outcome["point"]["y"] == pytest.approx(1.0)
    assert outcome["n_feasible"] == 10


def test_optimise_reports_which_constraint_binds():
    with pytest.raises(ValueError) as excinfo:
        search.optimise(
            _square,
            variables={
                "x": np.arange(0.0, 6.0),
                "y": np.arange(0.0, 3.0),
            },
            objective="cost",
            constraints={"y_out": (99.0, None)},
        )

    message = str(excinfo.value)

    assert "y_out>=99" in message
    assert "passes 0/18" in message


def test_solve_for_lands_on_target():
    solved = search.solve_for(
        _square,
        variable="x",
        key="cost",
        target=1.0,
        bracket=(2.0, 4.0),
        fixed={"y": 0.0},
    )

    assert solved["value"] == pytest.approx(3.0, abs=1e-6)
    assert solved["residual"] == pytest.approx(0.0, abs=1e-9)


def test_solve_for_reports_a_missing_bracket():
    with pytest.raises(ValueError, match="does not cross"):
        search.solve_for(
            _square,
            variable="x",
            key="cost",
            target=100.0,
            bracket=(2.0, 4.0),
            fixed={"y": 0.0},
        )


def test_pareto_indices_on_a_known_set():
    # Minimise both columns.
    values = np.array(
        [
            [1.0, 5.0],   # non-dominated
            [2.0, 2.0],   # non-dominated
            [5.0, 1.0],   # non-dominated
            [3.0, 3.0],   # dominated by [2, 2]
        ]
    )

    keep = search.pareto_indices(values, ["min", "min"])

    assert sorted(keep) == [0, 1, 2]


def test_pareto_front_sorts_by_the_first_objective():
    table = search.sweep_design(
        _square,
        variables={
            "x": np.arange(0.0, 4.0),
            "y": np.arange(0.0, 3.0),
        },
    )

    front = search.pareto_front(
        table,
        {"cost": "min", "y_out": "max"},
    )

    costs = front.column("cost")

    assert list(costs) == sorted(costs)


# ----------------------------------------------------------------------
# Compare
# ----------------------------------------------------------------------

def test_matched_current_gives_both_devices_the_same_gm(kit):
    matched = compare.matched_current(
        kit,
        ID=50e-6,
        gm_id=10.0,
        L=kit.nmos.L[1],
        VDS=1.2,
    )

    assert matched["gm_mismatch_rel"] < 1e-9
    assert matched["gm"] == pytest.approx(10.0 * 50e-6, rel=1e-9)


def test_width_ratio_matches_the_current_density_ratio(kit):
    ratio = compare.complementary_width_ratio(
        kit,
        gm_id=10.0,
        L=kit.nmos.L[1],
        VDS=1.2,
    )

    matched = compare.matched_current(
        kit,
        ID=50e-6,
        gm_id=10.0,
        L=kit.nmos.L[1],
        VDS=1.2,
    )

    # The current-density ratio equals the EFFECTIVE width ratio. It
    # does not equal the drawn ratio, because the two devices have
    # opposite width offsets.
    assert ratio == pytest.approx(matched["W_ratio_eff"], rel=1e-9)
    assert ratio != pytest.approx(matched["W_ratio"], rel=1e-6)


def test_compare_by_gmid_returns_aligned_curves(kit):
    data = compare.compare_by_gmid(
        kit,
        "id_w",
        L=kit.nmos.L[1],
        VDS=1.2,
        points=11,
    )

    assert data["gm_id"].shape == (11,)
    assert data["nfet"].shape == data["pfet"].shape == (11,)

    assert data["ratio"] == pytest.approx(
        data["nfet"] / data["pfet"],
        nan_ok=True,
    )
