"""
This module holds the tools behind "moslut pdk", which help us look at
the PDK profiles that ship with moslut, write one for another PDK and
check that a profile is right before we spend time characterising with
it:

    moslut pdk list                  the shipped profiles and their devices
    moslut pdk show PROFILE          the devices, grids, table sizes,
                                     corners and simulator setups
    moslut pdk probe PROFILE         a short ngspice run per device that
                                     checks the profile against the PDK
    moslut pdk template              a commented profile to fill in

The probe is what a user should run first with a new profile. For each
device it writes a small deck with the profile's library line and
instance line, runs one operating point at the shortest length and one
at the longest, and then checks what ngspice says against the profile:
that the library loads and has a section for every corner, that
ngspice prints none of the lines moslut characterise stops at, that the
device sits at the path the profile gives (which we find from
"listing e"), that the lengths and the width come out as asked (which
they don't when the scale is wrong or a length is outside the model
bins), and that every operating-point quantity the table format needs
can be read from the device. We test the last one with
"show <device> : <names>", as ngspice prints "?????????" for a name the
device doesn't have, while a name it doesn't know in a save list only
gives a column of zeros without any warning.

The checks work on the text that ngspice prints, so they are kept in
assess() apart from running ngspice, which is how the tests try them on
canned output.
"""

from __future__ import annotations

import math
import re
import string
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import pdk
from .characterise import find_ngspice, log_problems
from .ngspice_deck import check_root


__all__ = [
    "NEEDED",
    "OPTIONAL",
    "ProbeResult",
    "add_parser",
    "assess",
    "describe",
    "device_path",
    "list_profiles",
    "parse_listing",
    "parse_show",
    "probe",
    "probe_deck",
    "spice_number",
    "template",
]


# The operating-point names that a table needs from ngspice, which are
# the ones moslut.characterise reads. Without the first three there is
# no table at all, and each of the others gives one optional array.
NEEDED = ("id", "gm", "gds")

OPTIONAL = (
    "gmbs", "vth", "vgsteff", "vdsat", "vdseff", "isub",
    "cgg", "cgd", "cgs", "cgb", "cdg", "cdd", "cds", "cdb",
    "csg", "csd", "css", "csb", "cbg", "cbd", "cbs", "cbb",
    "cgdo", "cgso", "cgbo", "capbd", "capbs",
    "qg", "qd", "qs", "qb", "qinv",
    "weff", "leff", "nf",
)

# The drawn length and width as the model saw them, in metres.
_GEOMETRY = ("l", "w")

# This is how many grid arrays a table built by the ngspice deck holds,
# which we use to say how large a table is.
_TABLE_ARRAYS = 34

_MISSING = "?????????"


# ----------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------

_SUFFIXES = {
    "t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "mil": 25.4e-6,
    "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18,
}


def spice_number(text):
    """Read a SPICE number such as 1.0u or 2.8e-07, or None if it isn't one."""

    match = re.fullmatch(
        r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)([a-zA-Z]*)",
        text.strip(),
    )

    if not match:
        return None

    value = float(match.group(1))
    unit = match.group(2).lower()

    for suffix in ("meg", "mil", "t", "g", "k", "m", "u", "n", "p", "f", "a"):
        if unit.startswith(suffix):
            return value * _SUFFIXES[suffix]

    return value


def device_path(setup, device):
    """
    The name ngspice gives the device's operating point, which is the
    profile's "device" with {model} filled in, in lower case as ngspice
    writes it.
    """

    return setup.device_path(device)


def _deck_number(value):
    return f"{value:.10g}"


def _length(value):
    return f"{value * 1e6:.4g} um"


def _grid_text(values, unit):
    values = np.asarray(values)
    count = len(values)

    def show(value):
        return _length(value) if unit == "m" else f"{value:.4g} {unit}"

    if count == 1:
        return f"1 value, {show(values[0])}"

    text = f"{count} values from {show(values[0])} to {show(values[-1])}"

    steps = np.diff(values)

    if np.allclose(steps, steps[0], rtol=1e-6, atol=0):
        return f"{text}, step {show(steps[0])}"

    if np.all(values > 0):
        ratios = values[1:] / values[:-1]

        if np.allclose(ratios, ratios[0], rtol=1e-6, atol=0):
            return f"{text}, geometric (x{ratios[0]:.4g})"

    return text


