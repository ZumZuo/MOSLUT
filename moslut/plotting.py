import numpy as np
import matplotlib.pyplot as plt


def _quantity_label(quantity, lut=None):
    if quantity == "VGS":
        if lut is not None and lut.device_type == "pfet":
            return "$V_{SG}$ [V]"
        return "$V_{GS}$ [V]"

    labels = {
        "gm_id": "$g_m/I_D$ [1/V]",
        "gm_gds": "$g_m/g_{ds}$",
        "gds_id": "$g_{ds}/I_D$ [1/V]",
        "id_w": "$I_D/W$ [$\\mu$A/$\\mu$m]",
        "gm_w": "$g_m/W$ [mS/$\\mu$m]",
        "gds_w": "$g_{ds}/W$ [mS/$\\mu$m]",
        "ro": "$r_o$ [$k\\Omega$]",
        "vstar": "$V^*$ [V]",
        "vov": "$V_{ov}$ [V]",
        "cgg": "$C_{gg}$ [fF]",
        "cgg_w": "$C_{gg}/W$ [fF/$\\mu$m]",
        "gmb_gm": "$g_{mb}/g_m$",
        "ft_est": "$f_{T,est}$ [GHz]",
        "ft": "$f_T$ [GHz]",

        # Block- and search-level keys.
        "Av": "$A_v$ [V/V]",
        "Av_db": "$A_v$ [dB]",
        "Av_ideal_load": "$A_v$ [V/V]",
        "Gm": "$G_m$ [mS]",
        "GBW": "GBW [MHz]",
        "f_3db": "$f_{3dB}$ [MHz]",
        "f_p_mirror": "$f_{p,mirror}$ [MHz]",
        "f_p2": "$f_{p2}$ [MHz]",
        "SR": "SR [V/$\\mu$s]",
        "PM_est": "PM [deg]",
        "power": "$P$ [$\\mu$W]",
        "ID": "$I_D$ [$\\mu$A]",
        "ID_tail": "$I_{tail}$ [$\\mu$A]",
        "ID_branch": "$I_{branch}$ [$\\mu$A]",
        "Rout": "$R_{out}$ [$M\\Omega$]",
        "C_out": "$C_{out}$ [fF]",
        "C_in": "$C_{in}$ [fF]",
        "CL": "$C_L$ [fF]",
        "W": "$W$ [$\\mu$m]",
        "W_in": "$W_{in}$ [$\\mu$m]",
        "W_out": "$W_{out}$ [$\\mu$m]",
        "W_load": "$W_{load}$ [$\\mu$m]",
        "W_tail": "$W_{tail}$ [$\\mu$m]",
        "L": "$L$ [$\\mu$m]",
        "L_in": "$L_{in}$ [$\\mu$m]",
        "L_load": "$L_{load}$ [$\\mu$m]",
        "area": "area [$\\mu m^2$]",
        "sigma_offset": "$\\sigma_{OS}$ [mV]",
        "sigma_id_rel": "$\\sigma(I_D)/I_D$ [%]",
        "mirror_error": "mirror error [%]",
        "vn_in": "$v_{n,in}$ [nV/$\\sqrt{Hz}$]",
        "output_swing": "output swing [V]",
        "swing": "output swing [V]",
        "gm_id_in": "$g_m/I_D$ [1/V]",
    }

    return labels.get(quantity, quantity)


def _axis_label(key, lut=None):
    """
    Axis label for any LUT, block or search key.

    Falls back to the raw key so a user-defined metric still plots.
    """

    return _quantity_label(key, lut)


