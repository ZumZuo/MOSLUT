"""
Extended databases: overlap and junction capacitance, binary RAW,
float32 storage, and process corners.
"""


import numpy as np
import pytest

from conftest import write_lut

from moslut import MOSLUT
from moslut.blocks import common_source
from moslut.corners import CornerSet, print_worst_case, worst_case
from moslut.design import cap, node_capacitance, scale_to_width
from moslut.ngspice_raw import (
    iter_raw_plots,
    raw_format,
    read_raw,
)


# ----------------------------------------------------------------------
# Optional quantities
# ----------------------------------------------------------------------

def test_base_database_exposes_no_totals(lut):
    assert lut.present_optional == {}
    assert lut.available_totals == {}

    for name in lut.TOTAL_CAPACITANCES:
        assert name not in lut.available_quantities


def test_extended_database_exposes_the_extras(extended_lut):
    for quantity in (
        "cgdo",
        "cgso",
        "capbd",
        "capbs",
        "qinv",
        "isub",
        "vdsat",
        "vdseff",
    ):
        assert quantity in extended_lut.present_optional
        assert quantity in extended_lut.available_quantities

    # The four pairwise totals, plus the three-part gate total that
    # feeds a transit frequency including both overlaps.
    assert set(extended_lut.available_totals) == set(
        extended_lut.TOTAL_CAPACITANCES
    ) | {"cgg_tot"}

    assert "ft" in extended_lut.available_quantities


def test_total_capacitance_is_intrinsic_plus_overlap(extended_lut):
    total = extended_lut.get("cgd_tot")

    expected = np.abs(extended_lut.get("cgd")) + np.abs(
        extended_lut.get("cgdo")
    )

    assert np.allclose(total, expected, rtol=1e-12)

    # And it is strictly larger than the intrinsic part alone.
    assert np.all(total > np.abs(extended_lut.get("cgd")))


def test_total_capacitance_lookup_matches_the_array(extended_lut):
    point = dict(
        L=extended_lut.L[1],
        VSB=extended_lut.VSB[1],
        VDS=extended_lut.VDS[2],
        VGS=extended_lut.VGS[20],
    )

    assert extended_lut.lookup("cdb_tot", **point) == pytest.approx(
        abs(extended_lut.lookup("cdb", **point))
        + abs(extended_lut.lookup("capbd", **point)),
        rel=1e-12, abs=0,
    )


def test_gmid_solve_carries_the_extra_quantities(extended_lut):
    op = extended_lut.lookup_by_gmid(
        12.0,
        L=extended_lut.L[1],
        VDS=extended_lut.VDS[2],
    )

    for quantity in ("cgdo", "capbd", "vdsat", "qinv"):
        assert quantity in op
        assert np.isfinite(op[quantity])


# ----------------------------------------------------------------------
# cap() and the Miller effect
# ----------------------------------------------------------------------

def test_cap_adds_the_overlap_partner(extended_lut):
    sized = extended_lut.size(
        ID=50e-6,
        gm_id=12.0,
        L=extended_lut.L[1],
        VDS=extended_lut.VDS[2],
    )

    intrinsic = cap(sized, "cgd", intrinsic_only=True)
    physical = cap(sized, "cgd")

    assert physical > intrinsic

    assert physical == pytest.approx(
        intrinsic + abs(cap(sized, "cgdo", intrinsic_only=True)),
        rel=1e-12, abs=0,
    )


