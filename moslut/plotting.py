import ast
import math

import numpy as np
import matplotlib.pyplot as plt

from .lut import MissingQuantity


# ----------------------------------------------------------------------
# Expressions
#
# A quantity written as "=gm/cgd" is an expression over the table's own
# quantities, evaluated at every operating point in SI. It is what the
# Y-Expr box on the plot tab sends, and it names the things no single
# quantity does: the feed-forward zero gm/Cgd, an overdrive VGS - vth.
#
# The grammar is deliberately small (arithmetic, a few functions and
# the quantity names), and it is walked rather than eval()ed.
# ----------------------------------------------------------------------

_EXPR_FUNCTIONS = {
    "sqrt": math.sqrt,
    "log10": math.log10,
    "log": math.log,
    "exp": math.exp,
    "abs": abs,
}

_EXPR_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name,
    ast.Call, ast.Load, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow,
    ast.USub, ast.UAdd,
)


def is_expression(quantity):
    return isinstance(quantity, str) and quantity.startswith("=")


def _parse_expression(quantity):
    text = quantity[1:].strip()

    if not text:
        raise ValueError("The expression is empty.")

    try:
        tree = ast.parse(text, mode="eval")

    except SyntaxError as error:
        raise ValueError(
            f"'{text}' is not an expression: {error.msg}."
        ) from None

    for node in ast.walk(tree):
        if not isinstance(node, _EXPR_NODES):
            raise ValueError(
                f"'{text}' uses something an expression cannot: "
                f"{type(node).__name__}."
            )

        if isinstance(node, ast.Call) and not (
            isinstance(node.func, ast.Name)
            and node.func.id in _EXPR_FUNCTIONS
        ):
            raise ValueError(
                f"'{text}' calls a function that is not one of "
                f"{', '.join(_EXPR_FUNCTIONS)}."
            )

        if isinstance(node, ast.Constant) and not isinstance(
            node.value, (int, float)
        ):
            raise ValueError(f"'{text}' contains a non-numeric literal.")

    return text, tree


def expression_names(quantity):
    """The quantity names an expression reads."""

    _, tree = _parse_expression(quantity)

    return sorted({
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and node.id not in _EXPR_FUNCTIONS
    })


def evaluate_expression(quantity, values):
    """
    An expression at one operating point, or NaN where it fails.

    Names match the table case-insensitively, so VGS - VTH reads the
    table's vth. A division by zero or a domain error at one point is
    that point's problem, not the sweep's, so it becomes NaN. However,
    a name the table can't give at all is the table's problem rather
    than the point's, so we let through the MissingQuantity that an
    operating point raises for it.
    """

    _, tree = _parse_expression(quantity)

    lowered = {key.lower(): value for key, value in values.items()}

    def named(name):
        if name in values:
            return values[name]

        if name.lower() in lowered:
            return lowered[name.lower()]

        # Neither spelling is there, so we ask the point itself, as an
        # operating point then says which array its table lacks rather
        # than giving a bare KeyError.
        return values[name]

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)

        if isinstance(node, ast.Constant):
            return float(node.value)

        if isinstance(node, ast.Name):
            return float(named(node.id))

        if isinstance(node, ast.UnaryOp):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value

        if isinstance(node, ast.BinOp):
            left, right = walk(node.left), walk(node.right)

            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            return left ** right

        # A call, where the parser has already limited what it may be.
        return _EXPR_FUNCTIONS[node.func.id](
            *(walk(argument) for argument in node.args)
        )

    try:
        result = walk(tree)

    except MissingQuantity:
        # The array would be missing at every other point as well.
        raise

    except (ZeroDivisionError, ValueError, OverflowError, KeyError):
        return np.nan

    return result if np.isfinite(result) else np.nan


# ----------------------------------------------------------------------
# Units
#
# Quantities are held in SI and shown in whatever prefix their own
# numbers call for, so a 31 MOhm output resistance reads as 31 MOhm
# rather than as 31000 kOhm. The prefix is picked once per axis, from
# the data that ended up on it, which keeps every tick in one unit.
#
# A few units are conventional rather than derived (an analogue
# designer reads slew rate in V/us and area in um^2 whatever the
# magnitude), and those keep a fixed scale.
# ----------------------------------------------------------------------

_SI_PREFIXES = (
    (1e12, "T"),
    (1e9, "G"),
    (1e6, "M"),
    (1e3, "k"),
    (1.0, ""),
    (1e-3, "m"),
    # The trailing space is needed as mathtext reads "\muS" as one
    # unknown command.
    (1e-6, "\\mu "),
    (1e-9, "n"),
    (1e-12, "p"),
    (1e-15, "f"),
    (1e-18, "a"),
)

# SI unit of each quantity. These are the ones that get a prefix.
_UNITS = {
    "ro": "\\Omega",
    "Rout": "\\Omega",

    "cgg": "F",
    "C_out": "F",
    "C_in": "F",
    "CL": "F",

    "ft": "Hz",
    "ft_est": "Hz",
    "GBW": "Hz",
    "f_3db": "Hz",
    "f_p_mirror": "Hz",
    "f_p2": "Hz",

    "Gm": "S",
    "power": "W",

    "ID": "A",
    "ID_tail": "A",
    "ID_branch": "A",

    "W": "m",
    "W_in": "m",
    "W_out": "m",
    "W_load": "m",
    "W_tail": "m",
    "L": "m",
    "L_in": "m",
    "L_load": "m",

    "vstar": "V",
    "vov": "V",
    "VGS": "V",
    "VDS": "V",
    "VSB": "V",
    "sigma_offset": "V",
    "output_swing": "V",
    "swing": "V",
    "V_diff_linear": "V",

    "vn_in": "V/\\sqrt{Hz}",
}

# These are stored per metre and read per micron, where the numerator
# takes the prefix.
_PER_MICRON = {
    "id_w": "A",
    "gm_w": "S",
    "gds_w": "S",
    "cgg_w": "F",
    "cgg_tot_w": "F",
}

# Fixed scale and unit, written as a finished label fragment.
_FIXED = {
    "SR": (1e-6, "V/$\\mu$s"),
    "area": (1e12, "$\\mu$m$^2$"),
    "sigma_id_rel": (1e2, "%"),
    "mirror_error": (1e2, "%"),
    "gm_id": (1.0, "1/V"),
    "gm_id_in": (1.0, "1/V"),
    "gds_id": (1.0, "1/V"),
    "Av": (1.0, "V/V"),
    "Av_ideal_load": (1.0, "V/V"),
    "Av_db": (1.0, "dB"),
    "PM_est": (1.0, "deg"),

    # A prefix glued onto A^2 would read as the square of the prefixed
    # unit (1 pA^2 is 1e-24 A^2 and not 1e-12 A^2), so we leave the
    # noise densities in SI and let the axis give the power of ten.
    "sth": (1.0, "A$^2$/Hz"),
    "sfl": (1.0, "A$^2$/Hz"),
}

