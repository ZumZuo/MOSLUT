"""
The circuit blocks and cap() on tables that carry less than the full set.

The reduced fixtures are written from the same analytic law and on the
same grid as the extended one, so we can compare results across them
exactly. On the minimal table (ID, GM and GDS only) a block has to keep
every metric that needs nothing else and leave out the rest with a
warning. On the totals table (gmb, vth and the six stored totals, with
no intrinsic matrix) it has to give the extended table's capacitances,
which agree to rounding as the stored totals were assembled from the
same parts.
"""

import io

import pytest

from conftest import MINIMAL_ARRAYS, write_reduced_lut

from moslut import MOSLUT, blocks
from moslut.design import (
    DesignKit,
    cap,
    choose_length_for_matching,
    diode_bias,
    print_design,
    scale_to_width,
)
from moslut.lut import MissingQuantity

from test_design_layer import GF180_PELGROM, with_pelgrom


# ----------------------------------------------------------------------
# The cases
# ----------------------------------------------------------------------

CS_BANDWIDTH = ("C_out", "C_in", "f_3db", "GBW")
FOLLOWER_BANDWIDTH = ("C_out", "f_3db")
OTA_BANDWIDTH = (
    "C_out", "GBW", "f_3db", "SR", "C_mirror", "f_p_mirror", "PM_est",
)
TELESCOPIC_BANDWIDTH = ("C_out", "GBW", "f_3db", "SR")


def _mirror(kit, device):
    lut = kit.device(device)

    return blocks.current_mirror(
        kit, device=device, ID_in=20e-6, gm_id=10.0, L=lut.L[1],
        ratio=2.0, VDS_out=2.0,
    )


def _diode(kit, device):
    return blocks.diode_load(
        kit, device=device, ID=20e-6, gm_id=10.0, L=kit.device(device).L[1],
    )


def _cs(load):
    def run(kit, device):
        lut = kit.device(device)
        other = kit.complement(device)

        extra = {
            "resistive": {"V_out_dc": 1.65},
            "current_source": {
                "gm_id_load": 10.0, "L_load": other.L[1], "V_out_dc": 1.65,
            },
            "diode": {"gm_id_load": 10.0, "L_load": other.L[1]},
        }[load]

        return blocks.common_source(
            kit, device=device, load=load, ID=50e-6, gm_id=12.0,
            L=lut.L[1], CL=1e-12, **extra,
        )

    return run


def _follower(**extra):
    def run(kit, device):
        lut = kit.device(device)

        if extra.get("tail"):
            options = dict(gm_id_tail=10.0, L_tail=lut.L[2], VDS_tail=0.5)
        else:
            options = dict(extra)

        return blocks.source_follower(
            kit, device=device, ID=50e-6, gm_id=12.0, L=lut.L[1], VDS=1.5,
            CL=1e-12, VSB=0.3, **options,
        )

    return run


def _pair(kit, device):
    return blocks.differential_pair(
        kit, device=device, ID_tail=40e-6, gm_id=15.0,
        L=kit.device(device).L[1], VDS=1.2,
    )


def _cascode(kit, device):
    lut = kit.device(device)

    return blocks.cascode_stage(
        kit, device=device, ID=20e-6, gm_id_in=12.0, L_in=lut.L[1],
        gm_id_cas=12.0, L_cas=lut.L[1], VDS_in=0.4, VDS_cas=1.0, CL=1e-12,
    )


def _ota(kit, device):
    lut = kit.device(device)
    other = kit.complement(device)

    return blocks.ota_5t(
        kit, input_device=device, ID_tail=20e-6, CL=2e-12, gm_id_in=15.0,
        L_in=lut.L[1], gm_id_load=10.0, L_load=other.L[1], gm_id_tail=10.0,
        L_tail=lut.L[2], V_tail=0.30,
    )


def _telescopic(kit, device):
    lut = kit.device(device)
    other = kit.complement(device)

    return blocks.telescopic_ota(
        kit, input_device=device, ID_tail=20e-6, CL=2e-12, gm_id_in=15.0,
        L_in=lut.L[1], gm_id_cas=12.0, L_cas=lut.L[1], gm_id_load=10.0,
        L_load=other.L[1], gm_id_load_cas=10.0, L_load_cas=other.L[1],
        gm_id_tail=10.0, L_tail=lut.L[2], V_tail=0.30,
    )


