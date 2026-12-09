"""
The help of the browser interface, which is what each field and each
quantity is, the Guide, and what each row of a result is and how its
value was found.

We keep the words apart from moslut.ui so that they are in one place,
and we take what we can from the code itself, the meanings and units of
the quantities from moslut.database and moslut.lut, what each quantity
sets from moslut.calculator and the units and defaults of the block
fields from their forms, so that the help can't drift from what the
page does. The tests hold the rest to the code, as every field, every
quantity the page offers and every row a block returns has to have its
help, every example of the Guide has to calculate and every link of the
Guide has to reach its section.

The help is set as markup on the page, so it is written as HTML, with
the quantities in <code> as they are typed.
"""

import html

from . import calculator, database, scales
from .lut import MOSLUT


# Where the derivations are, which the Guide links to by section.
DESIGN = "https://github.com/ZumZuo/MOSLUT/blob/main/DESIGN.md"
VALIDATION = "https://github.com/ZumZuo/MOSLUT/blob/main/docs/validation.md"


def _design(anchor, text):
    return (
        f'<a href="{DESIGN}#{anchor}" target="_blank" rel="noopener">'
        f"{text}</a>"
    )


def _guide(anchor, text):
    return f'<a href="#guide-{anchor}">{text}</a>'


# ----------------------------------------------------------------------
# How a value is typed
# ----------------------------------------------------------------------

_UNITS_LINK = _guide("units", "Numbers, units and prefixes")

_SPICE = (
    "A voltage in V, where a prefix scales it (m is milli) and the unit "
    "may follow it, so <code>150m</code> and <code>150mV</code> are both "
    "150 mV, and the line under the field says how it was read. "
    f"{_UNITS_LINK} in the Guide lists the prefixes."
)

# How a row's value is typed, which every tab with rows shares.
_ROW_NUMBER = (
    "its value is a number in the quantity's own unit (A for ID, m for L "
    "and W, V for VGS and V*, 1/V for gm/ID and none for a ratio), where "
    "a prefix scales it and the unit may follow it, so 100 µA is "
    "<code>100u</code> or <code>100uA</code>, while <code>100</code> "
    "alone is 100 A. The line under the row says how it was read, and "
    f"{_UNITS_LINK} in the Guide lists the prefixes and the units."
)

TYPING = {
    "spice": _SPICE,
    "spice list": (
        _SPICE + " A comma list (<code>1, 1.5</code>) gives one column "
        "per value."
    ),
    "spice one": _SPICE + " One value only, as the length is swept.",
    "plain": (
        "A number in the unit beside the name, so <code>40</code> in a "
        "field in µA is 40 µA, or one with a prefix or the SI unit (A, m, F "
        "or V) after it, which is then read in SI units, so "
        "<code>40u</code>, <code>40uA</code> and <code>0.04mA</code> are "
        "all 40 µA. The line under the field says how it was read, and "
        f"{_UNITS_LINK} in the Guide lists the prefixes."
    ),
    "percent": (
        "A number in %, with or without the % after it, so <code>2</code> "
        "and <code>2%</code> are both 2 %."
    ),
    "plain no unit": (
        "A number, without a unit, which a prefix scales (<code>1k</code> "
        "is 1000)."
    ),
    "inversion": (
        "g<sub>m</sub>/I<sub>D</sub> in 1/V, or with the chooser set to "
        "V*, V* = 2/(g<sub>m</sub>/I<sub>D</sub>) as a voltage, which a "
        "prefix scales (<code>150m</code> or <code>150mV</code> is 150 mV). "
        "The field starts empty when the chooser is changed, and the line "
        "under it says how it was read."
    ),
    "choice": "Chosen from the list.",
    "rows": (
        "The quantity is chosen from the table its button opens, which "
        "puts the quantities under what they set, and " + _ROW_NUMBER +
        " One row may hold a comma list, which gives one column per value. "
        "A row is added with + Add a quantity and taken away with its "
        "×, and a row left empty is not used."
    ),
    "matching rows": (
        "The quantity is chosen from the table its button opens, and " +
        _ROW_NUMBER + " One value per row. A row is added with + Add a "
        "quantity and taken away with its ×, and a row left empty is "
        "not used."
    ),
    "chart rows": (
        "The quantity is chosen from the table its button opens, and " +
        _ROW_NUMBER + " A number holds it and <code>low:high</code> sweeps it "
        "(<code>100mV:400mV</code>), where only one row of a chart holds a "
        "range (two, on gm/ID and L, draw a map), and only L takes a comma "
        "list, one curve per length."
    ),
    "expressions": (
        "Quantity names (in any case) with + - * / ** and brackets, and "
        "sqrt, log10, log, exp and abs, separated by commas. There is no "
        "π, so 2π is written 6.2832."
    ),
    "expression": (
        "Quantity names (in any case) with + - * / ** and brackets, and "
        "sqrt, log10, log, exp and abs, then Plot or Enter. There is no "
        "π, so 2π is written 6.2832."
    ),
    "filter": "Part of a name or of the words beside it, which keeps only the quantities that hold it.",
    "click": "Clicked, or chosen with the keyboard and Enter.",
}


def _field(label, what, typing, example, guide, unit=None):
    return {
        "label": label,
        "what": what,
        "typing": TYPING.get(typing, typing),
        "example": example,
        "guide": guide,
        "unit": unit,
    }


# ----------------------------------------------------------------------
# The fields of the page's own forms
# ----------------------------------------------------------------------

_CORNER = _field(
    "Corner",
    "The process corner whose tables are used. It appears when the "
    "folder holds the tables of more than one corner, and starts at the "
    "nominal corner.",
    "choice", "typical", "start-header",
)

PAGE_FIELDS = {
    "op.device": _field(
        "Device",
        "The device to work out, the NFET or the PFET, or both, which "
        "works out each from the same facts and puts them side by side "
        "with an N/P column.",
        "choice", "nfet", "op-fill",
    ),
    "op.VDS": _field(
        "VDS",
        "Drain-source voltage of the device, which is held and never "
        "solved. On a PFET it is the source-drain voltage, as the tables "
        "store magnitudes.",
        "spice list", "1.22", "op-fill", unit="V",
    ),
    "op.VSB": _field(
        "VSB",
        "Source-bulk voltage, which is 0 for a source tied to the body. "
        "On a PFET it is the bulk-source voltage.",
        "spice list", "0", "op-fill", unit="V",
    ),
    "op.rows": _field(
        "What is known",
        "One fact about the device in each row. Three facts fix its gate, "
        "its length and its width, and the line under the rows says what "
        "each one sets, or which compete when there is one too many.",
        "rows", "gm/ID 15, L 1u and ID 100u", "op-fill",
    ),
    "op.expressions": _field(
        "Also report",
        "Expressions in the quantities, worked out at the result and shown "
        "at the top of it. They only report, so a quantity to hold is "
        "chosen in a row of What is known instead.",
        "expressions", "gm/cgd_tot, cgd_tot/cgg_tot", "op-fill",
    ),
    "op.use_valid": _field(
        "Restrict to valid region",
        "With yes, a gate found from gm/ID, V* or gm with ID is looked for "
        "only where the device carries at least 1 nA/µm, its gm is "
        "positive and its VDS is above its saturation voltage, and above "
        "50 mV in any case. Other facts are not restricted.",
        "choice", "no", "op-fill",
    ),
    "block.topology": _field(
        "Topology",
        "The building block to analyse, which has a form of its own "
        "beneath.",
        "choice", "Five-transistor OTA", "block-fill",
    ),
    "plot.device": _field(
        "Device",
        "The device this chart draws, the NFET or the PFET, or both, which "
        "draws each as its own family of curves.",
        "choice", "nfet", "plot-fill",
    ),
    "plot.rows": _field(
        "Operating point",
        "What this chart holds and what it sweeps, one thing per row. The "
        "swept row is the x axis, and an empty row is not used.",
        "chart rows", "gm/ID 5:25, L 1u, VDS 1.22 and VSB 0", "plot-fill",
    ),
    "plot.traces": _field(
        "Traces on this chart",
        "The quantities and expressions this chart draws, where clicking "
        "one takes it off the chart.",
        "click", "gm_gds", "plot-fill",
    ),
    "plot.quantities": _field(
        "Quantities",
        "Every quantity the chart's tables carry, grouped by what it sets "
        "as in the rows' tables and with a few words on each, where "
        "Plot beside one puts it on the current chart, and the filter "
        "above narrows the list by name or by those words.",
        "filter", "gain", "plot-fill",
    ),
    "plot.yexpr": _field(
        "Y-Expr",
        "An expression in the quantities to draw on the current chart as "
        "a trace.",
        "expression", "gm/cgd_tot", "plot-fill",
    ),
    "plot.columns": _field(
        "Columns",
        "How many charts sit side by side when there are several.",
        "choice", "1", "plot-fill",
    ),
    "match.device": _field(
        "Device",
        "The device whose length is chosen, the NFET or the PFET.",
        "choice", "nfet", "match-fill",
    ),
    "match.VDS": _field(
        "VDS",
        "Drain-source voltage of the device at every length (source-drain "
        "on a PFET).",
        "spice one", "1.22", "match-fill", unit="V",
    ),
    "match.VSB": _field(
        "VSB",
        "Source-bulk voltage of the device at every length, 0 for a "
        "source tied to the body.",
        "spice one", "0", "match-fill", unit="V",
    ),
    "match.rows": _field(
        "The device, less its length",
        "The facts that set the gate and the width at each length, as on "
        "Operating point but without L, which this tab chooses itself.",
        "matching rows", "gm/ID 10 and ID 20u", "match-fill",
    ),
    "match.target": _field(
        "Mismatch budget",
        "The largest σ(I<sub>D</sub>)/I<sub>D</sub> allowed for one "
        "device. A matched pair is √2 worse, so 1.41 keeps a pair "
        "within 2 %.",
        "percent", "2", "match-fill", unit="%",
    ),
    "corner.topology": _field(
        "Topology",
        "The building block to run at every corner, with the form of "
        "Circuit blocks beneath.",
        "choice", "Five-transistor OTA", "corner-fill",
    ),
    "corner": _CORNER,
}


# ----------------------------------------------------------------------
# The fields of the block forms
#
# What each field is, by its name, and in _BLOCK_FIELD_OWN where a
# block means something of its own by it. The unit, the kind of field
# and the example are the form's own.
# ----------------------------------------------------------------------

_BLOCK_FIELD_WHAT = {
    "device": "The type of the devices the block is built from.",
    "input_device": (
        "The type of the input pair, where the load is of the other type."
    ),
    "ID": "Drain current of the block.",
    "ID_in": "Current into the diode-connected input device M1.",
    "ID_tail": (
        "Tail current, which the input pair shares, so each side carries "
        "half of it."
    ),
    "gm_id": "Inversion level of the devices, which sets their gate.",
    "L": "Channel length of the devices.",
    "ratio": (
        "Output current over input current, which makes the output "
        "device that many times as wide as the input one."
    ),
    "VDS_out": (
        "Drain-source voltage of the output device M2. Left blank, it is "
        "the diode drop, which gives no systematic error."
    ),
    "VSB": "Source-bulk voltage (the body bias) of the devices.",
    "load": (
        "What loads the output, a current source (a device of the other "
        "type), a resistor to the rail, or a diode-connected device."
    ),
    "CL": (
        "Load capacitance at the output, which is added to what the "
        "devices put there."
    ),
    "V_out_dc": (
        "DC level of the output above ground (VSS), where the driver's "
        "VDS is its distance from the driver's own rail, and for a "
        "resistive load it sets the resistor. A diode load sets the "
        "output itself, so the field is hidden with a diode load."
    ),
    "gm_id_load": "Inversion level of the load device.",
    "L_load": "Channel length of the load device.",
    "VDS": "Drain-source voltage of the device.",
    "bulk_to_source": (
        "Whether the bulk is tied to the source, as in a device in a well "
        "of its own, which takes the body effect out of the gain."
    ),
    "gm_id_in": "Inversion level of the input device.",
    "L_in": "Channel length of the input device.",
    "gm_id_cas": "Inversion level of the cascode device.",
    "L_cas": "Channel length of the cascode device.",
    "VDS_in": (
        "Drain-source voltage of the input device M1, which is the "
        "source of the cascode M2 above the rail."
    ),
    "VDS_cas": "Drain-source voltage of the cascode device M2.",
    "gm_id_tail": "Inversion level of the tail current source.",
    "L_tail": "Channel length of the tail current source.",
    "V_tail": (
        "Voltage of the tail node, where the sources of the input pair "
        "meet, which is the tail device's VDS. It has to stay above the "
        "tail's V* for the tail to stay in saturation."
    ),
    "gm_id_load_cas": "Inversion level of the load cascode devices.",
    "L_load_cas": "Channel length of the load cascode devices.",
}

_BLOCK_FIELD_OWN = {
    ("current_mirror", "gm_id"): (
        "Inversion level of both mirror devices, which sets their gate."
    ),
    ("current_mirror", "L"): "Channel length of both mirror devices.",
    ("current_mirror", "VSB"): "Source-bulk voltage of both devices.",
    ("diode_load", "device"): "The type of the diode-connected device.",
    ("diode_load", "ID"): "Current through the diode.",
    ("diode_load", "gm_id"): "Inversion level of the diode.",
    ("diode_load", "L"): "Channel length of the diode.",
    ("common_source", "ID"): "Drain current of the driver and the load.",
    ("common_source", "gm_id"): "Inversion level of the driver M1.",
    ("common_source", "L"): "Channel length of the driver M1.",
    ("common_source", "VSB"): "Source-bulk voltage of the driver M1.",
    ("common_source", "gm_id_load"): (
        "Inversion level of the load device, for a current-source or a "
        "diode load, so the field is hidden with a resistive load."
    ),
    ("common_source", "L_load"): (
        "Channel length of the load device, for a current-source or a "
        "diode load, so the field is hidden with a resistive load."
    ),
    ("source_follower", "ID"): "Current of the follower, from an ideal tail.",
    ("source_follower", "gm_id"): "Inversion level of the follower M1.",
    ("source_follower", "L"): "Channel length of the follower M1.",
    ("source_follower", "VDS"): "Drain-source voltage of the follower M1.",
    ("source_follower", "VSB"): (
        "Source-bulk voltage of the follower, which is how far its source "
        "(the output) sits from its rail while its bulk is on the rail. "
        "With the bulk tied to the source it only sets the output level, "
        "and the device is sized at VSB = 0."
    ),
    ("differential_pair", "gm_id"): (
        "Inversion level of each device of the pair."
    ),
    ("differential_pair", "L"): "Channel length of the pair.",
    ("differential_pair", "VDS"): "Drain-source voltage of each device.",
    ("cascode_stage", "ID"): "Current through the input device and the cascode.",
    ("cascode_stage", "gm_id_in"): "Inversion level of the input device M1.",
    ("cascode_stage", "L_in"): "Channel length of the input device M1.",
    ("ota_5t", "gm_id_in"): "Inversion level of the input pair M1 and M2.",
    ("ota_5t", "L_in"): "Channel length of the input pair.",
    ("ota_5t", "gm_id_load"): (
        "Inversion level of the mirror load M3 and M4, which sets its "
        "diode drop and with it the output's DC level."
    ),
    ("ota_5t", "L_load"): "Channel length of the mirror load.",
    ("telescopic_ota", "gm_id_in"): "Inversion level of the input pair.",
    ("telescopic_ota", "L_in"): "Channel length of the input pair.",
    ("telescopic_ota", "gm_id_cas"): (
        "Inversion level of the input cascodes."
    ),
    ("telescopic_ota", "L_cas"): "Channel length of the input cascodes.",
    ("telescopic_ota", "gm_id_load"): "Inversion level of the load pair.",
    ("telescopic_ota", "L_load"): "Channel length of the load pair.",
}

