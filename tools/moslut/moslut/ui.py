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
import base64
import io
import json
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import re

import numpy as np

from . import blocks as blocks_module
from . import compare as compare_module
from . import plotting
from .corners import CornerSet, worst_case
from .design import (
    DesignKit,
    cap,
    choose_length_for_matching,
    diode_bias,
    scale_to_width,
)
from .lut import MOSLUT
from .ui_page import PAGE


# ----------------------------------------------------------------------
# Form definitions
#
# The server owns these so the page can render every control without
# hard-coding the library's parameters in JavaScript.
# ----------------------------------------------------------------------

def _number(name, label, default, unit=None, step=None, hint=None):
    return {
        "name": name,
        "label": label,
        "type": "number",
        "default": default,
        "unit": unit,
        "step": step,
        "hint": hint,
    }


def _choice(name, label, options, default=None):
    return {
        "name": name,
        "label": label,
        "type": "choice",
        "options": options,
        "default": default if default is not None else options[0],
    }


DEVICE_FIELD = _choice("device", "Device", ["nfet", "pfet"])

BLOCK_FORMS = {
    "current_mirror": [
        DEVICE_FIELD,
        _number("ID_in", "Input current", 20.0, "uA"),
        _number("gm_id", "gm/ID", 10.0, "1/V"),
        _number("L", "Length", 1.0, "um"),
        _number("ratio", "Mirror ratio", 2.0),
        _number("VDS_out", "Output VDS", 1.2, "V",
                hint="blank uses the diode drop"),
        _number("VSB", "Body bias", 0.0, "V"),
    ],
    "diode_load": [
        _choice("device", "Device", ["pfet", "nfet"]),
        _number("ID", "Current", 50.0, "uA"),
        _number("gm_id", "gm/ID", 10.0, "1/V"),
        _number("L", "Length", 1.0, "um"),
    ],
    "common_source": [
        DEVICE_FIELD,
        _choice("load", "Load", ["current_source", "resistive", "diode"]),
        _number("ID", "Current", 50.0, "uA"),
        _number("gm_id", "gm/ID", 12.0, "1/V"),
        _number("L", "Length", 1.0, "um"),
        _number("CL", "Load capacitance", 1.0, "pF"),
        _number("V_out_dc", "Output DC", 1.65, "V"),
        _number("gm_id_load", "Load gm/ID", 10.0, "1/V"),
        _number("L_load", "Load length", 2.0, "um"),
        _number("VSB", "Body bias", 0.0, "V"),
    ],
    "source_follower": [
        DEVICE_FIELD,
        _number("ID", "Current", 50.0, "uA"),
        _number("gm_id", "gm/ID", 12.0, "1/V"),
        _number("L", "Length", 1.0, "um"),
        _number("VDS", "VDS", 1.5, "V"),
        _number("CL", "Load capacitance", 1.0, "pF"),
        _number("VSB", "Body bias", 0.4, "V"),
        _choice("bulk_to_source", "Bulk tied to source", ["no", "yes"]),
    ],
    "differential_pair": [
        DEVICE_FIELD,
        _number("ID_tail", "Tail current", 40.0, "uA"),
        _number("gm_id", "gm/ID", 15.0, "1/V"),
        _number("L", "Length", 1.0, "um"),
        _number("VDS", "VDS", 1.2, "V"),
    ],
    "cascode_stage": [
        DEVICE_FIELD,
        _number("ID", "Current", 20.0, "uA"),
        _number("gm_id_in", "Input gm/ID", 12.0, "1/V"),
        _number("L_in", "Input length", 1.0, "um"),
        _number("gm_id_cas", "Cascode gm/ID", 12.0, "1/V"),
        _number("L_cas", "Cascode length", 1.0, "um"),
        _number("VDS_in", "Input VDS", 0.4, "V"),
        _number("VDS_cas", "Cascode VDS", 1.0, "V"),
    ],
    "ota_5t": [
        _choice("input_device", "Input pair", ["nfet", "pfet"]),
        _number("ID_tail", "Tail current", 20.0, "uA"),
        _number("CL", "Load capacitance", 2.0, "pF"),
        _number("gm_id_in", "Input gm/ID", 15.0, "1/V"),
        _number("L_in", "Input length", 1.0, "um"),
        _number("gm_id_load", "Load gm/ID", 10.0, "1/V"),
        _number("L_load", "Load length", 1.0, "um"),
        _number("gm_id_tail", "Tail gm/ID", 10.0, "1/V"),
        _number("L_tail", "Tail length", 2.0, "um"),
        _number("V_tail", "Tail node", 0.30, "V"),
    ],
    "telescopic_ota": [
        _choice("input_device", "Input pair", ["nfet", "pfet"]),
        _number("ID_tail", "Tail current", 20.0, "uA"),
        _number("CL", "Load capacitance", 2.0, "pF"),
        _number("gm_id_in", "Input gm/ID", 15.0, "1/V"),
        _number("L_in", "Input length", 1.0, "um"),
        _number("gm_id_cas", "Cascode gm/ID", 12.0, "1/V"),
        _number("L_cas", "Cascode length", 1.0, "um"),
        _number("gm_id_load", "Load gm/ID", 10.0, "1/V"),
        _number("L_load", "Load length", 1.0, "um"),
        _number("gm_id_load_cas", "Load cascode gm/ID", 10.0, "1/V"),
        _number("L_load_cas", "Load cascode length", 1.0, "um"),
        _number("gm_id_tail", "Tail gm/ID", 10.0, "1/V"),
        _number("L_tail", "Tail length", 2.0, "um"),
        _number("V_tail", "Tail node", 0.30, "V"),
    ],
}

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