_SYMBOLS = {
    "gm_id": "$g_m/I_D$",
    "gm_id_in": "$g_m/I_D$",
    "gm_gds": "$g_m/g_{ds}$",
    "gds_id": "$g_{ds}/I_D$",
    "id_w": "$I_D/W$",
    "gm_w": "$g_m/W$",
    "gds_w": "$g_{ds}/W$",
    "cgg_w": "$C_{gg}/W$",
    "cgg_tot_w": "$C_{gg,tot}/W$",
    "ro": "$r_o$",
    "vstar": "$V^*$",
    "vov": "$V_{ov}$",
    "cgg": "$C_{gg}$",
    "gmb_gm": "$g_{mb}/g_m$",
    "ft_est": "$f_{T,est}$",
    "ft": "$f_T$",

    # Block- and search-level keys.
    "Av": "$A_v$",
    "Av_db": "$A_v$",
    "Av_ideal_load": "$A_v$",
    "Gm": "$G_m$",
    "GBW": "GBW",
    "f_3db": "$f_{3dB}$",
    "f_p_mirror": "$f_{p,mirror}$",
    "f_p2": "$f_{p2}$",
    "SR": "SR",
    "PM_est": "PM",
    "power": "$P$",
    "ID": "$I_D$",
    "ID_tail": "$I_{tail}$",
    "ID_branch": "$I_{branch}$",
    "Rout": "$R_{out}$",
    "C_out": "$C_{out}$",
    "C_in": "$C_{in}$",
    "CL": "$C_L$",
    "W": "$W$",
    "W_in": "$W_{in}$",
    "W_out": "$W_{out}$",
    "W_load": "$W_{load}$",
    "W_tail": "$W_{tail}$",
    "L": "$L$",
    "L_in": "$L_{in}$",
    "L_load": "$L_{load}$",
    "area": "area",
    "sigma_offset": "$\\sigma_{OS}$",
    "sigma_id_rel": "$\\sigma(I_D)/I_D$",
    "mirror_error": "mirror error",
    "vn_in": "$v_{n,in}$",
    "output_swing": "output swing",
    "swing": "output swing",
    "V_diff_linear": "$V_{diff,lin}$",
}


# The capacitance matrix, the overlap and junction terms, and the
# terminal charges, where every one of them is extensive and belongs on an
# axis of its own, so they are named and given a unit here rather than
# falling through to the raw database key.
_CAPACITANCES = (
    "cgg", "cgd", "cgs", "cgb",
    "cdg", "cdd", "cds", "cdb",
    "csg", "csd", "css", "csb",
    "cbg", "cbd", "cbs", "cbb",
    "cgdo", "cgso", "capbd", "capbs",
    "cgg_tot", "cgd_tot", "cgs_tot", "cgb_tot", "cdb_tot", "csb_tot",
)

_CHARGES = ("qg", "qd", "qs", "qb", "qinv")


def _capacitance_symbol(name):
    if name.startswith("cap"):
        # capbd is the bd junction capacitance.
        return "$C_{j," + name[3:] + "}$"

    stem = name[1:]

    if stem.endswith("_tot"):
        stem = stem[:-4] + ",tot"

    elif stem.endswith("o"):
        # cgdo is the gate-drain overlap term.
        stem = stem[:-1] + ",ov"

    return "$C_{" + stem + "}$"


_UNITS.update({name: "F" for name in _CAPACITANCES})
_UNITS.update({name: "C" for name in _CHARGES})

_UNITS.update({
    "vth": "V",
    "vdsat": "V",
    "vdseff": "V",
    "gm": "S",
    "gds": "S",
    "gmb": "S",
    "id": "A",
    "isub": "A",
})

_SYMBOLS.update({
    name: _capacitance_symbol(name) for name in _CAPACITANCES
})

_SYMBOLS.update({
    name: "$Q_{" + name[1:] + "}$" for name in _CHARGES
})

_SYMBOLS.update({
    "vth": "$V_{th}$",
    "vdsat": "$V_{dsat}$",
    "vdseff": "$V_{ds,eff}$",
    "gm": "$g_m$",
    "gds": "$g_{ds}$",
    "gmb": "$g_{mb}$",
    "id": "$I_D$",
    "isub": "$I_{sub}$",
    "sth": "$S_{th}$",
    "sfl": "$S_{fl}$",
})


def _unit_text(quantity, prefix=""):
    """The bracketed unit for a label, or "" for a bare ratio."""

    if quantity in _UNITS:
        return "$\\mathrm{" + prefix + _UNITS[quantity] + "}$"

    if quantity in _PER_MICRON:
        return (
            "$\\mathrm{" + prefix + _PER_MICRON[quantity] + "/\\mu m}$"
        )

    if quantity in _FIXED:
        return _FIXED[quantity][1]

    return ""


def _is_prefixed(quantity):
    """Whether a quantity takes an SI prefix chosen from its data."""

    return quantity in _UNITS or quantity in _PER_MICRON


def _si_prefix(quantity, values):
    """
    Factor and prefix for one axis, chosen from the data on it.

    The largest value sets the prefix, so the top of the axis reads in
    whole units and everything below it stays in the same one.
    """

    if not _is_prefixed(quantity):
        return 1.0, ""

    magnitudes = [
        abs(float(value))
        for value in np.asarray(values, dtype=float).ravel()
        if np.isfinite(value) and value != 0.0
    ]

    if not magnitudes:
        return 1.0, ""

    peak = max(magnitudes)

    # Lengths and widths stay in µm at most, as a designer reads even a
    # very wide device in µm.
    largest = 1e-6 if _UNITS.get(quantity) == "m" else None

    for scale, prefix in _SI_PREFIXES:
        if largest is not None and scale > largest:
            continue

        if peak >= scale:
            return 1.0 / scale, prefix

    return 1.0, ""


# Terminal voltages are stored as magnitudes, so a PFET reads them the
# other way round: VGS is its source-gate voltage, VDS its source-drain.
_TERMINAL_SYMBOLS = {
    "VGS": ("$V_{GS}$", "$V_{SG}$"),
    "VDS": ("$V_{DS}$", "$V_{SD}$"),
    "VSB": ("$V_{SB}$", "$V_{BS}$"),
}


def _symbol(quantity):
    """The symbol a quantity is drawn with, or the text of an expression."""

    if is_expression(quantity):
        return quantity[1:].strip()

    return _SYMBOLS.get(quantity, quantity)


def _quantity_label(quantity, lut=None, prefix=""):
    if is_expression(quantity):
        return _symbol(quantity)

    if quantity in _TERMINAL_SYMBOLS:
        nfet, pfet = _TERMINAL_SYMBOLS[quantity]

        symbol = (
            pfet
            if lut is not None and lut.device_type == "pfet"
            else nfet
        )

    else:
        symbol = _symbol(quantity)

    unit = _unit_text(quantity, prefix)

    return f"{symbol} [{unit}]" if unit else symbol


def _axis_label(key, lut=None, prefix=""):
    """
    Axis label for any LUT, block or search key.

    Falls back to the raw key so a user-defined metric still plots.
    """

    return _quantity_label(key, lut, prefix)