def _megabytes(count):
    return f"{count / 1e6:,.0f} MB"


# ----------------------------------------------------------------------
# list and show
# ----------------------------------------------------------------------

def list_profiles():
    """The lines of "moslut pdk list"."""

    lines = []

    for name in pdk.shipped():
        profile = pdk.load(name)
        devices = ", ".join(
            f"{device.name} ({device.type})" for device in profile.devices.values()
        )

        lines.append(f"{name}  {profile.description}")
        lines.append(f"    devices      {devices}")
        lines.append(f"    simulators   {', '.join(profile.simulators) or 'none'}")

    if not lines:
        lines.append("No profiles ship with this moslut.")

    return lines


def describe(profile):
    """The lines of "moslut pdk show", for a loaded profile."""

    lines = [
        f"{profile.name}  {profile.description}".rstrip(),
        f"  file         {profile.path}",
        f"  sha256       {profile.sha256[:16]}",
        f"  PDK folder   {profile.pdk_root or 'from PDK_ROOT or --pdk-root'}",
        "",
        "Devices",
    ]

    for device in profile.devices.values():
        points = math.prod(device.shape)
        size = points * _TABLE_ARRAYS * 4

        lines += [
            f"  {device.name} ({device.type})",
            f"    vdd          {device.vdd:g} V",
            f"    W            {_length(device.W)}, nf = {device.nf}",
            f"    temperature  {device.temperature:g} C",
            f"    L            {_grid_text(device.L, 'm')}",
            f"    VSB          {_grid_text(device.VSB, 'V')}",
            f"    VDS          {_grid_text(device.VDS, 'V')}",
            f"    VGS          {_grid_text(device.VGS, 'V')}",
            f"    grid         {' x '.join(str(n) for n in device.shape)} = "
            f"{points:,} points per array",
            f"    table        about {_megabytes(size)} per corner "
            f"({_TABLE_ARRAYS} arrays in float32, before compression)",
            f"    corners      {', '.join(device.corners)}",
        ]

        if device.constants:
            constants = ", ".join(
                f"{key} = {value:g}" for key, value in device.constants.items()
            )
            lines.append(f"    mismatch     {constants}")

        else:
            lines.append("    mismatch     none given")

    for name, setup in profile.simulators.items():
        lines += ["", f"{name}"]

        for line in setup.library:
            lines.append(f"  library      {line}")

        corners = ", ".join(
            f"{corner} = {section}" for corner, section in setup.corners.items()
        )

        lines += [
            f"  corners      {corners}",
            f"  instance     {setup.instance}",
            f"  device       {setup.device}",
            f"  scale        {setup.scale:g}",
        ]

        for device in profile.devices.values():
            lines.append(
                f"  {device.name:<12} model {setup.model(device)}, "
                f"operating point at {device_path(setup, device)}"
            )

        if setup.options:
            lines.append(f"  options      {'; '.join(setup.options)}")

    return lines


# ----------------------------------------------------------------------
# template
# ----------------------------------------------------------------------

# The parts of the head that differ between the simulators, as moslut
# pdk probe runs ngspice and so refuses a profile with only [spectre].
_TEMPLATE_PARTS = {
    "ngspice": {
        "checks": """\
#     moslut pdk show mypdk.toml
#     moslut pdk probe mypdk.toml
#""",
        "root": """\
# the --pdk-root option. For ngspice, a relative path is taken from the
# folder of this file.""",
        "bins": """\
# every length in L, and the lengths should stay inside the bins too
# (moslut pdk probe checks both ends). Pelgrom constants can be given
# as avt (V m) and abeta (m), the single-device coefficients.""",
    },
    "spectre": {
        "checks": """\
#     moslut pdk show mypdk.toml
#
# while the device name is checked by run.sh on the first length it
# runs, as moslut pdk probe runs ngspice and needs an [ngspice] table
# (see docs/spectre.md).
#""",
        "root": """\
# the --pdk-root option. A relative path is taken from the folder of
# this file when Spectre runs on this machine, while a deck written for
# another machine keeps the path as it is written.""",
        "bins": """\
# every length in L, and the lengths should stay inside the bins too.
# Pelgrom constants can be given as avt (V m) and abeta (m), the
# single-device coefficients.""",
    },
}