PLOT_KINDS = {
    "vs_gmid": "Quantity vs gm/ID",
    "vs_length": "Quantity vs length",
    "vs_vgs": "Quantity vs gate voltage",
    "body_bias": "Body-bias dependence",
    "gmid_length_map": "gm/ID vs length map",
    "device_comparison": "NFET vs PFET",
}


# ----------------------------------------------------------------------
# Session: the loaded databases
# ----------------------------------------------------------------------

class Session:
    """
    Holds the loaded databases. Loading is deferred and cached because
    a float32 pair is still well over 400 MB.
    """

    def __init__(self, data_dir, VDD=3.3):
        self.data_dir = Path(data_dir)
        self.VDD = float(VDD)

        self._lock = threading.Lock()
        self._corner_set = None

    # ------------------------------------------------------------------

    def available_corners(self):
        found = {}

        for path in sorted(self.data_dir.glob("gf180_*_3v3_*.npz")):
            stem = path.stem.split("_")

            if len(stem) < 4:
                continue

            device = stem[1]
            corner = "_".join(stem[3:])

            found.setdefault(corner, set()).add(device)

        return sorted(
            corner
            for corner, devices in found.items()
            if {"nfet", "pfet"} <= devices
        )

    def corners(self):
        with self._lock:
            if self._corner_set is None:
                names = self.available_corners()

                if not names:
                    raise ValueError(
                        f"No database pairs found in {self.data_dir}. "
                        f"Expected files named "
                        f"gf180_nfet_3v3_<corner>.npz and the matching "
                        f"pfet. Build them with "
                        f"scripts/characterize_nfet.py."
                    )

                self._corner_set = CornerSet.load(
                    self.data_dir,
                    VDD=self.VDD,
                    corners=names,
                )

            return self._corner_set

    def kit(self, corner=None):
        corners = self.corners()

        if corner in (None, "", "nominal"):
            return corners.nominal_kit

        return corners[corner]

    def lut(self, device, corner=None):
        return self.kit(corner).device(device)

    # ------------------------------------------------------------------

    def describe(self):
        corners = self.corners()
        kit = corners.nominal_kit

        panels = {}

        for name in ("nfet", "pfet"):
            lut = kit.device(name)

            panels[name] = {
                "model": lut.model,
                "technology": lut.technology,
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
                "quantities": list(lut.available_quantities),
                "extended": bool(lut.present_optional),
                "L_values": [float(v) for v in lut.L],
            }

        return {
            "data_dir": str(self.data_dir),
            "VDD": self.VDD,
            "corners": list(corners),
            "nominal": corners.nominal,
            "devices": panels,
            "blocks": BLOCK_ORDER,
            "block_forms": BLOCK_FORMS,
            "plot_kinds": PLOT_KINDS,
            "constants": {
                "avt_n": kit.avt_n,
                "avt_p": kit.avt_p,
                "abeta_n": kit.abeta_n,
                "abeta_p": kit.abeta_p,
                "mismatch_dl": kit.mismatch_dl,
                "mismatch_dw": kit.mismatch_dw,
            },
        }


# ----------------------------------------------------------------------
# Display labels
#
# Result keys are lowercase identifiers because that is what reads well
# in Python. On a page they should look like the symbols a designer
# writes: V_GS, g_m/I_D, C_gd, W_eff. These render as HTML, so the
# subscripts are real.
# ----------------------------------------------------------------------