# name -> (run, capacitance metrics, metrics that use gmb, metrics the
# minimal table leaves out besides the capacitance ones, the array the
# capacitance warning must name)
CASES = {
    "current_mirror": (_mirror, (), (), ("vov",), None),
    "diode_load": (_diode, (), (), (), None),
    "common_source_resistive": (
        _cs("resistive"), CS_BANDWIDTH, (), ("ft_in",), "cgd_tot",
    ),
    "common_source_current_source": (
        _cs("current_source"), CS_BANDWIDTH, (), ("ft_in",), "cgd_tot",
    ),
    "common_source_diode": (
        _cs("diode"), CS_BANDWIDTH, (), ("ft_in",), "cgd_tot",
    ),
    "source_follower": (
        _follower(),
        FOLLOWER_BANDWIDTH,
        ("Av", "Av_db", "Rout", "G_out", "gmb", "gmb_gm", "body_effect_loss"),
        ("gmb", "gmb_gm", "body_effect_loss"),
        "csb_tot",
    ),
    "source_follower_bulk_to_source": (
        _follower(bulk_to_source=True),
        FOLLOWER_BANDWIDTH,
        ("gmb_gm",),
        ("gmb_gm",),
        "cdb_tot",
    ),
    "source_follower_mos_tail": (
        _follower(tail=True),
        FOLLOWER_BANDWIDTH,
        ("Av", "Av_db", "Rout", "G_out", "gmb", "gmb_gm", "body_effect_loss"),
        ("gmb", "gmb_gm", "body_effect_loss"),
        "cdb_tot",
    ),
    "differential_pair": (_pair, (), (), (), None),
    "cascode_stage": (
        _cascode,
        ("C_x", "f_p2", "C_out", "f_3db"),
        ("Rout", "gain_boost", "Av_ideal_load", "Av_db", "gmb_cas", "f_3db"),
        ("gmb_cas",),
        "cgs_tot",
    ),
    "ota_5t": (_ota, OTA_BANDWIDTH, (), ("ICMR", "ft_in"), "cgd_tot"),
    "telescopic_ota": (
        _telescopic,
        TELESCOPIC_BANDWIDTH,
        ("R_down", "R_up", "Rout", "Av", "Av_db"),
        ("ft_in",),
        "cdb_tot",
    ),
}

GMB_BLOCKS = (
    "source_follower",
    "source_follower_mos_tail",
    "cascode_stage",
    "telescopic_ota",
)


def _metrics(result):
    return {
        key: value
        for key, value in result.items()
        if key not in ("devices", "warnings", "assumptions", "device_roles")
    }


def _minimal_absent(name, device):
    _, capacitance, _, absent, _ = CASES[name]

    absent = set(capacitance) | set(absent)

    # Without vth the 5T OTA keeps only the limit the tail sets, which
    # is the lower one for an n-type pair.
    if name == "ota_5t":
        absent.add("ICMR_max" if device == "n" else "ICMR_min")

    return absent


# ----------------------------------------------------------------------
# Every block on the minimal table
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize("name", sorted(CASES))
def test_block_on_the_minimal_table_keeps_what_needs_nothing_else(
    name, device, minimal_kit, extended_kit,
):
    run, capacitance, uses_gmb, _, _ = CASES[name]

    full = _metrics(run(extended_kit, device))
    reduced = _metrics(run(minimal_kit, device))

    absent = _minimal_absent(name, device)

    # Nothing else goes missing, and nothing new appears.
    assert set(reduced) == set(full) - absent

    # Every DC, gain, noise and swing metric that doesn't involve gmb is
    # the extended table's number exactly, as the two tables carry the
    # same ID, GM and GDS on the same grid.
    for key, value in reduced.items():
        if key in uses_gmb:
            continue

        assert value == full[key], key