# The unit of a block field as the page writes it, from the form's own,
# which moslut.ui reads into each field as its unit_label.
FIELD_UNITS = {"uA": "µA", "um": "µm"}


def block_field(block, field):
    """The help of one field of a block form, from its definition."""

    name = field["name"]
    what = _BLOCK_FIELD_OWN.get((block, name)) or _BLOCK_FIELD_WHAT.get(name)

    if field["type"] == "slot":
        typing = "inversion"
    elif field["type"] == "choice":
        typing = "choice"
    else:
        typing = "plain" if field.get("unit") else "plain no unit"

    default = field.get("default")

    if default is None:
        example = "blank, for the block's own default"
    elif field["type"] == "slot":
        example = f"{default:g} (gm/ID), or 150m with the chooser on V*"
    elif isinstance(default, float):
        example = f"{default:g}"
    else:
        example = str((field.get("labels") or {}).get(default, default))

    unit = field.get("unit")

    return _field(
        field["label"], what, typing, example, "block-fill",
        unit=FIELD_UNITS.get(unit, unit),
    )


def fields(forms):
    """
    The help of every field, the page's own and those of the block
    forms `forms` (as moslut.ui.block_forms gives them, with their
    defaults), keyed as the page asks for them.
    """

    found = dict(PAGE_FIELDS)

    for block, form in forms.items():
        for field in form:
            found[f"block.{block}.{field['name']}"] = block_field(block, field)

    return found


# ----------------------------------------------------------------------
# The quantities
# ----------------------------------------------------------------------

# The page's names for quantities that the tables call otherwise.
PAGE_NAMES = {"gm/ID": "gm_id", "V*": "vstar", "ID": "id"}

_GEOMETRY = {
    "W": ("m", "drawn width"),
    "W_eff": (
        "m",
        "effective width, which is the drawn width less the offset "
        "ΔW that the model takes off it",
    ),
}

# What each role is called in a row's table, and what it means in a
# sentence of the help.
ROLES = {
    "gate": {
        "label": "sets the gate",
        "text": (
            "It sets the gate, as VGS, gm/ID and V* do, so beside L only "
            "one of them is given."
        ),
    },
    "length": {
        "label": "sets the length",
        "text": "It sets the length.",
    },
    "width": {
        "label": "sets the width",
        "text": (
            "It scales with the width, so the first such row sets the "
            "width, and a second one counts as its ratio to the first, "
            "which sets the gate or the length (ID with W is a current "
            "density)."
        ),
    },
    "gate or length": {
        "label": "sets the gate or the length",
        "text": (
            "It doesn't depend on the width, so it sets the gate, or the "
            "length when another row sets the gate."
        ),
    },
    "bias": {
        "label": "a bias",
        "text": "It is held at its value under Bias and never solved.",
    },
}

# The order the rows' tables offer the quantities in, within each role,
# with the ones a designer reaches for first, so that the physical
# capacitances come before the intrinsic matrix. Anything not named
# follows in the table's own order.
ORDER = (
    "gm/ID", "V*", "VGS", "L", "VDS", "VSB",
    "ID", "W", "W_eff", "gm", "gds", "gmb", "ro",
    "cgg_tot", "cgs_tot", "cgd_tot", "cgb_tot", "cdb_tot", "csb_tot",
    "gm_gds", "ft", "id_w", "gds_id", "gmb_gm", "gm_w", "gds_w", "cgg_w",
    "ft_est", "vth", "vov", "vdsat", "vdseff",
)


def _unit(text):
    return text.replace("^2", "²")


# A few words on a quantity, for the Quantities list of Plots, where its
# meaning is cut at its first aside, apart from these, whose meaning
# would read the same as another's once cut.
_SHORT = {
    "ft_est": "fT from the intrinsic Cgg",
    "vstar": "gm/ID as a voltage",
    "cgg_w": "intrinsic Cgg per width",
    "vdsat": "saturation voltage",
    "vdseff": "effective drain voltage",
}


def _short(key, meaning):
    if key in _SHORT:
        return _SHORT[key]

    if meaning.startswith("the "):
        meaning = meaning[4:]

    for aside in (" (", ", ", " which"):
        meaning = meaning.split(aside)[0]

    return meaning


def describe(name):
    """
    What a quantity is, as a dict with its "meaning", "short" (a few
    words for a list), "unit",
    "formula" (for a derived quantity, else None), "source" ("stored",
    "derived", "axis" or "geometry") and "role", or None for a name
    that is no quantity.
    """

    key = PAGE_NAMES.get(name, name)
    formula = None

    if name in database.AXIS_MEANINGS:
        unit, meaning = database.AXIS_UNITS[name], database.AXIS_MEANINGS[name]
        source = "axis"

    elif name in _GEOMETRY:
        (unit, meaning), source = _GEOMETRY[name], "geometry"

    elif key in database.BY_KEY:
        quantity = database.BY_KEY[key]
        unit, meaning, source = quantity.unit, quantity.meaning, "stored"

    elif key in MOSLUT.DERIVED_MEANINGS:
        unit, meaning, formula = MOSLUT.DERIVED_MEANINGS[key]
        source = "derived"

    else:
        return None

    return {
        "name": name,
        "key": key,
        "meaning": meaning,
        "short": _short(key, meaning),
        "unit": _unit(unit),
        "formula": formula,
        "source": source,
        "role": calculator.role(name),
    }


def quantities(offered):
    """
    The description of every quantity a device's tables offer, for the
    rows' tables, where `offered` maps each device to the names it offers.
    """

    names = []

    for listed in offered.values():
        names += [name for name in listed if name not in names]

    names += [name for name in PAGE_NAMES if name not in names]

    return {name: describe(name) for name in names}


# The names the rows of What is known and Matching don't offer, as the
# rows give gm_id and vstar as gm/ID and V*, and W_eff follows from W.
# The page reads this list too.
NOT_IN_A_ROW = ("W_eff", "gm_id", "vstar")

# The rows' names that an expression writes otherwise, as it would read
# gm/ID as gm over ID.
_IN_AN_EXPRESSION = {"gm/ID": "gm_id", "V*": "vstar"}


def glossary(offered):
    """
    Every quantity a table can give, in the order the Guide lists them,
    each with whether the tables in use carry it (`offered` maps each
    device to the names its tables offer), whether a row offers it, and
    for gm/ID and V* the name an expression gives them, which is the
    one entry for both names.
    """

    names = ["gm/ID", "V*", "VGS", "VDS", "VSB", "L", "W", "W_eff", "ID"]

    for quantity in database.QUANTITIES:
        if quantity.key != "id":
            names.append(quantity.key)

    names += [name for name in MOSLUT.DERIVED_MEANINGS if name not in names]

    entries = []
    keys = set()

    for name in names:
        entry = describe(name)

        # gm_id and vstar are listed once, as gm/ID and V*.
        if entry["key"] in keys:
            continue

        keys.add(entry["key"])

        # The tables name gm/ID and V* as gm_id and vstar.
        entry["carried"] = {
            device: name in listed or entry["key"] in listed
            for device, listed in offered.items()
        }
        entry["in_row"] = name not in NOT_IN_A_ROW
        entry["written"] = _IN_AN_EXPRESSION.get(name)
        entries.append(entry)

    return entries


# ----------------------------------------------------------------------
# What each row of a result is, and how its value was found
# ----------------------------------------------------------------------

def _what(name):
    """One sentence on what a quantity is, with its unit."""

    found = describe(name)

    if found is None:
        return None

    unit = f", in {found['unit']}" if found["unit"] else ", without a unit"
    meaning = found["meaning"]

    return meaning[0].upper() + meaning[1:] + unit + "."


def _scaled(power, width_given, width_by):
    """How a value read at the characterised width came to this width."""

    if not power:
        return "It doesn't depend on the width."

    if not width_given:
        return (
            "It is that of the characterised width, as no row sets the "
            "width."
        )

    by = f"<code>{html.escape(width_by)}</code>" if width_by else "the width row"
    factor = {1: "r", -1: "1/r"}.get(power, f"r<sup>{power:g}</sup>")

    return (
        f"It is then scaled to this width by {factor}, where r = "
        f"W<sub>eff</sub>/W<sub>eff,char</sub>, which {by} sets."
    )


def _read(context):
    """
    How a stored quantity is read at the point, where a gate solved from
    gm/ID (or V*, or gm with ID) is solved at each grid corner around
    the point and averaged, and every quantity is read in the same way.
    """

    if context.get("gate_by_gm_id"):
        return (
            "read from the table at the gate that each grid corner around "
            "the point solves for, and averaged over the corners as the "
            "gate is"
        )

    return (
        "read from the table at this operating point, by linear "
        "interpolation between its grid points"
    )


def calculation_row(key, *, at, section, context, expression=None, shown=None):
    """
    The help of one row of a calculator result, as {"what", "how"}.

    `at` is the row's tag ("given", "solved" or ""), `section` its
    section, and `context` says how the point was found, with
    "width_given", "width_by" (the row that set the width), "gate",
    "length" and "together" (the rows that set them, as the plan of the
    facts names them), "gate_by_gm_id" (whether the gate's row is solved
    by the table's gm/ID solve, as gm/ID, V* and gm with ID are), "forms" (how the table gives each terminal
    capacitance), "partner" (the overlap or junction of each intrinsic
    capacitance) and "dW" (the offset of the drawn width, as text).
    """

    width_given = context["width_given"]
    width_by = context.get("width_by")

    if expression is not None:
        shown = shown or {}
        what = f"The expression <code>{expression}</code> of Also report."

        if shown.get("close"):
            close = shown["close"]
            name = {"gm_id": "gm/ID", "vstar": "V*"}.get(close, close)
            found = describe(name)
            meaning = f" ({found['short']})" if found else ""
            what += (
                f" It is close to <code>{html.escape(name)}</code>{meaning}, "
                f"which takes W<sub>eff</sub> where this takes the drawn W."
            )

        at_width = (
            "Worked out at the result, with each quantity in it at "
            + ("the sized width" if width_given
               else "the characterised width, as no row sets the width")
            + "."
        )

        if shown.get("like"):
            how = (
                f"{at_width} Its unit follows from those of its "
                f"quantities, as the expression combines them."
            )
        else:
            how = (
                f"{at_width} It is shown without a unit, as its value is in "
                "the SI units of its quantities combined as the expression "
                "combines them, so gm/cgd_tot is in S/F, which is 1/s."
            )

        return {"what": what, "how": how}

    name = {"gm_id": "gm/ID", "vstar": "V*"}.get(key, key)
    what = _what(name) or _what(key)
    power = calculator.width_power(key) if key not in ("VGS", "L") else 0

    if key in ("VDS", "VSB"):
        return {"what": what, "how": "Given under Bias."}

    if at == "given":
        how = "Given in a row of What is known."

        if key == "W":
            how += " W<sub>eff</sub> is this less ΔW."

        return {"what": what, "how": how}

    if at == "solved" and key == "VGS":
        if context.get("together"):
            first, second = context["together"]
            how = (
                f"Solved for, with L, so that <code>{first}</code> and "
                f"<code>{second}</code> both hold."
            )
        elif context.get("gate_by_gm_id"):
            gate = context["gate"]
            if gate == "gm/ID":
                typed = "gm/ID"
            elif gate == "V*":
                typed = "V* (as gm/ID = 2/V*)"
            else:
                # gm with ID, in either order, as the plan labels it.
                first, _, second = gate.partition(" with ")
                typed = (
                    f"<code>{html.escape(first)}</code> with "
                    f"<code>{html.escape(second)}</code>, which together are "
                    f"gm/ID,"
                )
            how = (
                f"Solved from {typed} by the table's own solve, at each "
                f"grid corner around the point, which are then averaged."
            )
        elif context.get("gate"):
            how = (
                f"Solved for, as the gate at which "
                f"<code>{html.escape(context['gate'])}</code> holds, by a "
                f"search over "
                f"the table's gate voltages refined by Brent's method."
            )
        else:
            how = "Solved for from the facts."

        return {"what": what, "how": how}

    if at == "solved" and key == "L":
        if context.get("together"):
            first, second = context["together"]
            how = (
                f"Solved for, with VGS, so that <code>{first}</code> and "
                f"<code>{second}</code> both hold."
            )
        elif context.get("length"):
            how = (
                f"Solved for, as the length at which "
                f"<code>{html.escape(context['length'])}</code> holds, by a "
                f"search over "
                f"the characterised lengths refined by Brent's method."
            )
        else:
            how = "Solved for from the facts."

        return {"what": what, "how": how}

    if key == "W":
        by = f"<code>{html.escape(width_by)}</code>" if width_by else "the width row"

        if not width_given:
            return {
                "what": what,
                "how": "The characterised width, as no row sets the width.",
            }

        # r is the ratio of the widths, which the row's value gives
        # through the power of the width that its quantity scales with.
        p = calculator.width_power(width_by) if width_by else 1

        if p == 1:
            r = f"{by} over its value at the characterised width"
        elif p == -1:
            r = f"its value at the characterised width over {by}"
        else:
            r = (
                f"({by} over its value at the characterised "
                f"width)<sup>1/{p:g}</sup>"
            )

        return {
            "what": what,
            "how": (
                f"Solved for from {by}, as r = {r}, W<sub>eff</sub> = r "
                f"W<sub>eff,char</sub> and W = W<sub>eff</sub> + ΔW."
            ),
        }

    if key == "W_eff":
        return {
            "what": what,
            "how": f"The drawn W less ΔW = {context['dW']}.",
        }

    if key == "area":
        return {
            "what": "Gate area of the device, in µm².",
            "how": "W L, with the drawn W and L.",
        }

    scaled = _scaled(power, width_given, width_by)

    if key.endswith("_tot"):
        form = context["forms"].get(key[:-4])
        parts = database.TOTALS_FROM_PARTS.get(key)

        if form == "stored" or not parts:
            how = f"The total the table stores, {_read(context)}."
        else:
            terms = " + ".join(
                f"|{part}|" if index == 0 else part
                for index, part in enumerate(parts)
            )
            how = (
                f"Assembled from the table's parts as {terms}, each "
                f"{_read(context)}."
            )

        return {"what": what, "how": f"{how} {scaled}"}

    if section == "Capacitance":
        partner = context["partner"].get(key)
        form = context["forms"].get(key)

        if form == "intrinsic" or partner is None:
            how = (
                f"The magnitude of the intrinsic {key}, {_read(context)}, as "
                f"the table has no overlap or junction for it."
            )
        else:
            how = (
                f"|{key}| + {partner}, the intrinsic term with its overlap "
                f"or junction, {_read(context)}."
            )

        return {"what": what, "how": f"{how} {scaled}"}

    found = describe(name) or describe(key)

    if found is not None and found["formula"]:
        how = f"Worked out as {found['formula']} from the table's values at this operating point."
    elif found is not None and found["source"] == "stored":
        how = _read(context)
        how = how[0].upper() + how[1:] + "."
        if database.BY_KEY[found["key"]].group == "matrix":
            how += " It keeps the model's sign."
    else:
        how = "Read off the solved point."

    return {"what": what or "A quantity of the result.", "how": f"{how} {scaled}"}


