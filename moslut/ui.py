"""
A local browser interface for the LUT toolkit.

Start it with

    moslut-ui

or

    python -m moslut.ui --port 8765

and it opens a page that drives the same library the examples use:
operating-point lookup, device sizing, circuit blocks, plots, device
comparison and corner envelopes, without writing any Python.

It is served from the standard library so the package needs no web
dependency, and it binds to localhost only. The databases are hundreds
of megabytes, so they are loaded once on first use and cached for the
life of the process.
"""

import argparse
import ast
import base64
import errno
import html
import inspect
import io
import json
import math
import os
import re
import signal
import socket
import sys
import threading
import traceback
import weakref
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, urlsplit

import numpy as np

from . import blocks as blocks_module
from . import calculator
from . import plotting
from . import scales
from . import ui_help
from .corners import CornerSet, TablesToChooseFrom, discover, worst_case
from .design import (
    _CAPACITANCE_PARTNER,
    sigma_id_rel,
)
from .lut import MOSLUT, MissingQuantity
from .ui_page import PAGE


# ----------------------------------------------------------------------
# Form definitions
#
# These are kept on the server so that the page can render every
# control without hard-coding the library's parameters in JavaScript.
# ----------------------------------------------------------------------

# The SI unit of each unit a block field is written in, and the factor
# from that unit to it.
FIELD_SI = {
    "uA": ("A", 1e-6),
    "um": ("m", 1e-6),
    "pF": ("F", 1e-12),
    "fF": ("F", 1e-15),
    "kohm": ("\u03a9", 1e3),
    "V": ("V", 1.0),
    None: ("", 1.0),
}


def _number(name, label, default, unit=None, step=None, hint=None):
    si_unit, si_scale = FIELD_SI[unit]

    return {
        "name": name,
        "label": label,
        "type": "number",
        "default": default,
        "unit": unit,
        # The unit as the page writes it, µA for uA, say.
        "unit_label": ui_help.FIELD_UNITS.get(unit, unit),
        # The SI unit a value typed with a prefix or a unit is in, and
        # what a plain number in the field's own unit is in it, so 40 in
        # a field in µA is 40e-6 A, as is 40u or 40uA.
        "si_unit": si_unit,
        "si_scale": si_scale,
        "step": step,
        "hint": hint,
    }


def _inversion(name, label, default):
    """
    A gm/ID field that takes V* instead, if chosen.

    V* = 2/(gm/ID) is the same inversion level read as a voltage, which
    is how many designers think of it, and the form converts it back.
    """

    return {
        "name": name,
        "label": label,
        "type": "slot",
        "chooser": f"{name}_by",
        "choices": ["gm/ID", "V*"],
        "chosen": "gm/ID",
        "default": default,
        "unit": None,
        "hint": None,
        "placeholder": "gm/ID in 1/V, or V* as 150m",
    }


def _choice(name, label, options, default=None, labels=None):
    """
    A dropdown, where `labels` gives the words the page shows for an
    option whose value is a name of the library's (current source for
    current_source), and an option not in it is shown as it is.
    """

    field = {
        "name": name,
        "label": label,
        "type": "choice",
        "options": options,
        "default": default if default is not None else options[0],
    }

    if labels:
        field["labels"] = labels

    return field


# What the page calls each load of the common-source stage, in the form
# and in the Configuration of its result.
LOAD_LABELS = {
    "current_source": "current source",
    "resistive": "resistor",
    "diode": "diode",
}


def _volts(name, label, fraction, hint=None, headroom=None):
    """
    A voltage whose default is a fraction of the supply, which
    block_forms() fills in for the tables loaded.

    `headroom` names the inversion field of the device below this node,
    where the default is then kept at least that device's V* plus
    TAIL_MARGIN, so that at a low supply the fraction alone does not
    leave the device out of saturation.
    """

    field = _number(name, label, None, "V", hint=hint)
    field["fraction"] = fraction

    if headroom is not None:
        field["headroom"] = headroom

    return field


def _length(name, label, multiple):
    """
    A length whose default is a multiple of the shortest length the
    tables hold, which block_forms() fills in.
    """

    field = _number(name, label, None, "um")
    field["multiple"] = multiple

    return field


def _with_load(field, loads):
    """
    A field of the common-source stage that only the loads in `loads`
    use, which the page hides for the others and which those loads
    can't do without.
    """

    return {**field, "when": {"load": list(loads)}}


DEVICE_FIELD = _choice("device", "Device", ["nfet", "pfet"])

BLOCK_FORMS = {
    "current_mirror": [
        DEVICE_FIELD,
        _number("ID_in", "Input current", 20.0, "uA"),
        _inversion("gm_id", "Inversion", 10.0),
        _length("L", "Length", 3.5),
        _number("ratio", "Mirror ratio", 2.0),
        _volts("VDS_out", "Output VDS", 0.36,
               hint="blank uses the diode drop"),
        _volts("VSB", "Body bias", 0.0),
    ],
    "diode_load": [
        _choice("device", "Device", ["pfet", "nfet"]),
        _number("ID", "Current", 50.0, "uA"),
        _inversion("gm_id", "Inversion", 10.0),
        _length("L", "Length", 3.5),
    ],
    "common_source": [
        DEVICE_FIELD,
        _choice("load", "Load", ["current_source", "resistive", "diode"],
                labels=LOAD_LABELS),
        _number("ID", "Current", 50.0, "uA"),
        _inversion("gm_id", "Inversion", 12.0),
        _length("L", "Length", 3.5),
        _number("CL", "Load capacitance", 1.0, "pF"),
        _with_load(
            _volts("V_out_dc", "Output DC", 0.5),
            ("current_source", "resistive"),
        ),
        _with_load(
            _inversion("gm_id_load", "Load inversion", 10.0),
            ("current_source", "diode"),
        ),
        _with_load(
            _length("L_load", "Load length", 7.0),
            ("current_source", "diode"),
        ),
        _volts("VSB", "Body bias", 0.0),
    ],
    "source_follower": [
        DEVICE_FIELD,
        _number("ID", "Current", 50.0, "uA"),
        _inversion("gm_id", "Inversion", 12.0),
        _length("L", "Length", 3.5),
        _volts("VDS", "VDS", 0.45),
        _number("CL", "Load capacitance", 1.0, "pF"),
        _volts("VSB", "Body bias", 0.12),
        _choice("bulk_to_source", "Bulk tied to source", ["no", "yes"]),
    ],
    "differential_pair": [
        DEVICE_FIELD,
        _number("ID_tail", "Tail current", 40.0, "uA"),
        _inversion("gm_id", "Inversion", 15.0),
        _length("L", "Length", 3.5),
        _volts("VDS", "VDS", 0.36),
    ],
    "cascode_stage": [
        DEVICE_FIELD,
        _number("ID", "Current", 20.0, "uA"),
        _inversion("gm_id_in", "Input inversion", 12.0),
        _length("L_in", "Input length", 3.5),
        _inversion("gm_id_cas", "Cascode inversion", 12.0),
        _length("L_cas", "Cascode length", 3.5),
        _volts("VDS_in", "Input VDS", 0.12),
        _volts("VDS_cas", "Cascode VDS", 0.3),
    ],
    "ota_5t": [
        _choice("input_device", "Input pair", ["nfet", "pfet"]),
        _number("ID_tail", "Tail current", 20.0, "uA"),
        _number("CL", "Load capacitance", 2.0, "pF"),
        _inversion("gm_id_in", "Input inversion", 15.0),
        _length("L_in", "Input length", 3.5),
        _inversion("gm_id_load", "Load inversion", 10.0),
        _length("L_load", "Load length", 3.5),
        _inversion("gm_id_tail", "Tail inversion", 10.0),
        _length("L_tail", "Tail length", 7.0),
        _volts("V_tail", "Tail node", 0.09, headroom="gm_id_tail"),
    ],
    "telescopic_ota": [
        _choice("input_device", "Input pair", ["nfet", "pfet"]),
        _number("ID_tail", "Tail current", 20.0, "uA"),
        _number("CL", "Load capacitance", 2.0, "pF"),
        _inversion("gm_id_in", "Input inversion", 15.0),
        _length("L_in", "Input length", 3.5),
        _inversion("gm_id_cas", "Cascode inversion", 12.0),
        _length("L_cas", "Cascode length", 3.5),
        _inversion("gm_id_load", "Load inversion", 10.0),
        _length("L_load", "Load length", 3.5),
        _inversion("gm_id_load_cas", "Load cascode inversion", 10.0),
        _length("L_load_cas", "Load cascode length", 3.5),
        _inversion("gm_id_tail", "Tail inversion", 10.0),
        _length("L_tail", "Tail length", 7.0),
        _volts("V_tail", "Tail node", 0.09, headroom="gm_id_tail"),
    ],
}


# The headings a block's form is set out under, as the Operating point
# tab sets out its fields under Bias and What is known: what the whole
# block takes first, and then each device (or matched pair) with its own
# inversion, length and drain voltage, named as the result names it.
# The fields before the first heading (the device) stand alone.
BLOCK_GROUPS = {
    "current_mirror": [
        (None, ["device"]),
        ("Bias", ["ID_in", "ratio", "VSB"]),
        ("M1 and M2, the mirror", ["gm_id", "L", "VDS_out"]),
    ],
    "diode_load": [
        (None, ["device"]),
        ("Bias", ["ID"]),
        ("M, the diode", ["gm_id", "L"]),
    ],
    "common_source": [
        (None, ["device", "load"]),
        ("Bias and load", ["ID", "CL", "V_out_dc", "VSB"]),
        ("M1, the driver", ["gm_id", "L"]),
        ("MLOAD, the load", ["gm_id_load", "L_load"]),
    ],
    "source_follower": [
        (None, ["device", "bulk_to_source"]),
        ("Bias and load", ["ID", "CL", "VSB"]),
        ("M1, the follower", ["gm_id", "L", "VDS"]),
    ],
    "differential_pair": [
        (None, ["device"]),
        ("Bias", ["ID_tail"]),
        ("M1 and M2, the pair", ["gm_id", "L", "VDS"]),
    ],
    "cascode_stage": [
        (None, ["device"]),
        ("Bias", ["ID"]),
        ("M1, the input", ["gm_id_in", "L_in", "VDS_in"]),
        ("M2, the cascode", ["gm_id_cas", "L_cas", "VDS_cas"]),
    ],
    "ota_5t": [
        (None, ["input_device"]),
        ("Bias and load", ["ID_tail", "CL"]),
        ("M1 and M2, the input pair", ["gm_id_in", "L_in"]),
        ("M3 and M4, the mirror load", ["gm_id_load", "L_load"]),
        ("M5, the tail", ["gm_id_tail", "L_tail", "V_tail"]),
    ],
    "telescopic_ota": [
        (None, ["input_device"]),
        ("Bias and load", ["ID_tail", "CL"]),
        ("M1 and M1', the input pair", ["gm_id_in", "L_in"]),
        ("M2 and M2', the input cascodes", ["gm_id_cas", "L_cas"]),
        ("M4 and M4', the load pair", ["gm_id_load", "L_load"]),
        ("M3 and M3', the load cascodes", ["gm_id_load_cas", "L_load_cas"]),
        ("M5, the tail", ["gm_id_tail", "L_tail", "V_tail"]),
    ],
}


def _required(block):
    """
    The keywords of a block that have no default, which its form has to
    fill in, as a field left blank is left out so that the block's own
    default applies.
    """

    parameters = inspect.signature(getattr(blocks_module, block)).parameters

    return {
        name
        for name, parameter in parameters.items()
        if parameter.kind is parameter.KEYWORD_ONLY
        and parameter.default is parameter.empty
    }


def _refuse_blanks(block, values):
    """
    Refuse a field the block can't do without that came blank, naming it
    as the form does, where the block would otherwise fail on a missing
    keyword. A number field that held text the browser couldn't read as
    a number (such as 40u) arrives blank as well.
    """

    required = _required(block)

    for field in BLOCK_FORMS[block]:
        # A field that only some loads use is needed by those, except
        # the output of a current-source load, which defaults to VDD/2.
        when = field.get("when", {})
        needed = field["name"] in required or any(
            values.get(choice) in chosen
            and not (field["name"] == "V_out_dc"
                     and values.get(choice) == "current_source")
            for choice, chosen in when.items()
        )

        if not needed or values.get(field["name"]) is not None:
            continue

        unit = field.get("unit_label")

        if field["type"] == "number":
            how = f", a number in {unit}" if unit else ", a number"
        else:
            how = ""

        error = ValueError(f"{field['label']} needs a value{how}.")
        # The page puts the message under the field it names.
        error.field = field["name"]

        raise error


# The voltage defaults are rounded to this, in V.
VOLT_STEP = 0.05

# What the blocks add to the tail's V* when they are given no V_tail,
# in V, which the forms keep as the least default of the tail node.
TAIL_MARGIN = 0.05


def _length_default(length, low, high):
    # One significant figure in um, kept inside the tables' range. An
    # end of the range is written with four figures, or more where four
    # would round it past the end (1.7496 um to 1.75 um, say), as the
    # form's value is read back in metres and checked against the table.
    um = float(f"{length * 1e6:.1g}")
    um = min(max(um, low * 1e6), high * 1e6)

    for digits in range(4, 18):
        shown = float(f"{um:.{digits}g}")

        if low <= shown * 1e-6 <= high:
            return shown

    return um


def block_forms(VDD, L):
    """
    The block forms with their defaults filled in for a supply VDD in
    V and the lengths L in m that the tables hold.

    The voltages are fractions of VDD rounded to VOLT_STEP, and the
    lengths multiples of the shortest one rounded to one significant
    figure. We chose them so that the defaults are the ones the
    interface had before it read them from the tables (such as the
    output at VDD/2). A tail node is kept at least the V* of its tail
    at the form's default inversion plus TAIL_MARGIN, rounded up to
    VOLT_STEP, which is the blocks' own default, as at 1.8 V the
    fraction alone gives 0.15 V, below the 0.2 V of V* that the tail
    has at gm/ID = 10.
    """

    low, high = float(np.min(L)), float(np.max(L))

    forms = {}

    for name, fields in BLOCK_FORMS.items():
        forms[name] = []
        required = _required(name)

        for field in fields:
            field = dict(field)

            # The page refuses such a field left blank before it asks.
            field["required"] = field["name"] in required

            if "fraction" in field:
                steps = round(field["fraction"] * VDD / VOLT_STEP)

                if "headroom" in field:
                    gm_id = next(
                        other["default"] for other in fields
                        if other["name"] == field["headroom"]
                    )
                    least = (2.0 / gm_id + TAIL_MARGIN) / VOLT_STEP

                    # The small allowance keeps a floor that is a whole
                    # number of steps, such as 0.25 V, from rounding up
                    # to the next one through a rounding error.
                    steps = max(steps, math.ceil(least - 1e-9))

                field["default"] = round(steps * VOLT_STEP, 2)

            elif "multiple" in field:
                field["default"] = _length_default(
                    field["multiple"] * low, low, high,
                )

            forms[name].append(field)

    return forms


# Fields that arrive in engineering units and must be converted to SI.
UNIT_SCALE = {
    "uA": 1e-6,
    "pF": 1e-12,
    "fF": 1e-15,
    "um": 1e-6,
    "kohm": 1e3,
}

BLOCK_ORDER = [
    "current_mirror",
    "diode_load",
    "common_source",
    "source_follower",
    "differential_pair",
    "cascode_stage",
    "ota_5t",
    "telescopic_ota",
]

# What the page calls each block, where BLOCK_ORDER holds the names that
# moslut.blocks and the requests use.
BLOCK_NAMES = {
    "current_mirror": "Current mirror",
    "diode_load": "Diode load",
    "common_source": "Common-source stage",
    "source_follower": "Source follower",
    "differential_pair": "Differential pair",
    "cascode_stage": "Cascode stage",
    "ota_5t": "Five-transistor OTA",
    "telescopic_ota": "Telescopic OTA",
}

PLOT_KINDS = {
    "vs_gmid": "Quantity vs gm/ID",
    "vs_length": "Quantity vs length",
    "vs_vgs": "Quantity vs gate voltage",
    "vs_vds": "Quantity vs drain voltage",
    "vs_vsb": "Quantity vs body bias",
    "gmid_length_map": "gm/ID vs length map",
}


# ----------------------------------------------------------------------
# Session: the loaded databases
# ----------------------------------------------------------------------

class Session:
    """
    Holds the loaded databases, where loading is deferred and cached as
    a float32 pair is still well over 400 MB.

    We find the tables in data_dir by what they record (see
    moslut.corners.discover), and `technology` chooses between several
    technologies in one folder. VDD is taken from the tables unless it
    is given.
    """

    def __init__(self, data_dir, VDD=None, *, technology=None, demo=False):
        self.data_dir = Path(data_dir)
        self.given_VDD = None if VDD is None else float(VDD)
        self.technology = technology
        self.demo = demo

        self._lock = threading.Lock()
        self._corner_set = None
        self._found = None
        self._set_aside = []
        self._set_aside_older = True
        self._vdd_from = None

    # ------------------------------------------------------------------

    def tables(self):
        """
        The chosen technology, its {corner: {"nfet": info, "pfet":
        info}} and the notes, all from describe(), so nothing is loaded.
        """

        if self._found is None:
            found = discover(self.data_dir)

            try:
                technology, pairs = found.choose(self.technology)

            except TablesToChooseFrom as error:
                # choose() says how to choose from Python, while here
                # there is --technology and no option for the devices.
                if error.choice == "technology":
                    how = "Choose one with --technology."
                else:
                    how = (
                        "moslut ui takes one device of each kind, so keep "
                        "the tables of each device in a folder of its own."
                    )

                raise ValueError(f"{error.found} {how}") from None

            except ValueError as error:
                if found.tables:
                    raise

                raise ValueError(
                    f"No pair of tables found in {self.data_dir}. A pair "
                    f"is an nfet and a pfet table of the same technology "
                    f"and corner. Build them with moslut characterise "
                    f"(see docs/ngspice.md), start moslut-ui with --data "
                    f"pointing at the directory that holds them, or try "
                    f"moslut ui --demo."
                    + (f" {' '.join(found.notes)}" if found.notes else "")
                ) from error

            notes = list(found.notes)
            VDD = self._supply(pairs, notes)

            self._found = (technology, pairs, notes, VDD)
            self._set_aside = list(found.set_aside_notes)
            self._set_aside_older = found.set_aside_are_older

        return self._found

    def _supply(self, pairs, notes):
        if self.given_VDD is not None:
            self._vdd_from = "given"
            return self.given_VDD

        recorded = {
            info["vdd"]
            for devices in pairs.values()
            for info in devices.values()
            if info["vdd"] is not None
        }

        if len(recorded) > 1:
            raise ValueError(
                f"The tables give different supplies ("
                f"{', '.join(f'{v:g} V' for v in sorted(recorded))}), so "
                f"choose one with --vdd."
            )

        if recorded:
            self._vdd_from = "tables"
            return recorded.pop()

        # Nothing records it, so we take the largest VDS both devices
        # were swept to, which is the supply the tables were built for.
        # A swept axis ends a rounding error away from its nominal
        # value, so we round it to the millivolt.
        VDD = round(
            min(
                float(info["axes"]["VDS"][-1])
                for devices in pairs.values()
                for info in devices.values()
            ),
            3,
        )

        self._vdd_from = "VDS"

        notes.append(
            f"The tables don't record their supply, so VDD is taken as "
            f"{VDD:g} V, the largest VDS they were swept to. Give "
            f"another with --vdd."
        )

        return VDD

    @property
    def VDD(self):
        return self.tables()[3]

    @property
    def notes(self):
        return list(self.tables()[2])

    def available_corners(self):
        _, pairs, _, _ = self.tables()

        return sorted(pairs)

    def corners(self):
        with self._lock:
            if self._corner_set is None:
                _, pairs, _, VDD = self.tables()

                self._corner_set = CornerSet.from_tables(pairs, VDD=VDD)

            return self._corner_set

    def kit(self, corner=None):
        corners = self.corners()

        if corner in (None, "", "nominal"):
            return corners.nominal_kit

        try:
            return corners[corner]

        except KeyError:
            raise ValueError(
                f"No corner '{corner}'. The corners are: "
                f"{', '.join(corners)}."
            ) from None

    def lut(self, device, corner=None):
        return self.kit(corner).device(device)

    # ------------------------------------------------------------------

    def describe(self):
        corners = self.corners()
        kit = corners.nominal_kit

        panels = {}

        for name in ("nfet", "pfet"):
            lut = kit.device(name)

            # The page offers a chart or a form whatever its device's
            # tables carry at any corner, the nominal one's first, as a
            # corner other than the nominal one may carry more.
            offered = []

            for _, one in [(None, kit), *corners.items()]:
                offered += [
                    q for q in one.device(name).available_quantities
                    if q != "id" and q not in offered
                ]

            # What the table says about itself, leaving out what it
            # doesn't give so the page never shows a null.
            described = {
                "model": lut.model,
                "device": lut.device,
                "technology": lut.technology,
                "corner": (
                    None if lut.corner == "unspecified" else lut.corner
                ),
                "vdd": lut.vdd,
                "temperature": lut.temperature,
                "notes": lut.provenance.get("notes"),
            }

            panels[name] = {
                **{
                    key: value for key, value in described.items()
                    if value is not None
                },
                "label": lut.label,
                "dtype": str(lut.dtype),
                "W": lut.W,
                "W_eff": lut.W_eff,
                "nf": lut.nf,
                "axes": {
                    axis: {
                        "min": float(values[0]),
                        "max": float(values[-1]),
                        "count": int(len(values)),
                    }
                    for axis, values in (
                        ("L", lut.L),
                        ("VSB", lut.VSB),
                        ("VDS", lut.VDS),
                        ("VGS", lut.VGS),
                    )
                },
                # "id" is the characterised device's current, which
                # "ID" now reports whenever nothing else is sized, so
                # offering both would be the same number twice.
                "quantities": (
                    offered
                    + list(BIAS_QUANTITIES)
                    + list(SIZING_QUANTITIES)
                ),
                # The page reads this as "the capacitances include the
                # overlap and the junction", so it has to mean that,
                # whether the totals are stored or assembled from parts.
                "extended": _overlap_included(lut),
                "L_values": [float(v) for v in lut.L],
                "ranges": _quantity_ranges(lut),
            }

        technology, _, notes, VDD = self.tables()
        set_aside = self._set_aside

        # Both devices' lengths, so a default suits either.
        lengths = [
            max(kit.nmos.L[0], kit.pmos.L[0]),
            min(kit.nmos.L[-1], kit.pmos.L[-1]),
        ]

        state = {
            "data_dir": str(self.data_dir),
            "technology": technology,
            "VDD": VDD,
            "VDD_from": self._vdd_from,
            "corners": list(corners),
            "nominal": corners.nominal,
            "devices": panels,
            "blocks": BLOCK_ORDER,
            "block_names": BLOCK_NAMES,
            "block_forms": block_forms(VDD, lengths),
            "block_groups": BLOCK_GROUPS,
            "plot_kinds": PLOT_KINDS,
            "slot_variables": list(SLOT_VARIABLES),
            # The page reads every number with the server's own table.
            "numbers": scales.table(),
            # The kit takes these from its tables, which may not carry
            # them, and the page then says there is no mismatch data.
            "constants": {
                key: getattr(kit, key, None)
                for key in (
                    "avt_n", "avt_p", "abeta_n", "abeta_p",
                    "mismatch_dl", "mismatch_dw",
                )
            },
            # The tables set aside for newer ones are folded into one
            # line on the page, as there may be several and they need
            # nothing done, while the other notes stay in view.
            "notes": [note for note in notes if note not in set_aside],
            "set_aside": {
                "summary": _set_aside_summary(
                    len(set_aside), self.data_dir,
                    older=self._set_aside_older,
                ),
                "notes": set_aside,
                "advice": (
                    f"Only the tables they were set aside for are used, "
                    f"and moving them out of "
                    f"{self.data_dir.name or self.data_dir} removes this "
                    f"line."
                ),
            } if set_aside else None,
            "demo": self.demo,
        }

        return state


