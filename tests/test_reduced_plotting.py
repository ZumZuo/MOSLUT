"""
Plotting on tables that carry less than the extended fixture.

The minimal tables carry only ID, GM and GDS, and the totals tables
carry gmb, vth and the six stored totals with no intrinsic matrix. All
of them are built from the same analytic law and on the same grid as
the extended fixture, so where a plot draws something both tables can
give we expect the same numbers, and where it asks for something the
table lacks we expect a MissingQuantity that names the array and the
table, raised before a figure is made.
"""

import matplotlib

matplotlib.use("Agg")

import matplotlib.axes
import matplotlib.pyplot as plt
import numpy as np
import pytest

from moslut import MissingQuantity, compare, database, plotting, search
from moslut.design import DesignKit
from moslut.lut import MOSLUT
from moslut.plotting import (
    evaluate_expression,
    plot_body_bias,
    plot_device_comparison,
    plot_design_table,
    plot_gmid_length_map,
    plot_panels,
    plot_pareto,
    plot_quantities,
    plot_table_contour,
    plot_vs_gmid,
    plot_vs_length,
    plot_vs_vds,
    plot_vs_vgs,
)

from conftest import MINIMAL_ARRAYS, reduced_arrays, write_reduced_lut


NFET = "synthetic_nfet (typical)"
PFET = "synthetic_pfet (typical)"

# What every one of these tables can give, as names and as expressions.
FROM_ID_GM_GDS = (
    "gm_gds", "id_w", "ro", "vstar", "gds_id", "gm_w", "VGS", "gm", "id",
    "=2*id/gm",
)


@pytest.fixture(autouse=True)
def no_figures_left():
    plt.close("all")
    yield
    plt.close("all")


@pytest.fixture
def surfaces(monkeypatch):
    """The surfaces plot_gmid_length_map() hands to contourf()."""

    seen = []
    original = matplotlib.axes.Axes.contourf

    def spy(self, *args, **kwargs):
        seen.append(np.array(args[2], dtype=float))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(matplotlib.axes.Axes, "contourf", spy)

    return seen


def drawn(fig):
    """The y data of every line in a figure, axis by axis."""

    return [
        np.asarray(line.get_ydata(), dtype=float)
        for ax in fig.axes
        for line in ax.get_lines()
    ]


def labels(fig):
    return [(ax.get_xlabel(), ax.get_ylabel()) for ax in fig.axes]


def assert_same_figure(reduced, full, *, rtol=None):
    """
    Two figures that draw the same lines under the same labels. With
    no rtol the data has to be identical.
    """

    ours, theirs = drawn(reduced), drawn(full)

    assert ours and len(ours) == len(theirs)
    assert labels(reduced) == labels(full)
    assert any(np.isfinite(line).any() for line in ours)

    for one, other in zip(ours, theirs):
        if rtol is None:
            np.testing.assert_array_equal(one, other)
        else:
            np.testing.assert_allclose(one, other, rtol=rtol, atol=0.0)

    plt.close(reduced)
    plt.close(full)


def refused(call, *args, **kwargs):
    """The MissingQuantity a plot raises, checked to leave no figure."""

    assert plt.get_fignums() == []

    with pytest.raises(MissingQuantity) as caught:
        call(*args, **kwargs)

    assert plt.get_fignums() == []

    return caught.value


def sweeps(lut):
    """Each sweep entry point with arguments that suit the fixtures."""

    lengths = list(lut.L[:3])
    VDS = lut.VDS[2]

    return {
        "vs_gmid": (plot_vs_gmid, dict(L_values=lengths, VDS=VDS, points=30)),
        "vs_vgs": (
            plot_vs_vgs, dict(L_values=lengths, VDS=VDS, VSB=lut.VSB[1]),
        ),
        "vs_vsb": (
            plot_body_bias, dict(gm_id=12.0, L_values=lengths, VDS=VDS),
        ),
        "vs_vds": (plot_vs_vds, dict(gm_id=12.0, L_values=lengths)),
        "vs_length": (
            plot_vs_length, dict(gm_id=12.0, VDS=VDS, points=30),
        ),
    }