@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize(
    "name", sorted(name for name in CASES if CASES[name][1]),
)
def test_block_on_the_minimal_table_names_the_missing_capacitance(
    name, device, minimal_kit,
):
    run, capacitance, _, _, array = CASES[name]

    result = run(minimal_kit, device)

    left_out = [
        warning
        for warning in result["warnings"]
        if capacitance[0] in warning and "left out" in warning
    ]

    assert len(left_out) == 1

    warning = left_out[0]

    assert array in warning
    assert minimal_kit.device(device).label + " table" in warning

    for metric in capacitance:
        assert metric in warning

    # With no capacitance at all, there is neither the optimistic note
    # nor the claim that the Miller effect is modelled.
    assert not any("optimistic" in w for w in result["warnings"])
    assert not any("Miller" in a for a in result["assumptions"])


@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize("name", GMB_BLOCKS)
def test_block_without_gmb_warns_that_the_body_effect_is_left_out(
    name, device, minimal_kit, extended_kit,
):
    run, _, uses_gmb, _, _ = CASES[name]

    result = run(minimal_kit, device)

    body = [w for w in result["warnings"] if "body effect is left out" in w]

    assert body
    assert all("carries no gmb" in w for w in body)

    # At least one gain or resistance metric moved, and the warning
    # names it.
    full = run(extended_kit, device)

    moved = [
        key for key in uses_gmb
        if key in result and result[key] != full[key]
    ]

    assert moved
    assert any(any(key in w for key in moved) for w in body)


@pytest.mark.parametrize("name", ["diode_load", "common_source_diode", "ota_5t"])
def test_a_diode_on_the_rail_needs_no_gmb(name, minimal_kit, extended_kit):
    # The diode's source and bulk are both at AC ground, so gmb carries
    # no current, and a table without it gives the same gain and
    # conductance with nothing to warn about.
    reduced = CASES[name][0](minimal_kit, "n")
    full = CASES[name][0](extended_kit, "n")

    assert not any("body effect" in w for w in reduced["warnings"])

    for key in ("g_out", "r_out", "Av", "Rout", "G_out", "vn_out"):
        if key in full:
            assert reduced[key] == full[key], key


def test_body_effect_left_out_of_a_cascode_lowers_its_gain(
    minimal_kit, extended_kit,
):
    # gmb adds to the cascode's transconductance, so taking it as zero
    # gives a lower output resistance, and the warning says so rather
    # than calling the result optimistic.
    reduced = _cascode(minimal_kit, "n")
    full = _cascode(extended_kit, "n")

    assert reduced["Rout"] < full["Rout"]

    (warning,) = [w for w in reduced["warnings"] if "body effect" in w]

    assert "Rout" in warning and "come out low" in warning


def test_source_follower_with_the_bulk_tied_still_reports_no_body_effect(
    minimal_kit, extended_kit,
):
    reduced = _follower(bulk_to_source=True)(minimal_kit, "n")
    full = _follower(bulk_to_source=True)(extended_kit, "n")

    # These are zero by construction, whatever the table carries.
    assert reduced["gmb"] == full["gmb"] == 0.0
    assert reduced["body_effect_loss"] == full["body_effect_loss"] == 0.0
    assert reduced["Av"] == full["Av"]

    assert "gmb_gm" not in reduced
    assert any(
        "gmb_gm is left out" in w and "carries no gmb" in w
        for w in reduced["warnings"]
    )


@pytest.mark.parametrize("device", ["n", "p"])
def test_ota_without_vth_keeps_the_tail_limit(
    device, minimal_kit, extended_kit,
):
    reduced = _ota(minimal_kit, device)
    full = _ota(extended_kit, device)

    kept, lost = (
        ("ICMR_min", "ICMR_max") if device == "n"
        else ("ICMR_max", "ICMR_min")
    )

    assert reduced[kept] == full[kept]
    assert lost not in reduced
    assert "ICMR" not in reduced

    (warning,) = [w for w in reduced["warnings"] if "vth" in w]

    assert lost in warning and "ICMR " in warning
    assert minimal_kit.device(device).label in warning

    # The assumption about the threshold no longer applies.
    assert not any("V_TH" in a for a in reduced["assumptions"])


@pytest.mark.parametrize(
    "name", ["common_source_resistive", "ota_5t", "telescopic_ota"],
)
def test_ft_in_is_left_out_with_a_warning(name, minimal_kit):
    result = CASES[name][0](minimal_kit, "n")

    assert "ft_in" not in result
    assert any(
        "ft_in is left out" in w and "cgg" in w and "synthetic_nfet" in w
        for w in result["warnings"]
    )