def _display_value(quantity, value):
    """
    Value in the unit an axis is built from, before any SI prefix.

    Prefixed quantities stay in SI here, as the prefix cannot be chosen
    until the whole axis is known, so it is applied afterwards.
    """

    if quantity in _PER_MICRON:
        # Per metre -> per micron, where the prefix lands on the
        # numerator.
        return value * 1e-6

    if quantity in _FIXED:
        return value * _FIXED[quantity][0]

    return value


def _scaled(quantity, values):
    """Data and prefix for an axis that has not been drawn yet."""

    array = np.asarray(values, dtype=float)
    factor, prefix = _si_prefix(quantity, array)

    return array * factor, prefix


def _rescale_axis(ax, quantity, lut=None, which="y"):
    """
    Put a drawn axis into the prefix its data calls for, and label it.

    Rescaling after the fact keeps every plot function free of unit
    handling, as it draws in SI and this decides how to read it.
    Anything positioned in data coordinates afterwards (an annotation,
    say) has to be placed once this has run.
    """

    index = 1 if which == "y" else 0

    lines = ax.get_lines()
    collections = list(ax.collections)

    values = []

    for line in lines:
        values.extend(line.get_ydata() if index else line.get_xdata())

    for collection in collections:
        offsets = np.asarray(collection.get_offsets(), dtype=float)

        if offsets.size:
            values.extend(offsets[:, index])

    factor, prefix = _si_prefix(quantity, values)

    if factor != 1.0:
        for line in lines:
            if index:
                line.set_ydata(np.asarray(line.get_ydata(), float) * factor)
            else:
                line.set_xdata(np.asarray(line.get_xdata(), float) * factor)

        for collection in collections:
            offsets = np.asarray(collection.get_offsets(), dtype=float)

            if offsets.size:
                offsets[:, index] = offsets[:, index] * factor
                collection.set_offsets(offsets)

        ax.relim()
        ax.autoscale_view()

    label = _quantity_label(quantity, lut, prefix)

    if index:
        ax.set_ylabel(label)
    else:
        ax.set_xlabel(label)

    return prefix


def _op_value(op, quantity):
    if quantity == "VGS":
        return op["VGS"]

    return op[quantity]


def _unit_group(quantity):
    """
    The set of quantities a y axis can hold at once.

    Two quantities may share an axis when they are read in the same
    unit, where V* against Vth is the usual case and ro against Cgg is
    not.
    """

    if quantity in _UNITS:
        return ("si", _UNITS[quantity])

    if quantity in _PER_MICRON:
        return ("per_micron", _PER_MICRON[quantity])

    if quantity in _FIXED:
        return ("fixed", _FIXED[quantity][1])

    return ("bare", "")


def _reading(op, quantity):
    """One quantity off an operating point, NaN where it does not exist."""

    if is_expression(quantity):
        # Expressions read SI throughout, as the display scaling that
        # the named quantities get would corrupt them.
        return evaluate_expression(quantity, op)

    try:
        value = _op_value(op, quantity)

    except MissingQuantity:
        raise

    except (KeyError, ValueError, ZeroDivisionError):
        return np.nan

    if not np.isfinite(value):
        return np.nan

    return _display_value(quantity, value)


def _solve_gate(lut, target, *, L, VDS, VSB):
    """
    The VGS at which the current density equals the target.

    id_w rises monotonically with the gate, so the crossing is
    bracketed by the ends of the characterised gate range.
    """

    from scipy.optimize import brentq

    def residual(VGS):
        return lut.lookup("id_w", L=L, VDS=VDS, VGS=VGS, VSB=VSB) - target

    low, high = float(lut.VGS[0]), float(lut.VGS[-1])
    at_low, at_high = residual(low), residual(high)

    if at_low * at_high > 0:
        raise ValueError(
            f"a current density of {target:.4g} A/m is not reached at "
            f"L = {L * 1e6:.3f} µm over the characterised gate range"
        )

    return float(brentq(residual, low, high, xtol=1e-6))


def _solve_length(lut, target, *, VGS, VDS, VSB):
    """
    The length at which the current density equals the target.

    id_w falls as the channel lengthens, so the crossing is bracketed
    by the shortest and longest characterised lengths.
    """

    from scipy.optimize import brentq

    def residual(L):
        return lut.lookup("id_w", L=L, VDS=VDS, VGS=VGS, VSB=VSB) - target

    low, high = float(lut.L[0]), float(lut.L[-1])
    at_low, at_high = residual(low), residual(high)

    if at_low * at_high > 0:
        raise ValueError(
            f"a current density of {target:.4g} A/m is not reached at "
            f"VGS = {VGS:.3f} V over the characterised length range"
        )

    return float(brentq(residual, low, high, xtol=1e-12))


def _device_list(devices):
    """
    One LUT, or several, as a list of (name, LUT).

    A bare LUT carries no name, as a figure showing a single device has
    nothing to tell apart in its legend.
    """

    if devices is None:
        return []

    if hasattr(devices, "lookup_by_gmid"):
        return [(None, devices)]

    listed = []

    for entry in devices:
        if hasattr(entry, "lookup_by_gmid"):
            listed.append((str(entry.device_type).upper(), entry))

        else:
            listed.append((entry[0], entry[1]))

    return listed


# The bias an operating point is read at, and the current and width of
# the device it describes. A sweep knows these without asking the table,
# as the bias is what it holds or sweeps and the size comes from the
# device, so no table has to carry them.
_BIAS_QUANTITIES = ("VGS", "VDS", "VSB", "L")
_SIZING_QUANTITIES = ("ID", "W", "W_eff")


def _require_quantities(devices, quantities):
    """
    Raise MissingQuantity when a device's table can't give something
    the plot is about to read, and ValueError for a name that is no
    quantity at all.

    We check every name the plot reads, which includes the names inside
    an expression and the quantity on the x axis, against every device
    in (name, LUT) form, and we do it before a figure is made. Without
    this, a quantity the table lacks would read as NaN at every point
    and the plot would come back with an empty trace and nothing to say
    why. An expression names every array its table lacks at once, and
    matches names case-insensitively, as the expression engine does. A
    plain name must be spelt as the package spells it, so a name in the
    wrong case is refused with the right spelling, as the interface
    does, rather than drawn on one sweep and left empty on another.
    """

    for _, lut in devices:
        available = (
            list(lut.available_quantities)
            + list(_BIAS_QUANTITIES)
            + list(_SIZING_QUANTITIES)
        )
        lowered = {}

        for name in available:
            lowered.setdefault(name.lower(), name)

        for quantity in quantities:
            if quantity is None:
                continue

            if is_expression(quantity):
                text = quantity[1:].strip()
                reads = []

                for name in expression_names(quantity):
                    if name.lower() in lowered:
                        continue

                    if not lut.knows(name):
                        raise ValueError(
                            f"'{name}' in '{text}' is not a quantity."
                        )

                    reads.append(name)

                _require_all(
                    lut,
                    reads,
                    quantity=text,
                    purpose=f"the expression {text}",
                )

                continue

            if quantity in available:
                continue

            if lut.knows(quantity) and not lut.has(quantity):
                lut.require(quantity)

            if quantity.lower() in lowered:
                raise ValueError(
                    f"'{quantity}' is not a quantity. Did you mean "
                    f"'{lowered[quantity.lower()]}'?"
                )

            raise ValueError(f"'{quantity}' is not a quantity.")