_TEMPLATE_HEAD = string.Template('''\
# A moslut PDK profile. Fill in everything in <angle brackets>, save it
# as, for example, mypdk.toml and check it with
#
$checks
# All values are in SI units, so 0.5 um is written 0.5e-6. The voltages
# are magnitudes measured from the source, so for a PFET VGS is V_SG,
# VDS is V_SD and VSB is V_BS, and they are positive for both types.
# A grid is a list of values or a table with start, stop and either
# step or points (with spacing = "linear" or "geometric").

[pdk]
name = "<short name, which goes into the table file names>"
description = "<one line about the PDK>"
# The folder the PDK is installed in. Leave it out to use PDK_ROOT or
$root
# pdk_root = "/path/to/pdks"

[defaults]
temperature = 27.0
# The corners we characterise, by the names the tables will carry. The
# simulator table below maps each one to a section of the library.
corners = ["typical", "ff", "ss", "fs", "sf"]

# One table per device. W should sit well inside one model bin for
$bins

[devices.<nfet name>]
type = "nfet"
vdd = <supply in volts>
W = <width in metres>
nf = 1
L = { start = <shortest length in metres>, stop = <longest length in metres>, points = 40, spacing = "geometric" }
VGS = { start = 0.0, stop = <supply in volts>, step = 0.01 }
VDS = { start = 0.05, stop = <supply in volts>, step = 0.05 }
VSB = { start = 0.0, stop = <largest body bias in volts>, step = 0.2 }

[devices.<pfet name>]
type = "pfet"
vdd = <supply in volts>
W = <width in metres>
nf = 1
L = { start = <shortest length in metres>, stop = <longest length in metres>, points = 40, spacing = "geometric" }
VGS = { start = 0.0, stop = <supply in volts>, step = 0.01 }
VDS = { start = 0.05, stop = <supply in volts>, step = 0.05 }
VSB = { start = 0.0, stop = <largest body bias in volts>, step = 0.2 }
''')

_TEMPLATE_NGSPICE = '''
# How ngspice simulates these devices.
#
# library   The line or lines that load the models, as a schematic of
#           this PDK would have them. {pdk_root} is the PDK folder and
#           {section} the library section of the corner being run.
# corners   Each corner above, and the section of the library that
#           simulates it.
# instance  The line that places one device between the nodes d, g, s
#           and b. Copy it from the "format" of the PDK's Xschem symbol
#           and put {model}, {L}, {W} and {nf} where the symbol has
#           @model, @L, @W and @nf, keeping the areas and perimeters.
# device    The name ngspice gives the device's operating point. For a
#           device inside the subcircuit XM1 it is m.xm1.<the element
#           inside it>, such as m.xm1.m0, and {model} stands for the
#           model name. moslut pdk probe says which name is right.
# scale     1e-6 when the library sets ".option scale=1.0u", so that
#           the instance line writes micrometres, and 1 otherwise.
# models    The model name of each device, when it isn't the device's
#           own name.
#
# For a PDK of plain .model cards rather than subcircuits, the instance
# line is "M1 d g s b {model} L={L} W={W}" and the device is "m1", with
# nf={nf} only when the model takes it (BSIM3 doesn't).

[ngspice]
library = '.lib "{pdk_root}/<path of the model library inside the PDK folder>" {section}'
corners = { typical = "<section for typical>", ff = "ff", ss = "ss", fs = "fs", sf = "sf" }
instance = "XM1 d g s b {model} L={L} W={W} nf={nf}"
device = "m.xm1.m0"
scale = 1
# models = { <nfet name> = "<model name>", <pfet name> = "<model name>" }
'''

_TEMPLATE_SPECTRE = '''
# How Spectre simulates these devices.
#
# library   The include line or lines that load the models, as the
#           PDK's documentation gives them. {pdk_root} is the PDK folder
#           and {section} the section of the corner being run.
# corners   Each corner above, and the section that simulates it.
# instance  The line that places one device between the nodes d, g, s
#           and b, with {model}, {L}, {W} and {nf} where the values go.
# device    The instance name Spectre gives the device's operating
#           point. For a device wrapped in a subcircuit it is the
#           instance and the element inside it, such as M1.m0, unless
#           the subcircuit is an inline one (as the *_mac models of some
#           PDKs are), where the device takes the instance's own name,
#           M1. run.sh checks it on the first length it runs.
# scale     1e-6 when the PDK sets "options scale=1u", so that the
#           instance line writes micrometres, and 1 otherwise.
# models    The model name of each device, when it isn't the device's
#           own name.

[spectre]
library = ['include "{pdk_root}/<path of the model file inside the PDK folder>" section={section}']
corners = { typical = "<section for typical>", ff = "ff", ss = "ss", fs = "fs", sf = "sf" }
instance = "M1 (d g s b) {model} l={L} w={W} nf={nf}"
device = "M1"
scale = 1
# models = { <nfet name> = "<model name>", <pfet name> = "<model name>" }
'''