def _set_aside_summary(count, data_dir, *, older):
    """The one line the page shows for the tables set aside."""

    older = "older " if older else ""
    tables = "table" if count == 1 else "tables"
    was = "was" if count == 1 else "were"

    return (
        f"{count} {older}{tables} in {Path(data_dir).name or data_dir} "
        f"{was} set aside"
    )


# ----------------------------------------------------------------------
# Display labels
#
# Result keys are lowercase identifiers as that is what reads well in
# Python, however on a page they should look like the symbols a
# designer writes (V_GS, g_m/I_D, C_gd, W_eff), and as these render as
# HTML the subscripts are real ones.
# ----------------------------------------------------------------------

# Symbols that may appear inside prose (assumptions, warnings and
# notes), which should be set with a real subscript there too. We use
# an explicit list rather than a pattern, as "use_valid" and
# "scale_to_width" also contain underscores and must be left alone.
_PROSE_SYMBOLS = (
    "ICMR_max", "ICMR_min", "GBW", "Gm",
    "V_DS", "V_GS", "V_SB", "V_TH", "V_D", "V_G", "V_S", "V_B",
    "V_tail", "V_out", "V_in", "V_diff,lin", "V_dsat", "V_ov",
    "VSB_in", "VSB_cas", "VDS_in", "VDS_out",
    "C_out", "C_in", "C_gd", "C_gs", "C_gg", "C_db", "C_sb", "C_sg",
    "C_x", "C_mirror",
    "R_out", "G_m", "g_m", "g_ds", "g_mb", "r_o",
    "I_D", "I_out", "I_in", "I_tail", "f_3dB", "f_3db", "f_T", "ft_in",
    "f_p2", "f_p_mirror", "A_mis",
    "W_eff", "L_eff", "A_VT", "A_β", "PM_est", "SR",
)

# Longest first, so V_DS is matched before V_D.
_PROSE_PATTERN = re.compile(
    "(?<![A-Za-z0-9_])("
    + "|".join(
        re.escape(symbol)
        for symbol in sorted(_PROSE_SYMBOLS, key=len, reverse=True)
    )
    + ")(?![A-Za-z0-9_])"
)


# The interface has no way to take the Pelgrom constants other than
# from the tables, so where the library's advice is to give them to
# DesignKit, the page says how to get them into the tables instead.
_PELGROM_NAMES = frozenset({"avt", "abeta"})

_LIBRARY_PELGROM_ADVICE = (
    "give them to DesignKit, or build the table from a profile with avt "
    "and abeta"
)

_PAGE_PELGROM_ADVICE = (
    "the interface takes them only from the tables, so add avt and abeta "
    "to the device in its profile and build the tables again"
)

_PAGE_PELGROM_HINT = (
    "The interface takes them only from the tables, so add avt and abeta "
    "to the device in its profile and build the tables again, or record "
    "them in the table as docs/table-format.md describes."
)


# The library tells a caller how to put a differential pair in its own
# well, which the block forms of the page have no field for, so the
# page leaves that out.
_LIBRARY_VSB_IN_ADVICE = " (pass VSB_in=0 for a pair in its own well)"

# Result keys that the library's sentences name, as a caller in Python
# reads them, which the page writes as their rows are labelled.
_PAGE_KEY_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])(Av_ideal_load|mirror_error|sigma_id_rel|vn_in)"
    r"(?![A-Za-z0-9_])"
)


# The library says LUT, which the page never introduces, as it calls
# them the tables throughout.
_LUT_WORD = re.compile(r"\bLUT\b")

# The first word of a message, which the page starts with a capital
# unless it is a quantity (gds, say) or the corner that a message of the
# Corners tab begins with ("typical: ...").
_FIRST_WORD = re.compile(r"([a-z]+)(?=[\s,])")


def _prose(text):
    """
    A message for the page, which sets it as markup. A table's name
    comes from its file and may hold < or &, so we escape the text
    before typeset() adds its subscripts.
    """

    text = text.replace(_LIBRARY_PELGROM_ADVICE, _PAGE_PELGROM_ADVICE)
    text = text.replace(_LIBRARY_VSB_IN_ADVICE, "")
    text = _LUT_WORD.sub("table", text)

    first = _FIRST_WORD.match(text)

    if first and first.group(1) not in LABELS:
        text = text[0].upper() + text[1:]

    return _PAGE_KEY_PATTERN.sub(
        lambda match: LABELS[match.group(1)],
        typeset(html.escape(text, quote=False)),
    )


def typeset(text):
    """
    Render the symbols in a sentence with real subscripts.

    Applied to assumptions, warnings and notes, which are written once
    in the library and read both in a terminal and on the page.
    """

    def replace(match):
        symbol = match.group(1)

        # A quantity of the result tables is set as the tables set it,
        # so that a warning about f_p_mirror shows f with "p,mirror"
        # below it, as its row does, rather than "p_mirror".
        if symbol in LABELS:
            return LABELS[symbol]

        if "_" not in symbol:
            return symbol

        base, subscript = symbol.split("_", 1)

        return _sub(base, subscript)

    return _joined_math(_PROSE_PATTERN.sub(replace, text))


def _sub(base, subscript):
    """
    A symbol with a subscript, in the LaTeX the page sets with KaTeX,
    where the page sets the subscript (and a base of several letters,
    such as ICMR) upright, so neither needs \\mathrm here.
    """

    return f"${base}_{{{subscript}}}$"


# A stretch of an equation around its LaTeX: numbers, operators,
# brackets and spaces, as in "= 1 / (2π · " before R_out.
_EQUATION = re.compile(
    r"(?:\$[^$]+\$|(?<![A-Za-z0-9])[0-9]+(?:\.[0-9]+)?|[()/*+=·−≈≤≥πσΔβγ√²°|-]|\s"
    # A single letter is a variable where it touches an operator or a
    # bracket, as W in (I_D/W) or W = ..., but not where it stands
    # between words, as the article a does.
    r"|(?:(?<=[/*(·|=+Δ−-])|(?<=[/*(·|=+−-] ))[A-Za-z](?![A-Za-z0-9])"
    r"|(?<![A-Za-z0-9])[A-Za-z](?= ?[/*)·|=+−-]))+"
)
_OPERATOR = re.compile(r"[/*+=·−≈≤≥√²-]")
_ISLAND = re.compile(r"\$[^$]+\$")


def _equation(run):
    """
    One stretch that _EQUATION found, with its LaTeX made one equation
    when it is one (two symbols, or a symbol and an operator), and the
    spaces, the full stop and the brackets that it doesn't close left
    outside.
    """

    if len(_ISLAND.findall(run)) < 2 and not _OPERATOR.search(_ISLAND.sub("", run)):
        return run

    start, end = 0, len(run)

    def trim():
        nonlocal start, end
        changed = True

        while changed and start < end:
            changed = False
            body = run[start:end]

            if body[0] in " \n=/*+·)" or (
                body[0] == "(" and body.count("(") > body.count(")")
            ):
                start += 1
                changed = True
            elif body[-1] in " \n/*+=·−-(" or (
                body[-1] == ")" and body.count(")") > body.count("(")
            ) or (body[-1] == "." and not body[-2:-1].isdigit()):
                end -= 1
                changed = True

    trim()
    body = run[start:end]

    # A stretch whose brackets or bars don't pair up runs into the words
    # around it, so it is left as it was.
    if (
        "$" not in body
        or body.count("(") != body.count(")")
        or body.count("|") % 2
    ):
        return run

    return run[:start] + "$" + body.replace("$", "") + "$" + run[end:]


def _joined_math(text):
    """
    Join the pieces of LaTeX in `text` that make one equation, with the
    numbers, operators and brackets between and around them, so that
    "$f_{3dB}$ = 1 / (2π · $R_{out}$ · $C_{out}$)" is set as one
    equation rather than as symbols in plain text.
    """

    return _EQUATION.sub(lambda match: _equation(match.group(0)), text)


def _build_labels():
    labels = {
        # Bias and terminal voltages
        "VGS": _sub("V", "GS"),
        "VDS": _sub("V", "DS"),
        "VSB": _sub("V", "SB"),
        "V_gs": _sub("V", "GS"),
        "vth": _sub("V", "TH"),
        "vov": _sub("V", "ov"),
        "vstar": "$V^{*}$",
        "vdsat": _sub("V", "dsat"),
        "vdseff": _sub("V", "ds,eff"),
        "VDS_in": _sub("V", "DS,in"),
        "VDS_out": _sub("V", "DS,out"),
        "VSB_cas": _sub("V", "SB,cas"),

        # Node voltages
        "V_out_dc": _sub("V", "out,DC"),
        "V_out_min": _sub("V", "out,min"),
        "V_out_max": _sub("V", "out,max"),
        "V_out": _sub("V", "out"),
        "V_in": _sub("V", "in"),
        "V_in_dc": _sub("V", "in,DC"),
        "V_node": _sub("V", "node"),
        "V_drain": _sub("V", "D"),
        "V_tail": _sub("V", "tail"),
        "V_icm": _sub("V", "ICM"),
        "V_diode": _sub("V", "diode"),
        "V_drop": _sub("V", "drop"),
        "V_drop_load": _sub("V", "drop,load"),
        "V_bias_tail": _sub("V", "bias,tail"),
        "V_bias_cas": _sub("V", "bias,cas"),
        "V_shift": _sub("V", "shift"),
        "V_stack": _sub("V", "stack"),
        "V_stack_required": _sub("V", "stack,req"),
        "V_headroom_spare": _sub("V", "headroom,spare"),
        "V_headroom_in": _sub("V", "headroom,in"),
        "V_diff_linear": _sub("V", "diff,lin"),
        "ICMR_min": _sub("ICMR", "min"),
        "ICMR_max": _sub("ICMR", "max"),
        "ICMR": "ICMR",
        "output_compliance": "Output compliance",
        "output_swing": "Output swing",
        "swing": "Output swing",
        "bias_residual": "Bias residual",

        # Currents
        "id": _sub("I", "D"),
        "ID": _sub("I", "D"),
        "ID_in": _sub("I", "in"),
        "ID_out": _sub("I", "out"),
        "ID_out_ideal": _sub("I", "out,ideal"),
        "ID_tail": _sub("I", "tail"),
        "ID_branch": _sub("I", "branch"),
        "isub": _sub("I", "sub"),

        # Conductances
        "gm": _sub("g", "m"),
        "gds": _sub("g", "ds"),
        "gmb": _sub("g", "mb"),
        "Gm": _sub("G", "m"),
        "G_out": _sub("G", "out"),
        "g_out": _sub("g", "out"),
        "gm_in": _sub("g", "m,in"),
        "gm_out": _sub("g", "m,out"),
        "gm_cas": _sub("g", "m,cas"),
        "gmb_cas": _sub("g", "mb,cas"),
        "gds_in": _sub("g", "ds,in"),
        "gds_out": _sub("g", "ds,out"),
        "gds_load": _sub("g", "ds,load"),

        # Resistances
        "ro": _sub("r", "o"),
        "r_out": _sub("r", "out"),
        "Rout": _sub("R", "out"),
        "ro_in": _sub("r", "o,in"),
        "ro_cas": _sub("r", "o,cas"),
        "ro_out": _sub("r", "o,out"),
        "R_up": _sub("R", "up"),
        "R_down": _sub("R", "down"),
        "R": "R",

        # Lumped capacitance
        "C_out": _sub("C", "out"),
        "C_in": _sub("C", "in"),
        "CL": _sub("C", "L"),
        "C_x": _sub("C", "x"),
        "C_mirror": _sub("C", "mirror"),
        "cgdo": _sub("C", "gd,ovl"),
        "cgso": _sub("C", "gs,ovl"),
        "cgbo": _sub("C", "gb,ovl"),
        "capbd": _sub("C", "db,junc"),
        "capbs": _sub("C", "sb,junc"),
        "qinv": _sub("Q", "inv"),

        # Ratios and densities
        "gm_id": f"{_sub('g', 'm')}/{_sub('I', 'D')}",
        "gm_gds": f"{_sub('g', 'm')}/{_sub('g', 'ds')}",
        "gds_id": f"{_sub('g', 'ds')}/{_sub('I', 'D')}",
        "gmb_gm": f"{_sub('g', 'mb')}/{_sub('g', 'm')}",
        "id_w": "$I_{D}/W$",
        "gm_w": "$g_{m}/W$",
        "gds_w": "$g_{ds}/W$",
        "cgg_w": "$C_{gg}/W$",

        # Frequency and dynamics
        "ft": _sub("f", "T"),
        "ft_est": _sub("f", "T,est"),
        "ft_in": _sub("f", "T,in"),
        "GBW": "$GBW$",
        "f_3db": _sub("f", "3dB"),
        "f_p_mirror": _sub("f", "p,mirror"),
        "f_p2": _sub("f", "p2"),
        "SR": "$SR$",
        "PM_est": _sub("PM", "est"),

        # Gain
        "Av": _sub("A", "v"),
        "Av_db": f"{_sub('A', 'v')} [dB]",
        "Av_ideal_load": _sub("A", "v,ideal"),
        "gain_boost": "Gain boost",

        # Geometry
        "W": "W",
        "W_eff": _sub("W", "eff"),
        "W_char": _sub("W", "char"),
        "W_char_eff": _sub("W", "char,eff"),
        "W_offset": "$ΔW$",
        "W_unit": _sub("W", "unit"),
        "W_in": _sub("W", "in"),
        "W_out": _sub("W", "out"),
        "W_in_eff": _sub("W", "in,eff"),
        "W_out_eff": _sub("W", "out,eff"),
        "W_load": _sub("W", "load"),
        "W_tail": _sub("W", "tail"),
        "W_cas": _sub("W", "cas"),
        "L": "L",
        "L_in": _sub("L", "in"),
        "L_load": _sub("L", "load"),
        "L_tail": _sub("L", "tail"),
        "L_cas": _sub("L", "cas"),
        "nf": _sub("n", "f"),
        "area": "Area",

        # Mismatch and noise
        "sigma_vth_in": "$σ(V_{TH})$, in",
        "sigma_vth_out": "$σ(V_{TH})$, out",
        "sigma_id_rel": "$σ(I_{D})/I_{D}$",
        "sigma_offset": _sub("σ", "OS"),
        "vn_in": _sub("v", "n,in"),
        "vn_out": _sub("v", "n,out"),
        "sth": _sub("S", "th"),
        "sfl": _sub("S", "fl"),

        # Whole-block figures
        "power": "P",
        "mirror_error": "Mirror error",
        "ratio": "Ratio",
        "m_out": "Unit devices m",
        "topology": "Topology",
        "load": "Load",
        "body_effect_loss": "Body-effect loss",
        "W_ratio": "W ratio",
        "gm_gds_out": f"{_sub('g', 'm')}/{_sub('g', 'ds')} out",
        "W_load_cas": _sub("W", "load,cas"),
        "L_load_cas": _sub("L", "load,cas"),
        "gain_ratio": f"{_sub('g', 'm')}/{_sub('g', 'ds')} ratio",
        "ft_ratio": f"{_sub('f', 'T')} ratio",
        "cgg_ratio": f"{_sub('C', 'gg')} ratio",
        "cgg_tot": _sub("C", "gg,total"),
        "gm_mismatch_rel": "Solver residual",
    }

    # The capacitance matrix and the terminal charges follow one rule
    # each, so they are generated rather than listed.
    for row in "gdsb":
        for column in "gdsb":
            labels[f"c{row}{column}"] = _sub("C", f"{row}{column}")

        labels[f"q{row}"] = _sub("Q", row.upper())

    for intrinsic in ("cgd", "cgs", "cgb", "cdb", "csb"):
        labels[f"{intrinsic}_tot"] = _sub(
            "C", f"{intrinsic[1:]},total"
        )

    return {key: _joined_math(label) for key, label in labels.items()}


LABELS = _build_labels()


def display_label(key):
    """
    HTML label for a result key.

    Falls back to splitting on the first underscore, so a key added to
    the library later still renders as a symbol with a subscript rather
    than as a raw identifier.
    """

    if key in LABELS:
        return LABELS[key]

    if "_" in key:
        base, subscript = key.split("_", 1)

        return _sub(base, subscript.replace("_", ","))

    return key


# ----------------------------------------------------------------------
# Value formatting
# ----------------------------------------------------------------------

_SI_UNITS = {
    "W": "m", "W_eff": "m", "W_in": "m", "W_out": "m", "W_load": "m",
    "W_tail": "m", "W_cas": "m", "W_unit": "m", "W_in_eff": "m",
    "W_out_eff": "m", "W_char": "m", "W_char_eff": "m",
    "W_offset": "m", "W_load_cas": "m",
    "L": "m", "L_in": "m", "L_load": "m", "L_tail": "m", "L_cas": "m",
    "L_load_cas": "m",
    "ID": "A", "ID_in": "A", "ID_out": "A", "ID_tail": "A",
    "ID_branch": "A", "ID_out_ideal": "A", "id": "A", "isub": "A",
    "gm": "S", "gds": "S", "gmb": "S", "Gm": "S", "G_out": "S",
    "gm_out": "S", "gds_out": "S", "g_out": "S", "gm_in": "S",
    "gm_cas": "S", "gmb_cas": "S", "gds_in": "S", "gds_load": "S",
    "ro": "\u03a9", "Rout": "\u03a9", "r_out": "\u03a9", "R": "\u03a9",
    "ro_in": "\u03a9", "ro_cas": "\u03a9", "ro_out": "\u03a9",
    "R_up": "\u03a9", "R_down": "\u03a9",
    "C_out": "F", "C_in": "F", "CL": "F", "C_x": "F", "C_mirror": "F",
    "cgg": "F", "cgd": "F", "cgs": "F", "cgb": "F",
    "cdg": "F", "cdd": "F", "cds": "F", "cdb": "F",
    "csg": "F", "csd": "F", "css": "F", "csb": "F",
    "cbg": "F", "cbd": "F", "cbs": "F", "cbb": "F",
    "cgdo": "F", "cgso": "F", "capbd": "F", "capbs": "F",
    "cgd_tot": "F", "cgs_tot": "F", "cdb_tot": "F", "csb_tot": "F",
    "cgg_tot": "F", "cgb_tot": "F",
    "GBW": "Hz", "f_3db": "Hz", "f_p_mirror": "Hz", "f_p2": "Hz",
    "ft": "Hz", "ft_est": "Hz", "ft_in": "Hz",
    "power": "W", "area": "m2", "SR": "V/s",
    "qg": "C", "qd": "C", "qs": "C", "qb": "C", "qinv": "C",
    "vn_in": "V/\u221aHz", "vn_out": "V/\u221aHz",
}

_VOLT_KEYS = {
    "VGS", "VDS", "VSB", "vth", "vov", "vstar", "vdsat", "vdseff",
    "V_out_dc", "V_out_min", "V_out_max", "V_diode", "V_drop",
    "V_drop_load", "V_tail", "V_icm", "ICMR_min", "ICMR_max", "ICMR",
    "V_bias_tail", "V_bias_cas", "V_in", "V_node", "V_stack",
    "V_shift", "V_headroom_in", "output_compliance", "swing",
    "output_swing", "V_diff_linear", "V_in_dc",
    "V_out", "V_drain", "VDS_in", "VDS_out", "V_stack_required",
    "V_headroom_spare", "V_gs", "VSB_cas",
}

# These are also in volts, but small ones, and as a fixed four decimals
# renders a 2.2 mV offset as "0.0022 V", they get an SI prefix instead.
_SMALL_VOLT_KEYS = {
    "sigma_offset", "sigma_vth_in", "sigma_vth_out", "bias_residual",
}

_RATIO_KEYS = {
    "mirror_error", "sigma_id_rel", "spread_rel", "body_effect_loss",
}

# Normalised quantities are stored per metre, which is never how a
# designer reads them, so each carries its own scale and label.
#
# 1 A/m is exactly 1 uA/um, which is why id_w scales by one.
_NORMALISED = {
    "id_w": (1.0, "\u00b5A/\u00b5m"),
    # 1 S/m is exactly 1 uS/um, the same identity as A/m == uA/um.
    "gm_w": (1.0, "\u00b5S/\u00b5m"),
    "gds_w": (1.0, "\u00b5S/\u00b5m"),
    "cgg_w": (1e9, "fF/\u00b5m"),
    "gm_id": (1.0, "1/V"),
    "gds_id": (1.0, "1/V"),
    "gm_gds": (1.0, ""),
    "gmb_gm": (1.0, ""),
    "vstar": (1.0, "V"),
}