# ----------------------------------------------------------------------
# What a minimal table can give is drawn as the extended table draws it
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "sweep", ["vs_gmid", "vs_vgs", "vs_vsb", "vs_vds", "vs_length"],
)
def test_sweep_plots_on_a_minimal_table_match_the_extended_one(
    minimal_lut, extended_lut, sweep,
):
    call, arguments = sweeps(minimal_lut)[sweep]

    for quantity in FROM_ID_GM_GDS:
        assert_same_figure(
            call(minimal_lut, quantity, **arguments)[0],
            call(extended_lut, quantity, **arguments)[0],
        )


def test_plot_quantities_on_a_minimal_table_matches_the_extended_one(
    minimal_lut, extended_lut,
):
    for layout, quantities in (
        ("overlaid", ["gm_gds", "vstar"]),
        ("stacked", ["gm_gds", "gm_id", "vstar"]),
    ):
        figures = [
            plot_quantities(
                lut,
                quantities,
                layout=layout,
                L_values=[lut.L[1]],
                VDS=lut.VDS[2],
                points=30,
            )[0]
            for lut in (minimal_lut, extended_lut)
        ]

        assert_same_figure(*figures)


def test_plot_panels_on_a_minimal_table_matches_the_extended_one(
    minimal_lut, extended_lut,
):
    """
    A parametric x quantity, a panel that holds a current density and
    solves the gate, and an expression, all on one figure.
    """

    def figure(lut):
        return plot_panels(
            lut,
            [
                {"quantities": ["gm_gds"], "x_quantity": "vstar"},
                {
                    "quantities": ["VGS"],
                    "sweep": {
                        "kind": "vs_length",
                        "density": (1e-5, None),
                        "L_values": None,
                    },
                },
                {"quantities": ["=gm/gds"], "x_quantity": "id_w"},
            ],
            L_values=list(lut.L[:2]),
            VDS=lut.VDS[2],
            points=30,
        )[0]

    assert_same_figure(figure(minimal_lut), figure(extended_lut))


def test_map_on_a_minimal_table_matches_the_extended_one(
    minimal_lut, extended_lut, surfaces,
):
    """The map also reads an expression now, in SI as the sweeps do."""

    for quantity in ("gm_gds", "id_w", "=2*id/gm"):
        for lut in (minimal_lut, extended_lut):
            fig, ax = plot_gmid_length_map(
                lut, quantity, VDS=lut.VDS[2], points=12,
            )

            plt.close(fig)

        ours, theirs = surfaces[-2:]

        assert np.isfinite(ours).any()
        np.testing.assert_array_equal(ours, theirs)

    # 2 ID / gm is V*, which the map draws in mV where the expression
    # stays in V.
    plt.close(plot_gmid_length_map(
        minimal_lut, "vstar", VDS=minimal_lut.VDS[2], points=12,
    )[0])

    np.testing.assert_allclose(
        surfaces[-1], 1e3 * surfaces[-2], rtol=1e-15, atol=0.0,
    )


def test_device_comparison_on_a_minimal_kit_matches_the_extended_one(
    minimal_kit, extended_kit,
):
    L, VDS = minimal_kit.nmos.L[1], minimal_kit.nmos.VDS[2]

    for quantity in ("gm_gds", "id_w", "VGS"):
        assert_same_figure(
            plot_device_comparison(
                minimal_kit, quantity, L=L, VDS=VDS, points=30,
                show_ratio=True,
            )[0],
            plot_device_comparison(
                extended_kit, quantity, L=L, VDS=VDS, points=30,
                show_ratio=True,
            )[0],
        )