def template(simulator="ngspice"):
    """A commented starter profile for a new PDK, for `simulator`."""

    if simulator not in pdk.SIMULATORS:
        raise ValueError(
            f"There is no template for {simulator}. There are: "
            f"{', '.join(pdk.SIMULATORS)}."
        )

    body = _TEMPLATE_NGSPICE if simulator == "ngspice" else _TEMPLATE_SPECTRE

    return _TEMPLATE_HEAD.substitute(_TEMPLATE_PARTS[simulator]) + body


# ----------------------------------------------------------------------
# probe: the deck
# ----------------------------------------------------------------------

_MARK = "moslut-probe"


def _names_to_show():
    return NEEDED + OPTIONAL + _GEOMETRY


def probe_deck(profile, device, corner, pdk_root, path=None):
    """
    The ngspice deck of the probe, for `device` at `corner`, with the
    device's operating point read at `path` (the profile's by default).
    """

    device = device if isinstance(device, pdk.Device) else profile.device(device)
    setup = profile.simulator("ngspice")
    path = path or device_path(setup, device)

    # We bias the device in saturation, at 60 % of vdd on the gate and
    # half of it on the drain, with the source and the body at ground.
    # A PFET gets the same magnitudes below its source.
    sign = -1.0 if device.type == "pfet" else 1.0
    vgs = sign * 0.6 * device.vdd
    vds = sign * 0.5 * device.vdd

    instance = (
        setup.instance.replace("{model}", setup.model(device))
        .replace("{L}", "L_val")
        .replace("{W}", _deck_number(setup.length(device.W)))
        .replace("{nf}", str(device.nf))
    )

    shortest = _deck_number(setup.length(device.L[0]))
    longest = _deck_number(setup.length(device.L[-1]))

    lines = [
        f"* moslut pdk probe: {profile.name} {device.name} at {corner}",
        instance,
        f"VG g 0 {_deck_number(vgs)}",
        f"VD d 0 {_deck_number(vds)}",
        "VS s 0 0",
        "VB b 0 0",
        f".param L_val={shortest}",
        *setup.options,
        *setup.library_lines(corner, pdk_root),
        f".temp {_deck_number(device.temperature)}",
        "",
        ".control",
        "set num_threads=1",
        f"echo {_MARK}-listing",
        "listing e",
        "op",
        f"echo {_MARK}-shortest",
    ]

    names = _names_to_show()

    # We ask for a few names at a time, which keeps each line short.
    for start in range(0, len(names), 8):
        lines.append(f"show {path} : {' '.join(names[start:start + 8])}")

    lines += [
        f"alterparam L_val = {longest}",
        "reset",
        "op",
        f"echo {_MARK}-longest",
        f"show {path} : l w id",
        f"echo {_MARK}-end",
        ".endc",
        "",
        ".end",
        "",
    ]

    return "\n".join(lines)


# ----------------------------------------------------------------------
# probe: reading what ngspice prints
# ----------------------------------------------------------------------

def _sections(text):
    """Split the output at our echo marks, into {mark: text}."""

    parts = {}
    current = "start"
    parts[current] = []

    for line in text.splitlines():
        stripped = line.strip()

        if stripped.startswith(f"{_MARK}-"):
            current = stripped[len(_MARK) + 1:]
            parts[current] = []
            continue

        parts[current].append(line)

    return {key: "\n".join(value) for key, value in parts.items()}