# ----------------------------------------------------------------------
# The rows of a block result
#
# What each metric is, by its name, and how it is worked out, in
# _METRIC_HOW where every block works it out in the same way and in
# _METRIC_OWN where a block has a formula of its own. The tests hold
# these to every key a block returns.
# ----------------------------------------------------------------------

_G = "g<sub>m</sub>"
_GDS = "g<sub>ds</sub>"
_GMID = "g<sub>m</sub>/I<sub>D</sub>"
_NODE = "from the node rule at the sized widths (Capacitance, in the Guide)"

_METRIC_WHAT = {
    "Av": "Small-signal voltage gain at DC.",
    "Av_db": "The voltage gain in decibels.",
    "Av_ideal_load": "Voltage gain with an ideal load of infinite impedance.",
    "Gm": "Transconductance of the stage, from the input voltage to the output current, in S.",
    "G_out": "Conductance at the output node, in S.",
    "Rout": "Output resistance, in Ω.",
    "R": "Load resistance, in Ω.",
    "R_down": "Resistance looking down into the input cascode, in Ω.",
    "R_up": "Resistance looking up into the load cascode, in Ω.",
    "gain_boost": "How many times the cascode multiplies the input device's r<sub>o</sub>.",
    "gm": "Transconductance of the device, in S.",
    "gds": "Output conductance of the device, in S.",
    "gmb": "Body transconductance of the device, in S.",
    "gm_gds": "Intrinsic gain of the device.",
    "gmb_gm": "Body transconductance of the device over its g<sub>m</sub>.",
    "g_out": "Conductance looking into the diode, in S.",
    "r_out": "Resistance looking into the diode, in Ω.",
    "gm_in": "Transconductance of the input device M1, in S.",
    "gm_cas": "Transconductance of the cascode M2, in S.",
    "gmb_cas": "Body transconductance of the cascode M2, in S.",
    "ro_in": "Output resistance of the input device M1, in Ω.",
    "ro_cas": "Output resistance of the cascode M2, in Ω.",
    "gds_in": "Output conductance of one input device, in S.",
    "gds_load": "Output conductance of one load device, in S.",
    "gm_out": "Transconductance of the output device M2, in S.",
    "gds_out": "Output conductance of the output device M2, in S.",
    "ro_out": "Output resistance of the output device M2, in Ω.",
    "gm_gds_out": "Intrinsic gain of the output device M2.",
    "GBW": "Gain-bandwidth product, in Hz.",
    "f_3db": "Frequency at which the gain is 3 dB below its DC value, in Hz.",
    "f_p_mirror": "Frequency of the pole at the mirror node, in Hz.",
    "f_p2": "Frequency of the pole at the node between M1 and the cascode, in Hz.",
    "SR": "Slew rate of the output, in V/µs.",
    "PM_est": "Estimated phase margin, in degrees.",
    "ft_in": "Transit frequency of the input device, in Hz.",
    "C_out": "Capacitance of the output node, in F.",
    "C_in": "Capacitance looking into the input, in F.",
    "C_x": "Capacitance of the node between M1 and the cascode, in F.",
    "C_mirror": "Capacitance of the mirror node, in F.",
    "CL": "Load capacitance, in F.",
    "VDS_out": "Drain-source voltage of the output device, in V.",
    "V_diode": "Diode drop of M1, where its VGS equals its VDS, in V.",
    "V_in": "Voltage of the input node, the gate and drain of M1, in V.",
    "bias_residual": "VGS less VDS of the diode after its solve, which should be about zero, in V.",
    "VDS": "Drain-source voltage of the device, in V.",
    "VGS": "Gate-source voltage of the device, in V.",
    "V_out_dc": "DC level of the output, in V.",
    "V_drain": "Voltage of the follower's drain, in V.",
    "V_in_dc": "DC level of the input, in V.",
    "V_shift": "Level shift from the input to the output, in V.",
    "V_gs": "Gate-source voltage of each device of the pair, in V.",
    "VSB_cas": "Source-bulk voltage of the cascode, in V.",
    "V_bias_cas": "Gate voltage the cascode needs, in V.",
    "VDS_in": "Drain-source voltage of the input pair, in V.",
    "V_bias_tail": "Gate voltage the tail needs, in V.",
    "V_drop_load": "Diode drop of the mirror load, in V.",
    "V_icm": "Input common-mode level that puts the tail node at V<sub>tail</sub>, in V.",
    "V_tail": "Voltage of the tail node, in V.",
    "V_drop": "Diode drop, in V.",
    "V_node": "Voltage of the diode's node, in V.",
    "V_headroom_in": "Headroom the input side takes, in V.",
    "V_out_max": "Highest output level at which the devices stay in saturation, in V.",
    "V_out_min": "Lowest output level at which the devices stay in saturation, in V.",
    "output_compliance": "Output range of the mirror, in V.",
    "vov": "Gate overdrive of M1, in V.",
    "vstar": "V* of the device, the inversion level as a voltage, in V.",
    "swing": "Output swing, in V.",
    "output_swing": "Output swing, in V.",
    "ICMR": "Width of the input common-mode range, in V.",
    "ICMR_max": "Highest input common-mode level, in V.",
    "ICMR_min": "Lowest input common-mode level, in V.",
    "V_diff_linear": "Differential input over which the pair is about linear, in V.",
    "V_stack": "Headroom the stack of M1 and M2 takes, in V.",
    "V_stack_required": "Supply the stack of devices needs, in V.",
    "V_headroom_spare": "Supply left over above what the stack needs, in V.",
    "ID_in": "Input current, in A.",
    "ID_out": "Output current, in A.",
    "ID_out_ideal": "Output current of an ideal mirror, in A.",
    "m_out": "Number of unit devices the output is built of.",
    "mirror_error": "Systematic error of the output current.",
    "power": "Power drawn from the supply, in W.",
    "ratio": "Output current over input current.",
    "ID": "Drain current, in A.",
    "ID_branch": "Current in each branch, in A.",
    "ID_tail": "Tail current, in A.",
    "L": "Channel length, in m.",
    "L_in": "Channel length of the input device, in m.",
    "L_cas": "Channel length of the cascode, in m.",
    "L_load": "Channel length of the load device, in m.",
    "L_tail": "Channel length of the tail device, in m.",
    "L_load_cas": "Channel length of the load cascode, in m.",
    "W": "Drawn width of the device, in m.",
    "W_in": "Drawn width of the input device, in m.",
    "W_in_eff": "Effective width of the input device, in m.",
    "W_out": "Drawn width of the output device, in m.",
    "W_out_eff": "Effective width of the output device, in m.",
    "W_unit": "Drawn width of one unit device, which is M1, in m.",
    "W_cas": "Drawn width of the cascode, in m.",
    "W_load": "Drawn width of the load device, in m.",
    "W_tail": "Drawn width of the tail device, in m.",
    "W_load_cas": "Drawn width of the load cascode, in m.",
    "area": "Gate area of the block, in µm².",
    "sigma_id_rel": "Relative current mismatch, one standard deviation.",
    "sigma_vth_in": "Threshold mismatch of M1, one standard deviation, in V.",
    "sigma_vth_out": "Threshold mismatch of M2, one standard deviation, in V.",
    "sigma_offset": "Input offset voltage, one standard deviation, in V.",
    "vn_in": "Input-referred thermal noise density, in V/√Hz.",
    "vn_out": "Output thermal noise density, in V/√Hz.",
    "body_effect_loss": "Share of the gain that the body effect takes.",
    "load": "The kind of load chosen.",
}

_SIZED = (
    f"W<sub>eff</sub> + ΔW, where W<sub>eff</sub> = I<sub>D</sub>/(I<sub>D</sub>/W) "
    f"with the current density read where the device's {_GMID} puts its gate."
)

_METRIC_HOW = {
    "Av_db": "20 log<sub>10</sub>|A<sub>v</sub>|.",
    "Rout": "1/G<sub>out</sub>.",
    "gm": f"({_GMID}) I<sub>D</sub> of the sized device.",
    "gds": f"{_G}/({_G}/{_GDS}), with {_G}/{_GDS} read from the table at the device's point.",
    "gmb": f"(g<sub>mb</sub>/{_G}) {_G}, read from the table at the device's point.",
    "gm_gds": "Read from the table at the device's point.",
    "gmb_gm": "Read from the table at the device's point.",
    "GBW": "G<sub>m</sub>/(2π C<sub>out</sub>), for a single dominant pole.",
    "f_3db": "1/(2π R<sub>out</sub> C<sub>out</sub>), for a single dominant pole.",
    "SR": "I<sub>tail</sub>/C<sub>out</sub>.",
    "ft_in": (
        f"{_G}/(2π C<sub>gg,total</sub>) of the input device, or with its "
        f"intrinsic C<sub>gg</sub>, and a warning, on a table without the "
        f"overlaps."
    ),
    "CL": "Given in the form.",
    "power": "The supply VDD times the current drawn from it.",
    "area": "The sum of W L over the devices, where each of a matched pair counts.",
    "vstar": f"2/({_GMID}) of the device.",
    "vn_in": (
        f"√(4kTγ/{_G}) of the input device, with γ = 2/3 and "
        f"T = 300 K and the load's noise referred to the input. Flicker noise "
        f"is not modelled."
    ),
    "ID": "Given in the form.",
    "ID_in": "Given in the form.",
    "ID_tail": "Given in the form.",
    "ID_branch": "Half of the tail current.",
    "load": "Chosen in the form.",
    "L": "Given in the form.",
    "L_in": "Given in the form.",
    "L_cas": "Given in the form.",
    "L_load": "Given in the form.",
    "L_tail": "Given in the form.",
    "L_load_cas": "Given in the form.",
    "W": _SIZED,
    "W_in": _SIZED,
    "W_cas": _SIZED,
    "W_load": _SIZED,
    "W_tail": _SIZED,
    "W_load_cas": _SIZED,
    "VGS": f"Solved from the device's {_GMID} at its VDS and VSB.",
    "VDS": "Given in the form.",
    "V_tail": "Given in the form, or V* of the tail plus 50 mV when left blank.",
    "V_out_max": "The output range over which each device keeps at least its V* across it.",
    "V_out_min": "The output range over which each device keeps at least its V* across it.",
}

_PELGROM = (
    "σ(V<sub>T</sub>) = A<sub>VT</sub>/√A<sub>mis</sub> over the "
    "device's mismatch area A<sub>mis</sub>"
)

_G1 = "g<sub>m1</sub>"


def _ends(first, second):
    """
    The help of V_out_min and V_out_max (or of the ends of another
    range), from the two limits the block takes, as which of them is the
    lower depends on the device type.
    """

    return {
        which: (
            f"The {word} of {first} and {second}, as which of them is the "
            f"{word} depends on the device type."
        )
        for which, word in (("min", "lower"), ("max", "higher"))
    }


_MIRROR_ENDS = _ends("V* of M1 from the mirror's rail", "the other rail")
_CS_ENDS = _ends(
    "V* of M1 from M1's rail",
    "V* of the load from the load's rail (the load's rail itself, for a "
    "resistor)",
)
# V_stack puts M1 at its V*, while the form holds M1 at its Input VDS,
# which V_bias_cas is reported for, so the end the stack sets says that
# it takes the cascode's bias as lowered.
_CASCODE_ENDS = {
    which: text + (
        " V<sub>stack</sub> takes the cascode's bias as lowered to put M1 "
        "at its V*, while with the bias reported as V<sub>bias,cas</sub>, "
        "which holds M1 at the form's Input VDS, M2 leaves saturation at "
        "Input VDS + V* of M2 from M1's rail."
    )
    for which, text in _ends(
        "V<sub>stack</sub> from M1's rail", "the other rail"
    ).items()
}
_OTA_ENDS = _ends(
    "V<sub>tail</sub> + V* of the pair, from the pair's rail",
    "V* of the mirror from the load rail",
)
_ICMR_ENDS = _ends(
    "V* of the tail + VGS of the pair, from the pair's rail",
    "V<sub>TH</sub> of the pair beyond V<sub>out,DC</sub>, away from the "
    "pair's rail, which is the square-law edge of saturation",
)
_TELESCOPIC_ENDS = _ends(
    "V<sub>tail</sub> + V* of M1 + V* of M2, from the pair's rail",
    "V* of M4 + V* of M3 from the load rail",
)

