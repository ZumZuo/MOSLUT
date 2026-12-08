"""
This module writes the ngspice deck that characterises one device of a
PDK profile at one corner, which moslut.characterise then runs and
turns into a table.

The deck holds one transistor and three voltage sources, one each for
the gate, the drain and the body, with the source at ground. For an
NFET these are VGS, VDS and VSB, and as the body sits below the source
for a positive VSB, the source of VSB is connected from ground to the
body. A PFET deck is the mirror image of this, where VSG and VSD drive
the gate and the drain below ground and VBS drives the body above it,
so every swept voltage is a positive magnitude in both decks, as in the
table format.

The sweep is two nested loops with a DC sweep inside. The outer loop
goes over the body bias and the inner one over the lengths, and both
are foreach loops over values written out in the deck, which each set
a parameter with alterparam and then reset the circuit so the model
bin is chosen again for the new length. Inside, a DC sweep of the gate
within the drain fills one plot, which is appended to one binary RAW
file.

Each plot carries the length and the body bias it was asked for in its
title, so the builder can place it without relying on the order of
the plots, and after each sweep the deck asks the device for its
length and quits with exit status 3 when it isn't the one requested.
We do this because ngspice does not stop when a length falls outside
every model bin inside the loop, as it then writes the previous plot
again under the new title and still exits with 0 (this and the other
ways it fails silently are described in moslut.characterise).
"""

from __future__ import annotations

import re

import numpy as np

from . import pdk as _pdk


__all__ = ["QUANTITIES", "FAIL_STATUS", "check_root", "write_deck", "sweep_steps"]


# These are the operating-point quantities the deck saves, by their
# BSIM4 names in ngspice, which are every quantity of the table format
# that ngspice reports for a BSIM4 device.
QUANTITIES = (
    "id", "gm", "gds", "gmbs",
    "vth", "vgsteff", "vdsat", "vdseff",
    "cgg", "cgd", "cgs", "cgb",
    "cdg", "cdd", "cds", "cdb",
    "csg", "csd", "css", "csb",
    "cbg", "cbd", "cbs", "cbb",
    "cgdo", "cgso", "cgbo", "capbd", "capbs",
    "qg", "qd", "qs", "qb", "qinv", "isub",
    "nf", "weff", "leff",
)

# The exit status of a deck whose guard found the wrong length.
FAIL_STATUS = 3

# The line the guard prints before it quits, which the runner looks for.
FAIL_MARK = "MOSLUT-FAIL"

# The nodes the instance line connects, as the profile writes them.
_NODES = ("d", "g", "s", "b")


def _number(value):
    """A number as the deck writes it, which reads back as the same float."""

    return repr(float(value))


def _voltage(value):
    """A voltage as the deck writes it, rounded to 12 significant digits."""

    return f"{float(value):.12g}"


def check_root(pdk_root):
    """
    Refuse a PDK folder whose path has a space in it, as ngspice reads
    the file name of a library line only up to the first space, even
    when it is in quotes, and then can't find the library.
    """

    if re.search(r"\s", str(pdk_root)):
        raise ValueError(
            f"The PDK folder can't have spaces in its path, as ngspice reads "
            f"a library line only up to the first space: {str(pdk_root)!r}. "
            f"A link to it from a path without spaces works."
        )


def _stop(steps):
    """
    The stop of a DC sweep as the deck writes it, which is half a step
    past the last value.

    ngspice steps the sweep by adding the step and stops once the value
    passes the stop, so a step that was rounded up when it was written
    would carry the last value just past it and lose that point. Half a
    step past it keeps the last point and adds none.
    """

    start, stop, step = steps

    return _voltage(stop + step / 2)


def sweep_steps(values, where):
    """
    The start, stop and step of an evenly spaced grid, as the DC sweep
    takes them, or a ValueError when the grid is not evenly spaced.
    """

    values = np.asarray(values, dtype=float)

    if values.size == 1:
        return values[0], values[0], 1.0

    step = (values[-1] - values[0]) / (values.size - 1)
    even = values[0] + step * np.arange(values.size)

    if not np.allclose(values, even, rtol=0, atol=1e-9 * max(1.0, abs(step))):
        raise ValueError(
            f"{where} is not evenly spaced, which ngspice's DC sweep needs."
        )

    return values[0], values[-1], float(np.round(step, 12))


def _instance(setup, device):
    """
    The instance line of the profile with the model, the geometry and
    the source node filled in.

    We take the lengths from the parameters L_val and W_val, which the
    loop changes, and connect the source node s to ground. The nodes are
    the four names after the instance name, so we change only those.
    """

    text = (
        setup.instance.replace("{model}", setup.model(device))
        .replace("{L}", "L_val")
        .replace("{W}", "W_val")
        .replace("{nf}", str(device.nf))
    )

    lines = text.strip().splitlines()
    tokens = lines[0].split()

    if len(tokens) < 6 or [t.lower() for t in tokens[1:5]] != list(_NODES):
        raise ValueError(
            f"The ngspice instance line must start with a name and the "
            f"nodes d g s b, as in 'XM1 d g s b {{model}} L={{L}} W={{W}}', "
            f"got {lines[0]!r}."
        )

    tokens[3] = "0"
    lines[0] = " ".join(tokens)

    return "\n".join(line.rstrip() for line in lines)