def parse_listing(text):
    """
    The elements and the scale option in the output of "listing e", as
    ([(name, tokens), ...], scale or None). We keep only the lines that
    start with "NNN : ", as the long model lines of some PDKs carry on
    over lines without it.
    """

    elements = []
    scale = None

    for line in text.splitlines():
        match = re.match(r"^\s*\d+\s*:\s+(\S+)(.*)$", line)

        if not match:
            continue

        name = match.group(1)
        rest = match.group(2)

        if name.lower().startswith(".option"):
            found = re.search(r"\bscale\s*=\s*(\S+)", rest, re.IGNORECASE)

            if found:
                scale = spice_number(found.group(1))

            continue

        if name.startswith("."):
            continue

        elements.append((name.lower(), rest.split()))

    return elements, scale


def parse_show(text):
    """
    The values in the output of "show <device> : names", as {name:
    value}, where a name the device doesn't have is None.
    """

    values = {}

    for line in text.splitlines():
        match = re.match(r"^\s*(\S+)\s+(\S+)\s*$", line)

        if not match:
            continue

        name, value = match.group(1).lower(), match.group(2)

        if value == _MISSING:
            values[name] = None
            continue

        number = spice_number(value)

        if number is not None:
            values[name] = number

    return values


def _transistors(elements):
    """The elements that are transistors (M, or N for an OSDI model)."""

    return [(name, tokens) for name, tokens in elements if name[0] in "mn"]


@dataclass
class ProbeResult:
    """What the probe found for one device."""

    profile: str
    device: str
    corner: str
    checks: list = field(default_factory=list)
    seconds: float = 0.0
    found_path: str | None = None

    def add(self, status, message):
        self.checks.append((status, message))

    @property
    def ok(self):
        return all(status != "problem" for status, _ in self.checks)

    def lines(self):
        head = f"{self.profile} {self.device} (ngspice, corner {self.corner})"

        if self.seconds:
            head += f", {self.seconds:.{1 if self.seconds >= 1 else 2}f} s"

        return [head] + [f"  {status:<8} {message}" for status, message in self.checks]


def _library_files(lines):
    """The (file, section) pairs that the library lines load."""

    files = []

    for line in lines:
        match = re.match(
            r"""^\s*\.(lib|include|inc)\s+(?:"([^"]+)"|'([^']+)'|(\S+))\s*(\S+)?""",
            line,
            re.IGNORECASE,
        )

        if match:
            path = match.group(2) or match.group(3) or match.group(4)
            section = match.group(5) if match.group(1).lower() == "lib" else None
            files.append((Path(path), section))

    return files


def _library_sections(path):
    """The section names that a library file defines."""

    sections = set()

    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            match = re.match(r"^\s*\.lib\s+(\S+)\s*$", line, re.IGNORECASE)

            if match:
                sections.add(match.group(1).strip("'\""))

    return sections


def check_library(profile, device, pdk_root, result):
    """
    Check that the library files exist and define a section for each of
    the device's corners, which we can do without ngspice. It returns
    False when a file or a section is missing, as ngspice would then
    only fail.
    """

    setup = profile.simulator("ngspice")
    usable = True

    for corner in device.corners:
        if corner not in setup.corners:
            result.add(
                "problem",
                f"the corner {corner} has no library section in [ngspice] "
                f"corners",
            )
            usable = False

    if not usable:
        return False

    first = device.corners[0]
    lines = setup.library_lines(first, pdk_root)

    for path, section in _library_files(lines):
        if not path.is_file():
            result.add(
                "problem",
                f"the library file {path} doesn't exist, so either the PDK "
                f"folder ({pdk_root}) or the library line is wrong",
            )
            usable = False
            continue

        if section is None:
            continue

        # The section in this line belongs to the first corner, and a
        # line that names a section of its own is the same for every
        # corner, so we only check the corners' sections in a file
        # whose section changes with the corner.
        if section != setup.section(first):
            continue

        sections = _library_sections(path)
        wanted = [setup.section(corner) for corner in device.corners]
        missing = [name for name in wanted if name not in sections]

        if missing:
            result.add(
                "problem",
                f"{path.name} has no section {', '.join(missing)}, which "
                f"[ngspice] corners asks for",
            )
            usable = False

        else:
            result.add(
                "ok",
                f"{path.name} has the sections {', '.join(wanted)} for the "
                f"corners {', '.join(device.corners)}",
            )

    return usable