def _display_value(quantity, value):
    scales = {
        # A/m -> uA/um
        "id_w": 1.0,

        # S/m -> mS/um
        "gm_w": 1e-3,
        "gds_w": 1e-3,

        # ohm -> kohm
        "ro": 1e-3,

        # F -> fF
        "cgg": 1e15,

        # F/m -> fF/um
        "cgg_w": 1e9,

        # Hz -> GHz
        "ft": 1e-9,
        "ft_est": 1e-9,

        # Block- and search-level keys. Note ft_est stays in GHz while
        # the block bandwidths are in MHz: separate keys, no conflict.
        "Gm": 1e3,           # S -> mS
        "GBW": 1e-6,         # Hz -> MHz
        "f_3db": 1e-6,
        "f_p_mirror": 1e-6,
        "f_p2": 1e-6,
        "SR": 1e-6,          # V/s -> V/us
        "power": 1e6,        # W -> uW
        "ID": 1e6,           # A -> uA
        "ID_tail": 1e6,
        "ID_branch": 1e6,
        "Rout": 1e-6,        # ohm -> Mohm
        "C_out": 1e15,       # F -> fF
        "C_in": 1e15,
        "CL": 1e15,
        "W": 1e6,            # m -> um
        "W_in": 1e6,
        "W_out": 1e6,
        "W_load": 1e6,
        "W_tail": 1e6,
        "L": 1e6,
        "L_in": 1e6,
        "L_load": 1e6,
        "area": 1e12,        # m^2 -> um^2
        "sigma_offset": 1e3,  # V -> mV
        "sigma_id_rel": 1e2,  # -> %
        "mirror_error": 1e2,
        "vn_in": 1e9,        # V/rtHz -> nV/rtHz
    }

    return value * scales.get(quantity, 1.0)


def _op_value(op, quantity):
    if quantity == "VGS":
        return op["VGS"]

    return op[quantity]


def _gate_voltage_label(lut):
    if lut.device_type == "pfet":
        return "$V_{SG}$ [V]"

    return "$V_{GS}$ [V]"


def _body_bias_label(lut):
    if lut.device_type == "pfet":
        return "$V_{BS}$ [V]"

    return "$V_{SB}$ [V]"


def plot_vs_gmid(
    lut,
    quantity,
    *,
    L_values,
    VDS,
    VSB=0.0,
    gm_id_min=5.0,
    gm_id_max=25.0,
    points=200,
):
    """
    Plot a LUT quantity versus gm/ID for several channel lengths.

    Parameters
    ----------
    lut : MOSLUT
        Loaded MOS lookup table.

    quantity : str
        Quantity returned by lookup_by_gmid(), e.g.
        "gm_gds", "id_w", "VGS", "gds_id", "vstar".

    L_values : iterable
        Channel lengths in meters.

    VDS : float
        Drain-source voltage.

    VSB : float
        Source-body voltage.

    gm_id_min, gm_id_max : float
        gm/ID plotting range in 1/V.

    points : int
        Number of gm/ID samples.
    """

    gm_id_values = np.linspace(
        gm_id_min,
        gm_id_max,
        points,
    )

    fig, ax = plt.subplots()

    for L in L_values:

        x = []
        y = []

        for gm_id in gm_id_values:
            try:
                op = lut.lookup_by_gmid(
                    gm_id,
                    L=L,
                    VDS=VDS,
                    VSB=VSB,
                )

                value = _op_value(op, quantity)

                if np.isfinite(value):
                    x.append(gm_id)
                    y.append(_display_value(quantity, value))

            except ValueError:
                # gm/ID may not exist over the full requested range.
                continue

        ax.plot(
            x,
            y,
            label=f"L = {L * 1e6:.3f} um",
        )

    ax.set_xlabel("$g_m/I_D$ [1/V]")
    ax.set_ylabel(_quantity_label(quantity, lut))

    ax.grid(True)
    ax.legend()

    return fig, ax


def plot_vs_vgs(
    lut,
    quantity,
    *,
    L_values,
    VDS,
    VSB=0.0,
):
    """
    Plot a quantity versus VGS for several channel lengths
    at fixed VDS and VSB.
    """

    fig, ax = plt.subplots()

    for L in L_values:

        values = []

        for VGS in lut.VGS:
            try:
                value = lut.lookup(
                    quantity,
                    L=L,
                    VSB=VSB,
                    VDS=VDS,
                    VGS=VGS,
                )

                value = _display_value(
                    quantity,
                    value,
                )

            except (ValueError, ZeroDivisionError):
                value = np.nan

            values.append(value)

        values = np.asarray(values)

        ax.plot(
            lut.VGS,
            values,
            label=f"L = {L * 1e6:.3f} um",
        )

    ax.set_xlabel(
        _gate_voltage_label(lut)
    )

    ax.set_ylabel(
        _quantity_label(
            quantity,
            lut,
        )
    )

    ax.grid(True)
    ax.legend()

    return fig, ax