_METRIC_OWN = {
    "current_mirror": {
        "ID_out": "(I<sub>D</sub>/W) read at M1's VGS and the output VDS, times W<sub>eff</sub> of M2.",
        "ID_out_ideal": "The ratio times I<sub>in</sub>.",
        "mirror_error": (
            "I<sub>out</sub>/(ratio I<sub>in</sub>) - 1, which comes from the "
            "output VDS differing from the diode drop."
        ),
        "m_out": "The ratio, when it is a whole number, so M2 is that many copies of M1.",
        "ratio": "Given in the form.",
        "gm_out": "(g<sub>m</sub>/W) read at M1's VGS and the output VDS, times W<sub>eff</sub> of M2.",
        "gds_out": "(g<sub>ds</sub>/W) read at M1's VGS and the output VDS, times W<sub>eff</sub> of M2.",
        "ro_out": "1/g<sub>ds,out</sub>.",
        "gm_gds_out": "g<sub>m,out</sub>/g<sub>ds,out</sub>.",
        "W_unit": _SIZED,
        "W_in": _SIZED,
        "W_in_eff": f"I<sub>in</sub>/(I<sub>D</sub>/W) at M1's {_GMID} and diode drop.",
        "W_out": "W<sub>eff</sub> of M2 + ΔW.",
        "W_out_eff": "The ratio times W<sub>eff</sub> of M1.",
        "V_diode": f"Solved as the VDS at which the gate found from {_GMID} equals VDS.",
        "V_in": "The diode drop from the rail.",
        "V_headroom_in": "VGS of M1.",
        "bias_residual": "VGS - VDS of M1 after the diode solve.",
        "VDS_out": "Given in the form, or the diode drop when left blank.",
        "V_out_min": _MIRROR_ENDS["min"],
        "V_out_max": _MIRROR_ENDS["max"],
        "output_compliance": "The supply less V* of M1.",
        "vstar": f"2/({_GMID}) of M1.",
        "vov": "Read from the table at M1's point.",
        "sigma_vth_in": _PELGROM + " of M1.",
        "sigma_vth_out": _PELGROM + " of M2.",
        "sigma_id_rel": (
            "√(σ<sub>1</sub>² + σ<sub>2</sub>²) of the two "
            "devices' σ(I<sub>D</sub>)/I<sub>D</sub>, each by Pelgrom's law "
            "over its mismatch area, as on Matching."
        ),
        "power": "VDD (I<sub>in</sub> + I<sub>out</sub>).",
        "area": "(W<sub>in</sub> + W<sub>out</sub>) L.",
    },
    "diode_load": {
        "V_drop": f"Solved as the VDS at which the gate found from {_GMID} equals VDS.",
        "V_node": "The diode drop from the rail.",
        "g_out": f"{_G} + {_GDS}, as its source and bulk are on the rail.",
        "r_out": "1/g<sub>out</sub>.",
        "area": "W L.",
    },
    "common_source": {
        "Av": (
            f"-({_GMID})/({_GDS}/I<sub>D</sub> of M1 + {_GDS}/I<sub>D</sub> of "
            f"the load), the ratio form in which the current cancels, with the "
            f"load's {_GMID} added for a diode and 1/(I<sub>D</sub> R) for a "
            f"resistor."
        ),
        "Gm": f"{_G} of M1.",
        "G_out": (
            f"{_GDS} of M1 plus that of the load, with {_G} of a diode load or "
            f"1/R of a resistor."
        ),
        "R": "|rail - V<sub>out,DC</sub>|/I<sub>D</sub>.",
        "C_out": (
            f"C<sub>L</sub> + M1's drain with its gate held + the load's drain "
            f"with its gate held (the whole node of a diode load, nothing for a "
            f"resistor), {_NODE}."
        ),
        "C_in": (
            "C<sub>gs,total</sub> + C<sub>gb</sub> + C<sub>gd,total</sub>"
            "(1 + |A<sub>v</sub>|), whose Miller term takes the DC gain, so it "
            "holds well below f<sub>3dB</sub>."
        ),
        "GBW": f"{_G} of M1/(2π C<sub>out</sub>), for a single dominant pole.",
        "V_out_dc": "Given in the form, or a diode drop from the load's rail for a diode load.",
        "V_out_min": _CS_ENDS["min"],
        "V_out_max": _CS_ENDS["max"],
        "swing": "V<sub>out,max</sub> - V<sub>out,min</sub>.",
        "VGS": f"Solved from M1's {_GMID} at its VDS and VSB.",
        "VDS": "V<sub>out,DC</sub> from M1's rail.",
        "vn_in": (
            f"√(4kTγ/{_G1} + the load's noise current over "
            f"{_G1}²), where an active load gives "
            f"4kTγ{_G},load and a resistor 4kT/R, with γ = 2/3 and "
            f"T = 300 K."
        ),
        "vn_out": "v<sub>n,in</sub> |A<sub>v</sub>|.",
        "power": "VDD I<sub>D</sub>.",
        "area": "W L of M1 plus that of the load device.",
    },
    "source_follower": {
        "Av": (
            f"{_G}/({_G} + g<sub>mb</sub> + {_GDS} + G<sub>load</sub>), where "
            f"g<sub>mb</sub> is 0 with the bulk tied to the source."
        ),
        "G_out": (
            f"{_G} + g<sub>mb</sub> + {_GDS} + G<sub>load</sub>, where the "
            f"page's tail is ideal, so G<sub>load</sub> = 0."
        ),
        "C_out": f"C<sub>L</sub> + the follower's source node with its gate following the output, {_NODE}.",
        "f_3db": (
            f"Where |({_G} + sC<sub>gs</sub>)/(G<sub>out</sub> + s(C<sub>out</sub> "
            f"+ C<sub>gs</sub>))| falls 3 dB below its DC value, with C<sub>gs</sub> "
            f"the coupling of the gate onto the output, and left out above the "
            f"device's f<sub>T</sub>."
        ),
        "body_effect_loss": "g<sub>mb</sub>/(g<sub>m</sub> + g<sub>mb</sub>).",
        "V_shift": "VGS of the follower.",
        "V_out_dc": "VSB from the rail, as the output is the follower's source.",
        "V_in_dc": "VSB + VGS, from the rail.",
        "V_drain": "VSB + VDS, from the rail.",
        "vn_in": f"√(4kTγ/{_G}), with γ = 2/3 and T = 300 K.",
        "power": "VDD I<sub>D</sub>.",
        "area": "W L.",
    },
    "differential_pair": {
        "Gm": f"{_G} of one device, which is the pair's differential transconductance.",
        "V_gs": f"Solved from the pair's {_GMID} at its VDS.",
        "V_diff_linear": "√2 V*, the square-law estimate, which is optimistic in weak inversion.",
        "sigma_offset": (
            "√2 σ(V<sub>T</sub>), where σ(V<sub>T</sub>) = "
            "A<sub>VT</sub>/√A<sub>mis</sub> over the mismatch area "
            "A<sub>mis</sub> of one device."
        ),
        "vn_in": f"√(2 × 4kTγ/{_G}), the two devices' thermal noise.",
        "power": "VDD I<sub>tail</sub>.",
        "area": "2 W L.",
    },
    "cascode_stage": {
        "Gm": f"{_G} of the input device M1.",
        "Rout": "r<sub>o,in</sub>(1 + gain boost) + r<sub>o,cas</sub>.",
        "gain_boost": "(g<sub>m,cas</sub> + g<sub>mb,cas</sub>) r<sub>o,cas</sub>.",
        "Av_ideal_load": "-g<sub>m,in</sub> R<sub>out</sub>, with a load of infinite impedance.",
        "Av_db": "20 log<sub>10</sub>(g<sub>m,in</sub> R<sub>out</sub>).",
        "C_x": f"M1's drain and M2's source, each with its gate held, {_NODE}.",
        "f_p2": "(g<sub>m,cas</sub> + g<sub>mb,cas</sub>)/(2π C<sub>x</sub>).",
        "V_stack": "V* of M1 + V* of M2.",
        "V_out_min": _CASCODE_ENDS["min"],
        "V_out_max": _CASCODE_ENDS["max"],
        "V_bias_cas": "VDS of M1 + VGS of M2, from the rail.",
        "VSB_cas": "VDS of M1, as M2's source is M1's drain, held to the table's largest VSB with a warning.",
        "gm_in": f"({_GMID}) I<sub>D</sub> of M1.",
        "gm_cas": f"({_GMID}) I<sub>D</sub> of M2.",
        "gmb_cas": "(g<sub>mb</sub>/g<sub>m</sub>) g<sub>m</sub> of M2, read from the table.",
        "ro_in": "1/g<sub>ds</sub> of M1.",
        "ro_cas": "1/g<sub>ds</sub> of M2.",
        "power": "VDD I<sub>D</sub>.",
        "area": "W<sub>in</sub> L<sub>in</sub> + W<sub>cas</sub> L<sub>cas</sub>.",
    },
    "ota_5t": {
        "Av": (
            f"({_GMID} of the pair)/({_GDS}/I<sub>D</sub> of the pair + "
            f"{_GDS}/I<sub>D</sub> of the mirror), which is "
            f"{_G1} R<sub>out</sub>."
        ),
        "Gm": f"{_G} of one input device.",
        "G_out": f"{_GDS} of M2 + {_GDS} of M4.",
        "gds_in": f"{_G}/({_G}/{_GDS}) of the input pair.",
        "gds_load": f"{_G}/({_G}/{_GDS}) of the mirror load.",
        "C_out": f"C<sub>L</sub> + the drains of M2 and M4 with their gates held, {_NODE}.",
        "f_3db": "GBW/A<sub>v</sub>, which is 1/(2π R<sub>out</sub> C<sub>out</sub>).",
        "C_mirror": f"The diode M3, the gate of M4 with its drain held and the drain of M1, {_NODE}.",
        "f_p_mirror": "g<sub>m3</sub>/(2π C<sub>mirror</sub>).",
        "PM_est": "90° - atan(GBW/f<sub>p,mirror</sub>), which counts the mirror pole only.",
        "V_drop_load": f"Solved as the VDS at which the gate found from the mirror's {_GMID} equals VDS.",
        "V_out_dc": "The mirror's diode drop from the load rail.",
        "VDS_in": "V<sub>out,DC</sub> - V<sub>tail</sub>, from the rail.",
        "V_icm": "V<sub>tail</sub> + VGS of the pair, from the pair's rail.",
        "V_bias_tail": "VGS of the tail, from its rail.",
        "ICMR_min": _ICMR_ENDS["min"],
        "ICMR_max": _ICMR_ENDS["max"],
        "ICMR": "ICMR<sub>max</sub> - ICMR<sub>min</sub>.",
        "V_out_min": _OTA_ENDS["min"],
        "V_out_max": _OTA_ENDS["max"],
        "output_swing": "V<sub>out,max</sub> - V<sub>out,min</sub>.",
        "sigma_offset": (
            "√(2σ(V<sub>T</sub>)<sub>1</sub>² + 2(g<sub>m3</sub>/"
            "g<sub>m1</sub>)² σ(V<sub>T</sub>)<sub>3</sub>²), "
            "with " + _PELGROM + "."
        ),
        "vn_in": (
            f"√(2 × 4kTγ/{_G1} × (1 + "
            f"γ<sub>load</sub>g<sub>m3</sub>/(γ {_G1}))), with "
            f"γ = 2/3 and T = 300 K."
        ),
        "power": "VDD I<sub>tail</sub>.",
        "area": "2 W<sub>in</sub>L<sub>in</sub> + 2 W<sub>load</sub>L<sub>load</sub> + W<sub>tail</sub>L<sub>tail</sub>.",
    },
    "telescopic_ota": {
        "Av": "G<sub>m</sub> R<sub>out</sub>.",
        "Gm": f"{_G} of one input device.",
        "R_down": "r<sub>o1</sub>(1 + (g<sub>m2</sub> + g<sub>mb2</sub>) r<sub>o2</sub>) + r<sub>o2</sub>.",
        "R_up": "r<sub>o4</sub>(1 + (g<sub>m3</sub> + g<sub>mb3</sub>) r<sub>o3</sub>) + r<sub>o3</sub>.",
        "Rout": "R<sub>down</sub> in parallel with R<sub>up</sub>.",
        "C_out": f"C<sub>L</sub> + the drains of the two cascodes with their gates held, {_NODE}.",
        "f_3db": "GBW/A<sub>v</sub>, which is 1/(2π R<sub>out</sub> C<sub>out</sub>).",
        "V_stack_required": (
            "V<sub>tail</sub> plus the VDS given to each of the four devices "
            "above it, which is its V* + 50 mV, or the table's lowest VDS when "
            "that is more."
        ),
        "V_headroom_spare": "VDD - V<sub>stack,req</sub>.",
        "V_out_min": _TELESCOPIC_ENDS["min"],
        "V_out_max": _TELESCOPIC_ENDS["max"],
        "output_swing": "V<sub>out,max</sub> - V<sub>out,min</sub>.",
        "V_bias_cas": "V<sub>tail</sub> + VDS of M1 + VGS of M2, from the pair's rail.",
        "V_icm": "V<sub>tail</sub> + VGS of M1, from the pair's rail.",
        "vn_in": (
            f"√(2 × 4kTγ/{_G1} × (1 + "
            f"γ<sub>load</sub>g<sub>m4</sub>/(γ {_G1}))), with "
            f"γ = 2/3 and T = 300 K."
        ),
        "power": "VDD I<sub>tail</sub>.",
        "area": "2 W L of each of the four matched pairs + W L of the tail.",
    },
}


def block_row(block, key):
    """The help of one row of a block result, as {"what", "how"}."""

    how = _METRIC_OWN.get(block, {}).get(key) or _METRIC_HOW.get(key)

    return {"what": _METRIC_WHAT.get(key), "how": how}


_DEVICE_HOW = {
    "W": "W<sub>eff</sub> + ΔW.",
    "W_eff": (
        "I<sub>D</sub>/(I<sub>D</sub>/W), with the current density read where "
        f"its {_GMID} puts the gate."
    ),
    "L": "Given in the form.",
    "ID": "The device's current, from the form.",
    "gm_id": "Given in the form, as gm/ID or as V*.",
    "VGS": f"Solved from its {_GMID} at its VDS and VSB, where a diode's VDS is its VGS.",
    "vstar": f"2/({_GMID}).",
    "gm": f"({_GMID}) I<sub>D</sub>.",
    "ro": f"1/{_GDS}, with {_GDS} = {_G}/({_G}/{_GDS}) from the table.",
}

_MIRROR_OUTPUT = (
    "M2 shares M1's gate, so this is read from the table at M1's VGS and "
    "the output VDS, at the width that the ratio gives, rather than sized."
)


def device_row(block, instance, key):
    """The help of one row of a sized device under Devices."""

    what = _what({"gm_id": "gm/ID", "vstar": "V*"}.get(key, key))

    if block == "current_mirror" and instance == "M2" and key not in ("L", "W"):
        how = {
            "W_eff": "The ratio times W<sub>eff</sub> of M1.",
            "VGS": "M1's VGS, as M2 shares its gate.",
        }.get(key, _MIRROR_OUTPUT)

        return {"what": what, "how": how}

    return {"what": what, "how": _DEVICE_HOW.get(key)}