def _require_all(lut, names, *, quantity, purpose):
    """
    Raise one MissingQuantity naming every array the table lacks for
    `names`, rather than only the first, as the calculator does.
    """

    missing = []
    hint = None

    for name in names:
        try:
            lut.require(name)

        except MissingQuantity as error:
            missing += [
                array for array in error.missing if array not in missing
            ]
            hint = hint or error.hint

    if missing:
        raise MissingQuantity(
            quantity,
            missing=missing,
            table=lut.label,
            purpose=purpose,
            hint=hint,
        )


def _sweep_curves(
    devices,
    quantities,
    *,
    kind,
    L_values,
    VDS,
    VSB,
    gm_id,
    gm_id_min,
    gm_id_max,
    points,
    VSB_values,
    show_grid_points,
    use_valid,
    L_sweep=None,
    VDS_values=None,
    VGS_values=None,
    VGS=None,
    density=None,
    density_values=None,
):
    """
    Sweep once and read every quantity off each operating point.

    One lookup carries the whole operating point, so drawing several
    quantities costs the table no more work than drawing one.

    devices is one LUT, or several as (name, LUT). Several means one
    curve family per device, which is how an NFET is laid over a PFET.

    What the sweep holds fixed decides what it means. By default it
    holds gm/ID, and the gate is solved for at every step, which is the
    gm/ID-methodology reading. When VGS is given instead, the table is
    read at that gate directly, and when density=(ID, W) is given
    instead of either, the current density ID/W_eff is what is held, so
    the gate is then solved from it at every length, or (when the gate
    is the sweep) the length is solved from it at every gate, which is
    how a known device's length is read off a VGS axis.

    L_values is the curve family (one curve per length), except for
    kind="vs_length", where length is the x axis and L_sweep carries
    the samples instead.

    Returns the x-axis label and a list of curves, each carrying its
    own x values and one y list per quantity. A point the solver could
    not reach is dropped, while a quantity that does not exist at a
    point it did reach becomes NaN, so one missing quantity never
    shifts the others against the x axis.
    """

    listed = _device_list(devices)

    if not listed:
        raise ValueError("Give at least one device to sweep.")

    first = listed[0][1]
    many = len(listed) > 1

    # The names the raw-grid path has to look up, which are the plain
    # quantities plus whatever any expression reads.
    wanted_names = set()

    for quantity in quantities:
        if is_expression(quantity):
            wanted_names.update(expression_names(quantity))
        else:
            wanted_names.add(quantity)

    if kind == "vs_gmid" and (VGS is not None or density is not None):
        raise ValueError(
            "The gm/ID sweep varies gm/ID, so it cannot hold a gate as "
            "well. Sweep length, drain or body bias to hold one."
        )

    def label_for(name, L=None):
        parts = []

        if many and name:
            parts.append(name)

        if L is not None:
            parts.append(f"L = {L * 1e6:.3f} µm")

        return ", ".join(parts)

    # "L" is read off the operating point like any bias, so a solved
    # length is plottable, although the raw-grid reader needs it named.
    if density is not None:
        wanted_names.add("L")

    def axis_label(terminal):
        if many:
            # The tables store terminal voltages as magnitudes, so with
            # both devices on one axis neither sign convention names it.
            return {
                "VGS": "$|V_{GS}|$ [V]",
                "VDS": "$|V_{DS}|$ [V]",
                "VSB": "$|V_{SB}|$ [V]",
            }[terminal]

        return _quantity_label(terminal, first)

    def as_device(lut, point):
        """
        The current and width of the device this point describes.

        A sized table reports them itself, and the characterised table is
        a device too (the one the deck simulated), so its current and
        width are the answer when nothing else has been asked for.
        """

        if "ID" not in point and "id" in point:
            point["ID"] = abs(point["id"])

        point.setdefault("W", lut.W)
        point.setdefault("W_eff", lut.W_eff)

        return point

    def readings(lut, *, L, VDS, VSB, VGS, density=density):
        """
        Every requested quantity at one bias.

        VGS of None means the gate is whatever holds gm/ID here, while a
        value means the table is read at that gate instead. With a
        density to hold, whichever of the gate and the length is not
        given is solved from it first.
        """

        if density is not None:
            ID, W = density

            # No width given means the device the deck simulated.
            if W is None:
                W = lut.W

            target = abs(ID) / (W - lut.dW)

            if VGS is None:
                VGS = _solve_gate(lut, target, L=L, VDS=VDS, VSB=VSB)

            elif L is None:
                L = _solve_length(lut, target, VGS=VGS, VDS=VDS, VSB=VSB)

        if VGS is None:
            op = as_device(lut, lut.lookup_by_gmid(
                gm_id, L=L, VDS=VDS, VSB=VSB, use_valid=use_valid
            ))

            return {
                quantity: _reading(op, quantity)
                for quantity in quantities
            }

        # The bias is known here without asking the table, and
        # everything else (the quantities themselves and whatever the
        # expressions read) is looked up, in SI, into one point.
        point = {"VGS": VGS, "VDS": VDS, "VSB": VSB, "L": L}

        for name in wanted_names:
            if name in point:
                continue

            # The characterised table has no sized quantities to look
            # up, so they are filled in below from the device it is.
            if name in _SIZING_QUANTITIES and not hasattr(lut, "_ratio_at"):
                continue

            try:
                point[name] = lut.lookup(
                    name, L=L, VSB=VSB, VDS=VDS, VGS=VGS
                )

            except MissingQuantity:
                raise

            except (ValueError, ZeroDivisionError, KeyError):
                point[name] = np.nan

        if "ID" in wanted_names and "ID" not in point:
            try:
                point["id"] = lut.lookup("id", L=L, VSB=VSB, VDS=VDS, VGS=VGS)
            except MissingQuantity:
                raise
            except (ValueError, ZeroDivisionError, KeyError):
                point["id"] = np.nan

        as_device(lut, point)

        return {quantity: _reading(point, quantity) for quantity in quantities}

    def over_lengths():
        """Every (device, length) pair, numbered for its colour."""

        family = 0

        for name, lut in listed:
            # With the length solved from a held density there is no
            # family to draw, so each device is one curve at L = None.
            for L in (L_values or [None]):
                yield family, name, lut, L
                family += 1

    def walk(x_values, at, label, family=0):
        x = []
        columns = {quantity: [] for quantity in quantities}

        for value in x_values:
            try:
                got = at(value)

            except MissingQuantity:
                # No other point would do any better.
                raise

            except (ValueError, ZeroDivisionError):
                # No operating point here at all.
                continue

            x.append(value)

            for quantity in quantities:
                columns[quantity].append(got[quantity])

        return {
            "label": label,
            "x": x,
            "values": columns,
            "family": family,
            "kind": "line",
        }

    if kind == "vs_gmid":
        sweep = np.linspace(gm_id_min, gm_id_max, points)

        def at_gmid(value, lut, L):
            op = as_device(lut, lut.lookup_by_gmid(
                value, L=L, VDS=VDS, VSB=VSB, use_valid=use_valid
            ))

            return {
                quantity: _reading(op, quantity)
                for quantity in quantities
            }

        return "$g_m/I_D$ [1/V]", [
            walk(
                sweep,
                lambda value, lut=lut, L=L: at_gmid(value, lut, L),
                label_for(name, L),
                family,
            )
            for family, name, lut, L in over_lengths()
        ]

    if kind == "vs_vsb":
        sweep = (
            np.linspace(first.VSB[0], first.VSB[-1], 100)
            if VSB_values is None
            else np.asarray(VSB_values, dtype=float)
        )

        return axis_label("VSB"), [
            walk(
                sweep,
                lambda value, lut=lut, L=L: readings(
                    lut, L=L, VDS=VDS, VSB=value, VGS=VGS
                ),
                label_for(name, L),
                family,
            )
            for family, name, lut, L in over_lengths()
        ]

    if kind == "vs_vds":
        # Holding gm/ID, the gate follows the drain and the curve reads
        # as headroom at a fixed inversion level. Holding VGS instead
        # gives the textbook output characteristic.
        sweep = (
            np.linspace(first.VDS[0], first.VDS[-1], 200)
            if VDS_values is None
            else np.asarray(VDS_values, dtype=float)
        )

        return axis_label("VDS"), [
            walk(
                sweep,
                lambda value, lut=lut, L=L: readings(
                    lut, L=L, VDS=value, VSB=VSB, VGS=VGS
                ),
                label_for(name, L),
                family,
            )
            for family, name, lut, L in over_lengths()
        ]

    if kind == "vs_vgs":
        # The gate is the axis here, so it is what the table is read at
        # whatever the figure otherwise holds. The table's own grid is
        # the default sweep, which a window replaces.
        gates = (
            None if VGS_values is None
            else np.asarray(VGS_values, dtype=float)
        )

        return axis_label("VGS"), [
            walk(
                lut.VGS if gates is None else gates,
                lambda value, lut=lut, L=L: readings(
                    lut, L=L, VDS=VDS, VSB=VSB, VGS=value
                ),
                label_for(name, L),
                family,
            )
            for family, name, lut, L in over_lengths()
        ]

    if kind == "vs_density":
        # ID or W is swept while the other is held, so each point is a
        # different current density, and the gate (or the length) is solved
        # from it as usual. What goes on the axis is read back off the
        # operating point, which is why the x values here are only
        # indices.
        pairs = list(density_values or [])

        if not pairs:
            raise ValueError("A density sweep needs (ID, W) pairs.")

        return "index", [
            walk(
                range(len(pairs)),
                lambda index, lut=lut, L=L: readings(
                    lut, L=L, VDS=VDS, VSB=VSB, VGS=VGS,
                    density=pairs[index],
                ),
                label_for(name, L),
                family,
            )
            for family, name, lut, L in over_lengths()
        ]

    if kind == "vs_length":
        # Length is the x axis here, not a curve family, so each device
        # contributes a single curve rather than one per length.
        curves = []

        for family, (name, lut) in enumerate(listed):
            sweep = (
                np.geomspace(lut.L[0], lut.L[-1], points)
                if L_sweep is None
                else np.asarray(L_sweep, dtype=float)
            )

            def at_length(value, lut=lut):
                return readings(lut, L=value, VDS=VDS, VSB=VSB, VGS=VGS)

            curves.append(walk(sweep, at_length, label_for(name), family))

            if show_grid_points:
                grid = walk(lut.L, at_length, "", family)
                grid["kind"] = "points"
                curves.append(grid)

        # The axis is read in microns, while the sweep is in metres.
        for curve in curves:
            curve["x"] = [value * 1e6 for value in curve["x"]]

        return "$L$ [$\\mu$m]", curves

    raise ValueError(
        f"Unknown plot '{kind}'. Available: vs_gmid, vs_vgs, vs_vds, "
        f"vs_vsb, vs_length, vs_density."
    )