def write_deck(profile, device, corner, pdk_root, raw_path, *, lengths=None):
    """
    Return the ngspice deck that characterises `device` of `profile` at
    `corner` and appends its plots to `raw_path`.

    `pdk_root` is the folder the PDK is installed in, which goes into
    the library lines, and `lengths` is a part of the device's L grid
    when the sweep is shared between several ngspice processes (all of
    it by default).
    """

    device = device if isinstance(device, _pdk.Device) else profile.device(device)
    setup = profile.simulator("ngspice")

    if corner not in device.corners:
        raise ValueError(
            f"{device.name} is characterised at the corners "
            f"{', '.join(device.corners)}, not '{corner}'."
        )

    check_root(pdk_root)

    raw_path = str(raw_path)

    if not raw_path or re.search(r"\s", raw_path):
        raise ValueError(
            f"The RAW file name can't be empty or have spaces in it, as the "
            f"write command of ngspice takes it as it is: {raw_path!r}."
        )

    lengths = device.L if lengths is None else tuple(float(v) for v in lengths)

    if not lengths:
        raise ValueError("The deck needs at least one length.")

    path = setup.device_path(device)
    pfet = device.type == "pfet"

    gate, drain, body = ("vsg", "vsd", "vbs") if pfet else ("vgs", "vds", "vsb")

    vgs = sweep_steps(device.VGS, f"{device.name}.VGS")
    vds = sweep_steps(device.VDS, f"{device.name}.VDS")

    if pfet:
        sources = [
            "VBS b 0 bulk",
            "VSG 0 g 0",
            f"VSD 0 d {_voltage(device.vdd)}",
        ]
        frame = (
            "* The PFET is the mirror image of the NFET, with the source at\n"
            "* ground, so VSG and VSD drive the gate and the drain below it\n"
            "* and VBS drives the body above it, and every swept voltage is\n"
            "* a positive magnitude."
        )

    else:
        sources = [
            "VGS g 0 0",
            "VSB 0 b bulk",
            f"VDS d 0 {_voltage(device.vdd)}",
        ]
        frame = (
            "* The source is at ground and VSB drives the body below it, so\n"
            "* every swept voltage is a positive magnitude."
        )

    title_scale = "" if setup.scale == 1 else f" scale={_number(setup.scale)}"
    requested = "$lval" if setup.scale == 1 else f"$lval * {_number(setup.scale)}"

    save = ["g", "d", "b"] + [f"@{path}[{name}]" for name in QUANTITIES]
    save_lines = []

    for start in range(0, len(save), 4):
        save_lines.append("    + " + " ".join(save[start:start + 4]))

    length_list = " ".join(_number(setup.length(v)) for v in lengths)
    vsb_list = " ".join(_voltage(v) for v in device.VSB)

    lines = [
        f"** moslut characterisation deck: {profile.name} {device.name}, "
        f"corner {corner}",
        "*",
        f"* Written by moslut from the profile {profile.path.name}",
        f"* (sha256 {profile.sha256[:16]}). The first line of a deck is",
        "* its title, so it stays a comment.",
        "*",
        frame,
        "",
        _instance(setup, device),
        *sources,
        "",
        *setup.library_lines(corner, pdk_root),
        *setup.options,
        "",
        f".param W_val={_number(setup.length(device.W))}",
        f".param L_val={_number(setup.length(lengths[0]))}",
        ".param bulk=0",
        f".temp {_voltage(device.temperature)}",
        "",
        ".control",
        "set filetype=binary",
        "",
        "* One thread. ngspice evaluates BSIM4 devices on several OpenMP",
        "* threads by default, and with a single transistor they spend the",
        "* run waking each other, which makes the sweep many times slower.",
        "set num_threads=1",
        "",
        f"foreach vsb {vsb_list}",
        # We write the lengths on one line, as that is the form of a
        # foreach list that the probe runs tried.
        f"  foreach lval {length_list}",
        "    alterparam bulk = $vsb",
        "    alterparam L_val = $lval",
        "    reset",
        "    save",
        *save_lines,
        f"    dc {gate} {_voltage(vgs[0])} {_stop(vgs)} {_voltage(vgs[2])} "
        f"{drain} {_voltage(vds[0])} {_stop(vds)} {_voltage(vds[2])}",
        "    let lchk = 0",
        f"    let lchk = @{path}[l]",
        f"    if abs(lchk - {requested}) > 1e-6 * {requested}",
        f'      echo "{FAIL_MARK} requested l={requested} simulated l=$&lchk"',
        f"      quit {FAIL_STATUS}",
        "    end",
        f'    set curplottitle = "moslut l=$lval{title_scale} vsb=$vsb"',
        f"    write {raw_path}",
        "    set appendwrite",
        # ngspice keeps every plot in memory until it quits, which is
        # about 2 GB for the GF180MCU grid, so we let go of each one
        # once it is in the file.
        "    destroy all",
        "  end",
        "end",
        ".endc",
        "",
        ".end",
        "",
    ]

    return "\n".join(lines)