_MATCHING_HOW = {
    "L": (
        "The shortest characterised length whose "
        "σ(I<sub>D</sub>)/I<sub>D</sub> meets the budget."
    ),
    "W": "The drawn width, solved from the rows at that length.",
    "gm_id": f"The {_GMID} of the point solved at that length.",
    "sigma_id_rel": (
        "√((g<sub>m</sub>/I<sub>D</sub> σ(V<sub>T</sub>))² + "
        "(σ(β)/β)²), with σ(V<sub>T</sub>) = "
        "A<sub>VT</sub>/√A<sub>mis</sub> and σ(β)/β = "
        "A<sub>β</sub>/√A<sub>mis</sub> over the mismatch area "
        "A<sub>mis</sub> = (L - ΔL<sub>mis</sub>)(W - ΔW<sub>mis</sub>)."
    ),
    "sigma": "As for the chosen length, at each length.",
    "gm_gds": "Read off the point solved at that length.",
    "gain": "Read off the point solved at that length, to the nearest whole number.",
    "area": "W L of one device, with the drawn W and L.",
}


def matching_row(key):
    """The help of one row or column of a Matching result."""

    name = {"gm_id": "gm/ID", "sigma": "sigma_id_rel", "gain": "gm_gds"}.get(key, key)

    if name == "area":
        # Matching reports one device, where a block's area is the sum.
        what = "Gate area of one device, in µm²."
    elif name == "sigma_id_rel":
        what = _METRIC_WHAT[name]
    else:
        what = _what(name)

    return {"what": what, "how": _MATCHING_HOW.get(key)}


_ENVELOPE = (
    " The row gives the lowest and the highest value over the corners, "
    "with the corner of each, the value at the nominal corner and the "
    "spread (max - min)/|nominal|, where each corner sizes its devices "
    "again from the same form."
)


def corner_row(block, key):
    """The help of one row of a corner envelope."""

    found = block_row(block, key)

    return {"what": found["what"], "how": (found["how"] or "") + _ENVELOPE}


# ----------------------------------------------------------------------
# The Guide
#
# One section for getting started, one for each tab, one for the
# capacitances, the glossary and the messages. A section is HTML, where
# <div data-examples="tab"> is filled by the page with the buttons of
# that tab's examples and <div data-glossary> with the glossary.
# ----------------------------------------------------------------------

_START = f"""
<p>MOSLUT sizes MOS devices by the g<sub>m</sub>/I<sub>D</sub> method, from
lookup tables of what the simulator reported for one device of each type
over a grid of lengths and biases, so that what we know about a device
(its g<sub>m</sub>/I<sub>D</sub>, its length and its current, say) gives
the rest of its operating point without a simulation. The page works on a
pair of tables, an NFET and a PFET of one technology and corner, which
<code>moslut characterise</code> builds with ngspice from a PDK profile,
<code>moslut spectre</code> builds with Spectre and <code>moslut import
csv</code> builds from the export of another tool, and <code>moslut ui
--data folder</code> serves the tables it finds in that folder
(<code>moslut ui --demo</code> serves a synthetic pair, which is not a real
process).</p>
<ul>
<li>{_guide("op", "Operating point")} is a calculator for one device, which
takes whatever we know about it and works out the rest.</li>
<li>{_guide("block", "Circuit blocks")} analyses one of eight building
blocks, with every device sized from its g<sub>m</sub>/I<sub>D</sub>, its
current and its length.</li>
<li>{_guide("plot", "Plots")} draws any quantity of the tables over a
sweep.</li>
<li>{_guide("match", "Matching")} finds the shortest length whose current
mismatch meets a budget.</li>
<li>{_guide("corner", "Corners")} runs a circuit block at every corner whose
tables are loaded.</li>
</ul>
<h3 id="guide-start-header">The header and the footer</h3>
<p>The line under the title says what the tables record about themselves,
which is</p>
<ul>
<li>the technology and the supply VDD, which is the one the tables record,
the one given with <code>--vdd</code>, or the largest VDS they were swept
to when they record none (and the line then says so), where only Circuit
blocks and Corners use it, for the rails, the power and the defaults of
their forms,</li>
<li>the names of the two devices and the temperature they were simulated
at,</li>
<li>the span of the lengths, with how many there are in brackets, and the
span of VDS, given once when both devices share them and for each device
when they don't,</li>
<li>the corners found, where with more than one a Corner field appears on
the tabs, set to the nominal corner,</li>
<li>the number format of the tables, float32 or float64,</li>
<li>and "overlap and junction capacitance included" when both tables give
the physical capacitances (with (N) or (P) after it when only one does),
which {_guide("caps", "Capacitance")} describes.</li>
</ul>
<p>A note may follow, for example when VDD was taken from the largest VDS. A
folder may also hold an older table of the same device at the same corner,
such as one built by an earlier version of moslut, which is then set aside
for the newer one, and a line such as "2 older tables in data were set
aside" says so. It opens to name the table used in place of each, and as
only the newer tables are used, nothing needs doing about it, although
moving the older ones out of the folder removes the line.</p>
<p>The footer gives the drawn and the effective width of the characterised
device, which is the width every current, conductance and capacitance is
read at before it is scaled (at the nominal corner, which it names when
there are others, as another corner may take a different ΔW off the drawn
width, and a result is always worked out with its own), the threshold mismatch coefficient
A<sub>VT</sub> of each device as the tables record it, which Matching
needs, and the folder the tables came from.</p>
<h3 id="guide-start-values">Typing values</h3>
<p>A value is a number with an optional prefix and an optional unit, so a
length of 1 µm is <code>1u</code> or <code>1um</code> and a current of
100 µA is <code>100u</code> or <code>100uA</code>, where M is milli as m
is and a million is Meg, as in SPICE, and the line under each field says
how what is typed was read. A comma list (<code>0.5u, 1u, 2u</code>)
gives one column per value, or one curve per length on Plots, and
<code>low:high</code> is a sweep, which only Plots draws. A field of a
block form with a unit beside its name (µA, µm, pF or V) takes a plain
number in that unit, and an inversion field takes
g<sub>m</sub>/I<sub>D</sub>, or V* when its chooser is set to V*. A value
that can't be what was meant, such as a width of <code>2</code>, which is
2 m, is refused under its field with the same digits at the scale that
would make sense, and a unit of the wrong kind is refused as well.
{_guide("units", "Numbers, units and prefixes")} gives the prefixes and
the units in full.</p>
<h3 id="guide-start-help">Help on the page</h3>
<p>Each field has a small <span class="info" aria-hidden="true">i</span>
beside its name, which opens a short note on what the field is, its unit,
how to type it and an example, with a link to the section of this Guide
that it belongs to. A row of What is known says under it what its quantity
is and what it sets, and its button opens a table of the quantities under
what they set, where the line at the foot of the table says what the quantity
under the pointer is. On a result, the name of each row explains itself when it is pointed
at, focused or clicked, with what the quantity is and how its value was
found (given, solved for, read from the table, worked out from other
quantities or scaled with the width). Escape closes a note, Back in the
browser returns from this Guide to the tab and the field a link was
followed from, and the {_guide("glossary", "glossary")} lists every
quantity at once.</p>
"""

_OP = f"""
<p>The Operating point tab is a calculator, which takes whatever we know
about one device and works out the rest, so it is where a single device is
sized.</p>
<h3 id="guide-op-fill">How to fill it in</h3>
<ul>
<li>Device chooses the NFET or the PFET, or both, which works out each from
the same facts and puts them side by side with an N/P column, so at the
same g<sub>m</sub>/I<sub>D</sub> and I<sub>D</sub> the columns show what
differs between them.</li>
<li>VDS and VSB are given under Bias, as every operating point needs them
and neither is solved, with VSB = 0 for a source tied to the body. On a
PFET they are VSD and VBS, as the tables store magnitudes.</li>
<li>Each row of What is known holds one fact, where the button chooses the
quantity and the field holds its value. A device at a given VDS and VSB has
three unknowns, its gate, its length and its width, so three facts fix it,
and the table that a row's button opens puts the quantities under what they
set, with a faint colour for each. The gate is set by
gm/ID, V* or VGS, the length by L, and the width by any quantity that scales
with it (ID, W, gm, gds, a capacitance such as cgg_tot, or ro). A quantity
that doesn't depend on the width (gm_gds, ft, id_w, vth and so on) sets the
gate, or the length when another row sets the gate, so gm/ID with gm_gds
solves the length for an intrinsic gain. A second quantity that scales with
the width counts as its ratio to the first, which has no width in it, so ID
with W is a current density, which sets the gate or the length, and gm with
ID is gm/ID.</li>
<li>The line under the rows says what each fact sets as they are typed, or
which facts compete when there is one too many and how many of them should
be left empty, or what is missing when there is one too few, and Calculate
refuses the same in the same words. A row is taken away with its × to
drop its fact, and added with + Add a quantity, and changing a row's quantity
empties its value.</li>
<li>A quantity worked out from others, such as ft_est, which is gm/(2π
cgg), has an asterisk after its name, and its formula is given at the foot
of the form when a row names it.</li>
<li>Without a row that sets the width, the currents, conductances,
capacitances and charges are those of the characterised device (the width
in the footer), and the result says so, while the ratios, densities,
voltages and f<sub>T</sub> are the same at any width.</li>
<li>One row, or VDS or VSB, may hold a comma list, which gives one column
per value.</li>
<li>Also report takes expressions in the quantities, separated by commas,
which are worked out at the result and only reported, so a quantity to hold
is chosen in a row instead (2*ID/gm is V*). They may use sqrt, log10, log,
exp and abs, and as there is no π, f<sub>T</sub> by hand is
<code>gm/(6.2832*cgg_tot)</code>. An expression that is a quantity written
another way (gm/iD is gm/ID) is shown as that quantity, with its unit and its
help, and given when that quantity is. Any other expression takes the unit
that its quantities give it, as the expression combines them, so cgg/W is in
fF/µm, and that expression is shown without a unit when the unit is
none the page names, or 1/s, as gm/cgd_tot is an angular frequency (a 2π
in it, as in gm/(6.2832*cgg_tot), makes it a frequency in Hz).</li>
<li>Restrict to valid region, set to yes, looks for a gate found from gm/ID,
V* or gm with ID only among the points where the device carries at least 1
nA/µm, its g<sub>m</sub> is positive and its VDS is above its saturation
voltage, and above 50 mV in any case (which is what decides in weak
inversion, where the saturation voltage falls below it), and leaves every
other fact alone.</li>
<li>When a fact other than gm/ID, V* or gm with ID is met at two gate
voltages, or a fact is met at two lengths, the lower gate or the shorter
length is used and a note lists every one that was found, so VGS or L can
be given to choose between them.</li>
</ul>
<h3 id="guide-op-example">Worked examples</h3>
<p>Each button fills in the tab with the example and calculates it.</p>
<div data-examples="op"></div>
<h3 id="guide-op-how">How it is calculated</h3>
<p>The calculator first sorts the facts without solving anything. VDS and
VSB, and VGS and L when they are given, are biases that pin the point. A
quantity that doesn't depend on the width at a fixed bias is a fact that
sets the gate or the length, where gm/ID, V* = 2/(gm/ID) and gm with ID
(which is gm/ID) are taken by the table's own gm/ID solve and any other is
met by a search. A quantity that
scales with a power p of the width (ID, gm, gds, gmb, every capacitance and
charge with p = 1, and ro with p = -1) is a size fact, and the first one
sets the width, while each later one becomes its ratio to the first, which
has no width in it. The facts for the gate and the length must then number
exactly two, which is what the line under the rows checks.</p>
<p>The gate and the length are then solved at the characterised width.</p>
<ul>
<li>With VGS and L given, the table is read at that point and nothing is
solved.</li>
<li>With L given, the gate is solved from the one fact left, by the gm/ID
solve for gm/ID, V* or gm with ID, and otherwise by scanning every gate
voltage of the table for a change of sign of the fact less its target and
refining each one by Brent's method, where the lowest root is taken and a
note lists the others.</li>
<li>With VGS given, the length is solved in the same way over the
characterised lengths, and the shortest root is taken.</li>
<li>With neither, the gate is solved from one fact (gm/ID, V* or gm with ID,
when one of them is given) at the characterised lengths, the second fact is
read there, and the length at which it is met is found by the same search.
A gate that has to be searched for is first found at every other length
over every fourth gate voltage, so as to be quick, and then solved in full
at the length found.</li>
</ul>
<p>A value is read from the table by linear interpolation in each of L, VSB,
VDS and VGS between its grid points, and nothing is extrapolated, so a
point outside the grid is refused with the table's range. A gm/ID or a V*
is solved at each grid corner around the point and the corners are then
averaged, and a ratio such as gm/gds is formed from the interpolated gm and
gds rather than interpolated itself. A target that the table doesn't reach
is refused with the span that it does reach.</p>
<p>The width then follows from the first size fact, as r = (target / its
value at the characterised width)<sup>1/p</sup>, and every quantity that
scales with the width is multiplied by r<sup>p</sup>, so W<sub>eff</sub> =
r W<sub>eff,char</sub>, the drawn W = W<sub>eff</sub> + ΔW (where
ΔW is the drawn less the effective width at the corner in use, which the
footer gives at the nominal corner) and the area is
W L. A row of the result is tagged given when it was typed and solved when
it is VGS, L or W and was worked out, and everything else is read off the
solved point, which the name of each row says when it is pointed at.</p>
<p>The derivations are in
{_design("84-the-operating-point-calculator", "DESIGN.md §8.4")} (the
calculator), {_design("71-quantity-classes", "§7.1")} and
{_design("72-derivation-after-interpolation", "§7.2")} (the classes of
quantities and how they are interpolated),
{_design("81-solve-at-the-corners-then-interpolate", "§8.1")} (the
gm/ID solve), {_design("5-drawn-and-effective-width", "§5")} (the drawn
and the effective width) and {_design("9-validity-masks", "§9")} (the
valid region).</p>
"""