# Noise densities, in A^2/Hz. We leave these without an SI prefix, as a
# prefix on a squared unit reads two ways (pA^2/Hz could be read as
# 1e-12 A^2/Hz or as 1e-24 A^2/Hz).
_DENSITY_UNITS = {
    "sth": "A\u00b2/Hz",
    "sfl": "A\u00b2/Hz",
}

# A value takes the larger of two prefixes from 0.3 of it upwards, so 300 fF
# is 0.3 pF and 948.2 nm is 0.9482 µm, while 299 fF and 280 nm keep the
# smaller prefix. Every result has the same boundary, so a table never has
# 948.2 nm beside 8.803 µm.
PREFIX_STEP_UP = 0.3


def _engineering(value, unit, digits=4, largest=None):
    """
    Format a number with an SI prefix, which is the largest whose scale
    times PREFIX_STEP_UP the number reaches, and never above `largest`
    (a scale such as 1e-6), where a number too large for that prefix is
    given in whole units rather than in exponent form (12850 µm).
    """

    if value is None:
        return "-"

    if isinstance(value, bool):
        return "yes" if value else "no"

    if not isinstance(value, (int, float)) or not np.isfinite(value):
        return "-"

    if value == 0.0:
        return f"0 {unit}".strip()

    prefixes = [
        (1e12, "T"), (1e9, "G"), (1e6, "M"), (1e3, "k"),
        (1.0, ""), (1e-3, "m"), (1e-6, "\u00b5"), (1e-9, "n"),
        (1e-12, "p"), (1e-15, "f"), (1e-18, "a"), (1e-21, "z"),
    ]

    magnitude = abs(value)

    for scale, prefix in prefixes:
        if largest is not None and scale > largest:
            continue

        if magnitude >= scale * PREFIX_STEP_UP:
            shown = value / scale
            text = (
                f"{shown:.0f}" if abs(shown) >= 10 ** digits
                else f"{shown:.{digits}g}"
            )
            return f"{text} {prefix}{unit}".strip()

    return f"{value:.{digits}g} {unit}".strip()


def format_value(key, value):
    """Human-readable string for one result entry."""

    if isinstance(value, str):
        return value

    if value is None:
        return "-"

    if isinstance(value, bool):
        return "yes" if value else "no"

    if not isinstance(value, (int, float)):
        return str(value)

    if not np.isfinite(value):
        return "-"

    # Headline tables label keys like "W (drawn)" or "cgg (sized)",
    # where the unit follows from the base name.
    base = key.split(" (")[0]

    if base in _VOLT_KEYS:
        return f"{value:.4f} V"

    if base in _SMALL_VOLT_KEYS:
        return _engineering(value, "V")

    if base in _NORMALISED:
        scale, label = _NORMALISED[base]

        return f"{value * scale:.5g} {label}".strip()

    if base in _RATIO_KEYS:
        return f"{value * 100:.3f} %"

    if base in _DENSITY_UNITS:
        return f"{value:.4g} {_DENSITY_UNITS[base]}"

    if base == "area":
        return f"{value * 1e12:.3f} \u00b5m\u00b2"

    if base == "PM_est":
        return f"{value:.1f}\u00b0"

    # Slew rate is conventionally quoted per microsecond.
    if base == "SR":
        return f"{value / 1e6:.4g} V/\u00b5s"

    unit = _SI_UNITS.get(base)

    if unit == "m2":
        return f"{value * 1e12:.3f} \u00b5m\u00b2"

    # Lengths and widths are never in mm, as a designer reads a wide
    # device in µm (669.2 µm, not 0.6692 mm).
    if unit == "m":
        return _engineering(value, unit, largest=1e-6)

    if unit:
        return _engineering(value, unit)

    return f"{value:.5g}"


def tabulate(mapping, skip=(), annotate=None):
    """
    Turn a result into ordered rows for the page.

    `mapping` is either a dict, or a list of (key, value) or
    (key, value, annotation) tuples. The list form exists because a
    comparison table needs the same key twice, once per device.

    `annotate` maps a key to a short qualifier shown after the symbol.
    It carries the width distinction, as a size() result mixes two, with
    ID, gm, gds and ro scaled to the sized device while the lower-case
    id, gmb and every capacitance are still at the characterisation
    width. Reading one for the other is a real mistake, so the page
    says which is which.
    """

    annotate = annotate or {}

    if isinstance(mapping, dict):
        entries = [
            (key, value, annotate.get(key, ""))
            for key, value in mapping.items()
        ]
    else:
        entries = [
            (row[0], row[1], row[2] if len(row) > 2 else annotate.get(row[0], ""))
            for row in mapping
        ]

    rows = []

    for key, value, qualifier in entries:
        if key in skip or key.startswith("_"):
            continue

        if isinstance(value, (list, dict)):
            continue

        rows.append(
            {
                "key": key,
                "label": display_label(key),
                "at": qualifier,
                "value": format_value(key, value),
                "raw": (
                    float(value)
                    if isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and np.isfinite(value)
                    else None
                ),
            }
        )

    return rows


# ----------------------------------------------------------------------
# Grouping
#
# A flat list of every quantity would bury the few that a designer is
# actually reading, so these helpers split a result into titled
# sections and put the bulk of it (the full charge matrix and the
# terminal charges) behind a fold.
# ----------------------------------------------------------------------

# A block result is one flat namespace covering gain, frequency, bias,
# headroom, currents, capacitance, geometry and matching, and grouping
# it is what makes a forty-row OTA readout easy to scan. The groups are
# in the order a designer reads them, which is what the stage does,
# then how fast it is, then where it sits and then what it costs.
#
# Blocks and corner envelopes share these names, so one table serves
# both.
RESULT_GROUPS = (
    ("Gain", (
        "Av", "Av_db", "Av_ideal_load", "gain_boost",
        "Gm", "G_out", "Rout", "g_out", "r_out", "R",
        "gm", "gmb", "gds", "ro",
        "gm_in", "gm_out", "gm_cas", "gmb_cas",
        "gds_in", "gds_out", "gds_load",
        "ro_in", "ro_cas", "ro_out", "R_up", "R_down",
        "gm_id", "gm_gds", "gds_id", "gmb_gm", "gm_gds_out",
    )),
    ("Per-width densities", (
        "id_w", "gm_w", "gds_w", "cgg_w",
    )),
    ("Frequency", (
        "GBW", "f_3db", "f_p_mirror", "f_p2", "SR", "PM_est",
        "ft", "ft_est", "ft_in",
    )),
    ("Bias", (
        "VGS", "VDS", "VSB", "VSB_cas", "VDS_in", "VDS_out",
        "V_out_dc", "V_in_dc", "V_out", "V_in", "V_node", "V_drain",
        "V_tail", "V_icm", "V_diode", "V_drop", "V_drop_load",
        "V_bias_tail", "V_bias_cas", "V_shift", "V_gs",
        "bias_residual",
    )),
    ("Headroom and swing", (
        "V_out_min", "V_out_max", "output_swing", "swing",
        "ICMR_min", "ICMR_max", "ICMR",
        "V_stack", "V_stack_required", "V_headroom_spare",
        "V_headroom_in", "output_compliance",
        "vstar", "vov", "vth", "vdsat", "vdseff",
        "V_diff_linear",
    )),
    ("Current and power", (
        "ID", "ID_in", "ID_out", "ID_out_ideal", "ID_tail",
        "ID_branch", "ratio", "m_out", "mirror_error", "power",
    )),
    ("Capacitance", (
        "C_out", "C_in", "C_x", "C_mirror", "CL",
    )),
    ("Geometry", (
        "W", "W_eff", "W_unit", "W_in", "W_out",
        "W_in_eff", "W_out_eff", "W_load", "W_tail", "W_cas",
        "W_load_cas",
        "L", "L_in", "L_load", "L_tail", "L_cas", "L_load_cas",
        "nf", "area",
    )),
    ("Mismatch and noise", (
        "sigma_id_rel", "sigma_offset", "sigma_vth_in",
        "sigma_vth_out", "vn_in", "vn_out", "body_effect_loss",
    )),
)


# The rows of a block whose W and L are its input device's alone, which
# are shown as W_in and L_in, as the other blocks name them, so they are
# not read as the block's while the area beside them is of every device.
_INPUT_GEOMETRY = {"common_source": {"W": "W_in", "L": "L_in"}}


def _named_rows(block, rows):
    """{key: value} of a block's result with its input geometry renamed."""

    names = _INPUT_GEOMETRY.get(block, {})

    return {names.get(key, key): value for key, value in rows.items()}


def classify(keys):
    """
    Split result keys into ordered groups.

    Returns (title, keys, collapsed) triples. Anything the table does
    not name falls into a final folded group, so a quantity added to a
    block later still appears rather than vanishing.
    """

    available = list(keys)
    taken = set()

    groups = []

    for title, members in RESULT_GROUPS:
        present = [
            key for key in members if key in available
        ]

        if present:
            groups.append((title, present, False))
            taken.update(present)

    leftover = [key for key in available if key not in taken]

    if leftover:
        groups.append(("Other", leftover, True))

    return groups


def _explained(rows, explain):
    """
    Rows with the help of each, which says what the quantity is and how
    its value was found, from explain(key).
    """

    for row in rows:
        row["help"] = explain(row["key"])

    return rows


def section(title, rows, *, collapsed=False, note=None):
    return {
        "title": title,
        "rows": rows,
        "collapsed": collapsed,
        "note": typeset(note) if note else None,
    }


def _present(mapping, keys):
    """Keep only the keys a given database actually carries."""

    return [key for key in keys if key in mapping]


# ----------------------------------------------------------------------
# Request handling
# ----------------------------------------------------------------------

# The fields of a block form that hold a bias of the device, which is
# held to that axis of the tables.
_FIELD_AXES = {
    "VSB": "VSB", "VDS": "VDS", "VDS_in": "VDS", "VDS_cas": "VDS",
    "VDS_out": "VDS",
}

# What an inversion field takes as V* without the tables to go by, in V,
# which is from a gm/ID of 40 (past any device) up to 3 V.
_INVERSION_BOUNDS = (0.05, 3.0)


def _kit_tables(kit):
    return [kit.device(name) for name in ("nfet", "pfet")]


def _inversion_bounds(kit):
    """
    The V* an inversion field may take, from the highest gm/ID that
    either table reaches up to the supply, in V.
    """

    if kit is None:
        return _INVERSION_BOUNDS

    reach = [
        _span(lut, "gm_id", per_width=False, valid=False)
        for lut in _kit_tables(kit)
    ]
    reach = [found[1] for found in reach if found is not None]

    if not reach:
        return _INVERSION_BOUNDS

    top = max(
        float(lut.vdd) if lut.vdd else float(lut.VGS[-1])
        for lut in _kit_tables(kit)
    )

    return 2.0 / max(reach), top


def _field_refusal(field, raw, number, kit):
    """
    Why a length or a bias typed in a block form, in the field's own
    unit, lies outside both tables, with the range in that unit, or
    None. Either table holding it is enough, as the form doesn't say
    which device a field is for.
    """

    if kit is None:
        return None

    if field.get("unit") == "um":
        axis, what, suffix, unit = "L", "the lengths", "u", "m"
    elif field["name"] in _FIELD_AXES:
        axis = _FIELD_AXES[field["name"]]
        what, suffix, unit = f"the {axis}", "", "V"
    else:
        return None

    low = min(float(getattr(lut, axis)[0]) for lut in _kit_tables(kit))
    high = max(float(getattr(lut, axis)[-1]) for lut in _kit_tables(kit))
    value = number * scales.factor(suffix)

    if low <= value <= high:
        return None

    # A number typed with a prefix or a unit is quoted as it was typed.
    typed = str(raw).strip()
    shown = (
        f"{typed} {scales.prefix(suffix)}{unit}" if _plain_number(typed)
        else typed
    )

    return (
        f"{field['label']} = {shown} is outside {what} the tables hold, "
        f"{scales.span_in(low, high, suffix, unit)}."
    )


def _plain_number(text):
    """Whether `text` is a number with neither a prefix nor a unit."""

    parts = scales.split(text)

    return parts is not None and parts[2] == "" and parts[3] is None


def _field_number(field, raw):
    """
    A block field's value in the field's own unit (40 for 40 µA), where
    a number with neither a prefix nor a unit is in that unit, as the
    form has always taken it, and one with a prefix or a unit is read
    in SI units, so 40u, 40uA and 0.04mA are all 40 µA.
    """

    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)

    text = str(raw).strip()
    si_unit, scale = FIELD_SI.get(field.get("unit"), ("", 1.0))
    value = scales.read(text, si_unit, field["label"])

    return value if _plain_number(text) else value / scale


def _field_value(field, raw, payload, kit):
    """The SI value of one filled-in field of a block form."""

    if field["type"] == "slot":
        by_vstar = payload.get(field["chooser"]) == "V*"

        try:
            number = scales.read(
                raw, "V" if by_vstar else "1/V",
                "V*" if by_vstar else "gm/ID",
            )

        except ValueError as error:
            # The field is named, as a value out of range names it,
            # since the form has several inversion fields.
            raise ValueError(f"{field['label']}: {error}") from None

        if by_vstar:
            low, high = _inversion_bounds(kit)

            if not low <= number <= high:
                text = str(raw)

                raise OutOfRange(
                    f"{field['label']}: " + _scale_message(
                        "V*", [text], [number], (low, high),
                        _rescaled("V*", [text], [number], (low, high)),
                        "the V* the tables reach", "V",
                    )
                )

            number = 2.0 / number

        return number

    number = _field_number(field, raw)
    refused = _field_refusal(field, raw, number, kit)

    if refused:
        raise OutOfRange(refused)

    scale = UNIT_SCALE.get(field.get("unit"))

    return number * scale if scale else number


def _to_si(fields, payload, kit=None):
    """
    Convert a submitted form into SI keyword arguments.

    With the `kit` of the tables it is for, a V* in an inversion field
    is held to what the tables reach, and a length or a bias to their
    axes, so that a value outside them is refused in the words and the
    unit of the form, rather than by the table in metres.
    """

    values = {}

    for field in fields:
        name = field["name"]

        if name not in payload:
            continue

        raw = payload[name]

        if raw is None or str(raw).strip() == "":
            values[name] = None
            continue

        if field["type"] == "choice":
            if raw in ("yes", "no"):
                values[name] = raw == "yes"
            else:
                values[name] = raw

            continue

        try:
            values[name] = _field_value(field, raw, payload, kit)

        except ValueError as error:
            # The page puts the message under the field it names.
            error.field = name
            raise

    return values


def _figure_to_png(fig):
    buffer = io.BytesIO()

    fig.savefig(
        buffer,
        format="png",
        dpi=110,
        bbox_inches="tight",
        facecolor="white",
    )

    import matplotlib.pyplot as plt

    plt.close(fig)

    return base64.b64encode(buffer.getvalue()).decode("ascii")


# ----------------------------------------------------------------------
# Figure extraction
#
# The page redraws a figure from the series behind it, so that a plot
# can be hovered over, read off and zoomed rather than being a flat
# raster. Anything built from artists that do not survive the trip (the
# contour maps) reports None, and the caller then keeps the PNG.
# ----------------------------------------------------------------------

def _math_to_html(text):
    """
    A label written for matplotlib (such as "$g_m/I_D$ [1/V]"), for the
    page, which sets its mathtext as LaTeX with KaTeX beside an axis it
    drew itself, so only the markup characters need escaping.
    """

    if not text:
        return ""

    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


_DASH_PATTERNS = {
    "-": "",
    "solid": "",
    "--": "6 4",
    "dashed": "6 4",
    ":": "1.5 3.5",
    "dotted": "1.5 3.5",
    "-.": "7 3 1.5 3",
    "dashdot": "7 3 1.5 3",
}


def _series_label(label):
    """
    A legend entry as the page can show it.

    Matplotlib names unlabelled artists "_child0", which stay unnamed.
    Anything else may carry the same mathtext as an axis label, since a
    legend now names the quantity it belongs to.
    """

    label = str(label or "")

    return "" if label.startswith("_") else _math_to_html(label)


def _series_values(values):
    """
    JSON has no NaN, and the response is dumped with allow_nan=False.

    A gap in a sweep (a gm/ID target the solver could not reach)
    becomes null, and the page lifts the pen there rather than drawing
    a line across it.
    """

    return [
        float(value) if np.isfinite(value) else None
        for value in np.asarray(values, dtype=float).ravel()
    ]


def _has_points(ax):
    """
    Whether a panel drew any point, counting the twin axes beside it
    that carry a second y scale.
    """

    for axes in ax.get_shared_x_axes().get_siblings(ax):
        for line in axes.get_lines():
            x = np.asarray(line.get_xdata(), dtype=float)
            y = np.asarray(line.get_ydata(), dtype=float)

            if x.size and np.any(np.isfinite(x) & np.isfinite(y)):
                return True

    return False


def _figure_to_chart(fig):
    """
    Describe a figure as series the page can redraw, or None.

    Axes sharing a position are a twinx pair, so they collapse into one
    panel with a second y scale, which is how plot_device_comparison
    puts the NFET/PFET ratio beside the curves.
    """

    from matplotlib.collections import PathCollection
    from matplotlib.colors import to_hex

    grouped = {}
    order = []

    for ax in fig.axes:
        key = tuple(round(value, 5) for value in ax.get_position().bounds)

        if key not in grouped:
            grouped[key] = []
            order.append(key)

        grouped[key].append(ax)

    panels = []

    for key in order:
        axes = grouped[key]
        base = axes[0]

        series = []

        for index, ax in enumerate(axes):
            if "linear" != ax.get_xscale() or "linear" != ax.get_yscale():
                return None

            for collection in ax.collections:
                if not isinstance(collection, PathCollection):
                    return None

            side = "y2" if index else "y"

            for line in ax.get_lines():
                x = np.asarray(line.get_xdata(), dtype=float)

                if x.size == 0:
                    continue

                series.append({
                    "kind": "line",
                    "axis": side,
                    "label": _series_label(line.get_label()),
                    "color": to_hex(line.get_color()),
                    "dash": _DASH_PATTERNS.get(str(line.get_linestyle()), ""),
                    "x": _series_values(x),
                    "y": _series_values(line.get_ydata()),
                })

            for collection in ax.collections:
                offsets = np.asarray(collection.get_offsets(), dtype=float)

                if offsets.size == 0:
                    continue

                faces = collection.get_facecolor()

                series.append({
                    "kind": "points",
                    "axis": side,
                    "label": _series_label(collection.get_label()),
                    "color": to_hex(faces[0]) if len(faces) else "#1f77b4",
                    "x": _series_values(offsets[:, 0]),
                    "y": _series_values(offsets[:, 1]),
                })

        if not series:
            return None

        panels.append({
            "title": _math_to_html(base.get_title()),
            "xlabel": _math_to_html(base.get_xlabel()),
            "ylabel": _math_to_html(base.get_ylabel()),
            "y2label": (
                _math_to_html(axes[1].get_ylabel())
                if len(axes) > 1
                else ""
            ),
            "series": series,
        })

    return {"panels": panels} if panels else None


# ----------------------------------------------------------------------
# Plot sizing
#
# A lookup_by_gmid() result describes the device that was
# characterised (at one fixed width), so the ro, gm and capacitances it
# reports belong to that device. A plot drawn straight from it is
# therefore pinned to the simulation geometry, which is not usually the
# device anyone is designing.
#
# Wrapping the LUT rescales each lookup on its way out, which means a
# plot can be drawn for a current or a width the user picked instead.
# The intensive quantities (the ratios, the voltages, the per-width
# values and fT) are unaffected by construction and are left alone.
# ----------------------------------------------------------------------

# The width classification lives with the calculator, which needs it
# to separate the width from the bias.
_width_exponent = calculator.width_exponent
_width_power = calculator.width_power


def _depends_on_width(quantity):
    return calculator.depends_on_width(quantity, SIZING_QUANTITIES)


def _width_note(devices, names):
    """
    Say which traces are at the characterised width, and how they scale.

    Only for a chart whose device had no width given: the intensive
    quantities are then left alone and the extensive ones are named,
    each with the power of W it carries, so the reader can rescale by
    hand. None when nothing on the chart has a width in it.
    """

    affected = [
        name for name in dict.fromkeys(names)
        if name and _depends_on_width(name)
    ]

    if not affected:
        return None

    def shown(name):
        if plotting.is_expression(name):
            return html.escape(name[1:].strip())

        return _math_to_html(plotting._symbol(name))

    scaling = []

    for name in affected:
        if plotting.is_expression(name) or name in ("W", "W_eff"):
            continue

        power = _width_power(name)
        scaling.append(
            f"{shown(name)} \u221d {'W' if power > 0 else '1/W'}"
        )

    widths = []

    for device, lut in devices:
        width = f"{lut.W * 1e6:.3g} \u00b5m"

        if width not in [w for w, _ in widths]:
            widths.append((width, device))

    if len(widths) == 1:
        at = f"W = {widths[0][0]}"
    else:
        at = "W = " + ", ".join(f"{w} ({d})" for w, d in widths)

    note = (
        f"W was not given, so {_spoken(shown(n) for n in affected)} "
        f"{'is' if len(affected) == 1 else 'are'} for the characterised "
        f"{at}"
    )

    if scaling:
        note += ", where " + _spoken(scaling)

    return note + "."