def test_use_valid_works_on_a_table_with_no_saturation_voltage(
    minimal_lut, minimal_kit, surfaces,
):
    """
    With neither vdsat nor vov the validity mask takes V* as the
    saturation boundary, and the plots that restrict their solve to it
    draw what lookup_by_gmid() gives under the same mask.
    """

    L, VDS = minimal_lut.L[1], minimal_lut.VDS[2]

    fig, ax = plot_vs_gmid(
        minimal_lut, "gm_gds", L_values=[L], VDS=VDS, points=30,
        use_valid=True,
    )

    assert minimal_lut.valid_criteria["saturation_from"] == "vstar"

    (line,) = ax.get_lines()
    gm_id, y = line.get_xdata(), line.get_ydata()

    assert len(gm_id) > 0

    for value, shown in zip(gm_id, y):
        op = minimal_lut.lookup_by_gmid(value, L=L, VDS=VDS, use_valid=True)
        assert shown == op["gm_gds"]

    plt.close(fig)

    plt.close(plot_gmid_length_map(
        minimal_lut, "gm_gds", VDS=VDS, points=12, use_valid=True,
    )[0])

    assert np.isfinite(surfaces[-1]).any()

    fig, _ = plot_device_comparison(
        minimal_kit, "gm_gds", L=L, VDS=VDS, points=30, use_valid=True,
    )

    assert all(np.isfinite(line).any() for line in drawn(fig))


# ----------------------------------------------------------------------
# What a table lacks is refused, naming the array and the table
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "sweep, quantity, message",
    [
        ("vs_gmid", "cgg", f"The {NFET} table does not carry cgg."),
        ("vs_vgs", "vth", f"The {NFET} table does not carry vth."),
        (
            "vs_vsb", "gmb_gm",
            f"gmb_gm needs gmb, which the {NFET} table does not carry.",
        ),
        (
            "vs_vds", "ft",
            f"ft needs cgg, cgso and cgdo, which the {NFET} table does "
            f"not carry. A table can store CGG_TOT itself, or the parts "
            f"cgg, cgso and cgdo that make it up.",
        ),
        (
            "vs_length", "cgg_w",
            f"cgg_w needs cgg, which the {NFET} table does not carry.",
        ),
    ],
)
def test_sweep_plots_refuse_what_a_minimal_table_lacks(
    minimal_lut, sweep, quantity, message,
):
    call, arguments = sweeps(minimal_lut)[sweep]

    error = refused(call, minimal_lut, quantity, **arguments)

    assert str(error) == message
    assert error.quantity == quantity
    assert error.table == NFET


@pytest.mark.parametrize(
    "expression, missing",
    [("=gm/cgd", "cgd"), ("=VGS - VTH", "vth"), ("=gm/(2*3.14159*cgg)", "cgg")],
)
def test_an_expression_is_refused_for_the_name_inside_it(
    minimal_lut, expression, missing,
):
    """
    The names inside an expression match case-insensitively, so VTH is
    the table's vth, and VGS is the bias rather than a table array.
    """

    error = refused(
        plot_vs_gmid,
        minimal_lut,
        expression,
        L_values=[minimal_lut.L[1]],
        VDS=minimal_lut.VDS[2],
    )

    assert str(error) == (
        f"The expression {expression[1:].strip()} needs {missing}, which "
        f"the {NFET} table does not carry."
    )
    # The expression is what was asked for, as in the calculator.
    assert error.quantity == expression[1:].strip()
    assert error.missing == (missing,)


def test_one_absent_quantity_refuses_the_whole_panel(minimal_lut):
    error = refused(
        plot_quantities,
        minimal_lut,
        ["gm_gds", "cgd_tot"],
        L_values=[minimal_lut.L[1]],
        VDS=minimal_lut.VDS[2],
    )

    assert error.quantity == "cgd_tot"
    assert error.missing == ("cgd", "cgdo")


def test_an_absent_x_quantity_is_refused(minimal_lut):
    VDS = minimal_lut.VDS[2]

    error = refused(
        plot_panels,
        minimal_lut,
        ["gm_gds"],
        L_values=[minimal_lut.L[1]],
        VDS=VDS,
        x_quantity="vth",
    )

    assert str(error) == f"The {NFET} table does not carry vth."

    # A panel's own x quantity is checked as well, and it is the panel
    # that fails rather than the figure's x quantity, which is present.
    error = refused(
        plot_panels,
        minimal_lut,
        [
            {"quantities": ["gm_gds"]},
            {"quantities": ["gm_gds"], "x_quantity": "=VGS - vth"},
        ],
        L_values=[minimal_lut.L[1]],
        VDS=VDS,
        x_quantity="vstar",
    )

    assert error.quantity == "VGS - vth"
    assert error.missing == ("vth",)