def plot_body_bias(
    lut,
    quantity,
    *,
    gm_id,
    L_values,
    VDS,
    VSB_values=None,
):
    """
    Plot a quantity versus VSB for several channel lengths
    at fixed gm/ID and VDS.
    """

    if VSB_values is None:
        VSB_values = np.linspace(
            lut.VSB[0],
            lut.VSB[-1],
            100,
        )

    fig, ax = plt.subplots()

    for L in L_values:

        x = []
        y = []

        for VSB in VSB_values:
            try:
                op = lut.lookup_by_gmid(
                    gm_id,
                    L=L,
                    VDS=VDS,
                    VSB=VSB,
                )

                value = _op_value(
                    op,
                    quantity,
                )

                if np.isfinite(value):
                    x.append(VSB)
                    y.append(
                        _display_value(
                            quantity,
                            value,
                        )
                    )

            except ValueError:
                continue

        ax.plot(
            x,
            y,
            label=f"L = {L * 1e6:.3f} um",
        )

    ax.set_xlabel(
        _body_bias_label(lut)
    )

    ax.set_ylabel(
        _quantity_label(
            quantity,
            lut,
        )
    )

    ax.grid(True)
    ax.legend()

    return fig, ax


def plot_vs_length(
    lut,
    quantity,
    *,
    gm_id,
    VDS,
    VSB=0.0,
    L_values=None,
    points=200,
    show_grid_points=True,
    use_valid=False,
):
    """
    Plot a LUT quantity versus channel length at fixed gm/ID.

    Parameters
    ----------
    lut : MOSLUT
        Loaded MOS lookup table.

    quantity : str
        Quantity returned by lookup_by_gmid(), e.g.
        "gm_gds", "id_w", "VGS", "ft_est".

    gm_id : float
        Target gm/ID in 1/V, held constant across the sweep.

    VDS, VSB : float
        Bias held constant across the sweep.

    L_values : iterable, optional
        Channel lengths in meters. Defaults to a geometric sweep
        across the LUT range, matching how the L axis was
        characterized.

    points : int
        Number of length samples when L_values is not given.

    show_grid_points : bool
        Overlay markers at the characterized lengths.

    use_valid : bool
        Restrict the gm/ID solve to points passing lut.valid.
    """

    if L_values is None:
        L_values = np.geomspace(
            lut.L[0],
            lut.L[-1],
            points,
        )

    def sweep(lengths):
        """Lengths and values where the gm/ID target is reachable."""

        got_x = []
        got_y = []

        for L in lengths:
            try:
                op = lut.lookup_by_gmid(
                    gm_id,
                    L=L,
                    VDS=VDS,
                    VSB=VSB,
                    use_valid=use_valid,
                )

            except ValueError:
                continue

            value = _op_value(op, quantity)

            if np.isfinite(value):
                got_x.append(L * 1e6)
                got_y.append(
                    _display_value(quantity, value)
                )

        return got_x, got_y

    x, y = sweep(L_values)

    fig, ax = plt.subplots()

    ax.plot(x, y)

    if show_grid_points:
        # Collected in parallel: skipping a length must not shift the
        # remaining values against the L axis.
        grid_x, grid_y = sweep(lut.L)

        ax.scatter(
            grid_x,
            grid_y,
        )

    ax.set_xlabel("$L$ [$\\mu$m]")
    ax.set_ylabel(_quantity_label(quantity, lut))
    ax.grid(True)

    return fig, ax

# ----------------------------------------------------------------------
# Design-space maps and comparisons
# ----------------------------------------------------------------------