def test_cap_is_unchanged_without_a_partner(lut):
    sized = lut.size(
        ID=50e-6,
        gm_id=12.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    assert cap(sized, "cgd") == cap(sized, "cgd", intrinsic_only=True)


def test_the_drain_column_falls_away_in_saturation(extended_lut):
    """
    In saturation the charges hardly depend on the drain voltage, so the
    synthetic matrix, as BSIM does, has the drain's own C_dd and the rest
    of its column at about zero, while the drain row keeps its C_dg and
    C_db and so has a positive C_ds.
    """

    sized = extended_lut.size(
        ID=50e-6, gm_id=12.0, L=extended_lut.L[1], VDS=1.5,
    )

    def entry(name):
        return scale_to_width(sized, name)

    for name in ("cgd", "cdd", "csd", "cbd"):
        assert abs(entry(name)) < 1e-9 * entry("cgg"), name

    assert entry("cdg") < 0.0 and entry("cdb") < 0.0
    assert entry("cds") == pytest.approx(
        -(entry("cdg") + entry("cdb")), rel=1e-12,
    )

    # So a drain whose gate is held carries only its overlap and its
    # junction, which is less than the sum of its terminal totals.
    held, _ = node_capacitance(sized, "d", fallback=("cdb", "cgd"))

    assert held == pytest.approx(entry("cgdo") + entry("capbd"), rel=1e-9)
    assert held < cap(sized, "cdb") + cap(sized, "cgd")

    # At the lowest VDS and the highest VGS the channel reaches the
    # drain, so the drain's own entry is there, and C_ds is negative.
    arrays = {
        name: extended_lut.get(name)[:, :, 0, -1]
        for name in ("cdg", "cdd", "cds", "cdb")
    }

    assert np.all(arrays["cdd"] > 0.0)
    assert np.all(arrays["cds"] < 0.0)
    assert np.allclose(sum(arrays.values()), 0.0, atol=1e-30)


def test_overlap_makes_miller_appear(kit, extended_kit):
    """
    The headline consequence: without the overlap term the intrinsic
    gate-drain capacitance collapses in saturation and Miller
    multiplication vanishes, badly understating input capacitance.
    """

    def stage(k):
        return common_source(
            k,
            device="n",
            load="current_source",
            ID=50e-6,
            gm_id=12.0,
            L=k.nmos.L[1],
            CL=1e-12,
            gm_id_load=10.0,
            L_load=k.pmos.L[1],
            V_out_dc=1.65,
        )

    without = stage(kit)
    with_overlap = stage(extended_kit)

    assert with_overlap["C_in"] > 5.0 * without["C_in"]
    assert with_overlap["C_out"] > without["C_out"]

    # And the intrinsic-only run says so in its warnings.
    assert any("optimistic" in w for w in without["warnings"])
    assert not any("optimistic" in w for w in with_overlap["warnings"])

    assert any(
        "Miller effect is modelled" in a
        for a in with_overlap["assumptions"]
    )


# ----------------------------------------------------------------------
# Binary RAW reading
# ----------------------------------------------------------------------

def _write_binary_raw(path, plots):
    """Write plots in ngspice binary RAW format."""

    with open(path, "wb") as handle:
        for title, names, table in plots:
            n_points, n_variables = table.shape

            header = [
                f"Title: {title}",
                "Date: Thu Jan  1 00:00:00 1970",
                "Plotname: DC transfer characteristic",
                "Flags: real",
                f"No. Variables: {n_variables}",
                f"No. Points: {n_points}",
                "Variables:",
            ]

            for index, name in enumerate(names):
                header.append(f"\t{index}\t{name}\tvoltage")

            header.append("Binary:")

            handle.write(
                ("\n".join(header) + "\n").encode("latin-1")
            )

            handle.write(
                table.astype("<f8").tobytes(order="C")
            )


def test_binary_raw_round_trip(tmp_path):
    path = tmp_path / "probe.raw"

    names = ["v-sweep", "@m.x1.m0[gm]", "v(d)"]

    tables = [
        np.arange(12, dtype=float).reshape(4, 3),
        np.arange(12, 24, dtype=float).reshape(4, 3),
    ]

    _write_binary_raw(
        path,
        [("first", names, tables[0]), ("second", names, tables[1])],
    )

    assert raw_format(path) == "binary"

    plots = read_raw(path)

    assert len(plots) == 2
    assert plots[0]["title"] == "first"
    assert plots[1]["n_points"] == 4
    assert plots[0]["n_variables"] == 3

    for plot, table in zip(plots, tables):
        for index, name in enumerate(names):
            assert np.array_equal(
                plot["vectors"][name],
                table[:, index],
            )


def test_iter_raw_plots_is_lazy(tmp_path):
    path = tmp_path / "lazy.raw"

    names = ["a", "b"]
    table = np.arange(8, dtype=float).reshape(4, 2)

    _write_binary_raw(
        path,
        [(f"plot{i}", names, table + i) for i in range(5)],
    )

    stream = iter_raw_plots(path)

    first = next(stream)

    assert first["title"] == "plot0"

    # The rest are still unread, so consuming them yields the remainder.
    assert [plot["title"] for plot in stream] == [
        "plot1",
        "plot2",
        "plot3",
        "plot4",
    ]


def test_truncated_binary_raw_is_reported(tmp_path):
    path = tmp_path / "short.raw"

    names = ["a", "b"]
    table = np.arange(8, dtype=float).reshape(4, 2)

    _write_binary_raw(path, [("only", names, table)])

    data = path.read_bytes()
    path.write_bytes(data[:-16])

    with pytest.raises(ValueError, match="truncated"):
        read_raw(path)


def _write_ascii_raw(path, *, n_points=3, blank_between_points=True):
    """
    An ASCII RAW file laid out as ngspice writes one: each point is its
    index and first value on one line, the remaining values one to a
    line, and then an empty line.
    """

    lines = [
        "Title: ascii probe",
        "Plotname: DC transfer characteristic",
        "Flags: real",
        "No. Variables: 3",
        f"No. Points: {n_points}",
        "Variables:",
        "\t0\tv-sweep\tvoltage",
        "\t1\tgm\tadmittance",
        "\t2\tv(d)\tvoltage",
        "Values:",
    ]

    for point in range(n_points):
        lines.append(f" {point}\t{point * 1.0:.15e}")
        lines.append(f"\t{point * 2.0:.15e}")
        lines.append(f"\t{point * -3.0:.15e}")

        if blank_between_points:
            lines.append("")

    path.write_text("\n".join(lines) + "\n")

    return path


@pytest.mark.parametrize("blank_between_points", [True, False])
def test_ascii_raw_still_reads(tmp_path, blank_between_points):
    path = _write_ascii_raw(
        tmp_path / "ascii.raw",
        blank_between_points=blank_between_points,
    )

    assert raw_format(path) == "ascii"

    plots = read_raw(path)

    assert len(plots) == 1
    assert np.allclose(plots[0]["vectors"]["v-sweep"], [0.0, 1.0, 2.0])
    assert np.allclose(plots[0]["vectors"]["gm"], [0.0, 2.0, 4.0])
    assert np.allclose(plots[0]["vectors"]["v(d)"], [0.0, -3.0, -6.0])


def test_appended_ascii_plots_are_all_read(tmp_path):
    first = _write_ascii_raw(tmp_path / "first.raw", n_points=3)
    second = _write_ascii_raw(tmp_path / "second.raw", n_points=5)

    path = tmp_path / "both.raw"
    path.write_text(first.read_text() + second.read_text())

    plots = read_raw(path)

    assert [plot["n_points"] for plot in plots] == [3, 5]
    assert np.allclose(plots[1]["vectors"]["gm"], [0, 2, 4, 6, 8])


@pytest.mark.parametrize("lines_dropped", [1, 2, 3, 5])
def test_truncated_ascii_raw_is_reported(tmp_path, lines_dropped):
    path = _write_ascii_raw(tmp_path / "short.raw")

    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:-lines_dropped]) + "\n")

    if lines_dropped == 1:
        # Only the empty line after the last point is gone, and the
        # data is whole.
        assert len(read_raw(path)) == 1
        return

    with pytest.raises(ValueError, match="truncated"):
        read_raw(path)