_BLOCK = f"""
<p>The Circuit blocks tab analyses one of eight building blocks in closed
form (the current mirror, the diode load, the common-source stage, the
source follower, the differential pair, the cascode stage, the
five-transistor OTA and the telescopic OTA), from the inversion level, the
current and the length of each device, which is how a block is designed by
the g<sub>m</sub>/I<sub>D</sub> method.</p>
<h3 id="guide-block-fill">How to fill it in</h3>
<ul>
<li>Topology chooses the block, and each has a form of its own beneath,
with defaults that follow the tables, as each voltage is a fraction of VDD
and each length a multiple of the shortest one.</li>
<li>A number field takes a plain number in the unit beside its name, µA
for currents, µm for lengths, pF for the load capacitance and V for
voltages, or a number with a prefix or the SI unit after it, which is read
in SI units, so <code>40</code>, <code>40u</code>, <code>40uA</code> and
<code>0.04mA</code> are all 40 µA in Tail current, and the line under the
field says how it was read.</li>
<li>An inversion field takes g<sub>m</sub>/I<sub>D</sub> in 1/V, or with its
chooser set to V*, V* = 2/(g<sub>m</sub>/I<sub>D</sub>) as a voltage, such
as <code>150m</code> or <code>150mV</code>, and it starts empty when its
chooser is changed, as the number it held was for the other.</li>
<li>The common-source stage hides the fields its load doesn't use, the
load's inversion and length with a resistor and the output DC with a
diode, which sets the output itself.</li>
<li>A field left blank takes the block's own default where it has one,
such as the diode drop for the output VDS of the current mirror, while a
field the block can't do without (a current, a length, an inversion level,
the load capacitance, a VDS the block doesn't work out itself, or a field
of the load that the chosen load needs) is refused under it, as is a
number that can't be read, a unit of the wrong kind and a V* the tables
don't reach.</li>
<li>Analyse gives the gain, the frequency response, the bias, the headroom,
the current and power, the capacitances, the geometry and the mismatch and
noise, then each device's operating point under Devices, and last the
warnings and the assumptions that applied.</li>
</ul>
<h3 id="guide-block-example">Worked examples</h3>
<p>Each button fills in the tab with the example and analyses it.</p>
<div data-examples="block"></div>
<h3 id="guide-block-how">How it is calculated</h3>
<p>Every device of a block is sized in the same way, from its
g<sub>m</sub>/I<sub>D</sub>, its current and its length, at the VDS and VSB
that the block puts it at. The gate is found from
g<sub>m</sub>/I<sub>D</sub> by the table's own solve, the effective width is
W<sub>eff</sub> = I<sub>D</sub>/(I<sub>D</sub>/W) with the current density
read at that gate, the drawn width is W<sub>eff</sub> + ΔW, and then
g<sub>m</sub> = (g<sub>m</sub>/I<sub>D</sub>) I<sub>D</sub>,
g<sub>ds</sub> = g<sub>m</sub>/(g<sub>m</sub>/g<sub>ds</sub>) and
r<sub>o</sub> = 1/g<sub>ds</sub>. A diode-connected device has VDS = VGS,
which is solved as the VDS at which the gate found from its
g<sub>m</sub>/I<sub>D</sub> equals that VDS. What differs between the
blocks is where each device's VDS and VSB come from, which for the 5T OTA
is the mirror's diode drop first, which puts the output a drop below the
load rail, then the tail at the tail node, then the pair at the output less
the tail node, with its bulk at the rail.</p>
<p>The gains are written in the ratio form, in which the current cancels, as
in A<sub>v</sub> = (g<sub>m</sub>/I<sub>D</sub>) / (g<sub>ds</sub>/I<sub>D</sub>
of the driver + g<sub>ds</sub>/I<sub>D</sub> of the load) for a
common-source stage with a current-source load. The input-referred thermal
noise is 4kTγ/g<sub>m</sub> with γ = 2/3, with the load's noise
referred to the input through g<sub>m,load</sub>/g<sub>m</sub>, and flicker
noise is not modelled. The headroom and the swing come from V*, VGS and
V<sub>TH</sub>, the offset from Pelgrom's law over each device's area (as on
Matching), the power is the supply times the current, and the area counts
both devices of a matched pair. The capacitance of each node and the
bandwidths that follow from it are described under
{_guide("caps-blocks", "Capacitance")}, and the name of each row of the
result gives its own formula when it is pointed at.</p>
<p>The derivations are in {_design("12-circuit-blocks", "DESIGN.md §12")}
(the blocks, their ratio form and the order the bias is worked out in),
{_design("11-noise", "§11")} (noise) and
{_design("10-mismatch", "§10")} (mismatch).</p>
"""

_PLOT = f"""
<p>The Plots tab draws any quantity of the tables over a sweep, so that the
trade-offs behind a choice of g<sub>m</sub>/I<sub>D</sub> and length can be
seen rather than worked out point by point.</p>
<h3 id="guide-plot-fill">How to fill it in</h3>
<ul>
<li>Each row of Operating point names one thing, where a number holds it and
<code>low:high</code> sweeps it, and the swept row is the x axis. An empty
row is not used.</li>
<li>Choosing a quantity in a row fills in its whole range, which can be
shortened to zoom in. A quantity other than gm/ID, V*, VGS, L, VDS, VSB, ID
and W can only be swept, which puts it on the x axis while whichever bias
is free moves underneath it.</li>
<li>Only L takes a comma list, which draws one curve per length, and ranges
on both gm/ID and L draw a map of the first trace over the gm/ID and length
plane.</li>
<li>ID and W together hold the current density, from which the gate or the
length is solved, and either of them can be swept while the other is
held.</li>
<li>Plot beside a quantity puts it on the current chart, where several share
an axis when they share a unit and take the right-hand axis otherwise, and
its button under Traces on this chart takes it off again.
Y-Expr draws an expression in the quantities, + adds a chart beneath with
this one's rows and without its traces (a chart left without a trace is
left out of Draw, which says so), and Columns lays the charts side by side.</li>
<li>With no row holding a range, Draw gives the values at that point, as
Operating point does.</li>
<li>On the figure, pointing reads off the values, dragging zooms in, a
double-click resets the view, and typing an x or a y value in the readout
reads the curves there.</li>
</ul>
<h3 id="guide-plot-example">Worked examples</h3>
<p>Each button sets up the chart and draws it.</p>
<div data-examples="plot"></div>
<h3 id="guide-plot-how">How it is calculated</h3>
<p>A chart reads the table point by point rather than through the
calculator, although the numbers are the same at the same point. With gm/ID
or V* held or swept, each point is the table's gm/ID solve at that length
and bias, and with VGS held or swept, each point is read at that gate. A
gm/ID sweep takes 200 points and a length sweep 200 lengths spaced
geometrically, and a point the device can't reach is left out, so a sweep
past what the device reaches simply stops. With ID and W both held, the
current density ID/(W - ΔW) is held and the gate is solved from it at
each point, or the length when the gate is held or swept, and with one of
them swept the density follows it, so the device at each point is the one
of that ID and that W.</p>
<p>A chart is drawn at the width of its W row when W is held, which scales
every trace that depends on the width by a constant, and with ID held
beside a gate row the width follows the bias, as W<sub>eff</sub> =
I<sub>D</sub>/(I<sub>D</sub>/W) at each point, so W grows along a gm/ID
sweep. Without either, the traces are those of the characterised device,
and a line under the chart names each one that depends on the width and how
it scales, so it can be scaled by hand. A held bias outside the tables is
refused, while a swept one draws the part of its range that lies inside
them, and the valid region is not applied on this tab.</p>
<p>The derivations are in
{_design("81-solve-at-the-corners-then-interpolate", "DESIGN.md §8.1")}
(the gm/ID solve) and {_design("73-interpolation-in-length", "§7.3")}
(interpolation in length).</p>
"""

_MATCH = f"""
<p>The Matching tab finds the shortest length whose current mismatch meets a
budget, as a longer device has more gate area and so matches better, at a
cost in area and speed.</p>
<h3 id="guide-match-fill">How to fill it in</h3>
<ul>
<li>Device, VDS and VSB are as on Operating point, with one value each.</li>
<li>The rows describe the device less its length, which the tab chooses
itself, so they set the gate (gm/ID, V*, VGS or a quantity that doesn't
depend on the width) and the width (ID, W, gm and so on), and the line under
the rows says what each one sets.</li>
<li>Mismatch budget is the largest σ(I<sub>D</sub>)/I<sub>D</sub> of one
device, in per cent. A matched pair's difference is √2 larger, so to
keep a pair within 2 % we give 1.41.</li>
<li>It needs the Pelgrom coefficients A<sub>VT</sub> and A<sub>β</sub>
in the tables (the footer gives A<sub>VT</sub>), as the page takes them from
nowhere else.</li>
</ul>
<h3 id="guide-match-example">Worked examples</h3>
<p>Each button fills in the tab with the example and chooses a length.</p>
<div data-examples="match"></div>
<h3 id="guide-match-how">How it is calculated</h3>
<p>The calculator is run at every characterised length with the rows and
that length, so the gate and the width are solved at each as the rows say,
and a length they can't be solved at is skipped. Pelgrom's law is then
applied to the drawn W and L of each point, over the mismatch area
A<sub>mis</sub> = (L - ΔL<sub>mis</sub>)(W - ΔW<sub>mis</sub>), whose
offsets are those the profile records (150 nm and -100 nm on GF180MCU),
as</p>
<p class="eq">σ(V<sub>T</sub>) = A<sub>VT</sub>/√A<sub>mis</sub>,
σ(β)/β = A<sub>β</sub>/√A<sub>mis</sub>,
σ(I<sub>D</sub>)/I<sub>D</sub> =
√((g<sub>m</sub>/I<sub>D</sub> σ(V<sub>T</sub>))² +
(σ(β)/β)²),</p>
<p>with the g<sub>m</sub>/I<sub>D</sub> of the solved point, and the length
chosen is the shortest whose σ(I<sub>D</sub>)/I<sub>D</sub> meets the
budget. The table beneath gives every length with its width,
g<sub>m</sub>/I<sub>D</sub>, σ, g<sub>m</sub>/g<sub>ds</sub> and area.
With ID and gm/ID held, W grows roughly in proportion to L, so the area
grows as about L² and the mismatch falls as about 1/L, while without a
row that sets the width, the width is the characterised one at every
length.</p>
<p>The derivation is in {_design("10-mismatch", "DESIGN.md §10")}.</p>
"""

_CORNERS = f"""
<p>The Corners tab runs a circuit block once at every corner whose tables
are loaded and gives the envelope of each result, which needs the tables of
more than one corner in the folder, as with one the envelope is a single
point.</p>
<h3 id="guide-corner-fill">How to fill it in</h3>
<ul>
<li>Topology and the form are those of Circuit blocks, without a Corner
field, as every corner is used.</li>
<li>The tables of the other corners are built into the same folder with
<code>moslut characterise</code>, which builds every corner of the profile
unless <code>--corner</code> picks some, for example <code>--corner ff
--corner ss</code>.</li>
</ul>
<h3 id="guide-corner-example">Worked example</h3>
<p>The button fills in the tab with the example and runs it.</p>
<div data-examples="corner"></div>
<h3 id="guide-corner-how">How it is calculated</h3>
<p>Each corner sizes its devices again from the same
g<sub>m</sub>/I<sub>D</sub>, currents and lengths, so the envelope is that
of the same g<sub>m</sub>/I<sub>D</sub> design taken to each corner, not of
one set of widths. Therefore G<sub>m</sub> =
(g<sub>m</sub>/I<sub>D</sub>) I<sub>D</sub> is the same at every corner,
while the widths, VGS, g<sub>ds</sub>, the diode drops and the capacitances
move. For every number the block reports, the row gives the lowest and the
highest value over the corners with the corner of each (or "all" when
every corner gives the row, and gives it the same value), the value at the
nominal corner and the
spread (max - min)/|nominal|, which are a plain
minimum and maximum, so which end is the worst case depends on the metric.
The nominal corner is typical, else tt, else one named nom, typ or TT. A
corner at which the block can't be biased is listed apart rather than
stopping the sweep, as long as the nominal corner succeeds, and a row that
some corners couldn't give is taken over the others, with those corners
named beside it.</p>
<p>The method is in {_design("14-process-corners", "DESIGN.md §14")}.</p>
"""