def _errors(text):
    """
    The lines of ngspice's output that say why the netlist didn't load,
    with the netlist line that follows "Error on line", which is where
    ngspice names the line it couldn't read.
    """

    keep = ("error", "could not", "cannot", "not found", "no such", "unknown")
    lines = text.splitlines()

    # ngspice writes the netlist line out with every parameter, so we
    # keep only the start of it.
    def short(line):
        line = " ".join(line.split())

        return line if len(line) <= 100 else line[:96] + " ..."

    return [
        short(line)
        for index, line in enumerate(lines)
        if any(word in line.lower() for word in keep)
        or (index and lines[index - 1].lstrip().startswith("Error on line"))
    ]


def assess(profile, device, stdout, stderr, returncode, result=None, corner=None):
    """
    Check the output of the probe deck for `device` against the profile,
    and add what we find to `result`, which is returned.
    """

    device = device if isinstance(device, pdk.Device) else profile.device(device)
    setup = profile.simulator("ngspice")
    corner = corner or device.corners[0]
    result = result or ProbeResult(profile.name, device.name, corner)
    expected = device_path(setup, device)

    sections = _sections(stdout)
    errors = _errors(stderr) + _errors(sections.get("start", ""))

    if "listing" not in sections:
        # ngspice reads the library and the instance line together, so
        # either may be what stopped it.
        result.add(
            "problem",
            f"the netlist doesn't load (ngspice exit status {returncode})",
        )

        for line in errors[:8]:
            result.add("", line)

        if any("valid modelname" in line for line in errors):
            result.add(
                "",
                f"no model bin takes L = {_length(device.L[0])} and W = "
                f"{_length(device.W)}, so either these are outside the bins or "
                f"the scale is wrong (it is 1e-6 when the library sets "
                f".option scale=1.0u, else 1)",
            )

        if any("unknown subckt" in line.lower() for line in errors):
            result.add(
                "",
                "the instance line places a subcircuit that the library "
                "doesn't define, and for a PDK of plain .model cards it is "
                "\"M1 d g s b {model} L={L} W={W}\" with the device \"m1\"",
            )

        if any("unknown parameter" in line.lower() for line in errors):
            result.add(
                "",
                "the instance line gives a parameter that the model doesn't "
                "take, such as nf for a BSIM3 model",
            )

        return result

    result.add("ok", "the library loads")

    # moslut characterise refuses a run whose output has any of these
    # lines, so we report them here too, from what ngspice printed
    # while it loaded the deck.
    problems = log_problems(stderr + "\n" + sections.get("start", ""))

    if problems:
        result.add(
            "problem",
            "ngspice says that something went wrong, which moslut "
            "characterise would stop at",
        )

        for line in problems:
            result.add("", line)

    elements, scale = parse_listing(sections["listing"])
    transistors = _transistors(elements)
    names = [name for name, _ in transistors]
    shown = parse_show(sections.get("shortest", ""))

    # ngspice may cut a long listing short, so a device that answers to
    # "show" at the profile's path is there even when the listing
    # doesn't have it.
    answers = shown.get("id") is not None

    if expected in names or answers:
        result.add("ok", f"the device is at {expected}, as the profile says")

    elif len(transistors) == 1:
        found, tokens = transistors[0]
        result.found_path = found
        model = tokens[4] if len(tokens) > 4 else "?"
        result.add(
            "problem",
            f"the device is at {found} (model {model}), not at {expected}, "
            f"so the profile's [ngspice] device should be \"{found}\"",
        )

    else:
        result.add(
            "problem",
            f"there is no device {expected}, and the circuit has "
            f"{', '.join(names) or 'no transistor'}",
        )

    # The scale the library sets, against the profile's.
    library_scale = 1.0 if scale is None else scale

    if math.isclose(library_scale, setup.scale, rel_tol=1e-9):
        where = (
            "which the library sets with .option scale" if scale is not None
            else "as the library sets no scale"
        )
        result.add("ok", f"the scale is {setup.scale:g}, {where}")

    else:
        result.add(
            "problem",
            f"the library sets scale = {library_scale:g}, so the profile's "
            f"[ngspice] scale should be {library_scale:g}, not {setup.scale:g}",
        )

    if not shown:
        if expected in names:
            result.add("problem", "ngspice printed no operating point")

        return result

    # The drawn length and width come back in metres after scaling, so
    # they match the profile only when the scale is right.
    for name, wanted in (("l", device.L[0]), ("w", device.W)):
        value = shown.get(name)

        if value is None or not math.isclose(value, wanted, rel_tol=1e-6):
            given = "no value" if value is None else f"{value:g} m"
            result.add(
                "problem",
                f"ngspice gives {name} = {given} where the profile asks for "
                f"{wanted:g} m, so the scale or the instance line is wrong",
            )

    longest = parse_show(sections.get("longest", "")).get("l")

    if longest is not None and math.isclose(longest, device.L[-1], rel_tol=1e-6):
        result.add(
            "ok",
            f"L = {_length(device.L[0])} and {_length(device.L[-1])} at "
            f"W = {_length(device.W)} come out as asked, so the grid is "
            f"inside the model bins",
        )

    else:
        given = "no length" if longest is None else f"l = {longest:g} m"
        result.add(
            "problem",
            f"the longest length, {_length(device.L[-1])}, didn't simulate "
            f"(ngspice gives {given}), so it is likely outside the model bins",
        )

    missing_needed = [name for name in NEEDED if shown.get(name) is None]
    missing_optional = [name for name in OPTIONAL if shown.get(name) is None]

    if missing_needed:
        result.add(
            "problem",
            f"the device has no {', '.join(missing_needed)}, which every "
            f"table needs",
        )

    if missing_optional:
        result.add(
            "note",
            f"the device has no {', '.join(missing_optional)}, so the "
            f"tables won't carry these",
        )

    if not missing_needed and not missing_optional:
        result.add(
            "ok",
            f"all {len(NEEDED) + len(OPTIONAL)} operating-point names the "
            f"table uses exist",
        )

    zeros = [
        name for name in NEEDED + OPTIONAL
        if shown.get(name) is not None and shown[name] == 0.0
    ]

    if zeros:
        result.add(
            "note",
            f"{', '.join(zeros)} {'is' if len(zeros) == 1 else 'are'} exactly 0 "
            f"at this bias, which the model may give everywhere",
        )

    if shown.get("id") is not None and shown.get("gm") is not None:
        status = "ok" if shown["id"] > 0 and shown["gm"] > 0 else "problem"
        result.add(
            status,
            f"at VGS = {0.6 * device.vdd:g} V, VDS = {0.5 * device.vdd:g} V "
            f"and L = {_length(device.L[0])}, id = {shown['id']:.4g} A and "
            f"gm = {shown['gm']:.4g} S",
        )

    return result