def test_print_design_skips_what_was_left_out(minimal_kit):
    result = _ota(minimal_kit, "n")

    buffer = io.StringIO()
    print_design(result, file=buffer)

    text = buffer.getvalue()

    assert "Av " in text
    assert "GBW" not in text.split("Warnings")[0]
    assert "left out" in text


# ----------------------------------------------------------------------
# Every block on the totals table
# ----------------------------------------------------------------------

# The entries of the charge matrix and the overlap and junction terms,
# which a table of totals lacks. We keep cgb, which is the whole of the
# gate-bulk capacitance and so stands in for the stored CGB_TOT.
MATRIX = tuple(
    f"c{row}{column}" for row in "gdsb" for column in "gdsb"
    if row + column != "gb"
) + ("cgdo", "cgso", "capbd", "capbs")

# The cases with a node that a table of totals can give only as the sum
# of its terminal totals, or, for the follower, whose gate's coupling to
# its output it gives only as cgs_tot.
TOTALS_NODES = {
    "common_source_resistive",
    "common_source_current_source",
    "common_source_diode",
    "source_follower",
    "source_follower_bulk_to_source",
    "source_follower_mos_tail",
    "cascode_stage",
    "ota_5t",
    "telescopic_ota",
}


@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize("name", sorted(CASES))
def test_block_on_the_totals_table_matches_the_extended_table(
    name, device, totals_kit, extended_kit, monkeypatch,
):
    run, capacitance, _, _, _ = CASES[name]

    # With the coefficients given, the mismatch metrics are compared too.
    totals_kit = with_pelgrom(totals_kit)
    extended_kit = with_pelgrom(extended_kit)

    totals_result = run(totals_kit, device)

    # The totals table has no matrix, so its nodes add up the terminal
    # totals, and we compare it with the extended table's devices with
    # their matrix and parts taken away, which gives the same totals.
    def without_matrix(helper):
        def bare(device, *nodes, **options):
            return helper(
                {
                    key: value for key, value in device.items()
                    if key not in MATRIX
                },
                *nodes,
                **options,
            )

        return bare

    for helper in ("node_capacitance", "node_coupling"):
        monkeypatch.setattr(
            blocks, helper, without_matrix(getattr(blocks, helper)),
        )

    full_result = run(extended_kit, device)

    monkeypatch.undo()

    upper = [w for w in totals_result["warnings"] if "upper estimate" in w]

    assert len(upper) == (name in TOTALS_NODES)

    full = _metrics(full_result)
    totals = _metrics(totals_result)

    # The totals table carries no vov, which only the mirror reports.
    absent = {"vov"} if name == "current_mirror" else set()

    assert set(totals) == set(full) - absent

    for key, value in totals.items():
        if key in capacitance:
            # The stored totals were assembled from the same parts, so
            # they agree to rounding but are not always the same bits.
            assert value == pytest.approx(full[key], rel=1e-12, abs=0), key

        elif key == "ft_in":
            # ft_in is the total-capacitance fT on every table that can
            # give it, which both of these can.
            assert value == totals_result["devices"]["M1"]["ft"]
            assert full[key] == full_result["devices"]["M1"]["ft"]
            assert value == pytest.approx(full[key], rel=1e-12, abs=0)

        else:
            assert value == full[key], key

    # The same notes as on the extended table, so no "optimistic"
    # warning, and the Miller effect is modelled. The mirror also says
    # that it leaves out vov.
    warnings = totals_result["warnings"]

    if name == "current_mirror":
        assert warnings[0] == (
            f"vov is left out, as the {totals_kit.device(device).label} "
            f"table carries no vov"
        )

        warnings = warnings[1:]

    assert warnings == full_result["warnings"]
    assert totals_result["assumptions"] == full_result["assumptions"]
    assert not any("optimistic" in w for w in totals_result["warnings"])

    if capacitance:
        assert any(
            "Miller effect is modelled" in a
            for a in totals_result["assumptions"]
        )