# Symbols that may appear inside prose -- assumptions, warnings,
# notes -- and should be set with a real subscript there too. An
# explicit list rather than a pattern, because "use_valid" and
# "scale_to_width" also contain underscores and must be left alone.
_PROSE_SYMBOLS = (
    "ICMR_max", "ICMR_min", "GBW",
    "V_DS", "V_GS", "V_SB", "V_TH", "V_D", "V_G", "V_S", "V_B",
    "V_tail", "V_out", "V_in", "V_diff,lin", "V_dsat", "V_ov",
    "VSB_in", "VSB_cas", "VDS_in", "VDS_out",
    "C_out", "C_in", "C_gd", "C_gs", "C_gg", "C_db", "C_sb",
    "R_out", "G_m", "g_m", "g_ds", "g_mb", "r_o",
    "I_D", "I_out", "I_in", "I_tail", "f_3dB", "f_T", "A_mis",
    "W_eff", "L_eff", "A_VT", "PM_est", "SR",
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


def typeset(text):
    """
    Render the symbols in a sentence with real subscripts.

    Applied to assumptions, warnings and notes, which are written once
    in the library and read both in a terminal and on the page.
    """

    def replace(match):
        symbol = match.group(1)

        if "_" not in symbol:
            return symbol

        base, subscript = symbol.split("_", 1)

        return _sub(base, subscript)

    return _PROSE_PATTERN.sub(replace, text)


def _sub(base, subscript):
    return f"{base}<sub>{subscript}</sub>"


def _build_labels():
    labels = {
        # Bias and terminal voltages
        "VGS": _sub("V", "GS"),
        "VDS": _sub("V", "DS"),
        "VSB": _sub("V", "SB"),
        "V_gs": _sub("V", "GS"),
        "vth": _sub("V", "TH"),
        "vov": _sub("V", "ov"),
        "vstar": "V*",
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
        "id_w": f"{_sub('I', 'D')}/W",
        "gm_w": f"{_sub('g', 'm')}/W",
        "gds_w": f"{_sub('g', 'ds')}/W",
        "cgg_w": f"{_sub('C', 'gg')}/W",

        # Frequency and dynamics
        "ft": _sub("f", "T"),
        "ft_est": _sub("f", "T,est"),
        "ft_in": _sub("f", "T,in"),
        "GBW": "GBW",
        "f_3db": _sub("f", "3dB"),
        "f_p_mirror": _sub("f", "p,mirror"),
        "f_p2": _sub("f", "p2"),
        "SR": "SR",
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
        "W_offset": "&Delta;W",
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
        "sigma_vth_in": f"&sigma;({_sub('V', 'TH')}), in",
        "sigma_vth_out": f"&sigma;({_sub('V', 'TH')}), out",
        "sigma_id_rel": f"&sigma;({_sub('I', 'D')})/{_sub('I', 'D')}",
        "sigma_offset": _sub("&sigma;", "OS"),
        "vn_in": _sub("v", "n,in"),
        "vn_out": _sub("v", "n,out"),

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
        "cgg_tot": _sub("C", "gg"),
        "qinv": _sub("Q", "inv"),
        "gm_mismatch_rel": "Solver residual",
    }

    # The capacitance matrix and the terminal charges follow one rule
    # each, so they are generated rather than listed.
    for row in "gdsb":
        for column in "gdsb":
            labels[f"c{row}{column}"] = _sub("C", f"{row}{column}")

        labels[f"q{row}"] = _sub("Q", row.upper())

    for intrinsic in ("cgd", "cgs", "cdb", "csb"):
        labels[f"{intrinsic}_tot"] = _sub(
            "C", f"{intrinsic[1:]},total"
        )

    return labels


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
    "W_offset": "m",
    "L": "m", "L_in": "m", "L_load": "m", "L_tail": "m", "L_cas": "m",
    "ID": "A", "ID_in": "A", "ID_out": "A", "ID_tail": "A",
    "ID_branch": "A", "ID_out_ideal": "A", "id": "A", "isub": "A",
    "gm": "S", "gds": "S", "gmb": "S", "Gm": "S", "G_out": "S",
    "gm_out": "S", "gds_out": "S", "g_out": "S", "gm_in": "S",
    "gm_cas": "S", "gmb_cas": "S", "gds_in": "S", "gds_load": "S",
    "ro": "ohm", "Rout": "ohm", "r_out": "ohm", "R": "ohm",
    "ro_in": "ohm", "ro_cas": "ohm", "ro_out": "ohm",
    "R_up": "ohm", "R_down": "ohm",
    "C_out": "F", "C_in": "F", "CL": "F", "C_x": "F", "C_mirror": "F",
    "cgg": "F", "cgd": "F", "cgs": "F", "cgb": "F",
    "cdg": "F", "cdd": "F", "cds": "F", "cdb": "F",
    "csg": "F", "csd": "F", "css": "F", "csb": "F",
    "cbg": "F", "cbd": "F", "cbs": "F", "cbb": "F",
    "cgdo": "F", "cgso": "F", "capbd": "F", "capbs": "F",
    "cgd_tot": "F", "cgs_tot": "F", "cdb_tot": "F", "csb_tot": "F",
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
    "V_headroom_spare", "V_gs",
}