def plot_gmid_length_map(
    lut,
    quantity,
    *,
    VDS,
    VSB=0.0,
    gm_id_min=5.0,
    gm_id_max=25.0,
    points=60,
    L_values=None,
    filled=True,
    levels=12,
    use_valid=False,
):
    """
    Contour a quantity over the gm/ID versus channel-length plane.

    This is the signature design-space view: it shows at a glance where
    in the (inversion level, length) plane a target gain, current
    density or speed actually lives.

    L_values defaults to the characterized lengths themselves, so the
    map shows measured points rather than interpolation artefacts. The
    length axis is drawn logarithmically because the L grid is
    geometric.
    """

    if L_values is None:
        L_values = lut.L

    gm_id_values = np.linspace(
        gm_id_min,
        gm_id_max,
        points,
    )

    surface = np.full(
        (len(L_values), len(gm_id_values)),
        np.nan,
    )

    for row, L in enumerate(L_values):
        for column, gm_id in enumerate(gm_id_values):
            try:
                op = lut.lookup_by_gmid(
                    gm_id,
                    L=L,
                    VDS=VDS,
                    VSB=VSB,
                    use_valid=use_valid,
                )

            except ValueError:
                # Unreachable here; nan leaves a visible hole, which
                # is itself the useful part of the map.
                continue

            value = _op_value(op, quantity)

            if np.isfinite(value):
                surface[row, column] = _display_value(
                    quantity,
                    value,
                )

    fig, ax = plt.subplots()

    X, Y = np.meshgrid(
        gm_id_values,
        np.asarray(L_values) * 1e6,
    )

    if filled:
        mesh = ax.contourf(X, Y, surface, levels=levels)

        ax.contour(
            X,
            Y,
            surface,
            levels=levels,
            colors="k",
            linewidths=0.4,
            alpha=0.4,
        )

        bar = fig.colorbar(mesh, ax=ax)
        bar.set_label(_quantity_label(quantity, lut))

    else:
        contours = ax.contour(X, Y, surface, levels=levels)
        ax.clabel(contours, inline=True, fontsize=8)

    ax.set_yscale("log")

    ax.set_xlabel("$g_m/I_D$ [1/V]")
    ax.set_ylabel("$L$ [$\\mu$m]")

    ax.set_title(
        f"{_quantity_label(quantity, lut)} "
        f"at $V_{{DS}}$ = {VDS:.2f} V"
    )

    return fig, ax


def plot_device_comparison(
    kit,
    quantity,
    *,
    L,
    VDS,
    VSB=0.0,
    gm_id_min=5.0,
    gm_id_max=25.0,
    points=200,
    show_ratio=False,
    use_valid=False,
):
    """
    Overlay the NFET and PFET curves for one quantity versus gm/ID.

    With show_ratio=True the NFET/PFET ratio is added on a twin axis,
    which is usually the number a designer is really after.
    """

    from .compare import compare_by_gmid

    data = compare_by_gmid(
        kit,
        quantity,
        L=L,
        VDS=VDS,
        VSB=VSB,
        gm_id_min=gm_id_min,
        gm_id_max=gm_id_max,
        points=points,
        use_valid=use_valid,
    )

    fig, ax = plt.subplots()

    for name, style in (("nfet", "-"), ("pfet", "--")):
        ax.plot(
            data["gm_id"],
            [
                _display_value(quantity, value)
                for value in data[name]
            ],
            style,
            label=name.upper(),
        )

    ax.set_xlabel("$g_m/I_D$ [1/V]")
    ax.set_ylabel(_quantity_label(quantity, kit.nmos))

    ax.grid(True)

    if show_ratio:
        twin = ax.twinx()

        twin.plot(
            data["gm_id"],
            data["ratio"],
            ":",
            color="tab:green",
            label="NFET/PFET",
        )

        twin.set_ylabel("NFET / PFET")

    ax.legend(loc="best")

    ax.set_title(
        f"$L$ = {L * 1e6:.3f} $\\mu$m, "
        f"$V_{{DS}}$ = {VDS:.2f} V"
    )

    return fig, ax