@pytest.mark.parametrize(
    "name", ["common_source_current_source", "ota_5t", "telescopic_ota"],
)
def test_kit_overlap_is_not_counted_twice_on_a_totals_table(
    name, totals_nfet_path, totals_pfet_path, totals_kit,
):
    with_kit_value = DesignKit(
        nmos=MOSLUT.load(totals_nfet_path),
        pmos=MOSLUT.load(totals_pfet_path),
        VDD=3.3,
        cgdo_n=1.9e-10,
        cgdo_p=1.9e-10,
    )

    run, capacitance, _, _, _ = CASES[name]

    plain = run(totals_kit, "n")
    with_overlap = run(with_kit_value, "n")

    # The totals already include the overlap, so the kit value adds
    # nothing, where before it was added a second time.
    for metric in capacitance:
        assert with_overlap[metric] == plain[metric], metric

    (warning,) = [w for w in with_overlap["warnings"] if "ignored" in w]

    assert "kit.cgdo_n and kit.cgdo_p are set" in warning
    assert "synthetic_nfet (typical)" in warning
    assert "synthetic_pfet (typical)" in warning


# ----------------------------------------------------------------------
# The note looks at every table the capacitances come from
# ----------------------------------------------------------------------

def test_missing_capacitance_names_only_the_table_that_lacks_it(
    totals_nfet_path, minimal_pfet_path,
):
    kit = DesignKit(
        nmos=MOSLUT.load(totals_nfet_path),
        pmos=MOSLUT.load(minimal_pfet_path),
        VDD=3.3,
        **GF180_PELGROM,
    )

    result = _ota(kit, "n")

    for metric in OTA_BANDWIDTH:
        assert metric not in result

    (warning,) = [w for w in result["warnings"] if "left out, as" in w]

    assert (
        "the synthetic_pfet (typical) table lacks cgd_tot, cdb_tot, "
        "cgs_tot and cgb_tot" in warning
    )
    assert "synthetic_nfet" not in warning

    # The pair's own table still gives its fT, from cgg_tot.
    assert result["ft_in"] == result["devices"]["M1"]["ft"]


def test_intrinsic_load_table_makes_the_result_optimistic(
    extended_nfet_path, synthetic_pfet_path,
):
    # The driver's table is complete, but the load's has only the
    # intrinsic matrix, and the load's drain and gate-drain capacitances
    # are part of C_out, so the result is still optimistic and the note
    # says which table is to blame. C_in reads only the driver, so it is
    # not named.
    kit = DesignKit(
        nmos=MOSLUT.load(extended_nfet_path),
        pmos=MOSLUT.load(synthetic_pfet_path),
        VDD=3.3,
    )

    result = _cs("current_source")(kit, "n")

    (warning,) = [w for w in result["warnings"] if "optimistic" in w]

    assert warning == (
        "the overlap term of cgd and the junction term of cdb are missing "
        "from the synthetic_pfet (typical) table and kit.cgdo_p is zero, so "
        "C_out, f_3db and GBW are optimistic"
    )
    assert not any(
        "Miller effect is modelled" in a for a in result["assumptions"]
    )


def test_table_with_the_overlaps_but_no_junctions(tmp_path, extended_kit):
    # The gate overlaps make cgd_tot and cgs_tot whole, so the kit's
    # stand-in is not added, while cdb is still only intrinsic and the
    # note names it alone, with only the metrics that read it. C_in is
    # then the extended table's number exactly.
    keep = (
        "ID", "GM", "GDS", "GMB", "VTH",
        "CGG", "CGD", "CGS", "CGB", "CDB", "CSB", "CGDO", "CGSO",
    )

    nmos = write_reduced_lut(tmp_path / "n.npz", keep=keep)
    pmos = write_reduced_lut(tmp_path / "p.npz", keep=keep, device_type="pfet")

    def stage(**constants):
        kit = DesignKit(
            nmos=MOSLUT.load(nmos), pmos=MOSLUT.load(pmos), VDD=3.3,
            **constants,
        )

        return _cs("current_source")(kit, "n")

    plain = stage()
    with_kit_value = stage(cgdo_n=1.9e-10, cgdo_p=1.9e-10)

    assert with_kit_value["C_in"] == plain["C_in"]
    assert with_kit_value["C_out"] == plain["C_out"]

    assert plain["C_in"] == _cs("current_source")(extended_kit, "n")["C_in"]

    (optimistic,) = [w for w in plain["warnings"] if "optimistic" in w]

    assert optimistic == (
        "the junction term of cdb is missing from the synthetic_nfet "
        "(typical) and synthetic_pfet (typical) tables, so C_out, f_3db "
        "and GBW are optimistic"
    )

    assert any("ignored" in w for w in with_kit_value["warnings"])