def _clip_to_range(curves, low, high):
    """
    Keep only the samples whose x lies in the window.

    The bounds are read in the unit the axis ends up labelled in, so
    this runs after the x prefix has been settled. Either bound may be
    None, meaning "as far as the data goes".
    """

    for curve in curves:
        keep = [
            index
            for index, value in enumerate(curve["x"])
            if value is not None
            and np.isfinite(value)
            and (low is None or value >= low)
            and (high is None or value <= high)
        ]

        curve["x"] = [curve["x"][index] for index in keep]
        curve["values"] = {
            quantity: [column[index] for index in keep]
            for quantity, column in curve["values"].items()
        }

    return curves


def _curves(
    devices,
    quantities,
    *,
    kind,
    L_values,
    VDS,
    VSB,
    gm_id,
    gm_id_min,
    gm_id_max,
    points,
    VSB_values,
    show_grid_points,
    use_valid,
    L_sweep=None,
    VDS_values=None,
    VGS_values=None,
    VGS=None,
    density=None,
    density_values=None,
    x_quantity=None,
    x_range=None,
):
    """
    Sweep once, and decide what the x axis reads.

    Without x_quantity the x axis is the swept variable itself, which
    is the usual gm/ID, VGS, VSB or length plot. With it, the sweep
    still drives the operating point but both axes read quantities off
    it (ID against VGS, ro against ID), which is a parametric curve
    and may double back on itself.

    Returns the x label, the x quantity (None when the sweep itself is
    on the axis) and the curves.
    """

    low, high = x_range or (None, None)

    # Narrowing the sweep is better than filtering it afterwards, as the
    # same number of samples then lands inside the window that was
    # asked for, and only gm/ID has bounds that are ours to move.
    if x_quantity is None and kind == "vs_gmid":
        if low is not None:
            gm_id_min = max(gm_id_min, low)

        if high is not None:
            gm_id_max = min(gm_id_max, high)

        if not gm_id_max > gm_id_min:
            raise ValueError(
                "That leaves no gm/ID range to sweep."
            )

    # The x quantity has to be read off the same operating points, so
    # it joins the sweep and is dropped from the panel afterwards.
    wanted = list(quantities)

    if x_quantity is not None and x_quantity not in wanted:
        wanted.append(x_quantity)

    xlabel, curves = _sweep_curves(
        devices,
        wanted,
        kind=kind,
        L_values=L_values,
        VDS=VDS,
        VSB=VSB,
        gm_id=gm_id,
        gm_id_min=gm_id_min,
        gm_id_max=gm_id_max,
        points=points,
        VSB_values=VSB_values,
        show_grid_points=show_grid_points,
        use_valid=use_valid,
        L_sweep=L_sweep,
        VDS_values=VDS_values,
        VGS_values=VGS_values,
        VGS=VGS,
        density=density,
        density_values=density_values,
    )

    if x_quantity is not None:
        for curve in curves:
            curve["x"] = list(curve["values"][x_quantity])

    for curve in curves:
        curve["values"] = {
            quantity: curve["values"][quantity] for quantity in quantities
        }

    if x_quantity is not None:
        # A parametric x that does not exist cannot be placed on the
        # axis at all, unlike a missing y which simply breaks the line.
        _clip_to_range(curves, None, None)

    return xlabel, x_quantity, curves