def plot_pareto(
    table,
    *,
    x,
    y,
    sense_x="min",
    sense_y="max",
    annotate=None,
):
    """
    Scatter every swept design and highlight the non-dominated front.

    Parameters
    ----------
    table : DesignTable
        Result of sweep_design() or optimize()["table"].

    x, y : str
        Result keys to plot against each other.

    annotate : str, optional
        A swept variable name; its value is written beside each front
        point.
    """

    from .search import pareto_front

    fig, ax = plt.subplots()

    all_x = [_display_value(x, value) for value in table.column(x)]
    all_y = [_display_value(y, value) for value in table.column(y)]

    ax.scatter(
        all_x,
        all_y,
        s=10,
        alpha=0.25,
        color="tab:gray",
        label="all designs",
    )

    front = pareto_front(
        table,
        {x: sense_x, y: sense_y},
    )

    front_x = [_display_value(x, value) for value in front.column(x)]
    front_y = [_display_value(y, value) for value in front.column(y)]

    ax.plot(
        front_x,
        front_y,
        "o-",
        color="tab:red",
        label="Pareto front",
    )

    if annotate is not None:
        for point, px, py in zip(
            front.points,
            front_x,
            front_y,
        ):
            ax.annotate(
                f"{point[annotate]:.3g}",
                (px, py),
                textcoords="offset points",
                xytext=(6, 4),
                fontsize=8,
            )

    ax.set_xlabel(_axis_label(x))
    ax.set_ylabel(_axis_label(y))

    ax.grid(True)
    ax.legend()

    return fig, ax


def plot_design_table(
    table,
    *,
    x,
    y,
    curves=None,
):
    """
    Line-plot one column against another, one curve per value of a
    swept variable.
    """

    fig, ax = plt.subplots()

    x_values = table.column(x)
    y_values = table.column(y)

    if curves is None:
        order = np.argsort(x_values)

        ax.plot(
            [_display_value(x, value) for value in x_values[order]],
            [_display_value(y, value) for value in y_values[order]],
        )

    else:
        if curves not in table.variables:
            raise ValueError(
                f"'{curves}' is not a swept variable. "
                f"Available: {list(table.variables)}."
            )

        curve_values = table.column(curves)

        for level in np.unique(curve_values):
            selected = curve_values == level

            order = np.argsort(x_values[selected])

            label = (
                f"L = {level * 1e6:.3f} um"
                if curves.startswith("L")
                else f"{curves} = {level:.3g}"
            )

            ax.plot(
                [
                    _display_value(x, value)
                    for value in x_values[selected][order]
                ],
                [
                    _display_value(y, value)
                    for value in y_values[selected][order]
                ],
                label=label,
            )

        ax.legend()

    ax.set_xlabel(_axis_label(x))
    ax.set_ylabel(_axis_label(y))

    ax.grid(True)

    return fig, ax


def plot_table_contour(
    table,
    *,
    x,
    y,
    z,
    filled=True,
    levels=12,
    log_y=False,
):
    """
    Contour a swept result key over two swept variables.

    The block-level twin of plot_gmid_length_map(): it maps a circuit
    metric rather than a device quantity.
    """

    X, Y, Z = table.grid(z, x=x, y=y)

    X = np.vectorize(lambda value: _display_value(x, value))(X)
    Y = np.vectorize(lambda value: _display_value(y, value))(Y)
    Z = np.vectorize(lambda value: _display_value(z, value))(Z)

    fig, ax = plt.subplots()

    if filled:
        mesh = ax.contourf(X, Y, Z, levels=levels)

        bar = fig.colorbar(mesh, ax=ax)
        bar.set_label(_axis_label(z))

    else:
        contours = ax.contour(X, Y, Z, levels=levels)
        ax.clabel(contours, inline=True, fontsize=8)

    if log_y:
        ax.set_yscale("log")

    ax.set_xlabel(_axis_label(x))
    ax.set_ylabel(_axis_label(y))

    return fig, ax