def test_ascii_value_that_is_not_a_number_is_reported(tmp_path):
    path = _write_ascii_raw(tmp_path / "bad.raw")

    path.write_text(
        path.read_text().replace(f"\t{2.0:.15e}\n", "\tnot-a-number\n", 1)
    )

    with pytest.raises(ValueError, match="point 1 has 'not-a-number'"):
        read_raw(path)


# ----------------------------------------------------------------------
# float32 storage
# ----------------------------------------------------------------------

def test_float32_database_halves_memory_and_still_solves(tmp_path):
    wide = write_lut(tmp_path / "f64.npz", extended=True)
    narrow = write_lut(
        tmp_path / "f32.npz",
        extended=True,
        dtype="float32",
    )

    a = MOSLUT.load(wide)
    b = MOSLUT.load(narrow)

    assert a.dtype == np.dtype("float64")
    assert b.dtype == np.dtype("float32")

    assert b.ID.nbytes * 2 == a.ID.nbytes

    # Axes stay exact so grid comparisons still hit.
    assert b.L.dtype == np.dtype("float64")
    assert b._axis_weights(b.VDS, b.VDS[2], "VDS") == [(2, 1.0)]

    op_a = a.lookup_by_gmid(12.0, L=a.L[1], VDS=a.VDS[2])
    op_b = b.lookup_by_gmid(12.0, L=b.L[1], VDS=b.VDS[2])

    assert op_b["id_w"] == pytest.approx(op_a["id_w"], rel=1e-5)
    assert op_b["gm_gds"] == pytest.approx(op_a["gm_gds"], rel=1e-5)