def test_the_bias_and_the_size_are_never_refused(minimal_lut, extended_lut):
    """
    VGS, VDS, VSB and L are what the sweep holds, and ID, W and W_eff
    describe the device, so no table has to carry them.
    """

    def figure(lut):
        return plot_panels(
            lut,
            [
                {"quantities": ["VGS", "VDS", "VSB", "L"]},
                {"quantities": ["ID", "W"], "x_quantity": "=vgs"},
                {"quantities": ["W_eff", "=W/L"]},
            ],
            L_values=[lut.L[1]],
            VDS=lut.VDS[2],
            points=10,
        )[0]

    assert_same_figure(figure(minimal_lut), figure(extended_lut))


def test_the_map_refuses_what_a_minimal_table_lacks(minimal_lut):
    error = refused(
        plot_gmid_length_map, minimal_lut, "cgg", VDS=minimal_lut.VDS[2],
    )

    assert str(error) == f"The {NFET} table does not carry cgg."

    error = refused(
        plot_gmid_length_map, minimal_lut, "=gm/cgd", VDS=minimal_lut.VDS[2],
    )

    assert str(error) == (
        f"The expression gm/cgd needs cgd, which the {NFET} table does not "
        f"carry."
    )


def test_device_comparison_refuses_what_a_minimal_kit_lacks(minimal_kit):
    L, VDS = minimal_kit.nmos.L[1], minimal_kit.nmos.VDS[2]

    error = refused(
        plot_device_comparison, minimal_kit, "ft_est", L=L, VDS=VDS,
    )

    assert str(error) == (
        f"ft_est needs cgg, which the {NFET} table does not carry."
    )


def test_a_pair_is_refused_for_the_device_that_lacks_it(
    extended_lut, minimal_kit,
):
    """
    With an NFET that carries cgg and a PFET that doesn't, the message
    names the PFET's table.
    """

    pfet = minimal_kit.pmos
    L, VDS = extended_lut.L[1], extended_lut.VDS[2]

    error = refused(
        plot_panels,
        [("NFET", extended_lut), ("PFET", pfet)],
        ["gm_gds", "cgg"],
        L_values=[L],
        VDS=VDS,
    )

    assert str(error) == f"The {PFET} table does not carry cgg."
    assert error.table == PFET

    mixed = DesignKit(nmos=extended_lut, pmos=pfet, VDD=3.3)

    error = refused(plot_device_comparison, mixed, "cgg", L=L, VDS=VDS)

    assert str(error) == f"The {PFET} table does not carry cgg."

    # What both carry still draws.
    fig, _ = plot_device_comparison(mixed, "gm_gds", L=L, VDS=VDS, points=10)

    assert all(np.isfinite(line).any() for line in drawn(fig))


def test_a_full_table_refuses_a_total_it_cannot_assemble(extended_lut):
    """
    cgb_tot has no rule for assembling it from parts, so even the
    extended table refuses it, where it used to draw an empty trace.
    """

    error = refused(
        plot_vs_gmid,
        extended_lut,
        "cgb_tot",
        L_values=[extended_lut.L[1]],
        VDS=extended_lut.VDS[2],
    )

    assert str(error) == (
        f"The {NFET} table does not carry cgb_tot. A table can store "
        f"CGB_TOT itself."
    )


# ----------------------------------------------------------------------
# A totals table
# ----------------------------------------------------------------------

TOTALS = ("cgg_tot", "cgd_tot", "cgs_tot", "cdb_tot", "csb_tot", "ft")


