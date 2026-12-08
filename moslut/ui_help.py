"""
What each row of a result of the browser interface is, and how its value
was found, which the page shows beside the row.

We keep the words apart from moslut.ui so that they are in one place,
and we take what we can from the code itself, the meanings and units of
the quantities from moslut.database and moslut.lut and what each
quantity sets from moslut.calculator, so that they can't drift from what
the page does. The tests hold the rest to the code, as every row a
calculation or a block returns has to have its help.

The help is set as markup on the page, so it is written as HTML.
"""

import html

from . import calculator, database
from .lut import MOSLUT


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


def _unit(text):
    return text.replace("^2", "²")


def describe(name):
    """
    What a quantity is, as a dict with its "meaning", "unit",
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
        "unit": _unit(unit),
        "formula": formula,
        "source": source,
        "role": calculator.role(name),
    }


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


def calculation_row(key, *, at, section, context, expression=None):
    """
    The help of one row of a calculator result, as {"what", "how"}.

    `at` is the row's tag ("given", "solved" or ""), `section` its
    section, and `context` says how the point was found, with
    "width_given", "width_by" (the row that set the width), "gate",
    "length" and "together" (the rows that set them, as the plan of the
    facts names them), "forms" (how the table gives each terminal
    capacitance), "partner" (the overlap or junction of each intrinsic
    capacitance) and "dW" (the offset of the drawn width, as text).
    """

    width_given = context["width_given"]
    width_by = context.get("width_by")

    if expression is not None:
        return {
            "what": f"The expression <code>{expression}</code> of Also report.",
            "how": (
                "Worked out at the result, with each quantity in it at "
                + ("the sized width." if width_given
                   else "the characterised width, as no row sets the width.")
            ),
        }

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
        elif context.get("gate") in ("gm/ID", "V*"):
            how = (
                "Solved from gm/ID by the table's own solve, at each grid "
                "corner around the point, which are then averaged."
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

        return {
            "what": what,
            "how": (
                f"Solved for from {by}, as r = {by} over its value at the "
                f"characterised width, W<sub>eff</sub> = r "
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
            how = "Read from the table, which stores the total, at this operating point."
        else:
            terms = " + ".join(
                f"|{part}|" if index == 0 else part
                for index, part in enumerate(parts)
            )
            how = (
                f"Assembled from the table's parts at this operating point, as "
                f"{terms}."
            )

        return {"what": what, "how": f"{how} {scaled}"}

    if section == "Capacitance":
        partner = context["partner"].get(key)
        form = context["forms"].get(key)

        if form == "intrinsic" or partner is None:
            how = (
                f"The magnitude of the intrinsic {key}, read from the table "
                f"at this operating point, as the table has no overlap or junction for "
                f"it."
            )
        else:
            how = (
                f"|{key}| + {partner}, the intrinsic term with its overlap "
                f"or junction, read from the table at this operating point."
            )

        return {"what": what, "how": f"{how} {scaled}"}

    found = describe(name) or describe(key)

    if found is not None and found["formula"]:
        how = f"Worked out as {found['formula']} from the table's values at this operating point."
    elif found is not None and found["source"] == "stored":
        how = (
            "Read from the table at this operating point, by linear interpolation "
            "between its grid points."
        )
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
_NODE = "from the node rule at the sized widths"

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
        "V_out_min": "V* of M2 above its rail.",
        "V_out_max": "The other rail.",
        "output_compliance": "VDD less V* of M1.",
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
        "V_out_dc": "Given in the form, or the diode's drop below the rail for a diode load.",
        "V_out_min": "V* of M1 above its rail.",
        "V_out_max": "V* of the load below its rail (or the rail, for a resistor).",
        "swing": "V<sub>out,max</sub> - V<sub>out,min</sub>.",
        "VGS": f"Solved from M1's {_GMID} at its VDS and VSB.",
        "VDS": "V<sub>out,DC</sub> from M1's rail.",
        "vn_in": (
            f"√(4kTγ/{_G}<sub>1</sub> + the load's noise current over "
            f"{_G}<sub>1</sub>²), where an active load gives "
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
        "V_out_dc": "VSB above the rail, as the output is the follower's source.",
        "V_in_dc": "V<sub>out,DC</sub> + VGS.",
        "V_drain": "V<sub>out,DC</sub> + VDS.",
        "vn_in": f"√(4kTγ/{_G}), with γ = 2/3 and T = 300 K.",
        "power": "VDD I<sub>D</sub>.",
        "area": "W L.",
    },
    "differential_pair": {
        "Gm": f"{_G} of one device, which is the pair's differential transconductance.",
        "V_gs": f"Solved from the pair's {_GMID} at its VDS.",
        "V_diff_linear": "√2 V*, the square-law estimate, which is optimistic in weak inversion.",
        "sigma_offset": "√2 " + _PELGROM + " of one device.",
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
        "V_out_min": "V<sub>stack</sub> above the rail.",
        "V_out_max": "The other rail.",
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
            f"{_G}<sub>1</sub> R<sub>out</sub>."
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
        "V_out_dc": "The mirror's diode drop below the load rail.",
        "VDS_in": "V<sub>out,DC</sub> - V<sub>tail</sub>, from the rail.",
        "V_icm": "V<sub>tail</sub> + VGS of the pair.",
        "V_bias_tail": "VGS of the tail.",
        "ICMR_min": "V* of the tail + VGS of the pair.",
        "ICMR_max": "V<sub>out,DC</sub> + V<sub>TH</sub> of the pair, the square-law edge of saturation.",
        "ICMR": "ICMR<sub>max</sub> - ICMR<sub>min</sub>.",
        "V_out_min": "V<sub>tail</sub> + V* of the pair.",
        "V_out_max": "The load rail less V* of the mirror.",
        "output_swing": "V<sub>out,max</sub> - V<sub>out,min</sub>.",
        "sigma_offset": (
            "√(2σ(V<sub>T</sub>)<sub>1</sub>² + 2(g<sub>m3</sub>/"
            "g<sub>m1</sub>)² σ(V<sub>T</sub>)<sub>3</sub>²), "
            "with " + _PELGROM + "."
        ),
        "vn_in": (
            f"√(2 × 4kTγ/{_G}<sub>1</sub> × (1 + "
            f"γ<sub>load</sub>g<sub>m3</sub>/(γ g<sub>m1</sub>))), with "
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
        "V_out_min": "V<sub>tail</sub> + V* of M1 + V* of M2.",
        "V_out_max": "VDD - V* of M4 - V* of M3.",
        "output_swing": "V<sub>out,max</sub> - V<sub>out,min</sub>.",
        "V_bias_cas": "V<sub>tail</sub> + VDS of M1 + VGS of M2.",
        "V_icm": "V<sub>tail</sub> + VGS of M1.",
        "vn_in": (
            f"√(2 × 4kTγ/{_G}<sub>1</sub> × (1 + "
            f"γ<sub>load</sub>g<sub>m4</sub>/(γ g<sub>m1</sub>))), with "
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
        return {"what": what, "how": _MIRROR_OUTPUT}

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
    what = _METRIC_WHAT.get(name) if name in ("sigma_id_rel", "area") else _what(name)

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