# ----------------------------------------------------------------------
# cap() and scale_to_width() on each kind of table
# ----------------------------------------------------------------------

PAIRS = ("cgd", "cgs", "cdb", "csb", "cgb")


def _sized(lut):
    return lut.size(ID=50e-6, gm_id=12.0, L=lut.L[1], VDS=lut.VDS[2])


def test_cap_on_a_table_with_the_parts_is_unchanged(extended_lut):
    sized = _sized(extended_lut)

    for pair, partner in (
        ("cgd", "cgdo"), ("cgs", "cgso"), ("cdb", "capbd"), ("csb", "capbs"),
    ):
        # The same sum of the same two terms as before, bit for bit.
        assert cap(sized, pair) == (
            abs(scale_to_width(sized, pair))
            + abs(scale_to_width(sized, partner))
        )

    # There is no gate-bulk overlap in the table, so cgb is intrinsic.
    assert cap(sized, "cgb") == abs(scale_to_width(sized, "cgb"))


def test_cap_cgg_is_the_physical_gate_capacitance(extended_lut, lut):
    sized = _sized(extended_lut)

    assert cap(sized, "cgg") == scale_to_width(sized, "cgg_tot")
    assert cap(sized, "cgg") > cap(sized, "cgg", intrinsic_only=True)

    # A table with only the intrinsic matrix has no cgg_tot.
    sized = _sized(lut)

    assert cap(sized, "cgg") == abs(scale_to_width(sized, "cgg"))


def test_cap_on_a_totals_table_takes_the_stored_totals(
    totals_lut, extended_lut,
):
    sized = _sized(totals_lut)
    full = _sized(extended_lut)

    for pair in PAIRS + ("cgg",):
        assert cap(sized, pair) == scale_to_width(sized, f"{pair}_tot")

        assert cap(sized, pair) == pytest.approx(cap(full, pair), rel=1e-12, abs=0)


@pytest.mark.parametrize("pair", PAIRS + ("cgg",))
def test_cap_intrinsic_only_on_a_totals_table_says_what_is_missing(
    pair, totals_lut,
):
    sized = _sized(totals_lut)

    with pytest.raises(MissingQuantity) as caught:
        cap(sized, pair, intrinsic_only=True)

    assert caught.value.missing == (pair,)
    assert caught.value.table == totals_lut.label
    assert str(caught.value) == (
        f"The {totals_lut.label} table does not carry {pair}. It does "
        f"carry {pair}_tot, which includes the overlap or the junction."
    )


@pytest.mark.parametrize(
    "pair, message",
    [
        (
            "cgd",
            "The gate-drain capacitance needs cgd and cgdo, which the "
            "synthetic_nfet (typical) table does not carry. A table can "
            "store CGD_TOT itself, or the parts cgd and cgdo that make "
            "it up.",
        ),
        (
            "cdb",
            "The drain-bulk capacitance needs cdb and capbd, which the "
            "synthetic_nfet (typical) table does not carry. A table can "
            "store CDB_TOT itself, or the parts cdb and capbd that make "
            "it up.",
        ),
        (
            "cgb",
            "The gate-bulk capacitance needs cgb_tot, which the "
            "synthetic_nfet (typical) table does not carry. A table can "
            "store CGB_TOT itself, or the intrinsic cgb.",
        ),
        (
            "cgg",
            "The gate capacitance needs cgg, cgso and cgdo, which the "
            "synthetic_nfet (typical) table does not carry. A table can "
            "store CGG_TOT itself, or the parts cgg, cgso and cgdo that "
            "make it up.",
        ),
    ],
)
def test_cap_on_a_minimal_table_raises_missing_quantity(
    pair, message, minimal_lut,
):
    sized = _sized(minimal_lut)

    with pytest.raises(MissingQuantity) as caught:
        cap(sized, pair)

    assert str(caught.value) == message
    assert caught.value.table == minimal_lut.label
    assert caught.value.quantity == f"{pair}_tot"

    # It is still a ValueError and a KeyError for older handlers.
    assert isinstance(caught.value, ValueError)
    assert isinstance(caught.value, KeyError)