def _draw_panel(ax, lut, quantities, curves):
    """
    Draw every quantity of one panel over its shared sweep.

    Quantities read in the same unit share a scale, and a second unit
    moves to a twin axis on the right, while a third has nowhere left
    to go and asks for a panel of its own.

    Returns the axes actually used, primary first.
    """

    palette = plt.rcParams["axes.prop_cycle"].by_key()["color"]
    dashes = ("-", "--", ":", "-.")

    lines = [curve for curve in curves if curve["kind"] == "line"]

    # With one curve family there is nothing for colour to say about
    # the family, so it distinguishes the quantities instead, and with
    # several, colour carries the family and a dash carries the
    # quantity. A marker set always matches the line it samples.
    single_family = len(lines) == 1

    def draw(target, group, factor):
        for quantity in group:
            index = quantities.index(quantity)

            for curve in curves:
                y = [value * factor for value in curve["values"][quantity]]

                if len(quantities) == 1:
                    label = curve["label"]

                elif single_family:
                    label = _symbol(quantity)

                else:
                    label = f"{_symbol(quantity)}, {curve['label']}"

                colour = palette[
                    (index if single_family else curve["family"])
                    % len(palette)
                ]

                if curve["kind"] == "points":
                    target.scatter(curve["x"], y, color=colour, s=18)
                    continue

                target.plot(
                    curve["x"],
                    y,
                    "-" if single_family else dashes[index % len(dashes)],
                    color=colour,
                    label=label if curve["label"] or len(quantities) > 1
                    else None,
                )

    def scale_for(group):
        values = [
            value
            for quantity in group
            for curve in curves
            for value in curve["values"][quantity]
        ]

        return _si_prefix(group[0], values)

    def label_for(target, group, prefix):
        if len(group) == 1:
            target.set_ylabel(_quantity_label(group[0], lut, prefix))
            return

        symbols = ", ".join(_symbol(quantity) for quantity in group)
        unit = _unit_text(group[0], prefix)

        target.set_ylabel(f"{symbols} [{unit}]" if unit else symbols)

    groups = []

    for quantity in quantities:
        key = _unit_group(quantity)

        for group in groups:
            if group["key"] == key:
                group["quantities"].append(quantity)
                break

        else:
            groups.append({"key": key, "quantities": [quantity]})

    if len(groups) > 2:
        raise ValueError(
            "One panel holds one or two units, but "
            + ", ".join(
                "/".join(group["quantities"]) for group in groups
            )
            + f" are read in {len(groups)} different ones. Give them a "
            "panel each."
        )

    groups[0]["ax"] = ax

    if len(groups) == 2:
        groups[1]["ax"] = ax.twinx()

    for group in groups:
        factor, prefix = scale_for(group["quantities"])

        draw(group["ax"], group["quantities"], factor)
        label_for(group["ax"], group["quantities"], prefix)

    return [group["ax"] for group in groups]