def test_a_totals_table_draws_on_the_grid_what_the_extended_one_assembles(
    totals_lut, extended_lut,
):
    """
    On the grid the stored totals are the extended table's assembled
    ones to the last place or so, as the fixture adds the parts as NumPy
    arrays while lookup() adds them as plain floats, which Python 3.12
    and later round more carefully. gmb_gm and vth come from the same
    arrays in both, so they are equal exactly.
    """

    call, arguments = sweeps(totals_lut)["vs_vgs"]

    for quantity in TOTALS + ("=gm/cgd_tot",):
        assert_same_figure(
            call(totals_lut, quantity, **arguments)[0],
            call(extended_lut, quantity, **arguments)[0],
            rtol=1e-14,
        )

    for quantity in ("gmb_gm", "vth", "gmb"):
        assert_same_figure(
            call(totals_lut, quantity, **arguments)[0],
            call(extended_lut, quantity, **arguments)[0],
        )


@pytest.mark.parametrize("sweep", ["vs_gmid", "vs_vsb", "vs_length"])
def test_a_totals_table_draws_at_a_gm_id_what_the_extended_one_assembles(
    totals_lut, extended_lut, sweep,
):
    """
    Off the grid the totals table interpolates its stored total while
    the extended table interpolates each part and adds them, which
    agrees to a few units in the last place rather than exactly.
    """

    call, arguments = sweeps(totals_lut)[sweep]

    for quantity in TOTALS:
        assert_same_figure(
            call(totals_lut, quantity, **arguments)[0],
            call(extended_lut, quantity, **arguments)[0],
            rtol=1e-14,
        )

    for quantity in ("gmb_gm", "vth"):
        assert_same_figure(
            call(totals_lut, quantity, **arguments)[0],
            call(extended_lut, quantity, **arguments)[0],
        )


def test_a_totals_kit_compares_and_maps_like_the_extended_one(
    totals_kit, extended_kit, surfaces,
):
    L, VDS = totals_kit.nmos.L[1], totals_kit.nmos.VDS[2]

    for quantity in ("cgd_tot", "ft"):
        assert_same_figure(
            plot_device_comparison(
                totals_kit, quantity, L=L, VDS=VDS, points=30,
            )[0],
            plot_device_comparison(
                extended_kit, quantity, L=L, VDS=VDS, points=30,
            )[0],
            rtol=1e-14,
        )

        for kit in (totals_kit, extended_kit):
            plt.close(plot_gmid_length_map(
                kit.nmos, quantity, VDS=VDS, points=12,
            )[0])

        ours, theirs = surfaces[-2:]

        assert np.isfinite(ours).any()
        np.testing.assert_allclose(ours, theirs, rtol=1e-14, atol=0.0)


def test_a_totals_table_draws_cgb_tot_as_the_magnitude_of_cgb(
    totals_lut, extended_lut,
):
    call, arguments = sweeps(totals_lut)["vs_vgs"]

    fig, ax = call(totals_lut, "cgb_tot", **arguments)

    assert ax.get_ylabel().startswith("$C_{gb,tot}$ [")

    full, _ = call(extended_lut, "cgb", **arguments)

    for ours, theirs in zip(drawn(fig), drawn(full)):
        np.testing.assert_array_equal(ours, np.abs(theirs))


@pytest.mark.parametrize("quantity", ["cgg", "cgd", "ft_est", "cgg_w"])
def test_a_totals_table_refuses_the_intrinsic_matrix(totals_lut, quantity):
    call, arguments = sweeps(totals_lut)["vs_gmid"]

    error = refused(call, totals_lut, quantity, **arguments)

    assert error.missing in (("cgg",), ("cgd",))
    assert error.table == NFET


# ----------------------------------------------------------------------
# A missing array that slips past the check still surfaces
# ----------------------------------------------------------------------