def test_cap_on_a_spread_dict_has_no_table_to_name(minimal_lut):
    sized = dict(_sized(minimal_lut))

    with pytest.raises(MissingQuantity, match="which this table does not"):
        cap(sized, "cgs")


def test_scale_to_width_names_the_missing_array(minimal_lut):
    sized = _sized(minimal_lut)

    with pytest.raises(MissingQuantity) as caught:
        scale_to_width(sized, "gmb")

    assert str(caught.value) == (
        "The synthetic_nfet (typical) table does not carry gmb."
    )

    with pytest.raises(MissingQuantity, match="store CSB_TOT itself"):
        scale_to_width(sized, "csb_tot")

    # A name no table could carry is a mistake in the request, and it
    # stays a plain ValueError.
    with pytest.raises(ValueError, match="'nonsense' is not") as caught:
        scale_to_width(sized, "nonsense")

    assert not isinstance(caught.value, MissingQuantity)


def test_totals_and_noise_scale_with_the_effective_width(
    totals_lut, extended_lut,
):
    sized = _sized(totals_lut)

    def scaled(value):
        return value * sized["W_eff"] / sized["W_char_eff"]

    assert scale_to_width(sized, "cgd_tot") == scaled(sized["cgd_tot"])

    assert scale_to_width(sized, "cgd_tot") == pytest.approx(
        scale_to_width(_sized(extended_lut), "cgd_tot"), rel=1e-12, abs=0,
    )

    # A noise density in A^2/Hz grows with the width like a current.
    noisy = {**sized, "sth": 1.0e-24, "sfl": 2.0e-20}

    assert scale_to_width(noisy, "sth") == scaled(1.0e-24)
    assert scale_to_width(noisy, "sfl") == scaled(2.0e-20)


# ----------------------------------------------------------------------
# A missing array is not a point that can't be solved
# ----------------------------------------------------------------------

def _raise_missing(*args, **kwargs):
    raise MissingQuantity("gmb", table="synthetic_nfet (typical)")


def test_diode_bias_lets_missing_quantity_through(minimal_lut, monkeypatch):
    monkeypatch.setattr(minimal_lut, "lookup_by_gmid", _raise_missing)

    with pytest.raises(MissingQuantity, match="does not carry gmb"):
        diode_bias(minimal_lut, gm_id=10.0, L=minimal_lut.L[1])


def test_length_search_lets_missing_quantity_through(
    minimal_kit, monkeypatch,
):
    minimal_kit = with_pelgrom(minimal_kit)

    monkeypatch.setattr(minimal_kit.nmos, "size", _raise_missing)

    with pytest.raises(MissingQuantity, match="does not carry gmb"):
        choose_length_for_matching(
            minimal_kit,
            device="n",
            ID=20e-6,
            gm_id=10.0,
            VDS=1.0,
            sigma_id_rel_target=0.01,
        )


def test_kit_names_tables_without_a_technology_or_model(tmp_path, kit):
    bare = {"technology": None, "model": None}

    nmos = write_reduced_lut(
        tmp_path / "bare_n.npz", keep=MINIMAL_ARRAYS, meta=bare,
    )
    pmos = write_reduced_lut(
        tmp_path / "bare_p.npz", keep=MINIMAL_ARRAYS, device_type="pfet",
        meta=bare,
    )

    unnamed = DesignKit(
        nmos=MOSLUT.load(nmos), pmos=MOSLUT.load(pmos), VDD=3.3,
    )

    assert repr(unnamed) == (
        "DesignKit(bare_n (typical), VDD=3.3 V, n=bare_n (typical), "
        "p=bare_p (typical))"
    )

    # A table that names them is shown as before.
    assert repr(kit) == (
        "DesignKit(synthetic, VDD=3.3 V, n=synthetic_nfet, p=synthetic_pfet)"
    )


def test_reduced_fixtures_carry_what_they_say(minimal_lut, totals_lut):
    # A guard on the premise of this file.
    assert set(minimal_lut.primitives) == {
        name.lower() for name in MINIMAL_ARRAYS
    }

    assert not totals_lut.has("cgg")
    assert totals_lut.has("cgg_tot") and totals_lut.has("gmb")