class SizedDevice:
    """
    A LUT that reports its extensive quantities for a chosen device.

    Give it either a drain current or a drawn width. At a fixed current
    the width follows the bias, so the ratio is recomputed at every
    point of a sweep, while at a fixed width it is constant.

    Everything else (the axes, the valid mask and the device type)
    passes through to the wrapped LUT untouched.
    """

    def __init__(self, lut, ID=None, W=None):
        if (ID is None) == (W is None):
            raise ValueError(
                "Size a plot by exactly one of a current or a width."
            )

        self._lut = lut
        self._ID = ID
        self._W = W

    def __getattr__(self, name):
        if name == "_lut":
            raise AttributeError(name)

        return getattr(self._lut, name)

    @property
    def available_quantities(self):
        """The table's own, plus the ones sizing brings into being."""

        return tuple(self._lut.available_quantities) + SIZING_QUANTITIES

    def _rescale(self, op):
        reference = self._lut.W_eff

        actual = self._width_at(op.get("id_w"))

        # An undetermined width makes the extensive quantities
        # undetermined with it, which multiplying by NaN shows, while
        # every intensive quantity (which has no width in it) is left
        # alone.
        ratio = (
            actual / reference
            if np.isfinite(actual) and actual > 0 and reference > 0
            else np.nan
        )

        sized = {
            key: (
                value * ratio ** _width_exponent(key)
                if _width_exponent(key)
                else value
            )
            for key, value in op.items()
        }

        sized["W_eff"] = float(actual)
        sized["W"] = float(actual + self._lut.dW)
        sized["W_char"] = float(self._lut.W)
        sized["W_char_eff"] = float(reference)
        sized["ID"] = float(abs(sized["id"]))

        return sized

    def _width_at(self, id_w):
        """
        The effective width this reports on, at one operating point.

        At a fixed width that is simply the drawn width less the
        process offset. At a fixed current it is the width that carries
        it, which id_w (current per effective width) gives directly, and
        where no positive current density exists, no width does either.
        """

        if self._W is not None:
            return self._W - self._lut.dW

        if id_w is None or not np.isfinite(id_w) or id_w <= 0:
            return np.nan

        return self._ID / id_w

    def _ratio_at(self, **point):
        """
        Width ratio at one operating point.

        lookup() answers with a bare number rather than an operating
        point, so the width has to be found with a lookup of its own.
        """

        reference = self._lut.W_eff

        actual = self._width_at(
            None if self._W is not None
            else self._lut.lookup("id_w", **point)
        )

        if not np.isfinite(actual) or actual <= 0 or reference <= 0:
            return np.nan

        return actual / reference

    def _sized_value(self, quantity, **point):
        """
        W, W_eff and ID for the device being reported on.

        These describe the sizing itself rather than the table, so they
        are not quantities the LUT can be asked for, and are instead
        worked out here from the width the bias implies.
        """

        reference = self._lut.W_eff
        actual = reference * self._ratio_at(**point)

        if quantity == "W_eff":
            return actual

        if quantity == "W":
            return actual + self._lut.dW

        return abs(self._lut.lookup("id_w", **point)) * actual

    def lookup_by_gmid(self, *args, **kwargs):
        return self._rescale(self._lut.lookup_by_gmid(*args, **kwargs))

    def lookup(self, quantity, **point):
        if quantity in SIZING_QUANTITIES:
            return self._sized_value(quantity, **point)

        value = self._lut.lookup(quantity, **point)

        power = _width_exponent(str(quantity).lower())

        if not power:
            return value

        return value * self._ratio_at(**point) ** power


class SizedKit:
    """
    A DesignKit whose devices are sized like SizedDevice.

    plot_device_comparison() reaches for both LUTs through the kit, so
    the kit has to hand back sized devices for the comparison to be
    drawn at the same current or width as the single-device plots.
    """

    def __init__(self, kit, ID=None, W=None):
        self._kit = kit
        self._ID = ID
        self._W = W

    def __getattr__(self, name):
        if name == "_kit":
            raise AttributeError(name)

        value = getattr(self._kit, name)

        if isinstance(value, MOSLUT):
            return SizedDevice(value, ID=self._ID, W=self._W)

        return value

    def device(self, name):
        return SizedDevice(
            self._kit.device(name),
            ID=self._ID,
            W=self._W,
        )


# What the plot form shows when the x axis is the swept variable
# itself rather than a quantity read off it.
SWEEP_ON_X = "the swept variable"

# Quantities that describe a sized device rather than the
# characterised one, so they exist only once a sizing mode is chosen.
SIZING_QUANTITIES = ("W", "W_eff", "ID")

# The device choice that lays both over each other on one axis.
BOTH_DEVICES = "both"


def _devices_for(kit, name):
    """
    The LUTs a chart draws, from the form's device choice.

    "both" overlays the NFET and the PFET, which is what the old
    device-comparison plot did for one quantity against gm/ID and any
    sweep can now do.
    """

    if name == BOTH_DEVICES:
        return [
            ("NFET", kit.device("nfet")),
            ("PFET", kit.device("pfet")),
        ]

    return [(str(name).upper(), kit.device(name))]


def _quantity_ranges(lut):
    """
    The span of every quantity over the usable part of the table.

    The rows fill themselves with this when a quantity is chosen for
    the x axis. Only points passing lut.valid count, or ro would run
    to the petaohms the model reports in cut-off and the range would
    be useless as a starting point.
    """

    # The mask needs only ID and gm, as lut.valid takes the saturation
    # boundary from vdsat, else vov, else V* = 2 ID/gm, so this works on
    # a table that carries neither of the first two.
    valid = lut.valid
    ranges = {}

    for name in lut.available_quantities:
        try:
            # get() memoises every derived array, and the full set is
            # hundreds of megabytes, which a one-off range doesn't
            # justify keeping, so we ask for it without keeping it.
            values = np.asarray(lut.get(name, keep=False), dtype=float)[valid]

        except (ValueError, KeyError):
            # A quantity we can't put a span on gets none, and the row
            # is left for the user to fill in, rather than the whole
            # page failing to start over one quantity.
            continue

        finite = values[np.isfinite(values)]

        if finite.size:
            ranges[name] = [float(finite.min()), float(finite.max())]

    ranges.update({
        "VGS": [float(lut.VGS[0]), float(lut.VGS[-1])],
        "VDS": [float(lut.VDS[0]), float(lut.VDS[-1])],
        "VSB": [float(lut.VSB[0]), float(lut.VSB[-1])],
        "L": [float(lut.L[0]), float(lut.L[-1])],
        "gm/ID": [5.0, 25.0],
        "V*": [0.08, 0.4],
        # The widths a row may give (see _limits()), which the page
        # keeps a width it fills in inside.
        "W": [_narrowest(lut)[0], WIDEST],
    })

    return ranges


# The bias an operating point was solved at. The database does not list
# these among its quantities, since it is indexed by them, but they can
# be read off any point and are the most useful things to put on an x
# axis (such as ID against VGS, or W against V*).
BIAS_QUANTITIES = ("VGS", "VDS", "VSB", "L")

# The terminal capacitances that have to include the overlap and the
# junction for the page to say the capacitances are physical. These are
# the four that database.check() looks for when it reports on the
# terminal capacitances.
_TERMINAL_PAIRS = ("cgs", "cgd", "cdb", "csb")


def _overlap_included(lut):
    """
    Whether the table's terminal capacitances include the overlap and
    the junction, either stored as totals or assembled from the parts,
    as the table itself judges it.
    """

    return lut.gives_physical_capacitance(*_TERMINAL_PAIRS)


def _missing(lut, name, purpose=None):
    """
    The MissingQuantity for a name that a table can carry but this one
    doesn't, or None when the table has it or when it is not a quantity
    at all, which each caller words for itself. When the name is an
    intrinsic capacitance and the table has its total, the message
    says so, as lut.require() adds that.
    """

    key = str(name).lower()

    if not lut.knows(key) or lut.has(key):
        return None

    try:
        lut.require(key, purpose=purpose)

    except MissingQuantity as error:
        return error

    return None


def _expression_problem(lut, expression, names):
    """
    What is wrong with an expression whose `names` are not among what
    the table offers, or None when nothing is. A name that is not a
    quantity at all gives a plain ValueError, as that is a mistake in
    the expression, and otherwise one MissingQuantity names every array
    the table lacks for the expression rather than only the first.
    """

    purpose = f"the expression {expression}"
    errors = []

    for name in names:
        error = _missing(lut, name, purpose=purpose)

        if error is not None:
            errors.append(error)

        elif not lut.knows(name):
            return ValueError(
                f"'{name}' in '{expression}' is not a quantity."
            )

    if not errors:
        return None

    missing = []

    for error in errors:
        missing += [array for array in error.missing if array not in missing]

    return MissingQuantity(
        expression,
        missing=missing,
        table=lut.label,
        purpose=purpose,
        hint=next((error.hint for error in errors if error.hint), None),
    )


def _check_quantities(lut, names):
    """
    Reject a quantity the table cannot report, before any sweeping.

    Without this a missing key reads as "not finite" at every point,
    and the chart arrives blank with nothing to say why. A quantity
    that a table could carry but this one doesn't raises
    MissingQuantity naming the table, and a name that is not a quantity
    at all raises a plain ValueError.
    """

    available = (
        set(lut.available_quantities)
        | set(BIAS_QUANTITIES)
        | set(SIZING_QUANTITIES)
    )
    lowered = {name.lower(): name for name in available}

    for name in names:
        if name is None or name in available:
            continue

        if plotting.is_expression(name):
            problem = _expression_problem(
                lut,
                name[1:].strip(),
                [
                    used for used in plotting.expression_names(name)
                    if used not in available
                    and used.lower() not in lowered
                ],
            )

            if problem is not None:
                raise problem

            continue

        missing = _missing(lut, name)

        if missing is not None:
            raise missing

        if name.lower() in lowered:
            raise ValueError(
                f"'{name}' is not a quantity. Did you mean "
                f"'{lowered[name.lower()]}'?"
            )

        raise ValueError(f"'{name}' is not a quantity.")


def _bound(value):
    """One end of an axis window, and blank means as far as the data goes."""

    if value is None or str(value).strip() == "":
        return None

    return parse_eng(value)


# ----------------------------------------------------------------------
# Operating-point slots
#
# The plot form describes an operating point the way a SPICE deck does,
# with five slots (gate, length, drain, body and size) each holding a
# number, and any one of them holding a range instead. The range is
# the sweep, and there is no separate control saying which variable to
# sweep, as the range already says so. Values take SPICE suffixes
# (10u, 817m, 1.5Meg), and the length slot may also hold a comma list,
# which draws one curve per length.
# ----------------------------------------------------------------------

def parse_eng(text, unit=None, name=None):
    """
    A number with an optional SPICE prefix and an optional unit, as
    10u, 817m, 1.5Meg, 100uA or 2mm, in SI units (see scales.read).

    The prefix is case-insensitive except that "Meg" is a million and
    "m" or "M" a thousandth, as in SPICE. A unit, when typed, has to be
    `unit`, the unit of `name`, and None takes any.
    """

    return scales.read(text, unit, name)


def row_unit(name):
    """
    The unit a row of `name` takes, from what the quantity is (A for ID,
    "" for gm_gds), or None for a name that is no quantity, which takes
    any unit as it is refused for itself.
    """

    found = ui_help.describe(str(name or "").strip())

    return None if found is None else found["unit"]


def parse_slot(text, unit=None, name=None):
    """
    One slot's contents, classified.

    Returns ("number", value), ("list", [values]) or
    ("range", (low, high)). A range is written low:high and a list is
    comma-separated, while a blank is ("empty", None). Each number may
    carry a prefix and `unit`, the unit of `name` (see parse_eng).
    """

    if text is None:
        return "empty", None

    raw = str(text).strip()

    if raw == "":
        return "empty", None

    if ":" in raw:
        parts = [part.strip() for part in raw.split(":") if part.strip()]

        # The example is made of the numbers typed, as a fixed one would
        # be a value of some other quantity (100m:400m is a V* and not a
        # gm/ID).
        if len(parts) > 2:
            raise ValueError(
                f"'{raw}' is not a range. Write it as low:high, which "
                f"for the first and last of these is "
                f"{parts[0]}:{parts[-1]}."
            )

        if len(parts) != 2:
            raise ValueError(
                f"'{raw}' is not a range. Write it as low:high, with a "
                f"number on each side of the colon."
            )

        low, high = (parse_eng(part, unit, name) for part in parts)

        if high < low:
            raise ValueError(
                f"'{raw}' runs the wrong way, as a range needs "
                f"low:high with low below high, which is "
                f"{parts[1]}:{parts[0]}."
            )

        if not high > low:
            raise ValueError(
                f"'{raw}' is one value, as a range needs low:high with "
                f"low below high. To hold it, write {parts[0]} alone."
            )

        return "range", (low, high)

    if "," in raw or ";" in raw:
        values = [
            parse_eng(part, unit, name)
            for part in re.split(r"[,;]+", raw)
            if part.strip()
        ]

        if not values:
            return "empty", None

        return ("list", values) if len(values) > 1 else ("number", values[0])

    return "number", parse_eng(raw, unit, name)


# What a row of the operating-point table may pin.
SLOT_VARIABLES = ("gm/ID", "V*", "VGS", "ID", "W", "L", "VDS", "VSB")

_GATE_VARIABLES = frozenset({"gm/ID", "V*", "VGS"})
_SIZE_VARIABLES = frozenset({"ID", "W"})

# The swept quantity each slot puts on the x axis by default.
_SWEEP_KIND = {"L": "vs_length", "VDS": "vs_vds", "VSB": "vs_vsb"}

# ----------------------------------------------------------------------
# Values that can't be what was meant
#
# A value in a row is in SI units, so W = 2 is two metres, which is far
# more often a slip for 2u than a device. A value outside what makes
# sense for its quantity on the table is refused, and the message
# offers the same digits at the scale that would make sense (see
# moslut.scales), or says what range is expected when no scale does,
# written in the scale that was typed. The bias and the length are held
# to the table's own axes, the width to WIDEST and to a floor set by
# the shortest length, V* to what the table's gm/ID reaches and the
# supply, and a current or a size quantity to what the table gives at a
# width up to WIDEST.
# ----------------------------------------------------------------------

# The widest device a row may give, in m.
WIDEST = 1e-3

# The scales a value in each unit is usually written in, which a
# suggestion offers first.
_USUAL_SCALES = {
    "m": ("u", "n", "m"),
    "A": ("u", "n", "m"),
    "S": ("u", "m"),
    "F": ("f", "p"),
    "C": ("f", "p"),
    "V": ("", "m"),
    "Hz": ("Meg", "G", "k"),
}

# The rows held to the table's axes.
_BIAS_ROWS = ("L", "VDS", "VSB", "VGS")

# Spans of the table's quantities, by table, as the line under the rows
# asks for them as the rows are typed.
_SPANS = weakref.WeakKeyDictionary()


class OutOfRange(ValueError):
    """A value in a row that can't be what was meant."""


def _labelled(read):
    """
    The problems of each device, from [(label, problems)], where a
    value refused on one device but not in the same words on the other
    is prefixed with its device, as a refusal that is the same for both
    is said once.
    """

    if len(read) < 2:
        return [problems for _, problems in read]

    shared = set.intersection(*(
        {
            str(error) for _, error, _ in problems
            if isinstance(error, OutOfRange)
        }
        for _, problems in read
    ))

    return [
        [
            (
                name,
                OutOfRange(f"{label}: {error}")
                if isinstance(error, OutOfRange) and str(error) not in shared
                else error,
                row,
            )
            for name, error, row in problems
        ]
        for label, problems in read
    ]


def _unit_of(name):
    """The SI unit of a row's quantity, or "" when it has none."""

    if name in _VOLT_KEYS or name in ("V*", "vstar"):
        return "V"

    return _SI_UNITS.get(name, _SI_UNITS.get(str(name).lower(), ""))


def _span(lut, quantity, *, per_width=True, valid=True):
    """
    The span of |quantity| over the table as (low, high), per metre of
    effective width when `per_width`, and over the points that pass
    lut.valid when `valid`, or None when the table can't give it.
    """

    spans = _SPANS.setdefault(lut, {})
    key = (quantity, per_width, valid)

    if key not in spans:
        try:
            values = np.abs(
                np.asarray(lut.get(quantity, keep=False), dtype=float)
            )

        except (ValueError, KeyError):
            spans[key] = None
            return None

        if valid:
            values = values[lut.valid]

        values = values[np.isfinite(values) & (values > 0)]

        if per_width:
            values = values / lut.W_eff

        spans[key] = (
            (float(values.min()), float(values.max())) if values.size
            else None
        )

    return spans[key]


def _narrowest(lut):
    """
    The narrowest width a row may give and the narrowest one that a
    suggestion offers, in m.

    The first is half the shortest length the table holds, which is
    below the narrowest width of any process we know of, and the second
    is the shortest length itself, as a narrower device is rare in
    analogue design and is where a table scaled from a wider device is
    least to be trusted.
    """

    return float(lut.L[0]) / 2, float(lut.L[0])


def _near(numbers):
    """
    The point that the other rows pin, from {name: value} of the rows
    that hold one number, as {"gm_id" or "VGS", "L", "VDS", "VSB"}, or
    None when they don't pin one.
    """

    point = {
        name: numbers[name] for name in ("L", "VDS", "VSB")
        if name in numbers
    }

    if "gm/ID" in numbers:
        point["gm_id"] = numbers["gm/ID"]
    elif numbers.get("V*"):
        point["gm_id"] = 2.0 / numbers["V*"]
    elif "VGS" in numbers:
        point["VGS"] = numbers["VGS"]

    return point if len(point) == 4 else None


def _density(lut, quantity, near):
    """
    |quantity| per metre of effective width at the point the other
    rows pin, or None when they pin none or the table doesn't reach it.
    """

    if near is None:
        return None

    bias = {name: near[name] for name in ("L", "VDS", "VSB")}

    try:
        if "gm_id" in near:
            value = lut.lookup_by_gmid(near["gm_id"], **bias)[quantity]
        else:
            value = lut.lookup(quantity, VGS=near["VGS"], **bias)

    except (ValueError, KeyError, ZeroDivisionError):
        return None

    value = abs(float(value)) / lut.W_eff

    return value if np.isfinite(value) and value > 0 else None


def _limits(lut, name, near=None):
    """
    What a value of `name` may be on `lut`, as (refused, suggested,
    what), or None for a name that isn't held to anything here.

    `refused` is the (low, high) outside which a value is refused,
    where a low of None leaves it open below, `suggested` is a function
    that returns the (low, high) a suggestion has to land in, and
    `what` names the range in a message. `near` is the point the other
    rows pin, where the current density (or the density of a size
    quantity) is read, so that ID beside gm/ID and L is held to the
    currents of the widths a row may give, and ID = 100 there gives the
    current a sensible width carries.
    """

    if name in _BIAS_ROWS:
        axis = getattr(lut, name)
        bounds = (float(axis[0]), float(axis[-1]))
        what = (
            "the lengths the table holds" if name == "L"
            else f"the {name} the table holds"
        )

        return bounds, lambda: bounds, what

    narrowest, sensible = _narrowest(lut)

    if name in ("W", "W_eff"):
        return (
            (narrowest, WIDEST),
            lambda: (sensible, WIDEST),
            "the widths that make sense for the table",
        )

    if name == "V*":
        reach = _span(lut, "gm_id", per_width=False, valid=False)

        if reach is None:
            return None

        top = float(lut.vdd) if lut.vdd else float(lut.VGS[-1])
        bounds = (2.0 / reach[1], top)

        return bounds, lambda: bounds, "the V* the table reaches"

    quantity = "id" if name == "ID" else name

    if name != "ID" and calculator.width_exponent(name.lower()) != 1:
        return None

    per_width = _span(lut, quantity)

    if per_width is None:
        return None

    widths = (sensible - lut.dW, WIDEST - lut.dW)
    density = _density(lut, quantity, near)

    if density is not None:
        # The gate and the length are pinned, so the density is too,
        # and the value is a width, which is held to what a row may
        # give for one.
        refused = (density * (narrowest - lut.dW), density * widths[1])
        suggested = (density * widths[0], density * widths[1])
        where = "at this gate and length"
    else:
        refused = (None, per_width[1] * widths[1])
        suggested = (per_width[0] * widths[0], per_width[1] * widths[1])
        where = "at a sensible width"

    what = (
        f"the currents the table gives {where}" if name == "ID"
        else f"what the table gives for {name} {where}"
    )

    return refused, lambda: suggested, what


def _refusal(lut, name, text, value, near=None):
    """
    Why `value`, typed as `text` in the row of `name`, can't be what was
    meant on `lut`, as the message, or None when it can be.
    """

    limits = _limits(lut, name, near)

    if limits is None:
        return None

    (low, high), suggested, what = limits

    # A size quantity is taken as a magnitude, as the calculator takes
    # it, so a negative cgs is the same device as a positive one.
    size = value if name in _BIAS_ROWS else abs(value)

    if (low is None or size >= low) and size <= high:
        return None

    unit = _unit_of(name)
    options = _rescaled(name, [text], [size], suggested())

    return _scale_message(
        name, [text], [value], (low, high), options, what, unit,
    )


def _range_refusal(lut, name, texts, low, high, near=None):
    """
    Why a range typed as texts[0]:texts[1] in the row of `name` can't
    be what was meant on `lut`, or None when it can be.

    A range may run past an end of what makes sense, as a sweep then
    draws the part inside, so it is refused when it misses it
    altogether, or when its top is a thousand times past the top, which
    is a scale slipped at one end.
    """

    limits = _limits(lut, name, near)

    if limits is None or len(texts) != 2:
        return None

    (bottom, top), suggested, what = limits

    if high <= top * 1e3 and (bottom is None or high >= bottom) and (
        low <= top
    ):
        return None

    unit = _unit_of(name)
    options = _rescaled(name, texts, [low, high], suggested())

    return _scale_message(
        name, texts, [low, high], (bottom, top), options, what, unit,
    )


def _rescaled(name, texts, values, suggested):
    """
    The same digits as `texts` (one number, or the two ends of a range)
    at each scale that lands inside `suggested`, as long as the value is
    more than ten times outside it, as one just past an end (a VSB of
    1.5 V on a table that stops at 1.2 V) is a value that is too large,
    rather than a slip of the scale, and the same digits at another
    scale would then be a value nobody meant.
    """

    low, high = suggested
    size = max(abs(value) for value in values)

    if low / 10 <= size <= high * 10:
        return []

    prefer = _USUAL_SCALES.get(_unit_of(name), ())

    if len(texts) == 2:
        return scales.rescaled_range(*texts, low, high, prefer=prefer)

    return scales.rescaled(texts[0], low, high, prefer=prefer)