_CAPS = f"""
<p>The capacitances are behind every speed figure the page gives, so we
describe here what the tables hold and how each tab uses it.</p>
<h3 id="guide-caps-tables">What a table holds</h3>
<p>A table built by <code>moslut characterise</code> holds three kinds of
capacitance, each of the whole characterised device rather than per unit of
width.</p>
<ul>
<li>The intrinsic charge matrix, C<sub>tu</sub> =
∂Q<sub>t</sub>/∂V<sub>u</sub> for t and u among the gate, drain,
source and bulk (cgg, cgd, and so on to cbb), which are the charge-model
terms that BSIM reports, without the overlaps and the junctions, with the
model's own signs. The diagonal entries are positive, the other entries of
the gate row are negative, and every row sums to zero. The matrix is not
symmetric, and in saturation the whole drain column is about zero, so the
intrinsic cgd is about zero there.</li>
<li>The overlap and junction parts, cgdo, cgso, capbd and capbs, which are
positive.</li>
<li>The totals cgg_tot, cgd_tot, cgs_tot, cdb_tot and csb_tot (and cgb_tot
when it is stored), which are the physical capacitances between two
terminals with the overlap or the junction included. A total is used as it
is when the table stores it (a Spectre table stores only totals), and is
otherwise assembled from its parts as the sum of the magnitudes, as
cgd_tot = |cgd| + cgdo, cgs_tot = |cgs| + cgso, cdb_tot = |cdb| + capbd,
csb_tot = |csb| + capbs and cgg_tot = |cgg| + cgso + cgdo.</li>
</ul>
<p>Every one of them scales in proportion to the effective width, so a sized
device has each capacitance of the characterised one times
W<sub>eff</sub>/W<sub>eff,char</sub>. The junctions are the least exact
under this, as the deck gives the device the perimeter of a single finger,
so a folded layout with shared diffusions has less drain junction than
this.</p>
<h3 id="guide-caps-op">On Operating point, Plots and Matching</h3>
<ul>
<li>The Capacitance section of a result shows the physical ones, the total
of each pair when the table gives one and otherwise the intrinsic term plus
its partner, and its note says which they are. The matrix and the parts are
in folds beneath it, at the sized width as well. The physical ones are the
ones to design with.</li>
<li>f<sub>T</sub> = g<sub>m</sub>/(2π C<sub>gg,total</sub>) includes the
overlaps and is the one to use, while f<sub>T,est</sub> =
g<sub>m</sub>/(2π C<sub>gg</sub>) and C<sub>gg</sub>/W under Per-width
densities take the intrinsic cgg, so f<sub>T,est</sub> is optimistic. Both
are quasi-static estimates rather than the frequency at which the current
gain of an AC analysis falls to one.</li>
<li>A capacitance in a row sets the width, so to size by the gate
capacitance we choose cgg_tot (<code>100f</code>, say), as cgg is the
intrinsic term alone, and 100f of it gives a device whose real gate
capacitance is larger. A capacitance beside gm (gm and cgd_tot in two
rows, say) counts as their ratio, which has no width in it and so sets the
gate or the length, while the first of the two sets the width, and a ratio
such as gm/cgd_tot can be reported under Also report.</li>
<li>On Plots, a capacitance is drawn for the characterised device unless an
ID or a W row sizes the chart, and the line under the chart says how it
scales. Matching reports no capacitance.</li>
</ul>
<h3 id="guide-caps-blocks">In Circuit blocks and Corners</h3>
<p>The capacitance of a node is the change of the charge on the terminals
tied to it with the node's own voltage, with every other node held, which
for one device is the sum of its matrix entries over the terminals on the
node, plus the overlap and junction parts between a terminal on the node
and one off it. For the nodes the blocks have, this gives</p>
<table class="eqs">
<tr><td>a drain with its gate held</td><td>C<sub>dd</sub> + cgdo + capbd</td></tr>
<tr><td>a diode, its gate and drain together</td><td>C<sub>gg</sub> +
C<sub>gd</sub> + C<sub>dg</sub> + C<sub>dd</sub> + cgso + cgbo + capbd</td></tr>
<tr><td>a source with its gate held</td><td>C<sub>ss</sub> + cgso + capbs</td></tr>
<tr><td>a gate with its drain held</td><td>C<sub>gg</sub> + cgso + cgdo +
cgbo</td></tr>
</table>
<p>at each device's sized width, where a drain in saturation is about its
overlap and its junction alone, as C<sub>dd</sub> is about zero there, and
a diode adds its whole gate, which is why a diode load or a mirror node is
much larger than a drain. The load capacitance C<sub>L</sub> of the form is
added at the output. From these,</p>
<ul>
<li>C<sub>out</sub> takes the devices on the output, and gives f<sub>3dB</sub>
= 1/(2π R<sub>out</sub> C<sub>out</sub>), GBW =
G<sub>m</sub>/(2π C<sub>out</sub>) and SR = I<sub>tail</sub>/C<sub>out</sub>,
for a single dominant pole,</li>
<li>C<sub>in</sub> of the common-source stage is cgs_tot + cgb + cgd_tot
(1 + |A<sub>v</sub>|), whose Miller term takes the DC gain, so it holds well
below f<sub>3dB</sub>,</li>
<li>C<sub>x</sub>, between the input device and the cascode, gives
f<sub>p2</sub> = (g<sub>m</sub> + g<sub>mb</sub>)/(2π C<sub>x</sub>) of
the cascode,</li>
<li>C<sub>mirror</sub> of the 5T OTA, which is the diode, the gate of its
partner and the drain of the input device, gives f<sub>p,mirror</sub> =
g<sub>m3</sub>/(2π C<sub>mirror</sub>) and PM<sub>est</sub> = 90° -
atan(GBW/f<sub>p,mirror</sub>), which counts the mirror pole only,</li>
<li>the source follower's f<sub>3dB</sub> takes its output pole and the zero
of its gate's coupling onto the output, and is left out above its
f<sub>T</sub>, where the quasi-static capacitances no longer hold,</li>
<li>and f<sub>T,in</sub> is the f<sub>T</sub> of the input device.</li>
</ul>
<p>A table with less costs only the metrics that need what it lacks, and a
warning says which. With totals only (a Spectre table), each node adds up
its terminal totals, which is an upper estimate in saturation, so the
bandwidths are pessimistic. With the intrinsic matrix only, the overlaps and
the junctions are missing, so every capacitance is low and every bandwidth
optimistic. With no capacitance at all, the capacitances and the bandwidths
are left out and the rest is kept. On Corners, each corner takes its
capacitances from its own tables in the same way.</p>
<p>The derivations are in {_design("6-capacitance", "DESIGN.md §6")} (the
two components of the capacitance) and
{_design("126-node-capacitance", "§12.6")} (the node rule), and
<a href="{VALIDATION}" target="_blank" rel="noopener">docs/validation.md</a>
compares the nodes with ngspice.</p>
"""

_WIDTH = """
<p>Everything the page gives for a width other than the characterised one
comes from scaling, so it is worth knowing what the scaling takes for
granted and where it stops holding, which is mostly for narrow devices and
for the FinFET and nanosheet devices of the newest nodes (7 nm, 5 nm and
below).</p>
<h3 id="guide-width-how">What the scaling takes for granted</h3>
<p>A table holds one device at one width, W<sub>char</sub> (the footer gives
it), and a device of another width is taken to be the same device made wider
or narrower. Every quantity that grows with the width (the currents,
conductances, capacitances and charges) is that of the characterised device
times r = W<sub>eff</sub>/W<sub>eff,char</sub>, r<sub>o</sub> is divided by
r, and every quantity that has no width in it (g<sub>m</sub>/I<sub>D</sub>,
V*, V<sub>TH</sub>, f<sub>T</sub>, g<sub>m</sub>/g<sub>ds</sub> and the
current density) is taken to be the same at any width. The effective width
is the drawn width less the offset ΔW that the model takes off it, which on
gf180mcu is about 20 nm. In other words, we treat the device as a strip
whose every micron of width behaves as every other, which is a good model of
a planar device that is wide compared with the edges of its active area, and
it is why the length is an axis of the table while the width is not, as the
short-channel effects along the length (DIBL, velocity saturation and channel
length modulation) are in the table as they were simulated.</p>
<h3 id="guide-width-planar">Where it stops holding in a planar process</h3>
<ul>
<li>Narrow devices. Near the edges of the active area the threshold voltage
is not that of the middle of the channel (the narrow-width and inverse
narrow-width effects), so a device a lot narrower than the characterised
one has a different V<sub>TH</sub>, and therefore a different gate voltage
for the same g<sub>m</sub>/I<sub>D</sub>, which the scaling can't see.
The same holds the other way round for a table characterised at a narrow
width and used for a wide device, although less so.</li>
<li>Fingers and layout. A wide device is drawn as fingers, and the stress
from the shallow trench isolation (the length of diffusion effect) and the
well proximity effect move the threshold voltage and the mobility with the
layout rather than the width, while the junction capacitances follow the
perimeter and the shared diffusions of the fingers (Capacitance, above).
A table holds one layout, that of the characterisation deck.</li>
<li>Mismatch is the exception that is meant to change with the width, and
Pelgrom's law, which Matching uses, has its own area term, so it does.</li>
</ul>
<h3 id="guide-width-finfet">FinFET and nanosheet nodes</h3>
<p>We haven't tried MOSLUT on a FinFET kit, but it is clear that the
scaling describes these devices less well, for a few reasons.</p>
<ul>
<li>The width is quantised. A FinFET's width is its number of fins times the
width of one fin (about twice the fin height plus its thickness), so only
whole numbers of fins (and of fingers) can be drawn, while the page solves a
width that is continuous. A solved width has to be rounded to whole fins,
which for a device of two or three fins changes its current by as much as
a fifth, and the rest of its quantities with it.</li>
<li>The model counts fins, not microns. The FinFET models (BSIM-CMG) take
the number of fins as the instance parameter, so the deck would have to set
the fin count, and the offset ΔW has no meaning there. A table characterised
at a few fins scales well enough by the fin count, as long as the fins at the
edges of an array, which differ a little from those inside, are a small part
of it.</li>
<li>The parasitics are not in the model. In these nodes the capacitance from
the gate to the contacts and the local interconnect, and the resistance of
the raised source and drain and of their contacts, are a large part of the
total, and they come from extraction of the layout rather than from the
transistor model. A table of the model alone therefore gives an
f<sub>T</sub> and capacitances that are a lot better than the extracted
device, which makes every bandwidth on Circuit blocks optimistic.</li>
<li>Self-heating. A FinFET heats up more than a planar device, and a table
from DC sweeps holds the device at the temperature its own DC power gives it,
which is not the temperature at high frequency, and which also changes with
the number of fins that share the heat.</li>
</ul>
<h3 id="guide-width-use">What to do about it</h3>
<ul>
<li>Characterise at the width of one finger (or the number of fins of one
finger) that the layout will use, and read a solved width as a number of
those fingers, which keeps r close to a whole number and the device close to
the one simulated.</li>
<li>On a FinFET kit, round each solved width to whole fins and fingers, and
calculate again with W set to the rounded width, so that the rest of the
result follows it.</li>
<li>Take the page's numbers as a starting point, and check the final sizes
in the simulator, with the extracted layout for the speed figures.</li>
</ul>
"""


_GLOSSARY = """
<p>Every quantity a table can give, with what it is, its unit, what it sets
in a row of What is known (- for a name no row offers, which Plots can
still draw), and whether the tables in use carry it. A name is typed as it
is given here, in a row, in Also report and in Y-Expr, apart from gm/ID and
V*, which an expression writes gm_id and vstar, as it would read gm/ID as
gm over ID, and its case doesn't matter.</p>
<div data-glossary></div>
"""

# ----------------------------------------------------------------------
# Numbers, units and prefixes
#
# The tables of this section are made from moslut.scales, which the
# server and the page read every number with, and its examples are read
# by it as the section is made, so it can't say other than they do.
# ----------------------------------------------------------------------

# Values as a field reads them, as (typed, the quantity or field, its
# unit), for the examples.
_NUMBER_EXAMPLES = (
    ("100u", "ID", "A"),
    ("100uA", "ID", "A"),
    ("0.1mA", "ID", "A"),
    ("100", "ID", "A"),
    ("2A", "ID", "A"),
    ("2a", "ID", "A"),
    ("2", "W", "m"),
    ("2m", "W", "m"),
    ("2um", "W", "m"),
    ("2e-6", "W", "m"),
    ("500n", "L", "m"),
    ("150mV", "V*", "V"),
    ("1M", "VDS", "V"),
    ("100f", "cgg_tot", "F"),
    ("5F", "cgg_tot", "F"),
    ("1.5Meg", "ft", "Hz"),
    ("1MHz", "ft", "Hz"),
    ("10kohm", "ro", "Ω"),
    ("15", "gm/ID", "1/V"),
    ("1k", "gm_gds", ""),
)

# Refusals as the parser gives them, as (typed, quantity, unit).
_NUMBER_REFUSALS = (
    ("100mV", "ID", "A"),
    ("1uA", "L", "m"),
    ("50V", "gm_gds", ""),
    ("2x", "W", "m"),
)


def _numbers_html():
    prefixes = "".join(
        f"<tr><td><code>{html.escape(suffix)}</code></td><td>{prefix}</td>"
        f"<td>{name}</td><td>{factor:g}</td></tr>"
        for suffix, prefix, name, factor in scales.prefix_table()
    )

    units = "".join(
        f"<tr><td>{kind[0].upper() + kind[1:]}</td>"
        f"<td>{html.escape(unit) if unit else 'none'}</td>"
        f"<td>{', '.join(f'<code>{html.escape(one)}</code>' for one in spellings) or '-'}</td>"
        f"<td><code>{html.escape(scales.example(unit))}</code></td></tr>"
        for unit, (kind, spellings, _) in scales.UNITS.items()
    )

    def read(typed, unit, name):
        value = scales.read(typed, unit, name)

        return scales.read_as([value], unit)

    examples = "".join(
        f"<tr><td><code>{html.escape(typed)}</code></td><td>{html.escape(name)}</td>"
        f"<td>{html.escape(read(typed, unit, name))}</td></tr>"
        for typed, name, unit in _NUMBER_EXAMPLES
    )

    refusals = []

    for typed, name, unit in _NUMBER_REFUSALS:
        try:
            scales.read(typed, unit, name)

        except ValueError as error:
            refusals.append(
                f"<li><code>{html.escape(typed)}</code> as {html.escape(name)}: "
                f"{html.escape(str(error))}</li>"
            )

    return f"""
<p>Every number on the page is typed as digits with an optional prefix,
which scales it, and an optional unit after the prefix, which has to be the
unit of what the field holds. A current of 100 µA is therefore
<code>100u</code> or <code>100uA</code>, and as it is typed, the line
under the field says how it was read ("read as 100 µA"), so a reading
that wasn't meant is seen before anything is calculated. A number with
neither a prefix nor a unit is in SI units, so a width of <code>2</code>
is 2 m, which is refused with the same digits at the scale that would
make sense ("Did you mean 2u (2 µm)?"). The one exception is a field of a
block form with a unit of its own beside its name (µA, µm or pF), where a
plain number is in that unit, so <code>40</code> in Tail current is
40 µA, while <code>40u</code>, <code>40uA</code> and <code>0.04mA</code>
are read in SI units and are 40 µA as well.</p>
<h3 id="guide-units-prefixes">Prefixes</h3>
<p>These are the prefixes of SPICE, which are read in any case, so M is
milli as m is, and a million is <code>Meg</code> (in any case as well),
which means that <code>1M</code> is 1 m and <code>1MHz</code> is 1 mHz
rather than 1 MHz. The two exceptions are A and F alone after a number,
which are the units ampere and farad, so <code>2A</code> is 2 A and
<code>5F</code> is 5 F, while <code>2a</code> and <code>5f</code> are
2 aA and 5 fF in a field of a current and of a capacitance. m alone is
always milli, so a length of 2 mm is <code>2m</code> or
<code>2mm</code>. µ may be typed as <code>u</code> or as µ, and an
exponent works too, as <code>2e-6</code> is 2 µ and <code>2e3u</code> is
2 m.</p>
<table class="gloss"><tr><th>typed</th><th>prefix</th><th>name</th><th>factor</th></tr>
{prefixes}</table>
<h3 id="guide-units-units">Units</h3>
<p>The unit of each quantity is the one the glossary gives, and it may be
typed after the prefix in any of the spellings below (in any case after a
prefix, so <code>100ua</code> is 100 µA), or left out. A unit of another
kind is refused, as below, and a ratio (gm_gds, say) takes none.
On Plots, a row that puts a quantity on the x axis takes that quantity's
unit, and the mismatch budget of Matching is in %, with or without the %
after it.</p>
<table class="gloss"><tr><th>a value that is</th><th>unit</th><th>typed as</th><th>example</th></tr>
{units}</table>
<h3 id="guide-units-examples">Examples</h3>
<p>Each of these is read as the line under the field says, and each
number of a comma list (<code>0.5u, 1u, 2u</code>) or of a range
(<code>100mV:400mV</code>) is read in the same way.</p>
<table class="gloss"><tr><th>typed</th><th>in a row of</th><th>read as</th></tr>
{examples}</table>
<p>These are refused under the field, in these words:</p>
<ul>{''.join(refusals)}</ul>
"""


_NUMBERS = _numbers_html()