def test_reading_a_point_lets_a_missing_quantity_through(minimal_lut):
    op = minimal_lut.lookup_by_gmid(
        12.0, L=minimal_lut.L[1], VDS=minimal_lut.VDS[2],
    )

    with pytest.raises(MissingQuantity, match="does not carry cgg"):
        plotting._reading(op, "cgg")

    with pytest.raises(MissingQuantity, match="does not carry cgd"):
        evaluate_expression("=gm/cgd", op)

    with pytest.raises(MissingQuantity, match="does not carry vth"):
        evaluate_expression("=VGS - VTH", op)

    # A plain dict has no table to ask, and a name no table could carry
    # is not a missing array, so both still read as NaN.
    assert np.isnan(evaluate_expression("=gm/cgd", dict(op)))
    assert np.isnan(evaluate_expression("=gm/nothing", op))
    assert np.isnan(plotting._reading(op, "nothing"))

    assert evaluate_expression("=2*ID/GM", op) == pytest.approx(op["vstar"])


@pytest.mark.parametrize("kind", ["vs_gmid", "vs_vgs", "vs_length"])
def test_the_sweep_lets_a_missing_quantity_through(minimal_lut, kind):
    """
    Called below the check, on the gm/ID path, on the fixed-gate path
    and through walk(), a missing array still raises rather than
    becoming an empty trace.
    """

    with pytest.raises(MissingQuantity, match="does not carry cgg"):
        plotting._sweep_curves(
            minimal_lut,
            ["gm_gds", "cgg"],
            kind=kind,
            L_values=[minimal_lut.L[1]],
            VDS=minimal_lut.VDS[2],
            VSB=0.0,
            gm_id=12.0,
            gm_id_min=5.0,
            gm_id_max=25.0,
            points=10,
            VSB_values=None,
            show_grid_points=False,
            use_valid=False,
        )


def test_a_missing_quantity_from_the_solve_is_not_a_hole(
    minimal_lut, monkeypatch,
):
    """
    The map leaves a hole and the sweeps drop a sample where the solve
    raises a ValueError, which a MissingQuantity is too, so we make the
    table raise one and check that it is not swallowed.
    """

    def lacking(*args, **kwargs):
        raise MissingQuantity("gmb", table=minimal_lut.label)

    monkeypatch.setattr(minimal_lut, "lookup_by_gmid", lacking)

    with pytest.raises(MissingQuantity, match="does not carry gmb"):
        plot_gmid_length_map(minimal_lut, "gm_gds", VDS=minimal_lut.VDS[2])

    for sweep in ("vs_gmid", "vs_length"):
        call, arguments = sweeps(minimal_lut)[sweep]

        with pytest.raises(MissingQuantity, match="does not carry gmb"):
            call(minimal_lut, "gm_gds", **arguments)


# ----------------------------------------------------------------------
# Labels
# ----------------------------------------------------------------------

def test_every_quantity_a_table_can_give_has_a_symbol_and_a_unit():
    names = (
        set(database.BY_KEY)
        | set(MOSLUT.DERIVED)
        | set(MOSLUT.TOTALS)
        | {"ft"}
    )

    # These two are ratios of like quantities and have no unit.
    ratios = {"gm_gds", "gmb_gm"}

    for name in sorted(names):
        assert name in plotting._SYMBOLS, name
        assert (plotting._unit_group(name) == ("bare", "")) == (
            name in ratios
        ), name