def _scale_message(name, texts, values, refused, options, what, unit):
    """
    The message for a value, or a range of them, outside `refused`,
    with `options`, the same digits at each scale that would make sense,
    or the range expected when there are none.
    """

    parts = [scales.typed(text) for text in texts]
    bare = all(part is not None and part[1:] == ("", 0) for part in parts)
    suffix = (
        parts[-1][1] if parts[-1] is not None and not parts[-1][2] else ""
    )

    low, high = refused
    head = f"{name} = {':'.join(str(text).strip() for text in texts)}"
    where = f"{what}, {scales.span(low, high, suffix)}"
    size = max(abs(value) for value in values)
    # No prefix brings a zero inside, so it is only said to be outside.
    far = size > high * 1e3 or (bool(low) and 0 < size < low / 1e3)

    if bare and (options or far):
        meaning = " to ".join(scales.spoken(value, unit) for value in values)
        reading = (
            f"{head} is {meaning}, as a value without a prefix is in "
            f"{unit or 'SI units'}, and a prefix such as "
            f"{_prefixes_named(options, unit)} scales it"
        )

        if not options:
            return f"{reading}, which puts it outside {where}."

        return f"{reading}. Did you mean {_offered(options, unit)}?"

    message = f"{head} is outside {where}."

    if options:
        message += f" Did you mean {_offered(options, unit)}?"

    return message


def _prefixes_named(options, unit):
    """
    The prefixes a scale message names, with what each is, as "u (micro)
    or n (nano)", which are those of the options offered, or the scales
    the unit is usually written in when there are none.
    """

    found = []

    for option in options:
        parts = scales.typed(option.split(":")[0])

        if parts is not None and parts[1] and parts[1] not in found:
            found.append(parts[1])

    if not found:
        found = [one for one in _USUAL_SCALES.get(unit, ("u", "n", "m")) if one]

    named = [f"{one} ({scales.NAMES[one]})" for one in found[:3]]

    return " or ".join([", ".join(named[:-1]), named[-1]] if len(named) > 1 else named)


def _offered(options, unit):
    """["2u", "2m"] as "2u (2 µm) or 2m (2 mm)", and a range likewise."""

    def meaning(option):
        return " to ".join(
            scales.spoken(parse_eng(end), unit) for end in option.split(":")
        )

    return " or ".join(
        f"{option} ({meaning(option)})" if unit else option
        for option in options
    )


def _negative(name, value):
    """The refusal of a negative bias, length or size, or None."""

    if name in _CHECKED_ROWS and value < 0:
        return f"{name} cannot be negative (got {value:g})."

    return None


def _slot_texts(raw):
    """
    The text of each number in a slot, split as parse_slot() splits it,
    so a message can quote the one that is wrong as it was typed.
    """

    raw = str(raw if raw is not None else "").strip()

    if ":" in raw:
        return [part.strip() for part in raw.split(":") if part.strip()]

    if "," in raw or ";" in raw:
        return [
            part.strip() for part in re.split(r"[,;]+", raw)
            if part.strip()
        ]

    return [raw]


def _slots_from_rows(rows, tables=()):
    """
    The operating point from the table's rows.

    Each row names something and gives it a value, a list or a range.
    The bias variables pin or sweep the operating point. ID and W each
    size the device, and together they fix its current density, which
    pins the gate just as gm/ID does. Any other quantity may be named
    too, but only with a range, where it then goes on the x axis and
    whichever bias is left unpinned is what moves underneath it.

    `tables` are the LUTs the chart draws. A quantity any one of them
    offers can go on the x axis here, and _check_quantities() then
    holds each table to it. A quantity none of them carries raises
    MissingQuantity naming the first table. A current, a width or a V*
    that can't be what was meant on a table is refused here (see
    _refusal()), and "typed" keeps the text of every row, so that
    _within_tables() can quote a bias as it was typed.
    """

    slots = {
        "gate_by": None, "gate": None,
        "L": None, "VDS": None, "VSB": None,
        "ID": None, "W": None,
        "x": None,
        "typed": {},
    }

    tables = list(tables)

    seen = set()
    known = set(BIAS_QUANTITIES) | set(SIZING_QUANTITIES)

    for lut in tables:
        known.update(lut.available_quantities)

    for row in rows or []:
        variable = (row.get("var") or "").strip()
        kind, value = parse_slot(
            row.get("value"), row_unit(variable), variable or None,
        )

        if not variable or kind == "empty":
            continue

        if variable in seen:
            raise ValueError(f"{variable} is set on two rows.")

        seen.add(variable)
        slots["typed"][variable] = str(row.get("value")).strip()

        for one in [value] if kind == "number" else (
            value if kind == "list" else []
        ):
            negative = _negative(variable, one)

            if negative:
                raise OutOfRange(negative)

        if variable in _GATE_VARIABLES:
            if slots["gate"] is not None:
                raise ValueError(
                    "gm/ID, V* and VGS all fix the gate, so only one "
                    "of them can be set."
                )

            slots["gate_by"], slots["gate"] = variable, (kind, value)

        elif variable in _SIZE_VARIABLES:
            if kind == "list":
                raise ValueError(
                    f"Only the length row takes a list of values. Give "
                    f"{variable} one number, or a range to sweep it."
                )

            slots[variable] = (kind, value)

        elif variable in ("L", "VDS", "VSB"):
            slots[variable] = (kind, value)

        elif variable in known:
            if kind != "range":
                raise ValueError(
                    f"{variable} is read off the operating point, so it "
                    f"can only be swept (low:high) to put it on the x "
                    f"axis. To hold it, pin a bias instead."
                )

            if slots["x"] is not None:
                raise ValueError(
                    f"{slots['x'][0]} is already on the x axis, and a "
                    f"chart has only one."
                )

            slots["x"] = (variable, value)

        else:
            for lut in tables:
                missing = _missing(lut, variable)

                if missing is not None:
                    raise missing

            raise ValueError(
                f"'{variable}' is not something a row can set."
            )

    _check_sizes(slots, tables)

    return slots


def _check_sizes(slots, tables):
    """
    Refuse a current, a width or a V* in a chart's rows that can't be
    what was meant on one of its tables, once every row is read, as
    what a current can be depends on the gate and the length the other
    rows pin.
    """

    numbers = {
        name: slots[name][1] for name in ("L", "VDS", "VSB")
        if slots[name] is not None and slots[name][0] == "number"
    }

    gate = slots["gate"]

    if gate is not None and gate[0] == "number":
        numbers[slots["gate_by"]] = gate[1]

    near = _near(numbers)
    held = [
        (name, slots[name]) for name in ("ID", "W") if slots[name] is not None
    ]

    if slots["gate_by"] == "V*" and gate[0] == "number":
        held.append(("V*", gate))

    found = []

    for lut in tables:
        problems = []

        for name, (kind, value) in held:
            texts = _slot_texts(slots["typed"][name])

            if kind == "range":
                message = _range_refusal(lut, name, texts, *value, near)
            else:
                message = _refusal(lut, name, texts[0], value, near)

            if message:
                problems.append((name, OutOfRange(message), None))

        # The labels are those _devices_for() gives the two tables.
        found.append((str(lut.device_type).upper(), problems))

    for problems in _labelled(found):
        if problems:
            raise problems[0][1]


def _within_tables(devices, held, ranges, gate_by, typed=None):
    """
    Refuse a held bias that lies outside a chart's tables, with the
    message the calculator gives for the same value.

    The plots solve each point on its own and leave a gap where one
    fails, which suits a gm/ID sweep that runs past what the device
    reaches, however a held bias outside the table fails every point,
    and the chart would then come out empty with nothing to say why. A
    swept bias is refused only when it misses the table altogether (or
    its top is a thousand times past the table's, see
    _range_refusal()), as one that runs past an end still draws the
    part inside it, and the page fills a swept row with the table's
    span rounded to three figures (the NFET's, when both devices are
    drawn), which can fall just outside it. `typed` is the text of each
    row, which the message quotes.
    """

    typed = typed or {}

    values = {
        name: [held[name]] for name in ("VDS", "VSB", "VGS") if name in held
    }

    if "L_values" in held:
        values["L"] = held["L_values"]

    swept = {
        ("VGS" if name == "gate" else name): span
        for name, span in ranges.items()
        if name != "gate" or gate_by == "VGS"
    }

    def texts(name, count):
        found = _slot_texts(typed[name]) if name in typed else []
        return found if len(found) == count else None

    read = []

    for label, lut in devices:
        problems = []

        for name, numbers in values.items():
            written = texts(name, len(numbers)) or [
                f"{value:g}" for value in numbers
            ]

            message = next(
                (
                    found for text, value in zip(written, numbers)
                    for found in (_refusal(lut, name, text, value),)
                    if found
                ),
                None,
            )

            if message:
                problems.append((name, OutOfRange(message), None))

        for name, (low, high) in swept.items():
            written = texts(name, 2) or [f"{low:g}", f"{high:g}"]
            message = _range_refusal(lut, name, written, low, high)

            if message:
                problems.append((name, OutOfRange(message), None))

        read.append((label, problems))

    for problems in _labelled(read):
        if problems:
            raise problems[0][1]


def _plan_chart(kit, slots, device):
    """
    Turn one chart's rows into what plot_panels() draws.

    One thing is swept: a bias row holding a range, or a quantity row,
    under which whichever bias was left unpinned moves. Two ranges over
    gm/ID and length ask for the contour map instead, which the caller
    draws on its own. Everything else is held.
    """

    for name in ("VDS", "VSB", "gate"):
        if slots.get(name) and slots[name][0] == "list":
            raise ValueError(
                f"Only the length row takes a list of values. Give "
                f"{name} one number, or a range to sweep it."
            )

    # Sizing, and the density anchor
    ID = slots["ID"]
    W = slots["W"]

    swept_size = [
        name for name in ("ID", "W")
        if slots[name] is not None and slots[name][0] == "range"
    ]

    if len(swept_size) == 2:
        raise ValueError(
            "ID and W cannot both be swept. Hold one, and the other "
            "moves the current density."
        )

    ID_held = ID[1] if ID is not None and ID[0] == "number" else None
    W_held = W[1] if W is not None and W[0] == "number" else None

    if swept_size == ["W"] and ID_held is None:
        # A width alone says nothing about the gate, as it only
        # becomes a density together with a current. A swept current,
        # on the other hand, has a width by default, which is the
        # characterised one.
        raise ValueError(
            "Sweeping W needs ID held, so that each point is a current "
            "density and the gate follows it. Give ID a value."
        )

    gate_present = slots["gate"] is not None

    # ID and W together are a current density, which pins the gate.
    # ID alone is a density too (at the characterised width), but only
    # when nothing else pins the gate, as beside a gm/ID, V* or VGS row
    # it is the current to size for, and W is the result.
    if ID_held is not None and W_held is not None:
        density = (ID_held, W_held)
    elif ID_held is not None and not gate_present:
        density = (ID_held, None)
    else:
        density = None

    if swept_size == ["ID"] and gate_present:
        raise ValueError(
            "Sweeping ID with the gate held only scales the width in "
            "proportion. Remove the gate row and the gate follows the "
            "current instead."
        )

    # The width is what the table is rescaled to, where a device at a
    # held W reports at that W, one sized for a current reports at the
    # width that current implies, and a density at the characterised
    # width is the characterised device itself. A swept W with ID held
    # is sized for that current as well, as the gate is solved from
    # ID/(W - ΔW) at each point, so the width the current implies there
    # is the W of the sweep, where the characterised device would report
    # its own width and a current that falls as W grows.
    sized = kit

    if W_held is not None:
        sized = SizedKit(kit, W=W_held)
    elif ID_held is not None and (density is None or swept_size == ["W"]):
        sized = SizedKit(kit, ID=ID_held)

    devices = _devices_for(sized, device or "nfet")

    # With nothing sized and no width swept, the extensive quantities
    # are the characterised device's, and the chart has to say so.
    width_defaulted = sized is kit and swept_size != ["W"]

    gate_by = slots["gate_by"]
    gate = slots["gate"]

    length_pinned = (
        slots.get("L") is not None and slots["L"][0] in ("number", "list")
    )

    if (
        (density is not None or swept_size)
        and gate is not None
        and gate[0] == "number"
        and (length_pinned or gate_by != "VGS")
    ):
        raise ValueError(
            f"ID and W together already fix the gate, so the {gate_by} "
            f"row is one constraint too many. Remove it, or unpin one "
            f"of ID and W, or leave L empty and it is solved instead."
            if gate_by == "VGS" else
            f"ID and W together already fix the gate, so the {gate_by} "
            f"row is one constraint too many. Remove it, or unpin one "
            f"of ID and W."
        )

    # Held values
    held = {}

    for name in ("VDS", "VSB"):
        if slots.get(name) and slots[name][0] == "number":
            held[name] = slots[name][1]

    if slots.get("L") and slots["L"][0] in ("number", "list"):
        values = slots["L"][1]
        held["L_values"] = values if isinstance(values, list) else [values]

    if gate and gate[0] == "number":
        value = gate[1]

        if gate_by == "gm/ID":
            held["gm_id"] = value
        elif gate_by == "V*":
            if value <= 0:
                raise ValueError("V* must be positive.")
            held["gm_id"] = 2.0 / value
        else:
            held["VGS"] = value

    if density is not None:
        held["density"] = density

    # What moves
    ranges = {
        name: slots[name][1]
        for name in ("gate", "L", "VDS", "VSB")
        if slots.get(name) and slots[name][0] == "range"
    }

    _within_tables(devices, held, ranges, gate_by, slots.get("typed"))

    on_axis = slots["x"]

    if swept_size:
        # The current or the width moves, and everything else is held.
        if ranges or on_axis is not None:
            raise ValueError(
                f"{swept_size[0]} is swept, so the other rows must be "
                f"numbers."
            )

        name = swept_size[0]
        low, high = slots[name][1]

        if low <= 0:
            raise ValueError(f"A {name} range must start above zero.")

        steps = np.geomspace(low, high, 200)

        pairs = (
            [(value, W_held) for value in steps]
            if name == "ID"
            else [(ID_held, value) for value in steps]
        )

        on_axis = (name, (low, high))
        ranges = {}

        sweep_density = {"kind": "vs_density", "density_values": pairs}

    else:
        sweep_density = None

    if on_axis is not None and ranges:
        raise ValueError(
            f"{on_axis[0]} is on the x axis, so the other rows must be "
            f"numbers, and {' and '.join(ranges)} cannot be swept as "
            f"well."
        )

    if on_axis is None and not ranges:
        VDS = kit.device(device).VDS

        raise ValueError(
            f"Nothing is swept. Write one row as a range, such as "
            f"{VDS[0]:g}:{VDS[-1]:g} for VDS or 5:25 for gm/ID."
        )

    gate_pinned = gate is not None or density is not None or bool(swept_size)

    sweep = {}
    x_quantity = None
    x_range = None

    if sweep_density is not None:
        # The gate is pinned by the density at every point, so the
        # length must be held, or solved when the gate is what is held.
        x_quantity, x_range = on_axis[0], on_axis[1]
        sweep.update(sweep_density)

        if gate is not None and gate[0] == "range":
            raise ValueError(
                f"{on_axis[0]} is swept, so the gate cannot be swept "
                f"as well."
            )

    elif on_axis is not None:
        # For a quantity on the axis, whichever bias is free moves
        # under it.
        name, (low, high) = on_axis
        x_quantity, x_range = name, (low, high)

        if not gate_pinned:
            sweep.update(kind="vs_vgs")

        elif "L_values" not in held:
            sweep.update(kind="vs_length")

        else:
            raise ValueError(
                f"Every bias is pinned, so nothing can move to carry "
                f"{name} across its range. Leave the gate or the "
                f"length row empty."
            )

    elif (
        len(ranges) == 2
        and set(ranges) == {"gate", "L"}
        and gate_by == "gm/ID"
    ):
        # The map is drawn at one drain and body bias, which have to be
        # given as on any other chart.
        for key in ("VDS", "VSB"):
            if key not in held:
                raise ValueError(f"The {key} row needs a value.")

        return {
            "contour": True, "devices": devices, "held": held,
            "ranges": ranges, "x_quantity": None, "x_range": None,
            "width_defaulted": width_defaulted,
        }

    elif len(ranges) > 1:
        raise ValueError(
            f"{' and '.join(ranges)} are both ranges, but a chart "
            f"sweeps one thing. The only pair drawn together is gm/ID "
            f"with L, as a contour map."
        )

    else:
        (name, (low, high)), = ranges.items()

        if name == "gate":
            if gate_by == "gm/ID":
                if density is not None:
                    raise ValueError(
                        "A gm/ID sweep and a held ID and W both fix the "
                        "gate. Unpin one of ID and W, or sweep VGS."
                    )

                sweep.update(kind="vs_gmid", gm_id_min=low, gm_id_max=high)

            elif gate_by == "V*":
                if density is not None:
                    raise ValueError(
                        "A V* sweep and a held ID and W both fix the "
                        "gate. Unpin one of ID and W, or sweep VGS."
                    )

                if low <= 0:
                    raise ValueError("A V* range must start above zero.")

                # V* falls as gm/ID rises, so the gm/ID sweep runs the
                # other way and V* is read back onto the axis.
                sweep.update(kind="vs_gmid", gm_id_min=2.0 / high,
                             gm_id_max=2.0 / low)
                x_quantity = "vstar"

            else:
                sweep.update(
                    kind="vs_vgs", VGS_values=np.linspace(low, high, 200)
                )

                if density is not None and "L_values" in held:
                    raise ValueError(
                        "With VGS swept and ID and W held, the length "
                        "is what gets solved, so the L row is one "
                        "constraint too many."
                    )

        elif name == "L":
            sweep.update(kind="vs_length",
                         L_sweep=np.geomspace(low, high, 200))

        elif name == "VDS":
            sweep.update(kind="vs_vds",
                         VDS_values=np.linspace(low, high, 200))

        else:
            sweep.update(kind="vs_vsb",
                         VSB_values=np.linspace(low, high, 100))

    kind = sweep["kind"]

    # What must be pinned, given what moves
    # With the density fixed (or swept) and the gate given (held, or as
    # the sweep itself), the length is what gets solved.
    length_solved = (
        (density is not None or bool(swept_size))
        and (kind == "vs_vgs" or "VGS" in held)
    )

    if kind != "vs_length" and "L_values" not in held and not length_solved:
        raise ValueError(
            "L is not set. Give it a value or a comma list, or set "
            "both ID and W, and L is solved from the current density."
        )

    for key in ("VDS", "VSB"):
        if key not in held and kind != _SWEEP_KIND.get(key):
            raise ValueError(f"The {key} row needs a value.")


    if kind in ("vs_length", "vs_vds", "vs_vsb") and not gate_pinned:
        raise ValueError(
            "The gate is not fixed while "
            f"{'L' if kind == 'vs_length' else kind[3:].upper()} is "
            f"swept: give gm/ID, V* or VGS a value, or set both ID and "
            f"W."
        )

    sweep.update(held)

    return {
        "contour": False,
        "sweep": sweep,
        "devices": devices,
        "x_quantity": x_quantity,
        "x_range": x_range,
        "width_defaulted": width_defaulted,
    }


# ----------------------------------------------------------------------
# The calculator
#
# The Operating point tab takes the same rows as a chart, but every row
# holds a number, which is whatever is known about the device (a bias,
# gm/ID, a current, a capacitance or an intrinsic gain), and the rest
# is worked out. A row holding a comma list gives one column per value.
# ----------------------------------------------------------------------

# The page's spelling of a row, as the result key it shows up under.
_ROW_KEYS = {"gm/ID": "gm_id", "V*": "vstar"}

# Rows whose values are voltages, lengths, widths or currents, which
# are refused when negative (a forgotten suffix is _refusal()'s to find).
_CHECKED_ROWS = frozenset({"L", "VDS", "VSB", "VGS", "ID", "W"})


def _given_from_rows(rows, lut):
    """
    The facts a form states, and the one row that holds a list.

    Returns (given, varied): given is a list of (name, value) in SI
    units, varied is (name, [values]) or None.

    A row naming a quantity that a table can carry but this one doesn't
    raises MissingQuantity naming the table, and so does an expression
    reading one, while a name that is not a quantity at all raises a
    plain ValueError.
    """

    given, varied, problems = _read_rows(rows, lut)

    if problems:
        raise problems[0][1]

    return given, varied