# ----------------------------------------------------------------------
# probe: running ngspice
# ----------------------------------------------------------------------

def _run(ngspice, deck_text, folder, timeout, name="probe"):
    deck = folder / f"{name}.spice"
    deck.write_text(deck_text, encoding="utf-8")

    started = time.perf_counter()

    completed = subprocess.run(
        [ngspice, "-b", deck.name],
        cwd=folder,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )

    seconds = time.perf_counter() - started

    (folder / f"{name}.log").write_text(
        completed.stdout + completed.stderr, encoding="utf-8"
    )

    return completed, seconds


def probe(profile, device=None, *, pdk_root=None, corner=None,
          ngspice=None, timeout=600, keep=None):
    """
    Probe the ngspice setup of `profile` for `device` (or every device),
    and return a list of ProbeResult, one per device. `keep` is a folder
    to leave the decks and logs in. ngspice is found as moslut
    characterise finds it, from `ngspice`, else $MOSLUT_NGSPICE, else
    PATH.
    """

    profile = profile if isinstance(profile, pdk.Profile) else pdk.load(profile)
    # This refuses a profile without an ngspice setup before anything runs.
    profile.simulator("ngspice")
    root = profile.local_root(pdk_root)
    check_root(root)

    executable = find_ngspice(ngspice)

    names = [device] if device else list(profile.devices)
    results = []

    for name in names:
        dev = profile.device(name)
        chosen = corner or dev.corners[0]
        result = ProbeResult(profile.name, dev.name, chosen)

        if not check_library(profile, dev, root, result):
            results.append(result)
            continue

        with tempfile.TemporaryDirectory(prefix="moslut-probe-") as scratch:
            folder = Path(keep) / f"{profile.name}_{dev.name}" if keep else Path(scratch)
            folder.mkdir(parents=True, exist_ok=True)

            deck = probe_deck(profile, dev, chosen, root)
            completed, seconds = _run(executable, deck, folder, timeout)
            result.seconds = seconds

            assess(
                profile, dev, completed.stdout, completed.stderr,
                completed.returncode, result, chosen,
            )

            # When the device is somewhere else, we run again at the
            # path ngspice gave it, so the user learns about its names
            # too before changing the profile. The deck and the log of
            # the retry are kept beside the first ones.
            if result.found_path:
                retry = ProbeResult(profile.name, dev.name, chosen)
                deck = probe_deck(profile, dev, chosen, root, path=result.found_path)
                completed, seconds = _run(
                    executable, deck, folder, timeout, name="probe-retry"
                )
                result.seconds += seconds

                assess(
                    profile, dev, completed.stdout, completed.stderr,
                    completed.returncode, retry, chosen,
                )

                result.add("", f"with the device read at {result.found_path}:")
                result.checks += [
                    check for check in retry.checks
                    if check not in result.checks and "is at" not in check[1]
                ]

        results.append(result)

    return results