# ----------------------------------------------------------------------
# Corners
# ----------------------------------------------------------------------

@pytest.fixture
def corner_dir(tmp_path):
    """Three corners differing by a threshold shift."""

    import conftest

    original = conftest.VTH0

    try:
        for corner, vth in (
            ("typical", 0.65),
            ("ff", 0.55),
            ("ss", 0.75),
        ):
            conftest.VTH0 = vth

            for device, model in (
                ("nfet", "synthetic_nfet"),
                ("pfet", "synthetic_pfet"),
            ):
                write_lut(
                    tmp_path / f"gf180_{device}_3v3_{corner}.npz",
                    device_type=device,
                    model=model,
                    extended=True,
                    corner=corner,
                )
    finally:
        conftest.VTH0 = original

    return tmp_path


def test_corner_set_loads_and_selects(corner_dir):
    corners = CornerSet.load(corner_dir, VDD=3.3)

    assert set(corners) == {"typical", "ff", "ss"}
    assert corners.nominal == "typical"
    assert corners.nominal_kit is corners["typical"]

    # Aliases resolve to the nominal section name.
    assert corners["tt"] is corners["typical"]

    assert corners["ff"].corner == "ff"
    assert corners["ff"].nmos.corner == "ff"

    with pytest.raises(KeyError, match="not loaded"):
        corners["nonsense"]


def test_corner_set_keeps_a_corner_named_after_an_alias():
    """
    "tt" is an alias for "typical", but a set whose files really are
    named *_tt.npz loads a corner called "tt". The alias must not then
    redirect that name to a "typical" that does not exist.
    """

    class Kit:
        pass

    corners = CornerSet({"tt": Kit(), "ss": Kit()})

    assert corners.nominal == "tt"
    assert corners["tt"] is corners.kits["tt"]

    # The alias still works when the target really is there.
    both = CornerSet({"typical": Kit(), "ss": Kit()})

    assert both["tt"] is both.kits["typical"]


def test_corner_set_skips_absent_corners(corner_dir):
    with pytest.warns(UserWarning, match="The fs and sf corners are left"):
        corners = CornerSet.load(
            corner_dir,
            VDD=3.3,
            corners=("typical", "ff", "ss", "fs", "sf"),
        )

    assert set(corners) == {"typical", "ff", "ss"}
    assert set(corners.missing) == {"fs", "sf"}

    with pytest.raises(ValueError, match="Missing corner databases"):
        CornerSet.load(
            corner_dir,
            VDD=3.3,
            corners=("typical", "ff", "ss", "fs", "sf"),
            require_all=True,
        )