def test_the_noise_densities_are_labelled_in_si(tmp_path):
    """
    A prefix on A^2/Hz would read as the square of the prefixed unit,
    so the noise densities keep SI and the axis carries the power of
    ten. We write a table with STH and SFL on top of the minimal three
    and check that they draw as stored.
    """

    path = write_reduced_lut(tmp_path / "minimal.npz", keep=MINIMAL_ARRAYS)
    base = MOSLUT.load(path)

    arrays = reduced_arrays(L=base.L, VSB=base.VSB, VDS=base.VDS, VGS=base.VGS)
    kT = 1.380649e-23 * 300.0

    # A long-channel thermal density and a made-up flicker one, as only
    # the shape of the numbers matters here.
    arrays["STH"] = 8.0 / 3.0 * kT * arrays["GM"]
    arrays["SFL"] = 1e-3 * arrays["ID"] ** 2

    database.write(
        tmp_path / "noise.npz",
        axes={"L": base.L, "VSB": base.VSB, "VDS": base.VDS, "VGS": base.VGS},
        arrays={
            name: arrays[name] for name in MINIMAL_ARRAYS + ("STH", "SFL")
        },
        meta={
            "device_type": "nfet",
            "model": "synthetic_nfet",
            "corner": "typical",
            "W": base.W,
            "W_eff": base.W_eff,
        },
        dtype="float64",
    )

    lut = MOSLUT.load(tmp_path / "noise.npz")

    assert plotting._quantity_label("sth") == "$S_{th}$ [A$^2$/Hz]"
    assert plotting._quantity_label("sfl") == "$S_{fl}$ [A$^2$/Hz]"

    fig, ax = plot_vs_vgs(
        lut, "sth", L_values=[lut.L[1]], VDS=lut.VDS[2], VSB=lut.VSB[1],
    )

    (line,) = ax.get_lines()

    assert ax.get_ylabel() == "$S_{th}$ [A$^2$/Hz]"
    np.testing.assert_array_equal(
        line.get_ydata(), arrays["STH"][1, 1, 2, :],
    )

    # Both densities share one axis, as they are read in one unit.
    fig, axes = plot_quantities(
        lut, ["sth", "sfl"], kind="vs_vgs", L_values=[lut.L[1]],
        VDS=lut.VDS[2],
    )

    assert len(fig.axes) == 1
    assert len(axes[0].get_lines()) == 2


# ----------------------------------------------------------------------
# A key no row of a search reports, and a name that is no quantity
# ----------------------------------------------------------------------

def no_figure(call, *args, error=ValueError, **kwargs):
    """The error a plot raises, checked to leave no figure open."""

    assert plt.get_fignums() == []

    with pytest.raises(error) as caught:
        call(*args, **kwargs)

    assert plt.get_fignums() == []

    return caught.value


def test_the_search_plots_refuse_a_key_no_row_reports(minimal_kit):
    """
    matched_current() leaves ft_ratio out on the minimal kit, so no row
    of the sweep reports it. The grid and the three plots of a sweep
    say so, with the row's own reason, rather than draw an empty curve
    or a blank contour, and they leave no figure open.
    """

    lengths = list(minimal_kit.nmos.L[1:3])
    table = search.sweep_design(
        lambda gm_id, L: compare.matched_current(
            minimal_kit, ID=50e-6, gm_id=gm_id, L=L, VDS=1.2,
        ),
        variables={"gm_id": np.linspace(8.0, 16.0, 3), "L": lengths},
    )

    reason = (
        "cgg_ratio and ft_ratio are left out, as the synthetic_nfet "
        "(typical) and synthetic_pfet (typical) tables carry neither cgg "
        "nor cgg_tot."
    )

    for read in (lambda: table.grid("ft_ratio", x="gm_id", y="L"),
                 lambda: table.column("ft_ratio")):
        with pytest.raises(ValueError) as caught:
            read()

        assert str(caught.value) == f"No row reports ft_ratio. {reason}"

    # A key that the rows report reads as it always has.
    assert np.isfinite(table.column("W_ratio")).all()

    for call, kwargs in (
        (plot_design_table, dict(x="gm_id", y="ft_ratio", curves="L")),
        (plot_design_table, dict(x="ft_ratio", y="W_ratio")),
        (plot_table_contour, dict(x="gm_id", y="L", z="ft_ratio")),
    ):
        error = no_figure(call, table, **kwargs)

        assert str(error) == f"No row reports ft_ratio. {reason}"

    error = no_figure(plot_pareto, table, x="W_ratio", y="ft_ratio")

    assert str(error) == (
        f"No row reports ft_ratio, so there is no front on it. {reason}"
    )

    error = no_figure(plot_design_table, table, x="gm_id", y="W_ratio",
                      curves="nosuch")

    assert str(error).startswith("'nosuch' is not a swept variable.")

    # What the rows do report still draws.
    fig, ax = plot_design_table(table, x="gm_id", y="W_ratio", curves="L")

    assert len(ax.get_lines()) == 2