# ----------------------------------------------------------------------
# Mismatch on a kit without Pelgrom coefficients
# ----------------------------------------------------------------------

MISMATCH_METRICS = {
    "current_mirror": (
        _mirror, ("sigma_vth_in", "sigma_vth_out", "sigma_id_rel"),
    ),
    "differential_pair": (_pair, ("sigma_offset",)),
    "ota_5t": (_ota, ("sigma_offset",)),
}


@pytest.mark.parametrize("device", ["n", "p"])
@pytest.mark.parametrize("name", sorted(MISMATCH_METRICS))
def test_block_without_pelgrom_data_leaves_out_only_its_mismatch(
    name, device, extended_kit,
):
    run, sigmas = MISMATCH_METRICS[name]

    full = run(with_pelgrom(extended_kit), device)
    bare = run(extended_kit, device)

    for metric in sigmas:
        assert full[metric] > 0
        assert metric not in bare

    # Everything else is the same as with the coefficients.
    assert _metrics(bare) == {
        key: value for key, value in _metrics(full).items()
        if key not in sigmas
    }

    lost = [w for w in bare["warnings"] if w not in full["warnings"]]

    # The OTA's offset stops at the first device without avt, which is
    # the pair's own, so its load's table is named only once the pair's
    # has its coefficients.
    table = extended_kit.device(device).label

    assert lost == [
        f"{blocks._spoken_list(list(sigmas))} "
        f"{'is' if len(sigmas) == 1 else 'are'} left out, as the kit has "
        f"no avt{'' if sigmas == ('sigma_offset',) else ' or abeta'} for "
        f"the {table} table (give them to DesignKit, or build the table "
        f"from a profile with avt and abeta)"
    ]

    assert not any("Pelgrom" in note for note in bare["assumptions"])
    assert any("Pelgrom" in note for note in full["assumptions"])


def test_mirror_keeps_the_threshold_mismatch_without_abeta(extended_kit):
    kit = DesignKit(
        nmos=extended_kit.nmos, pmos=extended_kit.pmos, VDD=3.3,
        avt_n=GF180_PELGROM["avt_n"],
    )

    result = _mirror(kit, "n")

    assert result["sigma_vth_in"] > 0
    assert result["sigma_vth_out"] > 0
    assert "sigma_id_rel" not in result

    assert (
        "sigma_id_rel is left out, as the kit has no abeta for the "
        f"{kit.nmos.label} table"
    ) in " ".join(result["warnings"])


def test_ota_names_only_the_device_without_pelgrom_data(extended_kit):
    kit = DesignKit(
        nmos=extended_kit.nmos, pmos=extended_kit.pmos, VDD=3.3,
        avt_n=GF180_PELGROM["avt_n"], abeta_n=GF180_PELGROM["abeta_n"],
    )

    result = _ota(kit, "n")

    assert "sigma_offset" not in result

    (warning,) = [w for w in result["warnings"] if "sigma_offset" in w]

    assert f"no avt for the {kit.pmos.label} table" in warning
    assert kit.nmos.label not in warning


def test_mismatch_note_gives_the_kits_own_numbers(extended_kit):
    result = _pair(with_pelgrom(extended_kit), "n")

    label = extended_kit.nmos.label

    assert (
        "mismatch uses Pelgrom's law with A_VT = 5.05 mV·µm and "
        f"A_β = 0.496 %·µm for the {label} table over "
        "A_mis = (L − 150 nm)(W + 100 nm), and covers random "
        "device-to-device spread only, not global process corners"
    ) in result["assumptions"]

    # With no offsets the note says it is the drawn area, and the OTA
    # gives both devices' numbers.
    kit = DesignKit(
        nmos=extended_kit.nmos, pmos=extended_kit.pmos, VDD=3.3,
        avt_n=4e-9, avt_p=6e-9,
    )

    (note,) = [n for n in _ota(kit, "n")["assumptions"] if "Pelgrom" in n]

    assert note == (
        "mismatch uses Pelgrom's law with A_VT = 4 mV·µm for the "
        f"{kit.nmos.label} table over the drawn area  A_mis = W·L and "
        f"A_VT = 6 mV·µm for the {kit.pmos.label} table over the "
        "drawn area  A_mis = W·L, and covers random device-to-device "
        "spread only, not global process corners"
    )