def _read_rows(rows, lut):
    """
    _given_from_rows() without the raising, for the plan of the rows.

    Returns (given, varied, problems), where problems is [(name, error,
    row)] in the order of the rows, with `row` the place of the row in
    `rows`, of which _given_from_rows() raises the first. A row whose
    name is wrong is left out, while a row whose value is wrong (or is
    a range, or a second list) is kept with the value 1, as what a fact
    sets doesn't depend on its value, so the plan can still say what it
    sets.
    """

    known = (
        set(SLOT_VARIABLES) | set(lut.available_quantities) | {"W_eff"}
    )
    lowered = {name.lower(): name for name in known}

    given = []
    varied = None
    problems = []
    seen = set()

    # The values to check once every row is read, as (row, name, texts,
    # values, place in given), and the rows that hold one number.
    typed = []
    numbers = {}

    for index, row in enumerate(rows or []):
        variable = (row.get("var") or "").strip()

        try:
            kind, value = parse_slot(
                row.get("value"), row_unit(variable), variable or None,
            )

        except ValueError as error:
            if not variable:
                continue

            problems.append((variable, error, index))
            kind, value = "wrong", 1.0

        if not variable or kind == "empty":
            continue

        if plotting.is_expression(variable):
            problem = _expression_problem(
                lut,
                variable[1:].strip(),
                [
                    used for used in plotting.expression_names(variable)
                    if used not in known and used.lower() not in lowered
                ],
            )

            if problem is not None:
                problems.append((variable, problem, index))
                continue

        elif variable not in known:
            if variable.lower() not in lowered:
                missing = _missing(lut, variable)

                problems.append((
                    variable,
                    missing if missing is not None else ValueError(
                        f"'{variable}' is not something a row can set."
                    ),
                    index,
                ))
                continue

            variable = lowered[variable.lower()]

        if variable in seen:
            problems.append((
                variable, ValueError(f"{variable} is set on two rows."),
                index,
            ))
            continue

        seen.add(variable)

        if kind == "wrong":
            given.append((variable, value))
            continue

        if kind == "range":
            problems.append((variable, ValueError(
                f"{variable} holds a range. A range is a sweep, and "
                f"sweeps are drawn on the Plots tab. Here give one "
                f"value, or a comma list for one column per value."
            ), index))
            given.append((variable, 1.0))
            continue

        values = value if kind == "list" else [value]

        if kind == "list":
            if varied is not None:
                problems.append((variable, ValueError(
                    f"{varied[0]} and {variable} both hold lists, but "
                    f"only one row can, and each of its values becomes "
                    f"a column."
                ), index))
                given.append((variable, values[0]))
                continue

            varied = (variable, values)
            place = len(given)
        else:
            numbers[variable] = values[0]
            given.append((variable, values[0]))
            place = len(given) - 1

        typed.append(
            (index, variable, _slot_texts(row.get("value")), values,
             place, kind == "list")
        )

    # What a current can be depends on the gate and the length the
    # other rows pin, so the values are checked once every row is read.
    # A value refused is kept as 1, as one wrong in its sign is, and the
    # checks run from the last row up, so that putting back the row of
    # a list where it was leaves the places of the rows above it alone.
    near = _near(numbers)

    for index, variable, texts, values, place, listed in reversed(typed):
        message = next(
            (
                found for text, value in zip(texts, values)
                for found in (
                    _negative(variable, value)
                    or _refusal(lut, variable, text, value, near),
                )
                if found
            ),
            None,
        )

        if message is None:
            continue

        problems.append((variable, OutOfRange(message), index))

        if listed:
            varied = None
            given.insert(place, (variable, 1.0))
        else:
            given[place] = (variable, 1.0)

    problems.sort(key=lambda problem: problem[2])

    return given, varied, problems


def _row_key(variable):
    return _ROW_KEYS.get(variable, variable)


def _calculate_cases(kit, device, rows, *, use_valid=False):
    """
    One calculation per device and per value of the listed row.

    Returns a list of cases, each {"heading", "device", "lut",
    "result", "given"}, in column order.
    """

    devices = _devices_for(kit, device or "nfet")
    cases = []

    # Every device's rows are read before anything is solved, so a row
    # that the PFET's table can't give is refused as such, rather than
    # after the NFET finds a value out of its reach.
    read = [(label, lut, *_read_rows(rows, lut)) for label, lut in devices]

    for problems in _labelled([(label, found) for label, *_, found in read]):
        if problems:
            raise problems[0][1]

    for label, lut, given, varied, _ in read:
        values = varied[1] if varied else [None]

        for value in values:
            facts = list(given)
            parts = [label] if len(devices) > 1 else []

            # A message is plain text, so it names the column as the
            # row was typed rather than by its label in the table.
            said = list(parts)

            if varied:
                facts.append((varied[0], value))
                key = _row_key(varied[0])
                parts.append(
                    f"{display_label(key)} = {format_value(key, value)}"
                )
                said.append(
                    f"{varied[0]} = {_typed_value(rows, varied[0], value)}"
                )

            heading = ", ".join(parts)

            try:
                result = calculator.calculate(
                    lut, facts, use_valid=use_valid
                )

            except (calculator.ConstraintError, MissingQuantity):
                # A missing array names its table already, and no other
                # value in the list would do any better.
                raise

            except calculator.Unreached as error:
                again = _unreached_as_typed(error, rows)

                # The value of the listed row is in the message already
                # when it is that row's value that isn't reached.
                if varied and again is not error and error.label == varied[0]:
                    said = said[:-1]

                if not said and again is error:
                    raise

                raise ValueError(
                    f"{', '.join(said)}: {again}" if said else str(again)
                ) from error

            except ValueError as error:
                if not said:
                    raise

                raise ValueError(f"{', '.join(said)}: {error}") from error

            cases.append({
                "heading": heading,
                "device": label,
                "lut": lut,
                "result": result,
                "given": {_row_key(name) for name, _ in facts},
                "facts": facts,
            })

    return cases


def _typed_value(rows, name, value):
    """
    The value of the row of `name` as it was typed, or the one of its
    list that is `value`, or None when no row holds it as typed.
    """

    for row in rows or []:
        if (row.get("var") or "").strip().lower() != str(name).lower():
            continue

        texts = _slot_texts(row.get("value"))

        if len(texts) == 1:
            return texts[0]

        for text in texts:
            try:
                if math.isclose(parse_eng(text), value):
                    return text

            except ValueError:
                continue

    return None


def _unreached_as_typed(error, rows):
    """
    A value the table doesn't reach, said again with the value as it was
    typed and the span the table reaches in the same scale, and with the
    same digits at each scale inside that span when the value is far
    outside it, as ft = 1 is a slip for 1G. A fact that wasn't typed as
    one row (an expression, or the ratio of two size facts) is left as
    the calculator said it.
    """

    text = _typed_value(rows, error.label, error.target)

    if error.span is None or text is None:
        return error

    parts = scales.typed(text)
    suffix = parts[1] if parts is not None and not parts[2] else ""
    low, high = error.span

    message = (
        f"{error.label} = {text} is not reached {error.where}, as the "
        f"table spans {scales.span(low, high, suffix)} there."
    )

    options = _rescaled(error.label, [text], [error.target], (low, high))

    if options:
        message += f" Did you mean {_offered(options, _unit_of(error.label))}?"

    return ValueError(message)


_CALC_LAYOUT = (
    # title, keys, collapsed, note
    ("Geometry", ("W", "W_eff", "L", "area"), False, None),
    ("Bias", ("VGS", "VDS", "VSB"), False, None),
    ("Operating point", ("ID", "gm", "gds", "gmb", "ro"), False, None),
    (
        "Design ratios",
        ("gm_id", "gm_gds", "gds_id", "gmb_gm", "vstar"),
        False,
        "independent of width",
    ),
    (
        "Per-width densities",
        ("id_w", "gm_w", "gds_w", "cgg_w"),
        False,
        "independent of width",
    ),
    ("Headroom", ("vth", "vov", "vdsat", "vdseff"), False, None),
    # Each of these shows its total in place of the intrinsic term when
    # the table has one. cgb_tot has no intrinsic row of its own, as on
    # a table with the matrix the bare cgb stays in the matrix fold.
    (
        "Capacitance",
        ("cgg", "cgs", "cgd", "cgb_tot", "cdb", "csb"),
        False,
        None,
    ),
    ("Speed", ("ft", "ft_est"), False, None),
    ("Noise", ("sth", "sfl"), False, None),
    (
        "Intrinsic charge matrix",
        tuple(f"c{row}{column}" for row in "gdsb" for column in "gdsb"),
        True,
        None,
    ),
    (
        "Overlap and junction",
        ("cgdo", "cgso", "cgbo", "capbd", "capbs"),
        True,
        None,
    ),
    ("Terminal charges", ("qg", "qd", "qs", "qb", "qinv"), True, None),
    ("Leakage", ("isub",), True, None),
)

# Shown elsewhere, or the same number under another name.
_CALC_HIDDEN = frozenset({"id", "W_char"})


# What the Capacitance section holds for one table, by kind: the note
# when every column is of that kind, and the phrase for one device when
# the columns differ.
_CAPACITANCE_NOTES = {
    "parts": (
        "physical: intrinsic plus overlap or junction",
        "physical, intrinsic plus overlap or junction",
    ),
    "stored": (
        "physical: stored as totals, overlap and junction included",
        "physical, stored as totals",
    ),
    "intrinsic": (
        "intrinsic only, as these tables have no overlap terms",
        "intrinsic only, without the overlap terms",
    ),
    None: (None, "none in its table"),
}

# The sections a table may have nothing at all for, with what it would
# have to carry for each, so that the report can say why one is empty
# rather than leave it out without a word.
_LEFT_OUT = {
    "Headroom": "vth, vov, vdsat or vdseff",
    "Capacitance": "capacitance",
    "Speed": "cgg or cgg_tot",
}

_INTRINSIC_PAIRS = ("cgg", "cgs", "cgd", "cdb", "csb")


def _spoken(names):
    """["a", "b", "c"] -> "a, b and c"."""

    names = list(names)

    if len(names) <= 1:
        return "".join(names)

    return f"{', '.join(names[:-1])} and {names[-1]}"


def _layout_keys(title, keys):
    """Every key a section can show, the totals of the pairs included."""

    if title != "Capacitance":
        return tuple(keys)

    return tuple(
        name
        for key in keys
        for name in ((key,) if key.endswith("_tot") else (f"{key}_tot", key))
    )


def _tables(cases):
    """Each distinct table among the cases, as (device, lut, op)."""

    seen = set()
    tables = []

    for case in cases:
        if id(case["lut"]) in seen:
            continue

        seen.add(id(case["lut"]))
        tables.append((case["device"], case["lut"], case["result"]["op"]))

    return tables


def _physical_capacitance(op, terminal):
    """
    The capacitance a column shows for one terminal pair, from an
    already-sized op. That is the total when the op carries one, else
    the intrinsic term plus its overlap or junction partner when that
    is there, or None when the op has neither.
    """

    total = f"{terminal}_tot"

    if total in op:
        return abs(op[total])

    if terminal not in op:
        return None

    value = abs(op[terminal])
    partner = _CAPACITANCE_PARTNER.get(terminal)

    if partner is not None and partner in op:
        value += abs(op[partner])

    return value


def _capacitance_kind(lut, op):
    """
    What the Capacitance section holds for one table, as (kind, rows).
    The kind is "stored" totals, totals assembled from "parts", the
    "intrinsic" terms only, "partial" when some pairs are physical and
    the rest intrinsic only, or None when there is no capacitance at
    all, and rows names the pairs that are intrinsic only. We ask the
    table how it gives each pair the section shows, so the note agrees
    with the blocks and with moslut check on every kind of table.
    """

    shown = [
        pair for pair in _INTRINSIC_PAIRS
        if pair in op or f"{pair}_tot" in op
    ]

    if not shown:
        return None, ()

    forms = {pair: lut.capacitance_form(pair) for pair in shown}
    intrinsic = tuple(
        pair for pair in shown if forms[pair] not in ("stored", "assembled")
    )

    if len(intrinsic) == len(shown):
        return "intrinsic", intrinsic

    if intrinsic:
        return "partial", intrinsic

    if all(form == "stored" for form in forms.values()):
        return "stored", ()

    return "parts", ()


def _capacitance_text(kind, rows, *, alone):
    """
    The words for one table's kind: the whole note when every column
    is of that kind, else the phrase that follows its device's name.
    """

    if kind != "partial":
        return _CAPACITANCE_NOTES[kind][0 if alone else 1]

    return (
        f"physical{':' if alone else ','} intrinsic plus overlap or "
        f"junction, except {_spoken(rows)}, which "
        f"{'is' if len(rows) == 1 else 'are'} intrinsic only"
    )


def _capacitance_note(cases):
    """
    The note under the Capacitance section. We decide it for each
    table, so that with both devices on unequal tables each column is
    described by its own table.
    """

    kinds = [
        (device, *_capacitance_kind(lut, op))
        for device, lut, op in _tables(cases)
    ]

    if len({(kind, rows) for _, kind, rows in kinds}) == 1:
        return _capacitance_text(kinds[0][1], kinds[0][2], alone=True)

    return ". ".join(
        f"{device}: {_capacitance_text(kind, rows, alone=False)}"
        for device, kind, rows in kinds
    )


def _left_out_notes(cases):
    """
    One note for each table that has nothing to show in one of the
    sections of _LEFT_OUT, naming the table and what it lacks.
    """

    layout = {
        title: _layout_keys(title, keys)
        for title, keys, _, _ in _CALC_LAYOUT
    }

    notes = []

    for _, lut, op in _tables(cases):
        empty = [
            title for title in _LEFT_OUT
            if not any(key in op for key in layout[title])
        ]

        if not empty:
            continue

        # Without any capacitance there is no fT either, so we don't
        # name the gate capacitance a second time.
        reasons = [
            _LEFT_OUT[title] for title in empty
            if not (title == "Speed" and "Capacitance" in empty)
        ]

        notes.append(
            f"The {html.escape(lut.label, quote=False)} table carries no "
            f"{' and no '.join(reasons)}, so it has nothing to show under "
            f"{_spoken(empty)}."
        )

    return notes


def _expression_value(expression, op, lut):
    """
    One "Also report" expression at one operating point, as (value,
    problem).

    The rest of the report is right whatever the expression reads, so
    a name the expression can't be given doesn't fail the calculation.
    It gives NaN, and `problem` says why for the report to show beside
    the row: the MissingQuantity message, naming the table, for a name
    that a table can carry but this one doesn't, and a plain sentence
    for a name that is not a quantity at all.
    """

    lowered = {key.lower() for key in op}

    problem = _expression_problem(
        lut,
        expression,
        [
            name for name in plotting.expression_names("=" + expression)
            if name not in op and name.lower() not in lowered
        ],
    )

    if problem is not None:
        return np.nan, str(problem)

    return plotting.evaluate_expression("=" + expression, op), None


def _row_context(case, width_given):
    """
    What the help of each row of a calculator result needs to know about
    how the point was found, from the first case, as every column is
    worked out from the same rows (see ui_help.calculation_row).
    """

    lut = case["lut"]
    facts = case.get("facts") or []
    planned = calculator.plan(lut, facts) if facts else {}

    def first(labels):
        return labels[0] if labels else None

    width_by = next(
        (
            name for name, _ in facts
            if calculator.role(name) == "width"
        ),
        None,
    )

    forms = {pair: lut.capacitance_form(pair) for pair in lut.TERMINAL_PAIRS}

    return {
        "width_given": width_given,
        "width_by": width_by,
        "gate": first(planned.get("gate")),
        "gate_by_gm_id": (
            first(planned.get("gate")) in planned.get("by_gm_id", [])
        ),
        "length": first(planned.get("length")),
        "together": [
            html.escape(label) for label in planned.get("together") or []
        ],
        "forms": forms,
        "partner": dict(_CAPACITANCE_PARTNER),
        "dW": format_value("W_offset", float(lut.dW)),
    }


def _calculation_report(cases, expressions=()):
    """
    The cases as sectioned rows, one value per column.

    A row says whether it was given or solved for. With the NFET and
    the PFET side by side and nothing listed, an N/P column follows.

    A row is shown when any column has its quantity, and a column whose
    table lacks it shows "-". The capacitances are decided for each
    column, so a column with a total shows it on the total's row and
    one with only the intrinsic term shows that on the intrinsic row.
    """

    ratio = (
        len(cases) == 2
        and {case["lut"].device_type for case in cases} == {"nfet", "pfet"}
    )

    ops = [case["result"]["op"] for case in cases]
    given = set().union(*(case["given"] for case in cases))
    solved = set().union(*(case["result"]["solved"] for case in cases))
    width_given = cases[0]["result"]["width_given"]

    # Each table's own characterised width, which the columns are at
    # when nothing is sized. Tables of different widths are named each
    # with its own.
    widths = []

    for device, lut, _ in _tables(cases):
        one = f"{lut.W * 1e6:.3g} \u00b5m"

        if one not in [w for w, _ in widths]:
            widths.append((one, device))

    if len(widths) == 1:
        width = widths[0][0]
    else:
        width = ", ".join(f"{w} ({device})" for w, device in widths)

    # Two columns at two different widths can't be compared for a
    # quantity that scales with the width.
    unequal = not width_given and len(widths) > 1

    def scales(key, label):
        if label is not None:
            return _depends_on_width("=" + key)

        return bool(_width_power(key))

    def carried(key):
        return any(key in op for op in ops)

    def value_of(op, key, section):
        if section == "Capacitance" and not key.endswith("_tot"):
            # A column with the total has it on the total's row, so we
            # leave it blank here rather than show a second, smaller
            # number for the same pair.
            if f"{key}_tot" in op:
                return None

            return _physical_capacitance(op, key)

        return op.get(key)

    def row(key, section="", label=None, values=None, shown=None):
        # An expression's row has its own label, and `shown` is the
        # expression as _expression_shown() reads it, which gives the
        # quantity it is (or is shown as) and its unit.
        if values is None:
            values = [value_of(op, key, section) for op in ops]

        like = shown["like"] if shown else None
        same = shown["same"] if shown else None

        formatted = [
            format_value(like or key, value)
            if label is None or like
            else (
                _engineering(value, "")
                if isinstance(value, float) and np.isfinite(value)
                else "-"
            )
            for value in values
        ]

        tagged = same or key

        entry = {
            "key": key,
            "label": label or display_label(key),
            "at": (
                "given" if tagged in given
                and not (section == "Capacitance" and tagged[-4:] != "_tot")
                and (label is None or same)
                else "solved" if tagged in solved and (label is None or same)
                else ""
            ),
            "values": formatted,
            "raw": [
                float(value)
                if isinstance(value, float) and np.isfinite(value)
                else None
                for value in values
            ],
        }

        if same:
            # The expression is a quantity of the report, written as the
            # user wrote it, so it has that quantity's help.
            entry["help"] = ui_help.calculation_row(
                same, at=entry["at"], section=section, context=explained,
            )
            entry["help"]["what"] = (
                f"<code>{entry['label']}</code> is "
                f"{display_label(same)}. " + (entry["help"]["what"] or "")
            )
        else:
            entry["help"] = ui_help.calculation_row(
                key, at=entry["at"], section=section, context=explained,
                expression=entry["label"] if label is not None else None,
                shown=shown,
            )

        if ratio:
            n, p = values

            entry["ratio"] = (
                f"{n / p:.4g}"
                if isinstance(n, float) and isinstance(p, float)
                and np.isfinite(n) and np.isfinite(p) and p != 0
                and not (unequal and scales(key, label))
                else "-"
            )

        return entry

    at_char = f"at the characterised W = {width}"

    explained = _row_context(cases[0], width_given)

    sections = []
    shown = set(_CALC_HIDDEN)

    for title, keys, collapsed, note in _CALC_LAYOUT:
        if title == "Capacitance":
            present = []

            for key in keys:
                if key.endswith("_tot"):
                    if carried(key):
                        present.append(key)

                    continue

                total = f"{key}_tot"

                if carried(total):
                    present.append(total)

                if any(total not in op and key in op for op in ops):
                    present.append(key)

        else:
            present = [key for key in keys if carried(key)]

        shown.update(present)

        if not present:
            continue

        extensive = any(_width_power(key) for key in present)

        if title == "Capacitance":
            note = _capacitance_note(cases)

        if extensive and not width_given and title != "Geometry":
            note = f"{note}, {at_char}" if note else at_char

        rows = [row(key, title) for key in present]

        sections.append(
            section(
                title,
                rows,
                # A fold holding something given or solved opens, so
                # the number asked about is never hidden.
                collapsed=collapsed and not any(r["at"] for r in rows),
                note=note,
            )
        )

    leftover = []

    for op in ops:
        for key, value in op.items():
            if (
                key not in shown
                and key not in leftover
                and isinstance(value, float)
            ):
                leftover.append(key)

    if leftover:
        rows = [row(key) for key in sorted(leftover)]

        sections.append(
            section(
                "Other",
                rows,
                collapsed=not any(r["at"] for r in rows),
                note=None if width_given else (
                    f"extensive values {at_char}"
                ),
            )
        )

    if expressions:
        rows = []
        problems = []

        for expression in expressions:
            values = []

            for case, op in zip(cases, ops):
                value, problem = _expression_value(
                    expression, op, case["lut"]
                )

                values.append(value)

                if problem is not None and problem not in problems:
                    problems.append(problem)

            rows.append(
                row(
                    expression, label=html.escape(expression), values=values,
                    shown=_expression_shown(expression, ops),
                )
            )

        # The note quotes what was typed, and the page sets it as markup.
        why = " ".join(
            html.escape(problem, quote=False) for problem in problems
        )

        sections.insert(
            0,
            section("Expressions", rows, note=why or None),
        )

    notes = []

    if not width_given:
        notes.append(
            f"No size was given (ID, W, gm, cgg_tot, ...), so currents, "
            f"conductances, capacitances and charges are for the "
            f"characterised W = {width}, where each scales with W and "
            f"$r_{{o}}$ with 1/W. Ratios, densities, voltages and "
            f"$f_{{T}}$ do not depend on it."
        )

    notes.extend(_left_out_notes(cases))

    for case in cases:
        for note in case["result"]["notes"]:
            prefix = f"{case['heading']}: " if case["heading"] else ""
            notes.append(typeset(prefix + html.escape(note, quote=False)))

    return {
        "columns": [case["heading"] for case in cases],
        "ratio": "N/P" if ratio else None,
        "sections": sections,
        "notes": notes,
    }


# Also report reads quantities off the result and sets nothing, so an
# entry that sets one, such as "2*ID/gm = 5", is refused, and the
# message says where it can be set instead. These are the quantities a
# row offers that an expression may well be written for.
_ROW_FORMULAS = (
    ("gm/ID", "gm/ID"),
    ("V*", "2*ID/gm"),
    ("gm_gds", "gm/gds"),
    ("gds_id", "gds/ID"),
    ("gmb_gm", "gmb/gm"),
    ("id_w", "ID/W_eff"),
    ("gm_w", "gm/W_eff"),
    ("gds_w", "gds/W_eff"),
    ("cgg_w", "cgg/W_eff"),
    ("ro", "1/gds"),
)

_ROW_ALIASES = {"gm_id": "gm/ID", "vstar": "V*"}

# The units of an expression's quantities, as powers of the ampere, the
# volt, the metre and the second, which every unit of a table is made
# from (a siemens is A/V and a farad A s/V).
_BASE_UNITS = {
    "A": (1, 0, 0, 0), "V": (0, 1, 0, 0), "m": (0, 0, 1, 0),
    "s": (0, 0, 0, 1), "S": (1, -1, 0, 0), "\u03a9": (-1, 1, 0, 0),
    "F": (1, -1, 0, 1), "C": (1, 0, 0, 1), "Hz": (0, 0, 0, -1),
    "W": (1, 1, 0, 0), "1": (0, 0, 0, 0),
}