def test_a_panel_that_fails_after_the_figure_is_made_closes_it(minimal_lut):
    error = no_figure(
        plot_panels,
        minimal_lut,
        ["gm_gds"],
        L_values=[minimal_lut.L[1]],
        VDS=minimal_lut.VDS[2],
        points=10,
        x_quantity="vstar",
        x_range=(1e3, 2e3),
    )

    assert str(error) == "Nothing falls inside that x range."


@pytest.mark.parametrize("name", ["ID", "W", "W_eff", "=gm/W"])
def test_the_map_refuses_the_size_of_a_device(extended_lut, name):
    """
    The map reads each point at the table's characterisation width, so
    there is no current or width of a device to show, and it says so
    rather than raise a KeyError.
    """

    error = no_figure(plot_gmid_length_map, extended_lut, name,
                      VDS=extended_lut.VDS[2], points=5)

    used = "W" if name.startswith("=") else name

    assert str(error) == (
        f"The map reads the table at its characterisation width, so it "
        f"has no {used}. Map id or id_w in its place."
    )


@pytest.mark.parametrize(
    "quantity, message",
    [
        ("Gmb", "'Gmb' is not a quantity. Did you mean 'gmb'?"),
        ("CGG", "'CGG' is not a quantity. Did you mean 'cgg'?"),
        ("vgs", "'vgs' is not a quantity. Did you mean 'VGS'?"),
        ("cgdd", "'cgdd' is not a quantity."),
        ("=gm/cgdd", "'cgdd' in 'gm/cgdd' is not a quantity."),
    ],
)
def test_a_name_that_is_no_quantity_is_refused_alike(
    extended_lut, extended_kit, quantity, message,
):
    """
    A name in the wrong case or one that is no quantity at all used to
    draw an empty trace on the gm/ID sweep, raise KeyError on the map
    and a ValueError in the comparison. Every plot now says what the
    interface says.
    """

    L, VDS = extended_lut.L[1], extended_lut.VDS[2]

    for call, args, kwargs in (
        (plot_vs_gmid, (extended_lut,), dict(L_values=[L], VDS=VDS)),
        (plot_vs_vgs, (extended_lut,), dict(L_values=[L], VDS=VDS)),
        (plot_gmid_length_map, (extended_lut,), dict(VDS=VDS, points=5)),
        (plot_device_comparison, (extended_kit,), dict(L=L, VDS=VDS)),
    ):
        error = no_figure(call, *args, quantity, **kwargs)

        assert str(error) == message
        assert not isinstance(error, MissingQuantity)


def test_an_expression_names_every_array_it_lacks(minimal_lut):
    error = refused(
        plot_vs_gmid, minimal_lut, "=gmb/cgg",
        L_values=[minimal_lut.L[1]], VDS=minimal_lut.VDS[2],
    )

    assert str(error) == (
        f"The expression gmb/cgg needs cgg and gmb, which the {NFET} table "
        f"does not carry."
    )
    assert error.quantity == "gmb/cgg"
    assert error.missing == ("cgg", "gmb")


def test_device_comparison_draws_the_total_gate_capacitance_per_width(
    extended_kit, minimal_kit,
):
    L, VDS = extended_kit.nmos.L[1], extended_kit.nmos.VDS[2]

    fig, ax = plot_device_comparison(extended_kit, "cgg_tot_w", L=L,
                                     VDS=VDS, points=11)
    data = compare.compare_by_gmid(extended_kit, "cgg_tot_w", L=L, VDS=VDS,
                                   points=11)

    # Read per micron, in fF.
    assert ax.get_ylabel() == "$C_{gg,tot}/W$ [$\\mathrm{fF/\\mu m}$]"
    np.testing.assert_allclose(ax.get_lines()[0].get_ydata(),
                               data["nfet"] * 1e-6 * 1e15, rtol=1e-12)

    plt.close(fig)

    error = refused(plot_device_comparison, minimal_kit, "cgg_tot_w",
                    L=L, VDS=VDS)

    assert str(error) == (
        f"cgg_tot_w needs cgg, cgso and cgdo, which the {NFET} table does "
        f"not carry."
    )