GUIDE = (
    ("start", "Getting started", _START),
    ("units", "Numbers, units and prefixes", _NUMBERS),
    ("op", "Operating point", _OP),
    ("block", "Circuit blocks", _BLOCK),
    ("plot", "Plots", _PLOT),
    ("match", "Matching", _MATCH),
    ("corner", "Corners", _CORNERS),
    ("caps", "Capacitance", _CAPS),
    ("width", "Width scaling and its limits", _WIDTH),
    ("glossary", "Glossary", _GLOSSARY),
    ("messages", "Messages", None),
)


# ----------------------------------------------------------------------
# The worked examples
#
# Each fills in a tab and runs it. "{VDS}" and "{L}" are the defaults
# the page opens with for the tables loaded, and "{L3}" is up to three
# lengths about "{L}" that both devices' tables hold.
# ----------------------------------------------------------------------

EXAMPLES = {
    "op": [
        {
            "id": "op-current",
            "label": "Size for a current",
            "note": (
                "gm/ID 15 at the default length, carrying 100 µA, so "
                "gm/ID sets the gate, L the length and ID the width, and W "
                "is solved."
            ),
            "form": {"device": "nfet", "VDS": "{VDS}", "VSB": "0",
                     "expressions": "gm/cgd_tot", "use_valid": "no"},
            "rows": [["gm/ID", "15"], ["L", "{L}"], ["ID", "100u"], ["", ""]],
        },
        {
            "id": "op-gain",
            "label": "Solve the length for an intrinsic gain",
            "note": (
                "gm_gds 100 in place of L, at 10 µA, so gm/ID sets the "
                "gate and gm_gds the length, and L is solved."
            ),
            "form": {"device": "nfet", "VDS": "{VDS}", "VSB": "0",
                     "expressions": "", "use_valid": "no"},
            "rows": [["gm/ID", "15"], ["gm_gds", "100"], ["ID", "10u"],
                     ["", ""]],
        },
        {
            "id": "op-cap",
            "label": "Size by the gate capacitance",
            "note": (
                "cgg_tot 100f in place of ID, so the total gate capacitance "
                "sets the width and the current follows from it."
            ),
            "form": {"device": "nfet", "VDS": "{VDS}", "VSB": "0",
                     "expressions": "", "use_valid": "no"},
            "rows": [["gm/ID", "15"], ["L", "{L}"], ["cgg_tot", "100f"],
                     ["", ""]],
        },
        {
            "id": "op-lengths",
            "label": "Three lengths side by side",
            "note": (
                "A comma list in the L row, which gives one column per "
                "length, so the gain and the speed can be compared."
            ),
            "form": {"device": "nfet", "VDS": "{VDS}", "VSB": "0",
                     "expressions": "", "use_valid": "no"},
            "rows": [["gm/ID", "15"], ["L", "{L3}"], ["ID", "100u"], ["", ""]],
        },
        {
            "id": "op-both",
            "label": "The NFET and the PFET side by side",
            "note": (
                "Device set to both, so each is sized to the same gm/ID, "
                "length and current, with an N/P column."
            ),
            "form": {"device": "both", "VDS": "{VDS}", "VSB": "0",
                     "expressions": "", "use_valid": "no"},
            "rows": [["gm/ID", "15"], ["L", "{L}"], ["ID", "100u"], ["", ""]],
        },
    ],
    "block": [
        {
            "id": "block-ota",
            "label": "The 5T OTA at its defaults",
            "note": "The form as it opens, analysed.",
            "block": "ota_5t",
            "values": {},
        },
        {
            "id": "block-cs",
            "label": "A common-source stage with a diode load",
            "note": (
                "The diode sets the output level and its whole node loads "
                "the output, so the gain is low and C<sub>out</sub> large."
            ),
            "block": "common_source",
            "values": {"load": "diode"},
        },
    ],
    "plot": [
        {
            "id": "plot-gain",
            "label": "Intrinsic gain against gm/ID at three lengths",
            "note": "gm_gds over gm/ID 5:25, one curve per length.",
            "chart": {
                "device": "nfet",
                "rows": [["gm/ID", "5:25"], ["L", "{L3}"], ["VDS", "{VDS}"],
                         ["VSB", "0"], ["ID", ""]],
                "quantities": ["gm_gds"],
            },
        },
        {
            "id": "plot-width",
            "label": "fT and the width against gm/ID at 10 µA",
            "note": (
                "ID held at 10 µA, so the width follows the bias and "
                "grows with gm/ID, on the right-hand axis, while fT falls."
            ),
            "chart": {
                "device": "nfet",
                "rows": [["gm/ID", "5:25"], ["L", "{L}"], ["VDS", "{VDS}"],
                         ["VSB", "0"], ["ID", "10u"]],
                "quantities": ["ft", "W"],
            },
        },
    ],
    "match": [
        {
            "id": "match-device",
            "label": "One device within 2 %",
            "note": "gm/ID 10 at 20 µA, with a budget of 2 %.",
            "form": {"device": "nfet", "VDS": "{VDS}", "VSB": "0",
                     "target": "2"},
            "rows": [["gm/ID", "10"], ["ID", "20u"], ["", ""]],
        },
        {
            "id": "match-pair",
            "label": "A pair within 2 %",
            "note": (
                "The same device with a budget of 1.41 %, as a pair is "
                "√2 worse than one device."
            ),
            "form": {"device": "nfet", "VDS": "{VDS}", "VSB": "0",
                     "target": "1.41"},
            "rows": [["gm/ID", "10"], ["ID", "20u"], ["", ""]],
        },
    ],
    "corner": [
        {
            "id": "corner-ota",
            "label": "The 5T OTA at every corner",
            "note": "The form as it opens, run at each corner loaded.",
            "block": "ota_5t",
            "values": {},
        },
    ],
}


# ----------------------------------------------------------------------
# The messages
#
# What a newcomer is most likely to be told, with what to do about it.
# "said" is how the message reads, and the tests check that the code
# still says it for the cases they set up.
# ----------------------------------------------------------------------

MESSAGES = (
    {
        "id": "bias",
        "title": "A bias is missing",
        "said": "VSB needs a value.",
        "where": "Under the VSB field.",
        "do": (
            "Give it a value under Bias, which is 0 for a source tied to "
            "the body."
        ),
    },
    {
        "id": "too-many",
        "title": "One fact too many",
        "said": (
            "gm/ID and VGS both set the gate, so one of them should be left "
            "empty."
        ),
        "where": "In the line under the rows, and in place of the result.",
        "do": (
            "Take away one of the rows it names, as the other rows already "
            "set the gate and the length. Where the two both fix gm/ID "
            "(gm/ID and V*, say) and no row sets the length, one of them can "
            "instead be changed to a quantity that doesn't depend on the "
            "width, such as gm_gds, which then solves the length."
        ),
    },
    {
        "id": "too-few",
        "title": "One fact too few",
        "said": (
            "gm/ID sets the gate and ID the width, while the length needs L "
            "or a second quantity that doesn't depend on the width."
        ),
        "where": "In the line under the rows, and in place of the result.",
        "do": (
            "Add a row with what it asks for, such as L, or gm_gds "
            "or ft, which then solve the length."
        ),
    },
    {
        "id": "outside",
        "title": "A value outside the tables",
        "said": "L = 20u is outside the lengths the table holds, 0.3u to 6.03u.",
        "where": "Under the row or the field.",
        "do": (
            "Keep the value inside the range it gives, which is written in "
            "the scale that was typed, as nothing outside the tables is "
            "extrapolated, or build tables over a wider grid."
        ),
    },
    {
        "id": "scale",
        "title": "A value in the wrong scale",
        "said": (
            "W = 2 is 2 m, as a value without a prefix is in m, and a "
            "prefix such as u (micro) scales it. Did you mean 2u (2 µm)?"
        ),
        "where": "Under the row or the field.",
        "do": (
            "Type the prefix it offers, such as <code>2u</code> or "
            "<code>2um</code> for 2 µm, and check the line under the field, "
            "which says how the value was read."
        ),
    },
    {
        "id": "unit",
        "title": "A unit of the wrong kind",
        "said": "L is a length, so its unit is m, not A.",
        "where": "Under the row or the field.",
        "do": (
            "Type the quantity's own unit after the prefix, or leave the unit "
            "out, so 1 µm is <code>1um</code> or <code>1u</code>. A row "
            "whose quantity was meant to be another (a current typed in the "
            "row of L) needs its quantity changed with the row's button."
        ),
    },
    {
        "id": "plain",
        "title": "A number a block form can't read",
        "said": (
            "'40x' is not a number. Tail current is a number in µA, such as "
            "20, or one with a prefix or the unit A, such as 20uA."
        ),
        "where": "Under the field, and in place of the result.",
        "do": (
            "Type the number in the unit beside the field's name, so 40 µA "
            "is <code>40</code> in a field in µA, or with a prefix or the SI "
            "unit, such as <code>40u</code> or <code>40uA</code>."
        ),
    },
    {
        "id": "unreached",
        "title": "A target the device doesn't reach",
        "said": (
            "gm_gds = 5000 is not reached with gm/ID = 15 at any "
            "characterised length, as the table spans 74.6 to 1140 there."
        ),
        "where": "In place of the result.",
        "do": (
            "Choose a target inside the span it gives, or change the other "
            "facts, as a lower gm/ID or another VDS moves the span. The span "
            "quoted is that of the demonstration tables, and other tables "
            "give spans of their own."
        ),
    },
    {
        "id": "unsized",
        "title": "No row sets the width",
        "said": (
            "No size was given (ID, W, gm, cgg_tot, ...), so currents, "
            "conductances, capacitances and charges are for the characterised W"
        ),
        "where": "At the top of the result.",
        "do": (
            "Nothing is wrong, as the ratios, densities and voltages hold at "
            "any width, but a row such as ID or W sizes the device."
        ),
    },
    {
        "id": "report",
        "title": "A value set in Also report",
        "said": (
            "Also report only reports values at the result, so it can't take "
            "'2*ID/gm = 5'."
        ),
        "where": "Under Also report.",
        "do": (
            "Choose the quantity in a row of What is known instead, which "
            "for 2*ID/gm is V*."
        ),
    },
    {
        "id": "upper",
        "title": "An upper estimate of the capacitance",
        "said": (
            "C_out, f_3db and GBW rest on an upper estimate of the "
            "capacitance"
        ),
        "where": "Among the warnings of a block.",
        "do": (
            "The tables carry the totals only, as a Spectre table does, so "
            "each node adds up terminal totals and the bandwidths are "
            "pessimistic. Tables built with moslut characterise carry the "
            "matrix and the parts, which give each node exactly."
        ),
    },
    {
        "id": "optimistic",
        "title": "Optimistic capacitances",
        "said": "so C_out, f_3db and GBW are optimistic",
        "where": "Among the warnings of a block.",
        "do": (
            "The tables carry the intrinsic matrix without the overlap and "
            "junction parts, so every capacitance is low. Building them "
            "again with moslut characterise, which saves the parts, gives "
            "the physical ones."
        ),
    },
    {
        "id": "pelgrom",
        "title": "The Pelgrom constants are missing",
        "said": (
            "The interface takes them only from the tables, so add avt and "
            "abeta to the device in its profile and build the tables again"
        ),
        "where": "In place of the Matching result, and among the warnings of a block.",
        "do": (
            "Add avt and abeta to the device in its profile and build the "
            "tables again, or record them in the tables as "
            "docs/table-format.md describes."
        ),
    },
    {
        "id": "budget",
        "title": "No length meets the budget",
        "said": "No length reaches σ(ID)/ID ≤ 0.01 %.",
        "where": "In place of the Matching result.",
        "do": "Loosen the budget, raise ID, or lower gm/ID, as the message says.",
    },
    {
        "id": "saturation",
        "title": "A device out of saturation",
        "said": "so the device is not in strong saturation and its gds is unreliable",
        "where": "Among the warnings of a block.",
        "do": (
            "Give the device more VDS (the output level or the tail node), "
            "or a higher gm/ID, which lowers its V*."
        ),
    },
    {
        "id": "set-aside",
        "title": "Tables set aside",
        "said": "2 older tables in data were set aside",
        "where": "Under the header.",
        "do": (
            "Nothing needs doing, as only the newer tables are used, and "
            "moving the older ones out of the folder removes the line."
        ),
    },
    {
        "id": "no-tables",
        "title": "No tables found",
        "said": "No pair of tables found in",
        "where": "In place of the header.",
        "do": (
            "Start moslut ui with --data pointing at the folder that holds "
            "the tables, build them with moslut characterise, or try "
            "moslut ui --demo."
        ),
    },
)

_MESSAGES_INTRO = """
<p>These are the messages a newcomer is most likely to meet, each as it
reads (with the numbers of one example) and with what to do about it. A
message about one value is shown under its own row or field, one about the
facts as a whole is in the line under the rows, and a refusal of the whole
calculation is shown in place of the result.</p>
"""


def _messages_html(typeset):
    items = []

    for message in MESSAGES:
        said = typeset(html.escape(message["said"], quote=False))
        items.append(
            f'<div class="msg" id="guide-messages-{message["id"]}">'
            f'<h4>{message["title"]}</h4>'
            f'<p class="said">{said}</p>'
            f'<p><i>Where:</i> {message["where"]} <i>What to do:</i> '
            f'{message["do"]}</p></div>'
        )

    return _MESSAGES_INTRO + "".join(items)


def guide(typeset=None):
    """
    The sections of the Guide, as [{"id", "title", "html"}], where
    typeset(text) sets the symbols the messages quote (C_out, f_3db) as
    the page sets them.
    """

    typeset = typeset or (lambda text: text)

    return [
        {
            "id": section,
            "title": title,
            "html": _messages_html(typeset) if section == "messages" else text,
        }
        for section, title, text in GUIDE
    ]


# ----------------------------------------------------------------------
# What the page asks for
# ----------------------------------------------------------------------

def payload(state, label=None, typeset=None):
    """
    Everything the page's help needs, from the state that
    moslut.ui.Session.describe() gives (for the quantities each device
    offers and the block forms with their defaults), where label(key)
    gives the symbol the page writes a quantity with and typeset(text)
    sets the symbols of a message as the page sets them.
    """

    offered = {
        device: panel["quantities"]
        for device, panel in state["devices"].items()
    }

    described = quantities(offered)
    listed = glossary(offered)

    if label is not None:
        for entry in [*described.values(), *listed]:
            entry["symbol"] = label(entry["key"])

    return {
        "fields": fields(state["block_forms"]),
        "quantities": described,
        "roles": ROLES,
        "order": list(ORDER),
        "glossary": listed,
        "not_in_a_row": list(NOT_IN_A_ROW),
        "guide": guide(typeset),
        "examples": EXAMPLES,
    }