# ----------------------------------------------------------------------
# The command
# ----------------------------------------------------------------------

def _list(args):
    print("\n".join(list_profiles()))

    return 0


def _show(args):
    print("\n".join(describe(pdk.load(args.profile))))

    return 0


def _template(args):
    print(template(args.simulator), end="")

    return 0


def _probe(args):
    results = probe(
        args.profile,
        args.device,
        pdk_root=args.pdk_root,
        corner=args.corner,
        ngspice=args.ngspice,
        keep=args.keep,
    )

    for index, result in enumerate(results):
        if index:
            print()

        print("\n".join(result.lines()))

    problems = [result for result in results if not result.ok]

    print()

    if problems:
        print(
            f"The probe found a problem with "
            f"{', '.join(result.device for result in problems)}, and "
            f"docs/ngspice.md, section 7, says what to do about each."
        )

        return 1

    print("The ngspice setup of the profile works.")

    return 0


def run(args):
    """Run "moslut pdk" and return its exit status."""

    if args.action is None:
        args.pdk_parser.print_help()

        return 0

    try:
        return args.action(args)

    except (
        ValueError, RuntimeError, FileNotFoundError, subprocess.TimeoutExpired,
    ) as error:
        print(f"moslut pdk: {error}", file=sys.stderr)

        return 1


def add_parser(commands):
    """Add "pdk" to the subcommands of the moslut command."""

    parser = commands.add_parser(
        "pdk",
        help="list, show, check and start PDK profiles",
        description=(
            "Look at the PDK profiles that ship with moslut, check a "
            "profile against its PDK with a short ngspice run, or print "
            "a starter profile for another PDK."
        ),
    )
    parser.set_defaults(run=run, action=None, pdk_parser=parser)

    actions = parser.add_subparsers(metavar="action")

    listing = actions.add_parser("list", help="the profiles that ship with moslut")
    listing.set_defaults(action=_list)

    show = actions.add_parser(
        "show",
        help="the devices, grids, corners and simulators of a profile",
    )
    show.add_argument("profile", metavar="PROFILE", help="a shipped name or a TOML file")
    show.set_defaults(action=_show)

    check = actions.add_parser(
        "probe",
        help="check a profile's ngspice setup against the PDK",
        description=(
            "Run one short ngspice simulation per device and check the "
            "profile against what ngspice reports. The exit status is 1 "
            "when the profile needs changing."
        ),
    )
    check.add_argument("profile", metavar="PROFILE", help="a shipped name or a TOML file")
    check.add_argument("--device", metavar="NAME", help="probe only this device")
    check.add_argument("--corner", metavar="NAME", help="the corner to load (default: the first)")
    check.add_argument("--pdk-root", metavar="DIR", help="the folder the PDK is installed in")
    check.add_argument(
        "--ngspice",
        metavar="PATH",
        help="the ngspice to run (default: $MOSLUT_NGSPICE, else ngspice on PATH)",
    )
    check.add_argument("--keep", metavar="DIR", help="leave the decks and logs in DIR")
    check.set_defaults(action=_probe)

    start = actions.add_parser(
        "template",
        help="print a commented starter profile for another PDK",
    )
    start.add_argument(
        "--simulator",
        choices=pdk.SIMULATORS,
        default="ngspice",
        help="the simulator table to include (default: ngspice)",
    )
    start.set_defaults(action=_template)

    return parser