def plot_panels(
    devices,
    panels,
    *,
    kind="vs_gmid",
    L_values=None,
    L_sweep=None,
    VDS=None,
    VSB=0.0,
    gm_id=None,
    gm_id_min=5.0,
    gm_id_max=25.0,
    points=200,
    VSB_values=None,
    VDS_values=None,
    VGS_values=None,
    VGS=None,
    show_grid_points=True,
    use_valid=False,
    x_quantity=None,
    x_range=None,
    columns=1,
):
    """
    Stack panels over one sweep, each with its own content.

    Every panel names the quantities it carries (overlaid within the
    panel) and may name its own lengths. A panel that names none
    falls back to L_values, so a single entry can drive the whole
    figure while any one panel departs from it.

    Parameters
    ----------
    devices : MOSLUT, or sequence of (name, MOSLUT)
        The device each panel draws unless it names its own. Several
        means one curve family per device, overlaid.

    panels : sequence
        Each entry is a mapping with "quantities" and optionally
        "L_values", "devices" or "sweep", or a bare quantity name. A
        "sweep" mapping overrides any of this function's sweep
        arguments (kind, gm_id, VDS, VDS_values and the rest) for
        that panel alone, which is how one chart sweeps the drain
        while another sweeps the gate.

    columns : int
        Lay the panels out in this many columns, row by row.

    L_values : iterable, optional
        Lengths for panels that do not name their own.

    L_sweep : iterable, optional
        Only for kind="vs_length", where length is the x axis rather
        than a curve family. Defaults to the characterised range.

    VGS : float, optional
        Hold the gate here instead of holding gm/ID, so the table is
        read at a fixed gate rather than solved for one. Not available
        on the gm/ID sweep, which varies gm/ID itself.

    x_quantity : str, optional
        Put a quantity on the x axis instead of the swept variable,
        giving a parametric curve (ID against VGS, ro against ID).
        A panel carrying its own "x_quantity" overrides this, so one
        chart can read V* while the rest read VGS.

    x_range : (float, float), optional
        Clip the x axis. For a quantity on the axis the bounds are in
        SI, and for the swept variable itself they are in the axis unit.
        Either bound may be None, meaning as far as the data goes.
        Panels that choose their own x axis do not inherit it.

    Returns
    -------
    (Figure, list of Axes)
        The primary axes of each panel, top to bottom.
    """

    specs = []

    for panel in panels:
        if isinstance(panel, str):
            panel = {"quantities": [panel]}

        quantities = [name for name in (panel.get("quantities") or []) if name]

        if not quantities:
            raise ValueError("Every panel needs at least one quantity.")

        # The figure's sweep is the default, and a panel may replace any
        # part of it, its kind included.
        sweep = {
            "kind": kind,
            "L_values": L_values,
            "L_sweep": L_sweep,
            "VDS": VDS,
            "VSB": VSB,
            "gm_id": gm_id,
            "gm_id_min": gm_id_min,
            "gm_id_max": gm_id_max,
            "VSB_values": VSB_values,
            "VDS_values": VDS_values,
            "VGS_values": VGS_values,
            "VGS": VGS,
            "density": None,
            "density_values": None,
        }

        sweep.update(panel.get("sweep") or {})

        if panel.get("L_values"):
            sweep["L_values"] = panel["L_values"]

        lengths = sweep["L_values"]

        if (
            sweep["kind"] != "vs_length"
            and not lengths
            and sweep.get("density") is None
            and sweep.get("density_values") is None
        ):
            raise ValueError(
                f"'{sweep['kind']}' draws one curve per length, so it "
                f"needs lengths, on the panel or as the default."
            )

        # A panel may put a different quantity on its own x axis. The
        # key being absent means it follows the figure, while carrying
        # None means it asks for the swept variable itself.
        #
        # A window typed for one axis means nothing on another, so a
        # panel that chooses its own x inherits no range with it.
        if "x_quantity" in panel:
            on_x = panel["x_quantity"] or None
            window = panel.get("x_range")

        else:
            on_x = x_quantity
            window = panel.get("x_range") or x_range

        # A panel may draw a different device from the figure, or
        # both at once, which is how an NFET is laid over a PFET.
        panel_devices = _device_list(
            panel["devices"] if "devices" in panel else devices
        )

        if not panel_devices:
            raise ValueError("Every panel needs at least one device.")

        # No figure exists yet, so a table that lacks something this
        # panel reads stops the plot here and leaves nothing open.
        _require_quantities(panel_devices, quantities + [on_x])

        specs.append({
            "quantities": quantities,
            "x_quantity": on_x,
            "x_range": window,
            "devices": panel_devices,
            # Labels follow the first device's sign convention.
            "lut": panel_devices[0][1],
            "sweep": sweep,
        })

    if not specs:
        raise ValueError("Give at least one panel to plot.")

    columns = max(1, int(columns))

    if len(specs) == 1:
        fig, only = plt.subplots()
        axes = [only]

    else:
        rows = -(-len(specs) // columns)

        fig, grid = plt.subplots(
            rows,
            columns,
            figsize=(6.4 * columns, 3.0 * rows),
            layout="constrained",
            squeeze=False,
        )

        axes = list(grid.ravel())

        # A grid with more cells than panels leaves the spare ones
        # empty, so we drop them so they neither draw nor get extracted.
        for spare in axes[len(specs):]:
            fig.delaxes(spare)

        axes = axes[: len(specs)]

    # The figure is made before the sweeps, so a sweep or a panel that
    # fails closes it rather than leaving it open in pyplot.
    try:
        for spec, ax in zip(specs, axes):
            sweep = spec["sweep"]

            xlabel, on_axis, curves = _curves(
                spec["devices"],
                spec["quantities"],
                kind=sweep["kind"],
                L_values=sweep["L_values"],
                L_sweep=sweep["L_sweep"],
                VDS=sweep["VDS"],
                VSB=sweep["VSB"],
                gm_id=sweep["gm_id"],
                gm_id_min=sweep["gm_id_min"],
                gm_id_max=sweep["gm_id_max"],
                points=points,
                VSB_values=sweep["VSB_values"],
                VDS_values=sweep["VDS_values"],
                VGS_values=sweep["VGS_values"],
                VGS=sweep["VGS"],
                density=sweep.get("density"),
                density_values=sweep.get("density_values"),
                show_grid_points=show_grid_points,
                use_valid=use_valid,
                x_quantity=spec["x_quantity"],
                x_range=spec["x_range"],
            )

            if on_axis is not None:
                # The prefix comes from the whole sweep, so the window
                # below is read in the unit the axis will carry rather
                # than one that shifts as the window narrows.
                factor, prefix = _si_prefix(
                    on_axis,
                    [value for curve in curves for value in curve["x"]],
                )

                if factor != 1.0:
                    for curve in curves:
                        curve["x"] = [value * factor for value in curve["x"]]

                xlabel = _quantity_label(on_axis, spec["lut"], prefix)

            window = spec["x_range"]

            if window and any(bound is not None for bound in window):
                if on_axis is not None:
                    # The window is given in SI, like everything typed
                    # into the rows. The axis is in the quantity's display
                    # unit (per micron for the densities) and then
                    # carries a prefix, so both steps apply.
                    window = tuple(
                        None if bound is None
                        else _display_value(on_axis, bound) * factor
                        for bound in window
                    )

                _clip_to_range(curves, *window)

                if not any(curve["x"] for curve in curves):
                    raise ValueError(
                        "Nothing falls inside that x range."
                    )

            panel_axes = _draw_panel(
                ax, spec["lut"], spec["quantities"], curves
            )

            ax.set_xlabel(xlabel)
            ax.grid(True)

            handles = []
            names = []

            for target in panel_axes:
                found, labelled = target.get_legend_handles_labels()
                handles += found
                names += labelled

            if names:
                ax.legend(handles, names, loc="best")

    except BaseException:
        plt.close(fig)
        raise

    return fig, axes


def plot_quantities(
    lut,
    quantities,
    *,
    kind="vs_gmid",
    layout="overlaid",
    L_values=None,
    VDS,
    VSB=0.0,
    gm_id=None,
    gm_id_min=5.0,
    gm_id_max=25.0,
    points=200,
    VSB_values=None,
    VDS_values=None,
    VGS=None,
    show_grid_points=True,
    use_valid=False,
):
    """
    Draw one or more quantities over a shared sweep.

    A convenience over plot_panels() for the two uniform cases:
    "overlaid" puts every quantity in one panel, "stacked" gives each
    a panel of its own. Mixed figures (two quantities in the top panel
    and one below it) are built by calling plot_panels() directly.
    """

    quantities = [name for name in quantities if name]

    if not quantities:
        raise ValueError("Give at least one quantity to plot.")

    if layout not in ("overlaid", "stacked"):
        raise ValueError(
            f"Unknown layout '{layout}'. Use 'overlaid' or 'stacked'."
        )

    panels = (
        [{"quantities": quantities}]
        if layout == "overlaid"
        else [{"quantities": [quantity]} for quantity in quantities]
    )

    return plot_panels(
        lut,
        panels,
        kind=kind,
        L_values=L_values,
        L_sweep=L_values if kind == "vs_length" else None,
        VDS=VDS,
        VSB=VSB,
        gm_id=gm_id,
        gm_id_min=gm_id_min,
        gm_id_max=gm_id_max,
        points=points,
        VSB_values=VSB_values,
        VDS_values=VDS_values,
        VGS=VGS,
        show_grid_points=show_grid_points,
        use_valid=use_valid,
    )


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
    use_valid=False,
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
        Channel lengths in metres.

    VDS : float
        Drain-source voltage.

    VSB : float
        Source-body voltage.

    gm_id_min, gm_id_max : float
        gm/ID plotting range in 1/V.

    points : int
        Number of gm/ID samples.

    use_valid : bool
        Restrict the gm/ID solve to points passing lut.valid.
    """

    fig, axes = plot_quantities(
        lut,
        [quantity],
        kind="vs_gmid",
        L_values=L_values,
        VDS=VDS,
        VSB=VSB,
        gm_id_min=gm_id_min,
        gm_id_max=gm_id_max,
        points=points,
        use_valid=use_valid,
    )

    return fig, axes[0]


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

    fig, axes = plot_quantities(
        lut,
        [quantity],
        kind="vs_vgs",
        L_values=L_values,
        VDS=VDS,
        VSB=VSB,
    )

    return fig, axes[0]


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

    fig, axes = plot_quantities(
        lut,
        [quantity],
        kind="vs_vsb",
        L_values=L_values,
        VDS=VDS,
        gm_id=gm_id,
        VSB_values=VSB_values,
    )

    return fig, axes[0]


def plot_vs_vds(
    lut,
    quantity,
    *,
    gm_id,
    L_values,
    VSB=0.0,
    VDS_values=None,
):
    """
    Plot a quantity versus VDS for several channel lengths
    at fixed gm/ID.

    The gate follows the drain so that gm/ID (and with it the
    inversion level) stays put across the sweep, which is what makes
    the curve read as headroom rather than as a change of bias.
    """

    fig, axes = plot_quantities(
        lut,
        [quantity],
        kind="vs_vds",
        L_values=L_values,
        VDS=None,
        VSB=VSB,
        gm_id=gm_id,
        VDS_values=VDS_values,
    )

    return fig, axes[0]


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
        Channel lengths in metres. Defaults to a geometric sweep
        across the LUT range, matching how the L axis was
        characterised.

    points : int
        Number of length samples when L_values is not given.

    show_grid_points : bool
        Overlay markers at the characterised lengths.

    use_valid : bool
        Restrict the gm/ID solve to points passing lut.valid.
    """

    fig, axes = plot_quantities(
        lut,
        [quantity],
        kind="vs_length",
        L_values=L_values,
        VDS=VDS,
        VSB=VSB,
        gm_id=gm_id,
        points=points,
        show_grid_points=show_grid_points,
        use_valid=use_valid,
    )

    return fig, axes[0]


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

    This is the main design-space view, as it shows at a glance where
    in the (inversion level, length) plane a target gain, current
    density or speed actually lives.

    L_values defaults to the characterised lengths themselves, so the
    map shows measured points rather than interpolation artefacts. The
    length axis is drawn logarithmically because the L grid is
    geometric.

    The quantity may be an expression such as "=gm/cgd", which is read
    in SI at every point as on the other plots.
    """

    # A bare table is read at its characterisation width, where there is
    # no device to give a current or a width of its own, while a sized
    # device (the interface's, with ID or W held) does give them, as the
    # sweeps already allow.
    sized = hasattr(lut, "_ratio_at")

    for name in (
        expression_names(quantity) if is_expression(quantity)
        else [quantity]
    ):
        if not sized and (
            name in _SIZING_QUANTITIES
            or (is_expression(quantity) and name.lower() in ("w", "w_eff"))
        ):
            raise ValueError(
                f"The map reads the table at its characterisation width, "
                f"so it has no {name}. Map id or id_w in its place."
            )

    _require_quantities([(None, lut)], [quantity])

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

            except MissingQuantity:
                raise

            except ValueError:
                # This point is unreachable, and nan leaves a visible
                # hole, which is itself the useful part of the map.
                continue

            value = (
                evaluate_expression(quantity, op)
                if is_expression(quantity)
                else _op_value(op, quantity)
            )

            if np.isfinite(value):
                surface[row, column] = _display_value(
                    quantity,
                    value,
                )

    # The whole surface shares one prefix, so the colorbar and the
    # inline contour labels read in the same unit.
    surface, prefix = _scaled(quantity, surface)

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
        bar.set_label(_quantity_label(quantity, lut, prefix))

    else:
        contours = ax.contour(X, Y, surface, levels=levels)
        ax.clabel(contours, inline=True, fontsize=8)

    ax.set_yscale("log")

    ax.set_xlabel("$g_m/I_D$ [1/V]")
    ax.set_ylabel("$L$ [$\\mu$m]")

    ax.set_title(
        f"{_quantity_label(quantity, lut, prefix)} "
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

    from .compare import _PER_WIDTH, _require, compare_by_gmid

    # compare_by_gmid() reads op[quantity] off both devices, so we
    # check both tables here before it sweeps or a figure is made. The
    # comparison's own cgg_tot_w is checked by the comparison.
    if quantity in _PER_WIDTH:
        _require(kit, [quantity])

    else:
        _require_quantities(
            [(name, kit.device(name)) for name in ("nfet", "pfet")],
            [quantity],
        )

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
    _rescale_axis(ax, quantity, kit.nmos)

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
        Result of sweep_design() or optimise()["table"].

    x, y : str
        Result keys to plot against each other.

    annotate : str, optional
        A swept variable name, whose value is written beside each front
        point.
    """

    from .search import pareto_front

    # The front refuses a key that no row reports, and it does not need
    # the figure, so we find it before a figure is made.
    front = pareto_front(
        table,
        {x: sense_x, y: sense_y},
    )

    fig, ax = plt.subplots()

    raw_x = [_display_value(x, value) for value in table.column(x)]
    raw_y = [_display_value(y, value) for value in table.column(y)]

    # We settle one prefix per axis before anything is drawn, as the
    # annotations below sit in data coordinates and cannot be rescaled
    # after the fact.
    factor_x, prefix_x = _si_prefix(x, raw_x)
    factor_y, prefix_y = _si_prefix(y, raw_y)

    all_x = [value * factor_x for value in raw_x]
    all_y = [value * factor_y for value in raw_y]

    ax.scatter(
        all_x,
        all_y,
        s=10,
        alpha=0.25,
        color="tab:gray",
        label="all designs",
    )

    front_x = [
        _display_value(x, value) * factor_x for value in front.column(x)
    ]
    front_y = [
        _display_value(y, value) * factor_y for value in front.column(y)
    ]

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

    ax.set_xlabel(_axis_label(x, prefix=prefix_x))
    ax.set_ylabel(_axis_label(y, prefix=prefix_y))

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

    A key that no row reports is refused, with the row's own warning
    that says which array of which table it needed, rather than drawn
    as an empty curve.
    """

    if curves is not None and curves not in table.variables:
        raise ValueError(
            f"'{curves}' is not a swept variable. "
            f"Available: {list(table.variables)}."
        )

    x_values = table.column(x)
    y_values = table.column(y)

    fig, ax = plt.subplots()

    if curves is None:
        order = np.argsort(x_values)

        ax.plot(
            [_display_value(x, value) for value in x_values[order]],
            [_display_value(y, value) for value in y_values[order]],
        )

    else:
        curve_values = table.column(curves)

        for level in np.unique(curve_values):
            selected = curve_values == level

            order = np.argsort(x_values[selected])

            label = (
                f"L = {level * 1e6:.3f} µm"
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

    _rescale_axis(ax, x, which="x")
    _rescale_axis(ax, y)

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

    This is the block-level twin of plot_gmid_length_map(), which maps
    a circuit metric rather than a device quantity. A key that no row
    reports is refused by grid() before a figure is made.
    """

    X, Y, Z = table.grid(z, x=x, y=y)

    X, prefix_x = _scaled(x, np.vectorize(
        lambda value: _display_value(x, value))(X))
    Y, prefix_y = _scaled(y, np.vectorize(
        lambda value: _display_value(y, value))(Y))
    Z, prefix_z = _scaled(z, np.vectorize(
        lambda value: _display_value(z, value))(Z))

    fig, ax = plt.subplots()

    if filled:
        mesh = ax.contourf(X, Y, Z, levels=levels)

        bar = fig.colorbar(mesh, ax=ax)
        bar.set_label(_axis_label(z, prefix=prefix_z))

    else:
        contours = ax.contour(X, Y, Z, levels=levels)
        ax.clabel(contours, inline=True, fontsize=8)

    if log_y:
        ax.set_yscale("log")

    ax.set_xlabel(_axis_label(x, prefix=prefix_x))
    ax.set_ylabel(_axis_label(y, prefix=prefix_y))

    return fig, ax