# Also volts, but small ones. A fixed four decimals renders a 2.2 mV
# offset as "0.0022 V"; these get an SI prefix instead.
_SMALL_VOLT_KEYS = {
    "sigma_offset", "sigma_vth_in", "sigma_vth_out", "bias_residual",
}

_RATIO_KEYS = {
    "mirror_error", "sigma_id_rel", "spread_rel", "body_effect_loss",
}

# Normalized quantities. These are stored per metre, which is never how
# a designer reads them, so each carries its own scale and label.
#
# 1 A/m is exactly 1 uA/um, which is why id_w scales by one.
_NORMALIZED = {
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

# Widths deserve more digits: drawn and effective differ by tens of
# nanometres on a device tens of microns wide, and rounding them to
# four figures makes the distinction invisible.
_WIDE_PRECISION = {
    "W", "W_eff", "W_char", "W_char_eff", "W_in", "W_out", "W_unit",
    "W_load", "W_tail", "W_cas", "W_in_eff", "W_out_eff", "W_offset",
}


def _engineering(value, unit, digits=4):
    """Format a number with an SI prefix."""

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
        if magnitude >= scale:
            return f"{value / scale:.{digits}g} {prefix}{unit}".strip()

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

    # Headline tables label keys like "W (drawn)" or "cgg (sized)";
    # the unit follows from the base name.
    base = key.split(" (")[0]

    if base in _VOLT_KEYS:
        return f"{value:.4f} V"

    if base in _SMALL_VOLT_KEYS:
        return _engineering(value, "V")

    if base in _NORMALIZED:
        scale, label = _NORMALIZED[base]

        return f"{value * scale:.5g} {label}".strip()

    if base in _RATIO_KEYS:
        return f"{value * 100:.3f} %"

    if base == "area":
        return f"{value * 1e12:.3f} \u00b5m\u00b2"

    if base == "PM_est":
        return f"{value:.1f} deg"

    # Slew rate is conventionally quoted per microsecond.
    if base == "SR":
        return f"{value / 1e6:.4g} V/\u00b5s"

    unit = _SI_UNITS.get(base)

    if unit == "m2":
        return f"{value * 1e12:.3f} \u00b5m\u00b2"

    if unit:
        return _engineering(
            value,
            unit,
            digits=6 if base in _WIDE_PRECISION else 4,
        )

    return f"{value:.5g}"


def tabulate(mapping, skip=(), annotate=None):
    """
    Turn a result into ordered rows for the page.

    `mapping` is either a dict, or a list of (key, value) or
    (key, value, annotation) tuples. The list form exists because a
    comparison table needs the same key twice, once per device.

    `annotate` maps a key to a short qualifier shown after the symbol.
    It carries the width distinction: a size() result mixes two, with
    ID, gm, gds and ro scaled to the sized device while the lower-case
    id, gmb and every capacitance are still at the characterization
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
# A flat dump of every quantity buries the handful a designer is
# actually reading. These helpers split a result into titled sections
# and push the bulk -- the full charge matrix, the terminal charges --
# behind a fold.
# ----------------------------------------------------------------------

# A block result is one flat namespace covering gain, frequency, bias,
# headroom, currents, capacitance, geometry and matching. Grouping it
# is what makes a forty-row OTA readout scannable. The order is the
# order a designer reads in: what the stage does, then how fast, then
# where it sits, then what it costs.
#
# Blocks and corner envelopes share this vocabulary, so one table
# serves both.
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


def at_width(sized, quantity):
    """
    A size() entry expressed at the sized width.

    The four quantities size() already rescaled are returned as they
    are; everything else is inherited at the characterization width
    and is scaled here.
    """

    if quantity in MOSLUT.SCALED_BY_SIZE:
        return sized[quantity]

    return scale_to_width(sized, quantity)


def physical_capacitance(sized, terminal):
    """
    Terminal capacitance at the sized width, overlap included.

    Prefers the database's own total when it has one, so the value is
    the physical capacitance rather than the intrinsic half.
    """

    total = f"{terminal}_tot"

    if total in sized:
        return scale_to_width(sized, total)

    return cap(sized, terminal)


# ----------------------------------------------------------------------
# Request handling
# ----------------------------------------------------------------------

def _to_si(fields, payload):
    """Convert a submitted form into SI keyword arguments."""

    values = {}

    for field in fields:
        name = field["name"]

        if name not in payload:
            continue

        raw = payload[name]

        if raw is None or raw == "":
            values[name] = None
            continue

        if field["type"] == "choice":
            if raw in ("yes", "no"):
                values[name] = raw == "yes"
            else:
                values[name] = raw

            continue

        number = float(raw)

        scale = UNIT_SCALE.get(field.get("unit"))

        values[name] = number * scale if scale else number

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


class Api:
    """The JSON actions the page can invoke."""

    def __init__(self, session):
        self.session = session

    # ------------------------------------------------------------------

    def state(self, payload):
        return self.session.describe()

    def operating_point(self, payload):
        lut = self.session.lut(
            payload.get("device", "nfet"),
            payload.get("corner"),
        )

        L = float(payload["L"]) * 1e-6
        VDS = float(payload["VDS"])
        VSB = float(payload.get("VSB") or 0.0)

        use_valid = bool(payload.get("use_valid"))

        if payload.get("mode") == "vgs":
            VGS = float(payload["VGS"])

            result = {
                quantity: lut.lookup(
                    quantity,
                    L=L,
                    VDS=VDS,
                    VGS=VGS,
                    VSB=VSB,
                )
                for quantity in lut.available_quantities
            }

            result = {"VGS": VGS, "L": L, "VDS": VDS, "VSB": VSB, **result}

        else:
            result = lut.lookup_by_gmid(
                float(payload["gm_id"]),
                L=L,
                VDS=VDS,
                VSB=VSB,
                use_valid=use_valid,
            )

        low, high = lut.gmid_range(
            L=L,
            VDS=VDS,
            VSB=VSB,
            use_valid=use_valid,
        )

        def rows_for(keys):
            return tabulate(
                [(key, result[key], "") for key in _present(result, keys)]
            )

        # No width has been chosen here, so the width-independent
        # quantities are the answer and the absolute ones are only
        # meaningful once a device is sized. The latter are folded away.
        sections = [
            section("Bias", rows_for(("L", "VGS", "VDS", "VSB"))),
            section(
                "Design ratios",
                rows_for(
                    ("gm_id", "gm_gds", "gds_id", "gmb_gm", "vstar")
                ),
                note="independent of width",
            ),
            section(
                "Per-width densities",
                rows_for(("id_w", "gm_w", "gds_w", "cgg_w")),
                note="independent of width",
            ),
            section(
                "Headroom",
                rows_for(("vth", "vov", "vdsat", "vdseff")),
            ),
            section("Speed", rows_for(("ft", "ft_est"))),
            section(
                f"Absolute values at W = {lut.W * 1e6:.3f} um",
                rows_for(
                    ("id", "gm", "gds", "gmb", "ro", "isub")
                    + tuple(
                        f"c{row}{column}"
                        for row in "gdsb"
                        for column in "gdsb"
                    )
                    + ("cgdo", "cgso", "capbd", "capbs")
                    + ("qg", "qd", "qs", "qb", "qinv")
                ),
                collapsed=True,
                note=(
                    "the characterized device, not a sized one -- use "
                    "Size a device for a real width"
                ),
            ),
        ]

        return {
            "sections": [s for s in sections if s["rows"]],
            "gmid_range": [low, high],
            "device": lut.model,
        }

    def size(self, payload):
        lut = self.session.lut(
            payload.get("device", "nfet"),
            payload.get("corner"),
        )

        sized = lut.size(
            ID=float(payload["ID"]) * 1e-6,
            gm_id=float(payload["gm_id"]),
            L=float(payload["L"]) * 1e-6,
            VDS=float(payload["VDS"]),
            VSB=float(payload.get("VSB") or 0.0),
            use_valid=bool(payload.get("use_valid")),
        )

        # Every number below is at the sized width. The quantities
        # size() inherits at the characterization width are scaled
        # here rather than reported raw, because a current of 1.87 uA
        # next to a request for 100 uA is not information.
        def scaled(quantity):
            return at_width(sized, quantity)

        geometry = [
            ("W", sized["W"], "drawn"),
            ("W_eff", sized["W_eff"], ""),
            ("W_offset", sized["W"] - sized["W_eff"], "drawn - effective"),
            ("L", sized["L"], ""),
            ("nf", sized.get("nf", 1.0), ""),
            ("area", sized["W"] * sized["L"], ""),
        ]

        bias = [
            (key, sized[key], "")
            for key in _present(sized, ("VGS", "VDS", "VSB"))
        ]

        operating = [
            ("ID", sized["ID"], ""),
            ("gm", sized["gm"], ""),
            ("gds", sized["gds"], ""),
            ("gmb", scaled("gmb"), ""),
            ("ro", sized["ro"], ""),
        ]

        ratios = [
            (key, sized[key], "")
            for key in _present(
                sized,
                ("gm_id", "gm_gds", "gds_id", "gmb_gm", "vstar", "id_w"),
            )
        ]

        headroom = [
            (key, sized[key], "")
            for key in _present(sized, ("vth", "vov", "vdsat", "vdseff"))
        ]

        capacitance = [
            (terminal, physical_capacitance(sized, terminal), "")
            for terminal in _present(
                sized, ("cgg", "cgs", "cgd", "cdb", "csb")
            )
        ]

        speed = [
            (key, sized[key], "")
            for key in _present(sized, ("ft", "ft_est"))
        ]

        # The folds are far from the note at the top, so each states
        # the width again. Everything here is scaled, not raw.
        at_this_width = (
            f"at the sized width, W_eff = "
            f"{sized['W_eff'] * 1e6:.3f} \u00b5m"
        )

        matrix = [
            (f"c{row}{column}", scaled(f"c{row}{column}"), "")
            for row in "gdsb"
            for column in "gdsb"
            if f"c{row}{column}" in sized
        ]

        extrinsic = [
            (key, scaled(key), "")
            for key in _present(
                sized, ("cgdo", "cgso", "capbd", "capbs")
            )
        ]

        charges = [
            (key, scaled(key), "")
            for key in _present(sized, ("qg", "qd", "qs", "qb", "qinv"))
        ]

        leakage = [
            (key, scaled(key), "")
            for key in _present(sized, ("isub",))
        ]

        sections = [
            section("Geometry", tabulate(geometry)),
            section("Bias", tabulate(bias)),
            section("Operating point", tabulate(operating)),
            section(
                "Design ratios",
                tabulate(ratios),
                note="independent of width",
            ),
            section("Headroom", tabulate(headroom)),
            section(
                "Capacitance",
                tabulate(capacitance),
                note=(
                    "physical values: intrinsic plus overlap or "
                    "junction"
                    if any(f"{t}_tot" in sized for t in ("cgd", "cgs"))
                    else "intrinsic only; this database has no overlap "
                    "terms"
                ),
            ),
            section("Speed", tabulate(speed)),
            section(
                "Intrinsic charge matrix",
                tabulate(matrix),
                collapsed=True,
                note=at_this_width,
            ),
        ]

        if extrinsic:
            sections.append(
                section(
                    "Overlap and junction",
                    tabulate(extrinsic),
                    collapsed=True,
                    note=at_this_width,
                )
            )

        sections.append(
            section(
                "Terminal charges",
                tabulate(charges),
                collapsed=True,
                note=at_this_width,
            )
        )

        if leakage:
            sections.append(
                section(
                    "Leakage",
                    tabulate(leakage),
                    collapsed=True,
                    note=at_this_width,
                )
            )

        return {
            "sections": [s for s in sections if s["rows"]],
            "note": typeset(
                f"Every value is at the sized width. The device was "
                f"characterized at {lut.W * 1e6:.3f} um and the "
                f"per-width quantities have been scaled by "
                f"{sized['W_eff'] / lut.W_eff:.4g}x."
            ),
        }

    def block(self, payload):
        name = payload.get("block", "ota_5t")

        if name not in BLOCK_FORMS:
            raise ValueError(
                f"Unknown block '{name}'. Available: "
                f"{', '.join(BLOCK_ORDER)}."
            )

        kit = self.session.kit(payload.get("corner"))

        values = _to_si(BLOCK_FORMS[name], payload.get("values", {}))

        # Drop blanks so the library's own defaults apply.
        values = {
            key: value
            for key, value in values.items()
            if value is not None
        }

        result = getattr(blocks_module, name)(kit, **values)

        roles = result.get("device_roles", {})

        devices = {
            instance: tabulate(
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
            )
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

        sections = [
            section(
                title,
                tabulate([(key, scalars[key], "") for key in keys]),
                collapsed=collapsed,
            )
            for title, keys, collapsed in classify(scalars)
        ]

        # Anything non-numeric the block reported, such as the load
        # type, would be dropped by the grouping otherwise.
        labels = {
            key: value
            for key, value in result.items()
            if isinstance(value, str) and key != "topology"
        }

        if labels:
            sections.insert(
                0,
                section("Configuration", tabulate(labels)),
            )

        return {
            "topology": result.get("topology", name),
            "sections": sections,
            "devices": devices,
            "device_labels": device_labels,
            "warnings": [
                typeset(text) for text in result.get("warnings", [])
            ],
            "assumptions": [
                typeset(text) for text in result.get("assumptions", [])
            ],
        }

    def compare(self, payload):
        kit = self.session.kit(payload.get("corner"))

        gm_id = float(payload["gm_id"])
        L = float(payload["L"]) * 1e-6
        VDS = float(payload["VDS"])

        comparison = compare_module.compare_at(
            kit,
            gm_id=gm_id,
            L=L,
            VDS=VDS,
        )

        def row_for(quantity):
            entry = comparison[quantity]

            return {
                "key": quantity,
                "label": display_label(quantity),
                "nfet": format_value(quantity, entry["nfet"]),
                "pfet": format_value(quantity, entry["pfet"]),
                "ratio": f"{entry['ratio']:.4f}",
            }

        rows = [
            row_for(quantity)
            for quantity in compare_module.DEFAULT_QUANTITIES
        ]

        # The same grouping the block and corner tables use, so the
        # eight quantities read as densities, gain and bias rather than
        # as an undifferentiated list.
        groups = [
            section(
                title,
                [row_for(key) for key in keys],
                collapsed=collapsed,
            )
            for title, keys, collapsed in classify(
                compare_module.DEFAULT_QUANTITIES
            )
        ]

        matched = compare_module.matched_current(
            kit,
            ID=float(payload.get("ID", 50.0)) * 1e-6,
            gm_id=gm_id,
            L=L,
            VDS=VDS,
        )

        summary = tabulate(
            [
                ("W", matched["nfet"]["W"], "NFET, drawn"),
                ("W", matched["pfet"]["W"], "PFET, drawn"),
                ("W_ratio", matched["W_ratio_eff"], "effective, P/N"),
                ("gm", matched["gm"], "identical by construction"),
                ("gain_ratio", matched["gain_ratio"], "P/N"),
                ("ft_ratio", matched["ft_ratio"], "P/N"),
            ]
        )

        return {
            "rows": rows,
            "groups": groups,
            "summary": summary,
        }

    def matching(self, payload):
        kit = self.session.kit(payload.get("corner"))

        chosen = choose_length_for_matching(
            kit,
            device=payload.get("device", "nfet"),
            ID=float(payload["ID"]) * 1e-6,
            gm_id=float(payload["gm_id"]),
            VDS=float(payload["VDS"]),
            sigma_id_rel_target=float(payload["target"]) / 100.0,
        )

        table = [
            {
                "L": f"{row['L'] * 1e6:.4f}",
                "W": f"{row['W'] * 1e6:.3f}",
                "sigma": f"{row['sigma_id_rel'] * 100:.3f}",
                "gain": f"{row['gm_gds']:.0f}",
                "area": f"{row['area'] * 1e12:.2f}",
            }
            for row in chosen["table"]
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

        return {
            "headline": tabulate(
                [
                    ("L", chosen["L"], ""),
                    ("W", chosen["W"], "drawn"),
                    ("sigma_id_rel", chosen["sigma_id_rel"], ""),
                    ("area", chosen["area"], ""),
                ]
            ),
            "table": table,
            "columns": columns,
            "note": typeset(
                f"Sized at the requested current and gm/ID, so W "
                f"follows from the table and the gate area depends on "
                f"L alone. Mismatch is the single-device \u03c3(I_D)/I_D; "
                f"a matched pair is \u221a2 worse."
            ),
        }

    def corners(self, payload):
        corner_set = self.session.corners()

        name = payload.get("block", "ota_5t")

        values = _to_si(BLOCK_FORMS[name], payload.get("values", {}))
        values = {
            key: value
            for key, value in values.items()
            if value is not None
        }

        summary = worst_case(
            lambda kit: getattr(blocks_module, name)(kit, **values),
            corner_set,
        )

        envelope = summary["envelope"]

        def row_for(key):
            entry = envelope[key]
            spread = entry["spread_rel"]

            return {
                "key": key,
                "label": display_label(key),
                "min": format_value(key, entry["min"]),
                "min_corner": entry["min_corner"],
                "nominal": format_value(key, entry["nominal"]),
                "max": format_value(key, entry["max"]),
                "max_corner": entry["max_corner"],
                "spread": (
                    f"{spread * 100:.1f} %"
                    if np.isfinite(spread)
                    else "-"
                ),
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
            "corners": list(summary["corners"]),
            "nominal": summary["nominal_corner"],
            "sections": sections,
            "failures": summary["failures"],
        }

    def plot(self, payload):
        import matplotlib

        matplotlib.use("Agg")

        kind = payload.get("kind", "vs_gmid")

        kit = self.session.kit(payload.get("corner"))
        device = payload.get("device", "nfet")
        lut = kit.device(device)

        quantity = payload.get("quantity", "gm_gds")

        VDS = float(payload.get("VDS", 1.2))
        VSB = float(payload.get("VSB") or 0.0)

        lengths = payload.get("L_values") or [0.28, 0.5, 1.0, 2.0]
        lengths = [float(value) * 1e-6 for value in lengths]

        if kind == "vs_gmid":
            fig, _ = plotting.plot_vs_gmid(
                lut, quantity, L_values=lengths, VDS=VDS, VSB=VSB
            )

        elif kind == "vs_vgs":
            fig, _ = plotting.plot_vs_vgs(
                lut, quantity, L_values=lengths, VDS=VDS, VSB=VSB
            )

        elif kind == "vs_length":
            fig, _ = plotting.plot_vs_length(
                lut,
                quantity,
                gm_id=float(payload.get("gm_id", 10.0)),
                VDS=VDS,
                VSB=VSB,
            )

        elif kind == "body_bias":
            fig, _ = plotting.plot_body_bias(
                lut,
                quantity,
                gm_id=float(payload.get("gm_id", 10.0)),
                L_values=lengths,
                VDS=VDS,
            )

        elif kind == "gmid_length_map":
            fig, _ = plotting.plot_gmid_length_map(
                lut, quantity, VDS=VDS, VSB=VSB
            )

        elif kind == "device_comparison":
            fig, _ = plotting.plot_device_comparison(
                kit,
                quantity,
                L=lengths[0],
                VDS=VDS,
                VSB=VSB,
                show_ratio=True,
            )

        else:
            raise ValueError(
                f"Unknown plot '{kind}'. Available: "
                f"{', '.join(PLOT_KINDS)}."
            )

        return {"png": _figure_to_png(fig)}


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

    def do_GET(self):
        path = urlparse(self.path).path

        if path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
            return

        self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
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
            self._send(
                404,
                json.dumps({"error": f"Unknown action '{action}'."}),
                "application/json",
            )
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)

            payload = (
                json.loads(self.rfile.read(length) or b"{}")
                if length
                else {}
            )

            result = handler(payload)

            self._send(
                200,
                json.dumps(result, allow_nan=False, default=float),
                "application/json",
            )

        except ValueError as error:
            # The library raises ValueError for anything a designer can
            # actually fix -- an unreachable gm/ID, a bias outside the
            # characterized range -- so surface the message verbatim.
            self._send(
                400,
                json.dumps({"error": str(error)}),
                "application/json",
            )

        except Exception as error:  # noqa: BLE001
            self._send(
                500,
                json.dumps(
                    {
                        "error": f"{type(error).__name__}: {error}",
                        "traceback": traceback.format_exc(),
                    }
                ),
                "application/json",
            )


def default_data_dir():
    """
    Where the databases are unless told otherwise.

    The package's own data/ directory, resolved against this file, so
    that `moslut-ui` finds them from any working directory -- the
    repository root included, where a bare "data" would not exist.
    """

    return Path(__file__).resolve().parents[1] / "data"


def serve(data_dir=None, port=8765, VDD=3.3, open_browser=True):
    """Start the interface and block until interrupted."""

    if data_dir is None:
        data_dir = default_data_dir()

    session = Session(data_dir, VDD=VDD)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.api = Api(session)

    url = f"http://127.0.0.1:{port}/"

    print(f"moslut interface on {url}")
    print(f"  databases: {Path(data_dir).resolve()}")

    try:
        found = session.available_corners()

        print(
            f"  corners:   {', '.join(found) if found else 'none found'}"
        )

    except Exception:  # noqa: BLE001
        pass

    print("  press Ctrl+C to stop")

    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()

    except KeyboardInterrupt:
        print("\nstopped")

    finally:
        server.server_close()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Browser interface for the MOS LUT toolkit.",
    )

    parser.add_argument(
        "--data",
        default=None,
        help=(
            "directory holding the gf180_*_3v3_<corner>.npz databases "
            "(default: the package's own data/ directory)"
        ),
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--vdd", type=float, default=3.3)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="do not open a browser window automatically",
    )

    args = parser.parse_args(argv)

    serve(
        data_dir=args.data,
        port=args.port,
        VDD=args.vdd,
        open_browser=not args.no_browser,
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