def test_worst_case_reports_the_envelope(corner_dir):
    corners = CornerSet.load(corner_dir, VDD=3.3)

    summary = worst_case(
        lambda kit: common_source(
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
        ),
        corners,
    )

    assert summary["n_evaluated"] == 3
    assert summary["failures"] == {}
    assert summary["nominal_corner"] == "typical"

    entry = summary["envelope"]["VGS"]

    # A lower threshold needs a lower gate voltage for the same gm/ID.
    assert entry["min_corner"] == "ff"
    assert entry["max_corner"] == "ss"
    assert entry["min"] < entry["nominal"] < entry["max"]
    assert entry["spread"] > 0.0

    # gm/ID is a design input, so V* cannot move across corners.
    assert summary["envelope"]["Gm"]["spread"] == pytest.approx(
        0.0,
        abs=1e-12,
    )


def test_worst_case_records_a_corner_that_cannot_be_sized(corner_dir):
    corners = CornerSet.load(corner_dir, VDD=3.3)

    def evaluate(kit):
        # Unreachable at every corner except through the nominal one.
        target = 12.0 if kit.corner == "typical" else 1e4

        return common_source(
            kit,
            device="n",
            load="current_source",
            ID=50e-6,
            gm_id=target,
            L=kit.nmos.L[1],
            CL=1e-12,
            gm_id_load=10.0,
            L_load=kit.pmos.L[1],
            V_out_dc=1.65,
        )

    summary = worst_case(evaluate, corners)

    assert summary["n_evaluated"] == 1
    assert set(summary["failures"]) == {"ff", "ss"}

    with pytest.raises(ValueError):
        worst_case(evaluate, corners, on_error="raise")


def test_print_worst_case_runs(corner_dir, capsys):
    corners = CornerSet.load(corner_dir, VDD=3.3)

    summary = worst_case(
        lambda kit: common_source(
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
        ),
        corners,
    )

    print_worst_case(summary, keys=["Av", "GBW", "VGS"])

    output = capsys.readouterr().out

    assert "across 3 corners" in output
    assert "Av" in output and "GBW" in output


# ----------------------------------------------------------------------
# Effective geometry
# ----------------------------------------------------------------------

def test_effective_width_is_loaded_and_signed(lut):
    """
    The offset is signed and device-specific: the PDK gives the NFET
    wint = +10 nm and the PFET wint = -10 nm.
    """

    from conftest import WINT_NFET

    assert lut.W_eff == pytest.approx(lut.W - 2.0 * WINT_NFET)
    assert lut.dW == pytest.approx(2.0 * WINT_NFET)
    assert lut.nf == 1.0


def test_pfet_effective_width_offset_has_the_other_sign(
    synthetic_pfet_path,
):
    from conftest import WINT_PFET

    lut = MOSLUT.load(synthetic_pfet_path)

    assert lut.W_eff > lut.W
    assert lut.dW == pytest.approx(2.0 * WINT_PFET)


def test_densities_use_the_effective_width(lut):
    point = dict(
        L=lut.L[1],
        VSB=lut.VSB[1],
        VDS=lut.VDS[2],
        VGS=lut.VGS[25],
    )

    current = lut.lookup("id", **point)

    assert lut.lookup("id_w", **point) == pytest.approx(
        current / lut.W_eff,
        rel=1e-12, abs=0,
    )

    # And that is measurably different from the drawn-width answer.
    assert lut.lookup("id_w", **point) != pytest.approx(
        current / lut.W,
        rel=1e-6,
    )


def test_lookup_by_gmid_densities_use_the_effective_width(lut):
    op = lut.lookup_by_gmid(12.0, L=lut.L[1], VDS=lut.VDS[2])

    assert op["id_w"] == pytest.approx(
        op["id"] / lut.W_eff,
        rel=1e-12, abs=0,
    )
    assert op["gm_w"] == pytest.approx(
        op["gm"] / lut.W_eff,
        rel=1e-12, abs=0,
    )
    assert op["cgg_w"] == pytest.approx(
        op["cgg"] / lut.W_eff,
        rel=1e-12, abs=0,
    )