# A unit an expression can come out in, and the quantity whose own
# format it is then shown with, so that cgg/W is in fF/µm as cgg_w is.
# An expression in 1/s is left out, as gm/C is an angular frequency,
# which shown in Hz would read as 2π times too high, unless it carries
# the 2π (see _expression_shown).
_SHOWN_LIKE = {
    (0, 0, 0, 0): "gm_gds", (0, -1, 0, 0): "gm_id", (0, 1, 0, 0): "vstar",
    (0, 0, 1, 0): "L", (0, 0, 2, 0): "area", (1, 0, 0, 0): "ID",
    (1, -1, 0, 0): "gm", (-1, 1, 0, 0): "ro", (1, -1, 0, 1): "cgg",
    (1, 0, 0, 1): "qg", (1, 1, 0, 0): "power",
    (1, 0, -1, 0): "id_w", (1, -1, -1, 0): "gm_w", (1, -1, -1, 1): "cgg_w",
}


def _unit_powers(unit):
    """The powers of A, V, m and s in a unit such as F/m, or None."""

    if unit is None:
        return None

    unit = unit.strip() or "1"
    top, *bottom = unit.split("/")
    total = [0, 0, 0, 0]

    for sign, part in [(1, top)] + [(-1, piece) for piece in bottom]:
        for word in part.split():
            power = 2 if word.endswith("\u00b2") else 1
            base = _BASE_UNITS.get(word.rstrip("\u00b2"))

            if base is None:
                return None

            total = [t + sign * power * b for t, b in zip(total, base)]

    return tuple(total)


def _expression_powers(expression, unit_of):
    """
    The unit of an expression as powers of A, V, m and s, from the unit
    of each of its quantities (`unit_of`), or None where it has none we
    can name, such as a sum of a current and a voltage.
    """

    _, tree = plotting._parse_expression("=" + expression)

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)

        if isinstance(node, ast.Constant):
            return (0, 0, 0, 0)

        if isinstance(node, ast.Name):
            return _unit_powers(unit_of(node.id))

        if isinstance(node, ast.UnaryOp):
            return walk(node.operand)

        if isinstance(node, ast.Call):
            inner = [walk(argument) for argument in node.args]

            if None in inner or len(inner) != 1:
                return None

            if node.func.id == "abs":
                return inner[0]

            if node.func.id == "sqrt":
                return tuple(p / 2 for p in inner[0])

            # A logarithm or an exponential takes and gives a number.
            return (0, 0, 0, 0) if not any(inner[0]) else None

        left, right = walk(node.left), walk(node.right)

        if isinstance(node.op, ast.Pow):
            if left is None or any(right or (1,)):
                return None

            exponent = node.right
            if isinstance(exponent, ast.UnaryOp):
                exponent, sign = exponent.operand, -1
            else:
                sign = 1

            if not isinstance(exponent, ast.Constant):
                return None

            return tuple(p * sign * exponent.value for p in left)

        if left is None or right is None:
            return None

        if isinstance(node.op, (ast.Add, ast.Sub)):
            return left if left == right else None

        sign = 1 if isinstance(node.op, ast.Mult) else -1

        return tuple(a + sign * b for a, b in zip(left, right))

    powers = walk(tree)

    if powers is None or any(p != int(p) for p in powers):
        return None

    return tuple(int(p) for p in powers)


def _expression_shown(expression, ops):
    """
    How an expression of Also report is shown, as a dict with "same",
    the quantity of the report that it is (gm/iD is gm_id), "like", the
    quantity whose unit and format it is shown with (cgg/W is in fF/µm
    as cgg_w is), and "close", a quantity it would be if it took W_eff
    where it takes the drawn W (cgg/W is close to cgg_w).
    """

    keys = {key.lower(): key for op in ops for key in op}

    def report_key(name):
        if name is None:
            return None

        name = _ROW_KEYS.get(name, name)

        return keys.get(name.lower())

    def unit_of(name):
        found = ui_help.describe(name) or ui_help.describe(
            keys.get(name.lower(), name)
        )

        return found["unit"] if found else None

    same = report_key(_row_quantity(expression))

    close = None
    if same is None:
        widened = re.sub(r"\bW\b", "W_eff", expression, flags=re.IGNORECASE)
        if widened != expression:
            close = report_key(_row_quantity(widened))

    powers = _expression_powers(expression, unit_of)
    like = same or _SHOWN_LIKE.get(powers)

    # An expression in 1/s that carries 2π, as gm/(6.2832*cgg_tot) does,
    # is a frequency in Hz rather than an angular one.
    if like is None and powers == (0, 0, 0, -1) and any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and math.isclose(node.value, 2 * math.pi, rel_tol=1e-3)
        for node in ast.walk(plotting._parse_expression("=" + expression)[1])
    ):
        like = "ft"

    return {"same": same, "like": like, "close": close}

_SETS_A_VALUE = re.compile(r"[=<>]")


def _same_expression(first, second):
    """
    Whether two expressions are the same quantity, which we try at two
    points rather than by algebra, as depends_on_width() does.
    """

    names = {name.lower() for name in plotting.expression_names("=" + first)}
    other = {name.lower() for name in plotting.expression_names("=" + second)}

    if names != other:
        return False

    for start in (1.3, 2.9):
        values = {
            name: start + 0.7 * index
            for index, name in enumerate(sorted(names))
        }

        one = plotting.evaluate_expression("=" + first, values)
        two = plotting.evaluate_expression("=" + second, values)

        if not (
            np.isfinite(one) and np.isfinite(two)
            and np.isclose(one, two, rtol=1e-9, atol=0.0)
        ):
            return False

    return True


def _row_quantity(text, lut=None):
    """
    The quantity a row offers that `text` is, such as V* for 2*ID/gm,
    or None when it is none we know of.
    """

    lowered = text.lower()

    for name in SLOT_VARIABLES:
        if lowered == name.lower():
            return name

    if lowered in _ROW_ALIASES:
        return _ROW_ALIASES[lowered]

    try:
        names = plotting.expression_names("=" + text)

    except ValueError:
        return None

    for name, formula in _ROW_FORMULAS:
        if _same_expression(text, formula):
            return name

    if names == [text] and lut is not None and lut.knows(text):
        return text

    return None


def _refuse_a_setting(text, lut=None):
    """
    Refuse an entry of Also report that sets a value rather than asks
    for one, such as "2*ID/gm = 5", saying where it can be set.
    """

    if not _SETS_A_VALUE.search(text):
        return

    left = _SETS_A_VALUE.split(text, maxsplit=1)[0].strip()
    quantity = _row_quantity(left, lut) if left else None

    message = (
        f"Also report only reports values at the result, so it can't "
        f"take '{text}'."
    )

    if quantity in ("VDS", "VSB"):
        message += f" {quantity} is set in the Bias line."
    elif quantity is None or quantity.lower() == left.lower():
        message += (
            " A quantity is set by choosing it in a row of What is known."
        )
    else:
        message += (
            f" A quantity is set by choosing it in a row of What is "
            f"known, which for {left} is {quantity}."
        )

    raise ValueError(message)


def _expressions_from(payload, lut=None):
    raw = payload.get("expressions") or []

    if isinstance(raw, str):
        raw = raw.split(",")

    expressions = [
        str(text).strip().lstrip("=").strip()
        for text in raw
        if str(text).strip().lstrip("=").strip()
    ]

    for expression in expressions:
        _refuse_a_setting(expression, lut)
        plotting.expression_names("=" + expression)

    return expressions


# ----------------------------------------------------------------------
# The plan of the rows
#
# The line under the rows of the Operating point and Matching tabs says
# what each fact sets, the gate, the length and the width, or which
# facts compete and what is missing, as the rows are typed. It takes
# the calculator's own reading of the facts (calculator.plan), so it
# says what Calculate would do, and only the wording is the page's.
# ----------------------------------------------------------------------

_PLAN_NEEDS = {
    "gate": (
        "the gate needs gm/ID, V*, VGS or a quantity that doesn't depend "
        "on the width"
    ),
    "length": (
        "the length needs L or a second quantity that doesn't depend on "
        "the width"
    ),
    "gate and length": (
        "the gate and the length need two of L, VGS, gm/ID, V* or a "
        "quantity that doesn't depend on the width"
    ),
}


def _plan_label(label, planned):
    """A fact as the line names it, as typed in its row."""

    pair = planned["pairs"].get(label)

    if pair is None:
        return label

    first, second = pair
    both = {first, second}

    if both in ({"ID", "W"}, {"ID", "W_eff"}):
        what = "a current density"
    elif both == {"gm", "ID"}:
        what = "which is gm/ID"
    else:
        what = "their ratio"

    return f"{first} with {second} ({what})"


def _plan_clauses(clauses):
    """["A sets the gate", "B the length", "C the width"] as one clause."""

    if len(clauses) == 1:
        return clauses[0]

    # A first clause with "and" in it already takes a comma before the
    # next "and", so that the two don't run together.
    last = ", and " if " and " in clauses[0] and len(clauses) == 2 else " and "

    return ", ".join(clauses[:-1]) + last + clauses[-1]


def _plan_sentence(planned, matching):
    """What the facts set, or which compete, as one sentence."""

    def name(label):
        return _plan_label(label, planned)

    status = planned["status"]

    if status == "too many" and matching:
        # The length is the sweep's, so every other fact competes for
        # the gate.
        competing = [
            name(label) for label in planned["entries"] if label != "L"
        ]
        extra = len(competing) - 1
        together = "both" if len(competing) == 2 else "all"

        return (
            f"{_spoken(competing)} {together} set the gate, as the length "
            f"is swept, so {_counted(extra)} of them should be left empty."
        )

    if status == "too many":
        competing = [name(label) for label in planned["competing"]]
        extra = planned["extra"]

        if planned["slot"] == "gate and length":
            return (
                f"{_spoken(competing)} are {_counted(len(competing))} "
                f"facts for the gate and the length, which take two, so "
                f"{_counted(extra)} of them should be left empty."
            )

        together = "both" if len(competing) == 2 else "all"
        keep_one = [name(label) for label in planned["keep_one"]]

        # When VGS competes with two facts that each fix gm/ID, one of
        # those two should be left empty, as VGS and the other one then
        # set the gate and the length between them.
        which = "them" if keep_one == competing else _spoken(keep_one)

        return (
            f"{_spoken(competing)} {together} set the {planned['slot']}, "
            f"so {_counted(extra)} of {which} should be left empty."
        )

    clauses = []

    if planned["together"]:
        first, second = (name(label) for label in planned["together"])
        clauses.append(
            f"{first} and {second} together set the gate and the length"
        )
    else:
        if planned["gate"]:
            clauses.append(f"{name(planned['gate'][0])} sets the gate")

        if planned["length"] and not matching:
            verb = " sets" if not clauses else ""
            clauses.append(f"{name(planned['length'][0])}{verb} the length")

    if planned["width"]:
        verb = " sets" if not clauses else ""
        clauses.append(f"{name(planned['width'])}{verb} the width")

    sentence = _plan_clauses(clauses) if clauses else ""

    if matching and sentence and status == "ok":
        sentence += " at each length"

    if status == "too few":
        needs = _PLAN_NEEDS[planned["needs"]]
        sentence = (
            f"{sentence}, while {needs}" if sentence
            else needs[0].upper() + needs[1:]
        )

    return sentence + "." if sentence else ""


def _counted(count):
    return calculator._count_word(count)


def _no_list_in_matching(name):
    """
    Matching's refusal of a comma list, which may be in a row or in the
    VDS or VSB field.
    """

    where = "field" if name in ("VDS", "VSB") else "row"

    return ValueError(
        f"{name} holds a list, but matching takes one value per {where}."
    )


def _plans(kit, payload, matching):
    """
    The calculator's plan of a form's rows for each device, as
    [(label, lut, plan)], with what is wrong with any row among its
    problems, and in "located" the same problems as (name, message,
    row), with the place of the row they belong to among the rows sent,
    or None, so that the page can show each at its row.
    """

    rows = payload.get("rows") or []
    devices = _devices_for(kit, payload.get("device") or "nfet")

    read = [(label, lut, *_read_rows(rows, lut)) for label, lut in devices]
    labelled = _labelled([(label, found) for label, *_, found in read])

    places = {}

    for index, row in enumerate(rows):
        places.setdefault((row.get("var") or "").strip().lower(), index)

    def at(name):
        return places.get(str(name).lower())

    plans = []

    for (label, lut, given, varied, _), problems in zip(read, labelled):
        located = [(name, str(error), row) for name, error, row in problems]

        if varied is not None:
            # calculate() puts the listed row last, which matters when
            # it is the first of two size facts.
            given.append((varied[0], varied[1][0]))

            if matching:
                located.append((
                    varied[0], str(_no_list_in_matching(varied[0])),
                    at(varied[0]),
                ))

        if matching:
            if any(name == "L" for name, _ in given):
                located.append((
                    "L",
                    "Matching chooses the length itself, so leave L out "
                    "of the rows.",
                    at("L"),
                ))

            given = [fact for fact in given if fact[0] != "L"]
            given.append(("L", float(lut.L[0])))

        planned = calculator.plan(lut, given)
        located += [
            (name, message, at(name))
            for name, message in planned["problems"]
        ]
        planned["problems"] = [(name, message) for name, message, _ in located]
        planned["located"] = located

        plans.append((label, lut, planned))

    return plans


def _refuse_a_miscount(plans, matching):
    """
    Refuse facts that are one too many or too few, in the words of the
    line under the rows, before anything is solved. Anything else that
    is wrong is left to the solve, which says it in its own words.
    """

    for _, _, planned in plans:
        if not planned["problems"] and planned["status"] != "ok":
            raise calculator.ConstraintError(
                _plan_sentence(planned, matching)
            )


def _plan_text(plans, matching):
    """
    The line under the rows, from one plan per device, as (ok, text,
    facts_ok, problems).

    `ok` is whether Calculate would go ahead, `text` says what each
    fact sets, or which facts compete or what is missing, which is
    what `facts_ok` says is right or not, and `problems` is what is
    wrong with the rows themselves, as [{"name", "row", "message"}],
    which the page shows at the row, apart from the line, as the line
    is about the facts and not about any one value.
    """

    problems = []

    for _, _, planned in plans:
        for name, message, row in planned["located"]:
            if message not in (problem["message"] for problem in problems):
                problems.append(
                    {"name": name, "row": row, "message": message}
                )

    sentences = []

    for _, _, planned in plans:
        sentence = _plan_sentence(planned, matching)

        if sentence and sentence not in sentences:
            sentences.append(sentence)

    if len(sentences) > 1:
        sentences = [
            f"{label}: {_plan_sentence(planned, matching)}"
            for label, _, planned in plans
        ]

    parts = sentences

    if all(
        planned["width"] is None and planned["status"] != "too many"
        for _, _, planned in plans
    ):
        widths = []

        for label, lut, _ in plans:
            width = format_value("W", float(lut.W))

            if width not in (shown for _, shown in widths):
                widths.append((label, width))

        if len(widths) == 1:
            width = widths[0][1]
        else:
            width = _spoken(f"{shown} ({label})" for label, shown in widths)

        parts.append(
            f"Nothing sets the width, so W is the characterised {width} at "
            f"every length."
            if matching else
            f"Nothing sets the width, so the currents and capacitances "
            f"will be those of the characterised width, {width}."
        )

    facts_ok = all(planned["status"] == "ok" for _, _, planned in plans)

    return not problems and facts_ok, " ".join(parts), facts_ok, problems