def test_size_reports_drawn_and_effective_widths(lut):
    ID = 50e-6

    sized = lut.size(
        ID=ID,
        gm_id=12.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    # The current density solves for the effective width...
    assert sized["W_eff"] * sized["id_w"] == pytest.approx(
        ID,
        rel=1e-12, abs=0,
    )

    # ...and the drawn width is that plus the process offset.
    assert sized["W"] == pytest.approx(
        sized["W_eff"] + lut.dW,
        rel=1e-12, abs=0,
    )

    assert sized["W_char_eff"] == pytest.approx(lut.W_eff)


def test_scale_to_width_uses_the_effective_ratio(lut):
    sized = lut.size(
        ID=50e-6,
        gm_id=12.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    assert scale_to_width(sized, "cgg") == pytest.approx(
        sized["cgg_w"] * sized["W_eff"],
        rel=1e-12, abs=0,
    )

    assert scale_to_width(sized, "cgg") == pytest.approx(
        sized["cgg"] * sized["W_eff"] / lut.W_eff,
        rel=1e-12, abs=0,
    )


def test_width_scaling_refuses_the_length_scaled_term(lut):
    sized = lut.size(
        ID=50e-6,
        gm_id=12.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    with pytest.raises(ValueError, match="scales with the device LENGTH"):
        scale_to_width({**sized, "cgbo": 1e-20}, "cgbo")


def test_length_geometry_is_indexed_by_the_l_axis(lut):
    from conftest import CGBO_PER_L

    assert lut.L_eff is not None
    assert lut.L_eff.shape == lut.L.shape

    assert lut.CGBO_L.shape == lut.L.shape
    assert np.allclose(lut.CGBO_L / lut.L_eff, CGBO_PER_L, rtol=1e-9)


# ----------------------------------------------------------------------
# Regressions from the review
# ----------------------------------------------------------------------

def test_totals_travel_with_the_gmid_result(extended_lut):
    """
    Everything available_quantities advertises must be present in a
    lookup_by_gmid result, or a plot that reads op[quantity] crashes.
    """

    op = extended_lut.lookup_by_gmid(
        12.0,
        L=extended_lut.L[1],
        VDS=extended_lut.VDS[2],
    )

    # Every advertised quantity, derived ones included: "ro" was
    # advertised for a long time without being returned here.
    for quantity in extended_lut.available_quantities:
        assert quantity in op, quantity

    # And every one of them is reachable through lookup() as well.
    point = dict(
        L=extended_lut.L[1],
        VSB=extended_lut.VSB[1],
        VDS=extended_lut.VDS[2],
        VGS=extended_lut.VGS[25],
    )

    for quantity in extended_lut.available_quantities:
        value = extended_lut.lookup(quantity, **point)

        assert np.isfinite(value), quantity

    assert op["cgd_tot"] == pytest.approx(
        abs(op["cgd"]) + abs(op["cgdo"]),
        rel=1e-12, abs=0,
    )


def test_transit_frequency_with_overlap_is_below_the_intrinsic_estimate(
    extended_lut,
):
    op = extended_lut.lookup_by_gmid(
        12.0,
        L=extended_lut.L[1],
        VDS=extended_lut.VDS[2],
    )

    assert op["cgg_tot"] > op["cgg"]
    assert op["ft"] < op["ft_est"]

    assert op["ft"] == pytest.approx(
        op["gm"] / (2.0 * np.pi * op["cgg_tot"]),
        rel=1e-12, abs=0,
    )


def test_plotting_every_advertised_quantity_does_not_crash(extended_lut):
    import matplotlib

    matplotlib.use("Agg")

    import matplotlib.pyplot as plt

    from moslut.plotting import plot_vs_gmid

    for quantity in extended_lut.available_quantities:
        fig, _ = plot_vs_gmid(
            extended_lut,
            quantity,
            L_values=[extended_lut.L[1]],
            VDS=extended_lut.VDS[2],
            points=5,
        )

        plt.close(fig)


def test_kit_overlap_is_not_counted_twice_on_an_extended_database(
    extended_nfet_path, extended_pfet_path,
):
    from moslut.design import DesignKit

    without = DesignKit(
        nmos=MOSLUT.load(extended_nfet_path),
        pmos=MOSLUT.load(extended_pfet_path),
        VDD=3.3,
    )

    with_kit_value = DesignKit(
        nmos=MOSLUT.load(extended_nfet_path),
        pmos=MOSLUT.load(extended_pfet_path),
        VDD=3.3,
        cgdo_n=1.9e-10,
        cgdo_p=1.9e-10,
    )

    def stage(kit):
        return common_source(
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

    a = stage(without)
    b = stage(with_kit_value)

    assert b["C_in"] == pytest.approx(a["C_in"], rel=1e-12, abs=0)
    assert any("ignored" in w for w in b["warnings"])


def test_mirror_output_device_ratios_belong_to_its_own_bias(extended_kit):
    from moslut.blocks import current_mirror

    lut = extended_kit.nmos

    mirror = current_mirror(
        extended_kit,
        device="n",
        ID_in=20e-6,
        gm_id=10.0,
        L=lut.L[1],
        ratio=2.0,
        VDS_out=lut.VDS[-1],
    )

    m2 = mirror["devices"]["M2"]

    assert m2["gm_gds"] == pytest.approx(m2["gm"] / m2["gds"], rel=1e-12, abs=0)
    assert m2["vstar"] == pytest.approx(2.0 * m2["ID"] / m2["gm"], rel=1e-12, abs=0)
    assert m2["id_w"] == pytest.approx(m2["ID"] / m2["W_eff"], rel=1e-12, abs=0)


def test_ota_input_pair_defaults_to_the_tail_body_bias(extended_kit):
    from moslut.blocks import ota_5t

    common = dict(
        input_device="n",
        ID_tail=20e-6,
        CL=2e-12,
        gm_id_in=15.0,
        L_in=extended_kit.nmos.L[1],
        gm_id_load=10.0,
        L_load=extended_kit.pmos.L[1],
        gm_id_tail=10.0,
        L_tail=extended_kit.nmos.L[2],
        V_tail=0.30,
    )

    default = ota_5t(extended_kit, **common)
    own_well = ota_5t(extended_kit, VSB_in=0.0, **common)

    # The default pair sees V_tail of body bias and says so.
    assert default["devices"]["M1"]["VSB"] == pytest.approx(0.30)
    assert any("equals V_tail" in a for a in default["assumptions"])

    # Body effect raises the threshold, so VGS and the input common
    # mode both rise.
    assert default["devices"]["M1"]["VGS"] > own_well["devices"]["M1"]["VGS"]
    assert default["V_icm"] > own_well["V_icm"]


def test_follower_overrides_a_contradictory_body_bias(extended_kit):
    from moslut.blocks import source_follower

    lut = extended_kit.nmos

    stage = source_follower(
        extended_kit,
        device="n",
        ID=50e-6,
        gm_id=12.0,
        L=lut.L[1],
        VDS=lut.VDS[3],
        CL=1e-12,
        VSB=0.4,
        bulk_to_source=True,
    )

    assert stage["devices"]["M1"]["VSB"] == 0.0
    assert any("re-sized at VSB=0" in w for w in stage["warnings"])

    # The tied bulk takes the body bias away, but the source stays at the
    # level that was asked for, with the input and the drain above it.
    M1 = stage["devices"]["M1"]
    assert stage["V_out_dc"] == pytest.approx(0.4)
    assert stage["V_in_dc"] == pytest.approx(0.4 + M1["VGS"])
    assert stage["V_drain"] == pytest.approx(0.4 + lut.VDS[3])


def test_validity_uses_the_model_saturation_voltage_when_present(
    extended_lut, lut,
):
    # The criteria are recorded when the mask is first computed.
    assert extended_lut.valid is not None
    assert lut.valid is not None

    assert extended_lut.valid_criteria["saturation_from"] == "vdsat"
    assert lut.valid_criteria["saturation_from"] == "vov"