class Api:
    """The JSON actions the page can invoke."""

    def __init__(self, session):
        self.session = session

    # ------------------------------------------------------------------

    def state(self, payload):
        return self.session.describe()

    def help(self, payload):
        """
        The help of the page, which is what each field and quantity is,
        the Guide with its examples and the glossary (see
        moslut.ui_help.payload).
        """

        return ui_help.payload(
            self.session.describe(), display_label, typeset,
        )

    def calculate(self, payload):
        kit = self.session.kit(payload.get("corner"))

        # An entry of Also report that sets a value is refused before
        # the solve, as it is what was meant to set the point, and so is
        # a fact too many or too few.
        expressions = _expressions_from(payload, kit.device("nfet"))
        _refuse_a_miscount(_plans(kit, payload, matching=False), False)

        cases = _calculate_cases(
            kit,
            payload.get("device"),
            payload.get("rows"),
            use_valid=bool(payload.get("use_valid")),
        )

        return _calculation_report(cases, expressions)

    def plan(self, payload):
        """
        What each row sets, read as the calculator reads it but without
        solving anything, for the line under the rows, which the page
        asks for again as the rows change.

        The payload is that of calculate (or of matching, with "tab"
        set to "matching", where the length is swept). Returns "ok",
        which is whether Calculate would go ahead as far as the facts
        go, "text", which is the line, "facts_ok", which is whether the
        line says the facts are right (neither one too many nor one too
        few), "problems", which is what is wrong with any row as
        [{"name", "row", "message"}] with the place of the row among
        the rows sent (or None), so that each is shown at its row and
        not in the line, "expressions", which is what is wrong with Also
        report or None, and "devices", which is the calculator's plan
        for each device.
        """

        kit = self.session.kit(payload.get("corner"))
        matching = payload.get("tab") == "matching"
        plans = _plans(kit, payload, matching)

        ok, text, facts_ok, problems = _plan_text(plans, matching)

        try:
            _expressions_from(payload, kit.device("nfet"))
            expressions = None

        except ValueError as error:
            expressions = str(error)

        return {
            "ok": ok,
            "text": text,
            "facts_ok": facts_ok,
            "problems": problems,
            "expressions": expressions,
            "devices": [
                {"device": label, **planned} for label, _, planned in plans
            ],
        }

    def block(self, payload):
        name = payload.get("block", "ota_5t")

        if name not in BLOCK_FORMS:
            raise ValueError(
                f"Unknown block '{name}'. Available: "
                f"{', '.join(BLOCK_ORDER)}."
            )

        kit = self.session.kit(payload.get("corner"))

        values = _to_si(BLOCK_FORMS[name], payload.get("values", {}), kit)

        # We drop blanks so that the library's own defaults apply.
        values = {
            key: value
            for key, value in values.items()
            if value is not None
        }

        _refuse_blanks(name, values)

        result = getattr(blocks_module, name)(kit, **values)

        roles = result.get("device_roles", {})

        devices = {
            instance: _explained(tabulate(
                [
                    ("W", device["W"], "drawn"),
                    ("W_eff", device.get("W_eff"), ""),
                    ("L", device["L"], ""),
                    ("ID", device.get("ID", device.get("id")), ""),
                    ("gm_id", device["gm_id"], ""),
                    ("VGS", device["VGS"], ""),
                    ("vstar", device["vstar"], ""),
                    ("gm", device["gm"], ""),
                    ("ro", device["ro"], ""),
                ]
            ), lambda key, instance=instance: ui_help.device_row(
                name, instance, key,
            ))
            for instance, device in result.get("devices", {}).items()
        }

        # A result listing M1, M3 and M5 for a five-transistor OTA has
        # to say where M2 and M4 went.
        device_labels = {
            instance: {
                "instances": roles.get(instance, {}).get(
                    "instances", instance
                ),
                "role": roles.get(instance, {}).get("role", ""),
                "count": roles.get(instance, {}).get("count", 1),
            }
            for instance in devices
        }

        scalars = {
            key: value
            for key, value in result.items()
            if key
            not in {"topology", "devices", "warnings", "assumptions"}
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        }

        scalars = _named_rows(name, scalars)

        def explain(key):
            return ui_help.block_row(name, key)

        sections = [
            section(
                title,
                _explained(
                    tabulate([(key, scalars[key], "") for key in keys]),
                    explain,
                ),
                collapsed=collapsed,
            )
            for title, keys, collapsed in classify(scalars)
        ]

        # Anything non-numeric the block reported, such as the load
        # type, would be dropped by the grouping otherwise.
        labels = {
            key: LOAD_LABELS.get(value, value) if key == "load" else value
            for key, value in result.items()
            if isinstance(value, str) and key != "topology"
        }

        if labels:
            sections.insert(
                0,
                section("Configuration", _explained(tabulate(labels), explain)),
            )

        return {
            "topology": result.get("topology", name),
            "title": BLOCK_NAMES.get(name, name),
            "sections": sections,
            "devices": devices,
            "device_labels": device_labels,
            "warnings": [
                _prose(text) for text in result.get("warnings", [])
            ],
            "assumptions": [
                _prose(text) for text in result.get("assumptions", [])
            ],
        }

    def matching(self, payload):
        """
        The shortest length whose mismatch meets a budget.

        The rows describe the device as on the calculator, less its
        length, as the length is what is swept, and at each one the rest
        (the gate and the width) is solved as the rows say.
        """

        kit = self.session.kit(payload.get("corner"))
        device = payload.get("device", "nfet")
        lut = kit.device(device)

        given, varied = _given_from_rows(payload.get("rows"), lut)

        if varied is not None:
            raise _no_list_in_matching(varied[0])

        if any(name == "L" for name, _ in given):
            raise ValueError(
                "Matching chooses the length itself, so leave L out of "
                "the rows."
            )

        typed = payload.get("target")

        if typed is None or str(typed).strip() == "":
            raise ValueError(
                "Mismatch budget needs a value, a number in %, "
                "such as 2."
            )

        try:
            target = parse_eng(typed, "%", "Mismatch budget") / 100.0

        except ValueError as error:
            said = str(error)

            raise ValueError(
                said if said.startswith("Mismatch budget")
                else f"Mismatch budget: {said}"
            ) from None

        if not target > 0:
            raise ValueError("The mismatch budget must be positive.")

        # A fact too many or too few is the same at every length, so it
        # is refused before the sweep, in the words of the line under the
        # rows, which say that the length is swept.
        _refuse_a_miscount(
            _plans(kit, {**payload, "device": device}, matching=True), True
        )

        table = []
        width_given = True

        for L in lut.L:
            try:
                result = calculator.calculate(
                    lut, given + [("L", float(L))],
                    use_valid=bool(payload.get("use_valid")),
                )

            except (MissingQuantity, calculator.ConstraintError):
                # The table lacks it at every length, not just this one,
                # or the facts can't fix a point at any length.
                raise

            except ValueError:
                continue

            op = result["op"]
            width_given = result["width_given"]

            try:
                sigma = sigma_id_rel(
                    kit, device=device, gm_id=op["gm_id"],
                    W=op["W"], L=float(L),
                )

            except MissingQuantity as error:
                if not set(error.missing) <= _PELGROM_NAMES:
                    raise

                # The library's hint is to give them to DesignKit,
                # which the page cannot do.
                raise MissingQuantity(
                    error.quantity,
                    missing=error.missing,
                    table=error.table,
                    purpose=error.purpose,
                    hint=_PAGE_PELGROM_HINT,
                ) from error

            except ValueError:
                continue

            table.append({
                "L": float(L), "W": op["W"], "sigma_id_rel": sigma,
                "gm_gds": op["gm_gds"], "gm_id": op["gm_id"],
                "area": op["W"] * float(L),
            })

        if not table:
            raise ValueError(
                "These rows could not be solved at any characterised "
                "length."
            )

        chosen = next(
            (row for row in table if row["sigma_id_rel"] <= target), None
        )

        if chosen is None:
            best = min(table, key=lambda row: row["sigma_id_rel"])

            raise ValueError(
                f"No length reaches \u03c3(ID)/ID \u2264 "
                f"{target * 100:.4g} %. The best available is "
                f"{best['sigma_id_rel'] * 100:.4g} % at L = "
                f"{best['L'] * 1e6:.4f} \u00b5m. Loosen the budget, "
                f"raise ID, or lower gm/ID."
            )

        rows = [
            {
                "L": f"{row['L'] * 1e6:.4f}",
                "W": f"{row['W'] * 1e6:.3f}",
                "gm_id": f"{row['gm_id']:.3g}",
                "sigma": f"{row['sigma_id_rel'] * 100:.3f}",
                "gain": f"{row['gm_gds']:.0f}",
                "area": f"{row['area'] * 1e12:.2f}",
                # The length chosen, which the page marks in the table.
                "chosen": row is chosen,
            }
            for row in table
        ]

        # Bare column names left the reader guessing which width, and
        # what "gain" and "sigma" referred to.
        columns = [
            {"key": "L", "label": display_label("L"), "unit": "\u00b5m"},
            {
                "key": "W",
                "label": display_label("W"),
                "unit": "\u00b5m",
                "note": "drawn",
            },
            {"key": "gm_id", "label": display_label("gm_id"), "unit": "1/V"},
            {
                "key": "sigma",
                "label": display_label("sigma_id_rel"),
                "unit": "%",
            },
            {
                "key": "gain",
                "label": display_label("gm_gds"),
                "unit": "",
            },
            {
                "key": "area",
                "label": display_label("area"),
                "unit": "\u00b5m\u00b2",
                "note": "per device",
            },
        ]

        note = (
            "W and the gate follow from the rows at each length. "
            if width_given
            else
            f"No size was given, so W is the characterised "
            f"{lut.W * 1e6:.3g} \u00b5m at every length. "
        )

        for column in columns:
            column["help"] = ui_help.matching_row(column["key"])

        return {
            "headline": _explained(
                tabulate(
                    [
                        ("L", chosen["L"], ""),
                        ("W", chosen["W"], "drawn"),
                        ("gm_id", chosen["gm_id"], ""),
                        ("sigma_id_rel", chosen["sigma_id_rel"], ""),
                        ("area", chosen["area"], ""),
                    ]
                ),
                ui_help.matching_row,
            ),
            "table": rows,
            "columns": columns,
            "note": typeset(
                note + "Mismatch is the single-device \u03c3(I_D)/I_D, "
                "and a matched pair is \u221a2 worse."
            ),
        }

    def corners(self, payload):
        corner_set = self.session.corners()

        name = payload.get("block", "ota_5t")

        if name not in BLOCK_FORMS:
            raise ValueError(
                f"Unknown block '{name}'. Available: "
                f"{', '.join(BLOCK_ORDER)}."
            )

        values = _to_si(
            BLOCK_FORMS[name], payload.get("values", {}),
            corner_set.nominal_kit,
        )
        values = {
            key: value
            for key, value in values.items()
            if value is not None
        }

        _refuse_blanks(name, values)

        summary = worst_case(
            lambda kit: getattr(blocks_module, name)(kit, **values),
            corner_set,
        )

        envelope = _named_rows(name, summary["envelope"])

        def row_for(key):
            entry = envelope[key]
            spread = entry["spread_rel"]
            low = format_value(key, entry["min"])
            high = format_value(key, entry["max"])

            # When every corner gives the same value, as shown, naming
            # one of them as the lowest or the highest would suggest a
            # spread that isn't there. A corner that couldn't give the
            # row, or couldn't be biased at all, gave no value, so the
            # corners are named then.
            tied = (
                low == high
                and not entry.get("missing_corners")
                and not summary["failures"]
            )

            return {
                "key": key,
                "label": display_label(key),
                "min": low,
                "min_corner": "all" if tied else entry["min_corner"],
                "nominal": format_value(key, entry["nominal"]),
                "max": high,
                "max_corner": "all" if tied else entry["max_corner"],
                "spread": (
                    f"{spread * 100:.1f} %"
                    if np.isfinite(spread)
                    else "-"
                ),
                # The corners whose tables could not give it, so the
                # row is taken over the others only.
                "missing": entry.get("missing_corners", []),
                "help": ui_help.corner_row(name, key),
            }

        sections = [
            section(
                title,
                [row_for(key) for key in keys],
                collapsed=collapsed,
            )
            for title, keys, collapsed in classify(envelope)
        ]

        return {
            "topology": summary["topology"],
            "title": BLOCK_NAMES.get(name, name),
            "corners": list(summary["corners"]),
            "nominal": summary["nominal_corner"],
            "sections": sections,
            "failures": summary["failures"],
            "warnings": [_prose(text) for text in summary["warnings"]],
        }

    def plot(self, payload):
        import matplotlib

        matplotlib.use("Agg")

        kit = self.session.kit(payload.get("corner"))

        charts = payload.get("charts") or []

        if not charts:
            raise ValueError("Add a chart and put a quantity on it.")

        columns = int(payload.get("columns") or 1)

        # With nothing swept anywhere there is no curve to draw, but
        # there is an operating point, so we report it as the
        # calculator does.
        if not any(
            ":" in str(row.get("value") or "")
            for chart in charts
            for row in chart.get("rows") or []
        ):
            # The report shows everything the table has, so a trace
            # naming something it lacks would otherwise just not be
            # there. A trace is what was asked for, so a plain one and
            # an expression are refused alike, as on a swept chart.
            for chart in charts:
                traces = [
                    name for name in chart.get("quantities") or [] if name
                ]

                for _, one in _devices_for(kit, chart.get("device") or "nfet"):
                    _check_quantities(one, traces)

            return {
                "values": [
                    _calculation_report(
                        _calculate_cases(
                            kit, chart.get("device"), chart.get("rows")
                        ),
                        [
                            name[1:].strip()
                            for name in chart.get("quantities") or []
                            if plotting.is_expression(name)
                        ],
                    )
                    for chart in charts
                ],
            }

        specs = []
        notes = []
        contour = None

        # A chart with no trace yet (as + leaves a new chart) is left
        # out with a note, so the charts that have traces are still
        # drawn.
        left_out = []

        # Every chart carries its whole operating point, so one can
        # sweep V* while another sweeps the gate voltage.
        for number, chart in enumerate(charts, start=1):
            quantities = [
                name for name in (chart.get("quantities") or []) if name
            ]

            if not quantities:
                left_out.append(number)
                continue

            # A row may put on the x axis whatever the chart's own
            # devices carry, rather than what the NFET carries.
            tables = [
                one
                for _, one in _devices_for(kit, chart.get("device") or "nfet")
            ]

            slots = _slots_from_rows(chart.get("rows"), tables)
            plan = _plan_chart(kit, slots, chart.get("device"))

            for _, one in plan["devices"]:
                _check_quantities(one, quantities + [plan["x_quantity"]])

            notes.append(
                _width_note(
                    plan["devices"], quantities + [plan["x_quantity"]]
                )
                if plan["width_defaulted"]
                else None
            )

            if plan["contour"]:
                contour = (plan, quantities[0])
                continue

            specs.append({
                "quantities": quantities,
                "devices": plan["devices"],
                "x_quantity": plan["x_quantity"],
                "x_range": plan["x_range"],
                "sweep": plan["sweep"],
            })

        if not specs and contour is None:
            raise ValueError(
                f"Chart {left_out[0]} has no trace. Press Plot beside a "
                f"quantity, or type an expression."
            )

        if contour is not None:
            if len(charts) - len(left_out) != 1:
                raise ValueError(
                    "A gm/ID-by-length map is a figure of its own, so "
                    "draw it as the only chart."
                )

            plan, quantity = contour

            if len(plan["devices"]) > 1:
                raise ValueError(
                    "The gm/ID vs length map draws one surface, so it "
                    "needs a single device rather than both."
                )

            # The bare table has no drain current or width of its own
            # at a point, only the sized device has.
            device = plan["devices"][0][1]
            sizing = [
                name for name in (
                    plotting.expression_names(quantity)
                    if plotting.is_expression(quantity)
                    else [quantity]
                )
                if name in SIZING_QUANTITIES
            ]

            if sizing and not isinstance(device, SizedDevice):
                raise ValueError(
                    f"A map of {_spoken(sizing)} needs the device sized. "
                    f"Give ID or W a value, with the gm/ID and L ranges."
                )

            low_g, high_g = plan["ranges"]["gate"]
            low_l, high_l = plan["ranges"]["L"]

            fig, ax = plotting.plot_gmid_length_map(
                device,
                quantity,
                VDS=plan["held"]["VDS"],
                VSB=plan["held"]["VSB"],
                gm_id_min=low_g,
                gm_id_max=high_g,
                L_values=np.geomspace(low_l, high_l, 40),
            )

            # The contours are paths, and a map with no point solved
            # has none.
            if not any(
                len(path.vertices)
                for collection in ax.collections
                for path in collection.get_paths()
            ):
                notes[0] = (
                    "Nothing is drawn, as no point of this map gave a "
                    "value, which happens when the device does not reach "
                    "the gm/ID asked for at this bias, or when what is "
                    "mapped is not finite there."
                )

        else:
            # We leave out the markers at the characterised lengths, as
            # with 74 of them the dots bury the curve they were meant to
            # annotate.
            fig, axes = plotting.plot_panels(
                specs[0]["devices"],
                specs,
                columns=columns,
                show_grid_points=False,
            )

            # A chart whose every point failed would be an empty frame,
            # so it says why in place of its other note.
            for number, ax in enumerate(axes):
                if not _has_points(ax):
                    notes[number] = (
                        f"{f'Chart {number + 1}: ' if len(axes) > 1 else ''}"
                        f"Nothing is drawn, as no point of this chart "
                        f"gave a value, which happens when the device "
                        f"does not reach the gm/ID, V* or current density "
                        f"asked for at this bias, or when what is plotted "
                        f"is not finite there."
                    )

        # This is extracted before the PNG, as _figure_to_png closes
        # the figure.
        chart = _figure_to_chart(fig)

        # Panels come out in the order the charts went in, so each
        # chart's note lands beneath its own legend.
        if chart is not None:
            for panel, note in zip(chart["panels"], notes):
                panel["note"] = note

        empty = [
            f"Chart {number} has no trace, so it is left out. Press Plot "
            f"beside a quantity, or type an expression, to draw it."
            for number in left_out
        ]

        return {
            "png": _figure_to_png(fig),
            "chart": chart,
            "notes": [note for note in notes if note],
            "left_out": empty,
        }


# The names a browser on this machine reaches the server by.
LOCAL_NAMES = frozenset({"127.0.0.1", "localhost"})

# A request is a form's worth of numbers, so nothing legitimate comes
# near this.
MAX_REQUEST_BYTES = 1 << 20

NOT_LOCAL = (
    "moslut-ui answers only requests addressed to 127.0.0.1 or "
    "localhost, from its own page."
)


def _named_host(value, *, is_origin):
    """
    The host a Host header or an Origin names, or None if it names
    none (such as "null", which is what a sandboxed or file:// page
    sends, or anything malformed).
    """

    try:
        parts = urlsplit(value if is_origin else "//" + value)

        return parts.hostname

    except ValueError:
        return None


def _as_equations(value):
    """
    A reply with the LaTeX of each of its strings joined into equations
    (_joined_math), as much of the help is put together from pieces,
    such as "$g_{m}$" and "/$(2π C_{out})$", that read as one.
    """

    if isinstance(value, str):
        return _joined_math(value) if "$" in value else value

    if isinstance(value, dict):
        return {key: _as_equations(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [_as_equations(item) for item in value]

    return value


# The files the page loads besides itself, which are KaTeX (to set the
# equations) and the drawings of the devices and the blocks, all inside
# the package, so the page needs no internet.
STATIC = Path(__file__).resolve().parent / "static"

_STATIC_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
}


def _static_file(name):
    """
    The file of moslut/static that `name` names, or None for a name that
    is not one of them (one that climbs out of the folder, say).
    """

    found = (STATIC / name).resolve()

    if (
        STATIC not in found.parents
        or found.suffix not in _STATIC_TYPES
        or not found.is_file()
    ):
        return None

    return found


class Handler(BaseHTTPRequestHandler):
    server_version = "moslut"

    # Quieter than the default per-request logging.
    def log_message(self, fmt, *args):
        pass

    def _send(self, status, body, content_type):
        payload = body if isinstance(body, bytes) else body.encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()

        self.wfile.write(payload)

    def _send_error(self, status, message, field=None):
        body = {"error": message}

        if field:
            body["field"] = field

        self._send(status, json.dumps(body), "application/json")

    def _is_local(self):
        """
        Whether the request was addressed to this machine by a page of
        this server.

        Binding to the loopback interface keeps other machines out but
        not other web pages, as any site a browser on this machine has
        open can make that browser send requests here, and a site that
        points its own name at 127.0.0.1 (DNS rebinding) can read the
        answers as well. Both of these can be detected, as the browser
        states the name it used in Host, and the page a cross-site
        request came from in Origin, and neither is under the page's
        control.
        """

        host = self.headers.get("Host")

        if host is not None and (
            _named_host(host, is_origin=False) not in LOCAL_NAMES
        ):
            return False

        origin = self.headers.get("Origin")

        if origin is not None and (
            _named_host(origin, is_origin=True) not in LOCAL_NAMES
        ):
            return False

        return True

    def do_GET(self):
        if not self._is_local():
            self._send(403, NOT_LOCAL, "text/plain; charset=utf-8")
            return

        path = urlparse(self.path).path

        if path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
            return

        if path.startswith("/static/"):
            found = _static_file(path[len("/static/"):])

            if found is not None:
                self._send(200, found.read_bytes(), _STATIC_TYPES[found.suffix])
                return

        self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
        if not self._is_local():
            self._send_error(403, NOT_LOCAL)
            return

        path = urlparse(self.path).path

        if not path.startswith("/api/"):
            self._send(404, "not found", "text/plain; charset=utf-8")
            return

        action = path[len("/api/"):]

        api = self.server.api

        handler = getattr(api, action, None)

        if (
            handler is None
            or action.startswith("_")
            or not callable(handler)
        ):
            self._send_error(404, f"Unknown action '{action}'.")
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)

        except ValueError:
            length = -1

        # This is checked before anything is read, as a negative length
        # would have the read wait for the connection to close.
        if length < 0:
            self._send_error(400, "The Content-Length is not a number.")
            return

        if length > MAX_REQUEST_BYTES:
            self._send_error(
                413,
                f"The request is larger than {MAX_REQUEST_BYTES} bytes.",
            )
            return

        try:
            payload = json.loads(self.rfile.read(length)) if length else {}

            if not isinstance(payload, dict):
                raise ValueError("The request body must be a JSON object.")

            result = handler(payload)

            self._send(
                200,
                json.dumps(_as_equations(result), allow_nan=False, default=float),
                "application/json",
            )

        except ValueError as error:
            # The library raises ValueError for anything a designer can
            # actually fix (an unreachable gm/ID, or a bias outside the
            # characterised range), so we pass the message on verbatim,
            # with the field of a form it belongs to when it names one.
            self._send_error(400, str(error), getattr(error, "field", None))

        except Exception as error:  # noqa: BLE001
            # This is a fault in the program rather than in the
            # request, so the traceback goes to the terminal the server
            # was started from, where it can be read and reported, and
            # the page gets one line saying where to look.
            print(
                f"\nmoslut-ui: '{action}' failed:",
                file=sys.stderr,
            )
            traceback.print_exc()

            self._send_error(
                500,
                f"Internal error in moslut-ui, {type(error).__name__}: "
                f"{error}. "
                f"The traceback is in the terminal running moslut-ui.",
            )


def default_data_dir():
    """
    Where the databases are unless told otherwise.

    The data/ directory beside the package, resolved against this file
    rather than the working directory, so that `moslut-ui` finds the
    databases wherever it is started from.
    """

    return Path(__file__).resolve().parents[1] / "data"


class PortInUse(OSError):
    """The port the interface was asked to listen on is taken."""


def _listen(port):
    """
    The server, bound to `port` on 127.0.0.1 and listening, which raises
    OSError when the port is taken.

    http.server sets SO_REUSEADDR, which on Linux and macOS lets a new
    server take a port that the connections of an old one are still
    closing on, but on Windows lets a socket bind a port that another
    one is listening on. A second moslut ui on a port that is in use
    would then start without saying so, and which of the two answers a
    request would be left to chance, so on Windows we leave SO_REUSEADDR
    out, which is what makes the bind fail there on a port that is
    taken, as it does elsewhere. In addition, we ask for the port to
    ourselves with SO_EXCLUSIVEADDRUSE, so that another program can't
    take it from moslut ui afterwards by binding it with SO_REUSEADDR.
    """

    server = ThreadingHTTPServer(
        ("127.0.0.1", port), Handler, bind_and_activate=False
    )

    try:
        if os.name == "nt":
            server.allow_reuse_address = False

            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                server.socket.setsockopt(
                    socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1
                )

        server.server_bind()
        server.server_activate()

    except BaseException:
        server.server_close()
        raise

    return server


def serve(
    data_dir=None,
    port=8765,
    VDD=None,
    open_browser=True,
    *,
    technology=None,
    demo=False,
):
    """
    Start the interface and block until interrupted.

    With demo set we write a synthetic nfet and pfet pair to a
    temporary folder and serve those, so the interface can be tried
    before any table is built.
    """

    from .characterise import _catch_stop_signals

    # SIGTERM and SIGHUP (kill, or the terminal being closed) become
    # SystemExit while the server runs, as characterise does, so that
    # they close the server and remove the demo's folder as Ctrl+C does,
    # where they used to end Python with neither.
    handlers = _catch_stop_signals()

    try:
        if demo:
            import tempfile

            from .synthetic import write_demo

            # The folder is removed once the server stops, however it
            # stops, rather than left to the garbage collector.
            with tempfile.TemporaryDirectory(prefix="moslut-demo-") as scratch:
                write_demo(scratch)

                return _serve(
                    Path(scratch), port, VDD, open_browser,
                    technology=None, demo=True,
                )

        if data_dir is None:
            data_dir = default_data_dir()

        return _serve(
            data_dir, port, VDD, open_browser,
            technology=technology, demo=False,
        )

    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)


def _serve(data_dir, port, VDD, open_browser, *, technology, demo):
    """serve() once the folder of tables is known."""

    session = Session(data_dir, VDD=VDD, technology=technology, demo=demo)

    try:
        server = _listen(port)

    except OSError as error:
        taken = {errno.EADDRINUSE}

        # Windows refuses a port that it keeps for its own use, and may
        # refuse one that another program has to itself, with EACCES.
        if os.name == "nt":
            taken.add(errno.EACCES)

        if error.errno not in taken:
            raise

        raise PortInUse(
            f"Port {port} is already in use. If that is another "
            f"moslut-ui, it is at http://127.0.0.1:{port}/ and otherwise "
            f"a free port can be chosen with --port, for example "
            f"--port {port + 1}."
        ) from error

    server.api = Api(session)

    url = f"http://127.0.0.1:{port}/"

    print(f"moslut interface on {url}")
    print(f"  databases: {Path(data_dir).resolve()}")

    if demo:
        print("  synthetic demonstration devices, not a real process")

    try:
        technology, pairs, notes, VDD = session.tables()

        print(f"  technology: {technology}, VDD {VDD:g} V")
        print(f"  corners:   {', '.join(sorted(pairs))}")

        for note in notes:
            print(f"  note:      {note}")

    except ValueError as error:
        # No tables, or several technologies and none chosen.
        print(f"  corners:   {error}")

    # We flush this, as output that is not going to a terminal is
    # buffered and `moslut-ui > log &` would otherwise show no address
    # until it stops.
    print("  press Ctrl+C to stop", flush=True)

    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()

    except KeyboardInterrupt:
        print("\nstopped")

    finally:
        server.server_close()


def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Browser interface of MOSLUT.",
    )

    parser.add_argument(
        "--data",
        default=None,
        help=(
            "directory holding the tables, an nfet and a pfet per corner "
            "(default: data/ beside the package)"
        ),
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--vdd",
        type=float,
        default=None,
        help="the supply in V (default: the one the tables record)",
    )
    parser.add_argument(
        "--technology",
        default=None,
        help="which technology to use when the directory holds several",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help=(
            "serve a synthetic demonstration device, which needs no "
            "tables"
        ),
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="do not open a browser window automatically",
    )

    args = parser.parse_args(argv)

    try:
        serve(
            data_dir=args.data,
            port=args.port,
            VDD=args.vdd,
            open_browser=not args.no_browser,
            technology=args.technology,
            demo=args.demo,
        )

    except PortInUse as error:
        print(f"moslut-ui: {error}", file=sys.stderr)

        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
