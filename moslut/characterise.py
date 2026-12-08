"""
This module characterises a device with ngspice and turns the result
into a table, which is what `moslut characterise` runs.

characterise() takes a PDK profile (see moslut/pdk.py), a device and a
corner. It writes the deck of moslut.ngspice_deck, runs ngspice on it,
builds the table with build_lut() and checks it with database.check(),
so a table comes from one command with nothing edited by hand. We look
for the ways ngspice fails without saying so, which were measured with
ngspice 46 on GF180MCU and SKY130, and turn each into an error:

  - a length outside every bin of the model doesn't stop the loop, and
    ngspice writes the previous plot again under the new title, which
    the deck's guard catches by quitting with exit status 3,
  - a wrong device path in the profile makes the guard quit in the
    same way, as it can't read the length, and we tell the two apart
    from what ngspice prints before it,
  - a vector the device doesn't have is written as a column of zeros
    flagged with dims=, which the builder doesn't take as data,
  - a write that failed, a skipped alterparam or a circuit that didn't
    parse inside the loop leave the exit status at 0, so we look for
    what ngspice prints in those cases in its output,
  - and a RAW file that is missing or empty is an error too.

build_lut() reads the RAW file, binary or ASCII, one plot at a time, so
peak memory is set by the output arrays rather than by the file (a
750 MB binary sweep imports in well under a second). A deck written
by moslut puts the length and the body bias of each plot in its
title, and we place every plot by its title. A RAW file from an older
deck without these titles is read as the old GF180MCU decks wrote it,
with the body bias in the outer loop and the length in the inner one,
on a grid given by the options, and `moslut characterise --from-raw`
does this from the command line.

The NFET and PFET decks are mirror images of each other, as the PFET
sweeps VSG, VSD and VBS with the source at ground, so the only
difference in the processing is the sign applied to the gate and drain
node voltages to recover the sweep axes, and both tables end up storing
positive magnitudes.

We write the table through database.write(), which is the one writer
in the package. In addition to what the sweep gives, we record the
simulator from the Command line of the RAW header, and either the name
and title of the RAW file or, for a table built from a profile, the
profile, as the table's source.
"""

import argparse
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np

from . import database
from .ngspice_raw import iter_raw_plots, raw_format

# The charge-conservation check lives with the table format.
from .database import check_capacitance_rows

# The arrays a table can't do without, which are the ones the table
# format requires. Every other array is read when the device reports
# it and left out otherwise, as older models such as BSIM3 have no
# vgsteff and lack several of the capacitances under BSIM4's names.
REQUIRED_ARRAYS = ("ID", "GM", "GDS")

# LUT array name -> ngspice vector name.
DEVICE_VECTORS = {
    "ID": "i(@m.xm1.m0[id])",
    "VTH": "v(@m.xm1.m0[vth])",
    "VOV": "v(@m.xm1.m0[vgsteff])",
}

# Captured only by the extended deck. Missing from a first-generation
# RAW file, so they are imported when present and skipped otherwise.
OPTIONAL_DEVICE_VECTORS = {
    "ISUB": "i(@m.xm1.m0[isub])",
    "VDSAT": "v(@m.xm1.m0[vdsat])",
    "VDSEFF": "v(@m.xm1.m0[vdseff])",
}

# Overlap and junction capacitance, which are not part of the
# intrinsic charge matrix, as BSIM reports the intrinsic cgd/cgs/cdb/csb
# separately, and the intrinsic cgd correctly falls to zero in
# saturation. The physical terminal capacitance is the sum of the two,
# which is what makes Miller multiplication real.
# Geometry the model reports back. None of these vary with bias, so
# storing them as 4-D arrays would waste tens of megabytes each:
#
#   weff, nf   constant everywhere            -> scalar
#   leff, cgbo vary with the length only      -> 1-D along the L axis
#
# weff matters, as it is the width the device physics actually uses,
# and it differs from the drawn width by 2*WINT (20 nm here), so
# normalising current density by the drawn width instead gives a
# systematic error of about 0.7%.
GEOMETRY_VECTORS = {
    "W_EFF": "v(@m.xm1.m0[weff])",
    "NF": "v(@m.xm1.m0[nf])",
}

LENGTH_VECTORS = {
    "L_EFF": "v(@m.xm1.m0[leff])",
    "CGBO": "@m.xm1.m0[cgbo]",
}


OPTIONAL_INSTANCE_PARAMETERS = {
    "CGDO": "cgdo",
    "CGSO": "cgso",
    "CAPBD": "capbd",
    "CAPBS": "capbs",
    "QINV": "qinv",
}

# LUT array name -> ngspice instance parameter.
INSTANCE_PARAMETERS = {
    "GM": "gm",
    "GDS": "gds",
    "GMB": "gmbs",

    "CGG": "cgg", "CGD": "cgd", "CGS": "cgs", "CGB": "cgb",
    "CDG": "cdg", "CDD": "cdd", "CDS": "cds", "CDB": "cdb",
    "CSG": "csg", "CSD": "csd", "CSS": "css", "CSB": "csb",
    "CBG": "cbg", "CBD": "cbd", "CBS": "cbs", "CBB": "cbb",

    "QG": "qg", "QD": "qd", "QS": "qs", "QB": "qb",
}

DEFAULT_VSB_VALUES = np.array(
    [0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2]
)


# ----------------------------------------------------------------------
# Axes
# ----------------------------------------------------------------------

def _chain(first, rest):
    """Re-attach the header-probe plot to the front of the stream."""

    yield first

    for item in rest:
        yield item


def make_geometric_axis(start, stop, multiplier):
    """Generate start, start*multiplier, ... <= stop."""

    if multiplier <= 1.0:
        raise ValueError(
            f"multiplier={multiplier:g} must exceed 1."
        )

    values = []
    value = start

    while value <= stop:
        values.append(value)
        value *= multiplier

    return np.asarray(values, dtype=float)


def _sweep_sign(device_type):
    """
    Sign that converts node voltages into source-referenced magnitudes.

    The PFET deck drives the gate and drain below the grounded source,
    so its node voltages are negative and must be flipped.
    """

    if device_type == "pfet":
        return -1.0

    if device_type == "nfet":
        return 1.0

    raise ValueError(
        f"device_type must be 'nfet' or 'pfet', "
        f"got '{device_type}'."
    )


# ----------------------------------------------------------------------
# Per-plot validation
# ----------------------------------------------------------------------

def validate_plot_grid(
    vectors,
    *,
    plot_index,
    VGS,
    VDS,
    VSB,
    sign,
    device_type,
):
    """
    Check that one plot carries the bias and grid it should.

    Raises ValueError naming the plot on any mismatch, which is what
    catches a deck edited without updating the axes here.
    """

    gate_label = "VSG" if device_type == "pfet" else "VGS"
    drain_label = "VSD" if device_type == "pfet" else "VDS"
    body_label = "VBS" if device_type == "pfet" else "VSB"

    # The NFET deck drives the body negative for positive VSB, while
    # the PFET deck drives it positive for positive VBS.
    expected_vb = -sign * VSB
    actual_vb = vectors["v(b)"]

    if not np.allclose(actual_vb, expected_vb, atol=1e-9):
        raise ValueError(
            f"Body-bias mismatch in plot {plot_index}: expected "
            f"VB={expected_vb:.3f} V for {body_label}={VSB:.3f} V, "
            f"but got VB={actual_vb[0]:.3f} V. Either the body-bias "
            f"points given here are not the ones the deck swept, or "
            f"the length ladder is not, as the plots are read as one "
            f"per length within each body bias, so a ladder of the "
            f"wrong size puts every later plot at the wrong bias."
        )

    plot_vgs = np.unique(sign * vectors["v(g)"])
    plot_vds = np.unique(sign * vectors["v(d)"])

    if not np.allclose(plot_vgs, VGS):
        raise ValueError(
            f"{gate_label} grid differs in plot {plot_index}: "
            f"{len(plot_vgs)} values spanning "
            f"{plot_vgs[0]:.3f} to {plot_vgs[-1]:.3f} V, expected "
            f"{len(VGS)} spanning {VGS[0]:.3f} to {VGS[-1]:.3f} V."
        )

    if not np.allclose(plot_vds, VDS):
        raise ValueError(
            f"{drain_label} grid differs in plot {plot_index}: "
            f"{len(plot_vds)} values spanning "
            f"{plot_vds[0]:.3f} to {plot_vds[-1]:.3f} V, expected "
            f"{len(VDS)} spanning {VDS[0]:.3f} to {VDS[-1]:.3f} V."
        )

    # The fill reshapes every vector as (n_vds, n_vgs), which is only
    # right when the gate is the inner sweep and the drain the outer.
    # The unique-value checks above cannot see the order, so we look at
    # the first drain step directly, where the gate must run its whole
    # grid while the drain holds still.
    gate = sign * vectors["v(g)"]
    drain = sign * vectors["v(d)"]

    if not (
        np.allclose(gate[: len(VGS)], VGS)
        and np.allclose(drain[: len(VGS)], drain[0])
    ):
        raise ValueError(
            f"Plot {plot_index} sweeps the drain inside the gate, but "
            f"the builder expects the gate as the inner sweep "
            f"(.dc with the gate source first). Reordering the deck "
            f"would transpose every array."
        )

    expected_points = len(VDS) * len(VGS)

    if len(vectors["v(g)"]) != expected_points:
        raise ValueError(
            f"Plot {plot_index} contains "
            f"{len(vectors['v(g)'])} points, but "
            f"{expected_points} = {len(VDS)} x {len(VGS)} were expected."
        )


# ----------------------------------------------------------------------
# Provenance
# ----------------------------------------------------------------------

def _raw_command(raw_file):
    """
    Return the Command line of the first header in a RAW file, or None.

    ngspice writes its name, version and build date there (for example
    "ngspice-46, Build Mon Jul  6 13:00:06 UTC 2026"), while the reader
    in ngspice_raw.py skips that line, so we read the header again here
    and stop at the list of variables, which comes before any data.
    """

    with open(raw_file, "rb") as handle:
        for raw_line in handle:
            line = raw_line.decode("latin-1").strip()

            if line.startswith("Command:"):
                return " ".join(line.split(":", 1)[1].split()) or None

            if line in ("Variables:", "Binary:", "Values:"):
                break

    return None


def _raw_provenance(raw_file, title):
    """
    Return the simulator and the source as the RAW file records them.

    We only take what the file says, so a header without a Command line
    gives no simulator rather than a guessed one. The source is the
    name of the RAW file without its directory, followed by the title
    of its first plot, which is the first line of the deck, unless it
    is the title moslut's deck gives each plot.
    """

    provenance = {}

    command = _raw_command(raw_file)

    if command:
        provenance["simulator"] = command

    # The first line of a deck is a comment, so we leave out the
    # asterisks it starts with. An Xschem netlist puts the schematic's
    # full path there, and as a table may be shared we keep only the
    # file name of any path in it. A directory may have a space in its
    # name, so we take out everything from the start of the path to the
    # last separator.
    title = (title or "").lstrip("*").strip()
    title = re.sub(r"(?<!\S)(?:[A-Za-z]:|~)?[\\/].*[\\/]", "", title)

    # A deck written by moslut titles each plot with its length and body
    # bias, which says nothing about the file as a whole.
    if _title_point(title) is not None:
        title = ""

    provenance["source"] = (
        f"{raw_file.name} (title: {title})" if title else raw_file.name
    )

    return provenance


# ----------------------------------------------------------------------
# Builder
# ----------------------------------------------------------------------

# The title moslut.ngspice_deck gives each plot, which is lowercased by
# ngspice like everything else in the file.
_TITLE = re.compile(
    r"^moslut l=(?P<l>\S+)(?: scale=(?P<scale>\S+))? vsb=(?P<vsb>\S+)$"
)


def _vectors(device_path):
    """
    The vector names of the tables above for the device at
    `device_path`, which is m.xm1.m0 in the GF180MCU decks.
    """

    path = device_path.lower()

    def rename(group):
        return {
            name: vector.replace("m.xm1.m0", path)
            for name, vector in group.items()
        }

    return (
        rename(DEVICE_VECTORS),
        rename(OPTIONAL_DEVICE_VECTORS),
        rename(GEOMETRY_VECTORS),
        rename(LENGTH_VECTORS),
        path,
    )


def _title_point(title):
    """The (L, VSB) a plot's title asks for, or None for another title."""

    match = _TITLE.match((title or "").strip().lower())

    if match is None:
        return None

    try:
        scale = float(match.group("scale") or 1.0)

        return float(match.group("l")) * scale, float(match.group("vsb"))

    except ValueError:
        return None


def _plots(raw_files):
    """Every plot of the RAW files, in order, with the file it came from."""

    for raw_file in raw_files:
        for plot in iter_raw_plots(raw_file):
            yield raw_file, plot


def _index(values, value, *, rtol=0.0, atol=0.0):
    """The position of `value` in `values`, or None when it isn't there."""

    found = np.flatnonzero(np.isclose(values, value, rtol=rtol, atol=atol))

    return int(found[0]) if found.size == 1 else None


def _increasing_vsb(values):
    VSB = np.atleast_1d(np.asarray(values, dtype=float))

    if VSB.ndim != 1 or VSB.size == 0 or np.any(np.diff(VSB) <= 0):
        raise ValueError(
            f"The body-bias points must be strictly increasing, got "
            f"{', '.join(f'{value:g}' for value in VSB.ravel())} V. The "
            f"deck has to sweep them in that order too."
        )

    return VSB


def build_lut(
    *,
    raw_file,
    output_file,
    device_type,
    model=None,
    device_path="m.xm1.m0",
    L=None,
    W_char=2.8e-6,
    L_min=280e-9,
    L_max=10e-6,
    L_multiplier=1.05,
    VSB_values=None,
    VGS=None,
    VDS=None,
    technology="gf180mcu",
    corner=None,
    meta=None,
    source=None,
    dtype="float64",
    verbose=True,
):
    """
    Read an ngspice RAW sweep, binary or ASCII, and write a canonical
    LUT .npz through database.write().

    A RAW file written by a deck from moslut.ngspice_deck gives each
    plot a title with the length and the body bias it was asked for, so
    we place every plot by its title, whatever order the plots come in,
    and the grid comes from the titles when L and VSB_values are not
    given. A RAW file from a deck written by hand has no such titles,
    and for it we take the plots as one per length within each body
    bias, with the lengths in L or else the geometric ladder of L_min,
    L_max and L_multiplier, and the body biases in VSB_values. Those
    defaults are what the old GF180MCU decks swept.

    Parameters
    ----------
    raw_file : path-like, or a list of them
        The RAW file to read, or several when the sweep was shared
        between ngspice processes.

    output_file : path-like
        The table to write, where ".npz" is added to a name that
        doesn't end in it.

    device_type : {"nfet", "pfet"}
        Selects the sign convention used to recover the sweep axes.

    model : str
        PDK model name, stored as metadata.

    device_path : str
        The name under which ngspice reports the operating point of
        the device, which is m.xm1.m0 for the instance XM1 of a
        GF180MCU device.

    L : array-like, optional
        The lengths the deck swept, in m.

    W_char : float
        Device width used in the characterisation deck, in m.

    L_min, L_max, L_multiplier : float
        The geometric length ladder of a deck without titles, used when
        L is not given.

    VSB_values : array-like, optional
        Body-bias points in increasing order.

    VGS, VDS : array-like, optional
        The gate and drain grids the deck swept, as the profile gives
        them. The RAW file's grids are checked against them before
        anything is written, and the table stores them in place of the
        node voltages, which carry the rounding of ngspice's steps.

    meta : dict, optional
        The description of the table, as PDK profiles give it through
        Profile.table_meta(), which replaces model, technology, corner
        and W_char. The width the model computes with and what the RAW
        file says about the simulator are added to it.

    source : str, optional
        What the table records as its source, in place of the name and
        title of the RAW file.

    dtype : {"float64", "float32"}
        Storage precision. float32 halves the file and still carries
        about seven significant digits, far more than the compact
        model's own accuracy, so it is the sensible default once
        corners multiply the database.

    Returns
    -------
    dict
        "geometry" (W_EFF and NF, and L_EFF and CGBO per length, as far
        as the deck saved them), "axes", "arrays",
        "capacitance_report" and "output_file", which is the file that
        was written.
    """

    sign = _sweep_sign(device_type)

    raw_files = (
        [Path(raw_file)]
        if isinstance(raw_file, (str, Path))
        else [Path(name) for name in raw_file]
    )

    if not raw_files:
        raise ValueError("There is no RAW file to read.")

    output_file = Path(output_file)

    if meta is not None:
        W_char = float(meta.get("W", W_char))

    # We add .npz to a name without it, as np.savez_compressed did when
    # it wrote the table, since the interface and CornerSet look for
    # .npz files.
    if not output_file.name.endswith(".npz"):
        output_file = output_file.with_name(output_file.name + ".npz")

    def log(message=""):
        if verbose:
            print(message)

    storage = np.dtype(dtype)

    if storage not in (np.dtype("float64"), np.dtype("float32")):
        raise ValueError(
            f"dtype must be 'float64' or 'float32', got '{dtype}'."
        )

    (
        device_vectors,
        optional_device_vectors,
        geometry_vectors,
        length_vectors,
        path,
    ) = _vectors(device_path)

    # The table stores VSB as an increasing axis and the plots are
    # placed in the order given, so we check this before reading the
    # file rather than have the writer refuse the table at the end.
    if VSB_values is not None:
        _increasing_vsb(VSB_values)

    for raw in raw_files:
        log(f"Reading {raw} ({raw_format(raw)})")

    plots = _plots(raw_files)

    first = next(plots, None)

    if first is None:
        raise ValueError(f"{raw_files[0]} contains no plots.")

    first_raw, first_plot = first

    provenance = _raw_provenance(first_raw, first_plot["title"])

    if source is not None:
        provenance["source"] = source

    titled = _title_point(first_plot["title"]) is not None

    # With titles and no grid given, we read the titles of every plot
    # first, which costs one more pass over the file.
    if titled and (L is None or VSB_values is None):
        points = [_title_point(plot["title"]) for _, plot in _plots(raw_files)]

        if any(point is None for point in points):
            raise ValueError(
                "Some plots of the RAW file have a moslut title and some "
                "don't, so we can't tell where they go."
            )

        if L is None:
            L = np.unique(np.array([point[0] for point in points]))

        if VSB_values is None:
            VSB_values = np.unique(
                np.round(np.array([point[1] for point in points]), 12)
            )

    if VSB_values is None:
        VSB_values = DEFAULT_VSB_VALUES

    VSB = _increasing_vsb(VSB_values)

    if L is None:
        L = make_geometric_axis(L_min, L_max, L_multiplier)

    L = np.atleast_1d(np.asarray(L, dtype=float))

    if L.ndim != 1 or L.size == 0 or np.any(np.diff(L) <= 0):
        raise ValueError("The lengths must be strictly increasing.")

    # ------------------------------------------------------------------
    # Axes
    # ------------------------------------------------------------------

    vectors = first_plot["vectors"]

    grids = {"VGS": VGS, "VDS": VDS}

    # ngspice steps a DC sweep by adding the step, so the node voltages
    # carry rounding noise (1.7000000000000002 V for 1.7 V), and with
    # the sign of a PFET turned its first gate voltage is -0.0 V. We
    # round the axes to 12 decimals, as the profile's grids are, and
    # adding 0.0 turns -0.0 into 0.0.
    VGS = np.unique(np.round(sign * vectors["v(g)"], 12)) + 0.0
    VDS = np.unique(np.round(sign * vectors["v(d)"], 12)) + 0.0

    # Read with the wrong sign convention, every gate and drain voltage
    # comes out negative. Caught here because the per-plot checks would
    # otherwise report it as something else.
    if VGS[-1] <= 0.0 and VDS[-1] <= 0.0 and (VGS[0] < 0.0 or VDS[0] < 0.0):
        other = "an NFET" if device_type == "pfet" else "a PFET"

        raise ValueError(
            f"Read as {device_type}, {first_raw} has no positive gate or "
            f"drain voltage: the gate runs {VGS[0]:.3f} to "
            f"{VGS[-1]:.3f} V and the drain {VDS[0]:.3f} to "
            f"{VDS[-1]:.3f} V. It looks like {other} sweep."
        )

    # The grids the deck was written from, when we have them, which the
    # RAW file's have to match and which we store in their place.
    for name, found in (("VGS", VGS), ("VDS", VDS)):
        if grids[name] is None:
            continue

        given = np.asarray(grids[name], dtype=float)

        if given.shape != found.shape or not np.allclose(found, given, atol=1e-9):
            raise ValueError(
                f"The {name} grid in the RAW file ({len(found)} values) is "
                f"not the one the profile gives ({len(given)} values)."
            )

    if grids["VGS"] is not None:
        VGS = np.asarray(grids["VGS"], dtype=float)

    if grids["VDS"] is not None:
        VDS = np.asarray(grids["VDS"], dtype=float)

    n_l = len(L)
    n_vsb = len(VSB)
    n_vds = len(VDS)
    n_vgs = len(VGS)

    log()
    log("Characterisation grid")
    log("---------------------")
    log(f"L   : {n_l:4d}   {L[0] * 1e6:.4f} -> {L[-1] * 1e6:.4f} um")
    log(f"VSB : {n_vsb:4d}   {VSB[0]:.3f} -> {VSB[-1]:.3f} V")
    log(f"VDS : {n_vds:4d}   {VDS[0]:.3f} -> {VDS[-1]:.3f} V")
    log(f"VGS : {n_vgs:4d}   {VGS[0]:.3f} -> {VGS[-1]:.3f} V")

    expected_plots = n_l * n_vsb

    # ------------------------------------------------------------------
    # Fill
    # ------------------------------------------------------------------

    shape = (n_l, n_vsb, n_vds, n_vgs)

    # ngspice writes a column of zeros, flagged with dims=, for a name
    # the device doesn't have, so those count as not recorded.
    unreported = set(first_plot.get("unreported", ()))
    available = set(vectors) - unreported

    candidates = {
        **device_vectors,
        **optional_device_vectors,
        **{
            name: f"@{path}[{parameter}]"
            for group in (OPTIONAL_INSTANCE_PARAMETERS, INSTANCE_PARAMETERS)
            for name, parameter in group.items()
        },
    }

    absent = sorted(
        name
        for name in REQUIRED_ARRAYS
        if candidates[name] not in available
    )

    if absent:
        raise ValueError(
            f"The RAW file has no {', '.join(absent)} for the device "
            f"{path}, or ngspice wrote them as zeros because the device "
            f"doesn't report them. Check the device path, which is the "
            f"profile's [ngspice] device, or --device-path of --from-raw."
        )

    wanted = {
        name: vector_name
        for name, vector_name in candidates.items()
        if vector_name in available
    }

    missing = sorted(name for name in candidates if name not in wanted)

    arrays = {
        name: np.empty(shape, dtype=storage)
        for name in wanted
    }

    filled = np.zeros((n_l, n_vsb), dtype=bool)

    # The file each point came from, which tells a step that failed in
    # one file from two runs' files given together.
    origin = {}

    geometry = {name: [] for name in geometry_vectors}
    per_length = {name: np.full(n_l, np.nan) for name in length_vectors}

    seen = 0

    for plot_index, (raw, plot) in enumerate(_chain(first, plots)):
        if titled:
            point = _title_point(plot["title"])

            if point is None:
                raise ValueError(
                    f"Plot {plot_index} of {raw.name} has the title "
                    f"{plot['title']!r}, while the plots before it have "
                    f"moslut titles."
                )

            l_idx = _index(L, point[0], rtol=1e-9)
            vsb_idx = _index(VSB, point[1], atol=1e-9)

            if l_idx is None or vsb_idx is None:
                raise ValueError(
                    f"Plot {plot_index} of {raw.name} is for L = "
                    f"{point[0]:g} m and VSB = {point[1]:g} V, which is "
                    f"not a point of the grid we were given."
                )

            if filled[l_idx, vsb_idx]:
                first = origin[l_idx, vsb_idx]

                if first != raw:
                    raise ValueError(
                        f"L = {point[0]:g} m at VSB = {point[1]:g} V is in "
                        f"both {first.name} and {raw.name}, so the RAW "
                        f"files of two runs may be mixed."
                    )

                raise ValueError(
                    f"The RAW file holds L = {point[0]:g} m at VSB = "
                    f"{point[1]:g} V twice (plot {plot_index} of "
                    f"{raw.name}), which is what ngspice writes when a "
                    f"step of its loop failed."
                )

            origin[l_idx, vsb_idx] = raw

        else:
            if plot_index >= expected_plots:
                raise ValueError(
                    f"The RAW file holds more than the expected "
                    f"{expected_plots} plots ({n_l} L values x {n_vsb} "
                    f"VSB values). Check L_multiplier: the deck and this "
                    f"builder must agree on the length ladder."
                )

            # VSB outer, L inner, matching the old decks' loop order.
            vsb_idx, l_idx = divmod(plot_index, n_l)

        filled[l_idx, vsb_idx] = True

        vectors = plot["vectors"]

        validate_plot_grid(
            vectors,
            plot_index=plot_index,
            VGS=VGS,
            VDS=VDS,
            VSB=VSB[vsb_idx],
            sign=sign,
            device_type=device_type,
        )

        for name, vector_name in wanted.items():
            arrays[name][l_idx, vsb_idx] = vectors[
                vector_name
            ].reshape(n_vds, n_vgs)

        # The geometry is bias-independent, so one sample per plot is
        # enough, but we check that the whole vector really is constant.
        for name, vector_name in geometry_vectors.items():
            if vector_name not in vectors or vector_name in unreported:
                continue

            values = vectors[vector_name]

            if not np.allclose(values, values[0], rtol=1e-9):
                raise ValueError(
                    f"Plot {plot_index}: {name} varies with bias "
                    f"({values.min():g} to {values.max():g}), which "
                    f"contradicts it being device geometry."
                )

            geometry[name].append(float(values[0]))

        for name, vector_name in length_vectors.items():
            if vector_name not in vectors or vector_name in unreported:
                continue

            value = float(vectors[vector_name][0])

            existing = per_length[name][l_idx]

            if np.isnan(existing):
                per_length[name][l_idx] = value

            elif not np.isclose(existing, value, rtol=1e-9):
                raise ValueError(
                    f"Plot {plot_index}: {name} is {value:g} at "
                    f"L index {l_idx} but was {existing:g} for the "
                    f"same length at another body bias."
                )

        seen += 1

    if titled and not filled.all():
        gaps = np.argwhere(~filled)

        l_idx, vsb_idx = gaps[0]

        raise ValueError(
            f"The RAW file has no plot for {len(gaps)} of the "
            f"{expected_plots} points of the grid, the first being L = "
            f"{L[l_idx]:g} m at VSB = {VSB[vsb_idx]:g} V."
        )

    if seen != expected_plots:
        raise ValueError(
            f"Expected {expected_plots} plots from {n_l} L values x "
            f"{n_vsb} VSB values, but the RAW file contains {seen}. "
            f"If the deck swept a different length ladder, pass the "
            f"matching L_multiplier: {seen} plots over {n_vsb} VSB "
            f"values implies {seen // n_vsb if seen % n_vsb == 0 else '?'} "
            f"lengths."
        )

    # ------------------------------------------------------------------
    # Consolidate geometry
    # ------------------------------------------------------------------

    extras = {}

    for name, samples in geometry.items():
        if not samples:
            continue

        values = np.asarray(samples, dtype=float)

        if not np.allclose(values, values[0], rtol=1e-9):
            raise ValueError(
                f"{name} differs between plots "
                f"({values.min():g} to {values.max():g}), but it is "
                f"expected to be one value for the whole sweep."
            )

        extras[name] = float(values[0])

    for name, values in per_length.items():
        if np.all(np.isnan(values)):
            continue

        if np.any(np.isnan(values)):
            raise ValueError(
                f"{name} was not recorded at every length, with "
                f"{int(np.sum(np.isnan(values)))} of {n_l} "
                f"missing."
            )

        extras[name] = values

    # A quantity the model doesn't compute may still be reported, as 0
    # at every point (SKY130 runs with tnoimod=1, where qinv isn't
    # computed), so we leave out an optional array that is 0 everywhere
    # rather than have the table carry it as data.
    zeros = [
        name for name in arrays
        if name not in REQUIRED_ARRAYS and not np.any(arrays[name])
    ]

    for name in zeros:
        del arrays[name]

    log()
    log(
        f"LUT arrays: {len(arrays)} quantities of shape {shape} "
        f"as {storage.name}"
    )

    if "W_EFF" in extras:
        offset = W_char - extras["W_EFF"]

        log(
            f"Geometry: W_eff = {extras['W_EFF'] * 1e6:.4f} um "
            f"(drawn {W_char * 1e6:.4f}, offset "
            f"{offset * 1e9:.1f} nm), nf = {extras.get('NF', 1):.0f}"
        )

    if "L_EFF" in extras:
        drift = extras["L_EFF"] - L

        log(
            f"          L_eff - L spans "
            f"{drift.min() * 1e9:+.1f} to {drift.max() * 1e9:+.1f} nm"
        )

    if missing:
        log(
            f"Not recorded by this deck: {', '.join(missing)}"
        )

    if zeros:
        log(f"Left out as 0 at every point: {', '.join(sorted(zeros))}")

    # ------------------------------------------------------------------
    # Integrity
    # ------------------------------------------------------------------

    report = check_capacitance_rows(arrays)

    log()

    # A model that reports only part of the matrix, as BSIM3 does in
    # ngspice, has no row with all four of its entries.
    if report:
        log("Capacitance-matrix charge conservation")
        log("--------------------------------------")

    else:
        log(
            "Capacitance-matrix charge conservation: no row of the matrix "
            "is complete, so none is checked"
        )

    for name, entry in report.items():
        log(
            f"{name:6s}: absolute={entry['absolute']:.3e} F, "
            f"relative={entry['relative']:.3e}"
            f"{'' if entry['ok'] else '   <-- CHECK'}"
        )

    # ------------------------------------------------------------------
    # Save
    # ------------------------------------------------------------------

    # The scalar geometry goes in with the description and L_EFF and
    # CGBO go in with the arrays, as one value per length. The writer
    # keeps all of it in float64 whatever the storage dtype is, as it
    # is a handful of values and a length rounded to float32 no longer
    # compares equal to the axis it came from.
    database.write(
        output_file,
        axes={"L": L, "VSB": VSB, "VDS": VDS, "VGS": VGS},
        arrays={
            **{
                name: extras[name]
                for name in LENGTH_VECTORS
                if name in extras
            },
            **arrays,
        },
        meta=(
            {**meta, "W_eff": extras.get("W_EFF"), **provenance}
            if meta is not None
            else {
                "device_type": device_type,
                "technology": technology,
                "model": model or f"{device_type}_03v3",
                "corner": corner if corner is not None else "unspecified",
                "W": W_char,
                "W_eff": extras.get("W_EFF"),
                "nf": extras.get("NF"),
                **provenance,
            }
        ),
        dtype=storage.name,
    )

    # We don't say where the table went, as characterise() builds it in
    # a work folder and says where it puts it, while the --from-raw
    # command says it itself.
    return {
        "geometry": extras,
        "axes": {
            "L": L,
            "VSB": VSB,
            "VDS": VDS,
            "VGS": VGS,
        },
        "arrays": arrays,
        "capacitance_report": report,
        "output_file": output_file,
    }


# ----------------------------------------------------------------------
# Running ngspice from a profile
# ----------------------------------------------------------------------

# ngspice exits with 0 after most of what goes wrong inside a .control
# block, so we look for these in its output. They are what the decks
# print when a step of the loop fails (a length outside the model's
# bins, a vector or parameter that isn't there, a write that failed),
# and a run that went well prints none of them. We don't take every
# "ignored", as ngspice prints "unrecognized parameter (x) - ignored"
# for each parameter of a model card it doesn't know, which is common
# in cards written for other simulators and does no harm to the run.
_SILENT_FAILURES = re.compile(
    r"^\s*Error\b|command '\w+' skipped|alterparam.*\b(?:skipped|ignored)\b|"
    r"could not find a valid modelname|no writable vector|is not available|"
    r"No such file or directory|circuit not parsed",
    re.IGNORECASE,
)


def find_ngspice(executable=None):
    """
    The ngspice program, from `executable`, else $MOSLUT_NGSPICE, else
    PATH, which moslut pdk probe finds in the same way.
    """

    name = executable or os.environ.get("MOSLUT_NGSPICE") or "ngspice"
    found = shutil.which(name)

    if found is None:
        raise RuntimeError(
            f"Can't find ngspice ('{name}'). Install it and put it on PATH, "
            f"or give the program with --ngspice or MOSLUT_NGSPICE."
        )

    return found


def log_problems(text, limit=6):
    """
    The lines of what ngspice printed that say a step went wrong, which
    moslut pdk probe also looks for, so that the two agree.
    """

    return [
        line.strip()
        for line in text.splitlines()
        if _SILENT_FAILURES.search(line)
    ][:limit]


def _log_problems(log_file, limit=6):
    """The lines of an ngspice log that say a step went wrong."""

    return log_problems(
        Path(log_file).read_text(encoding="utf-8", errors="replace"), limit
    )


def _check_run(status, log_file, raw_file):
    """Turn what ngspice did, and what it did silently, into an error."""

    from .ngspice_deck import FAIL_MARK, FAIL_STATUS

    text = Path(log_file).read_text(encoding="utf-8", errors="replace")

    if status == FAIL_STATUS:
        found = [line for line in text.splitlines() if FAIL_MARK in line]
        detail = found[0].split(FAIL_MARK, 1)[1].strip() if found else ""

        # The guard reads the length from the device, so it finds none
        # when the profile's device path is wrong too. A length outside
        # the bins stops the circuit from being parsed first, which is
        # how we tell the two apart.
        unparsed = re.search(
            r"could not find a valid modelname|circuit not parsed",
            text,
            re.IGNORECASE,
        )
        nowhere = re.search(
            r"no such device or model name (\S+)", text, re.IGNORECASE
        )

        if nowhere and not unparsed:
            raise RuntimeError(
                f"ngspice has no device {nowhere.group(1)}, so the device "
                f"path in the profile's [ngspice] table is wrong ({detail}), "
                f"and moslut pdk probe says which path to use. See "
                f"{log_file}."
            )

        raise RuntimeError(
            f"ngspice did not simulate the length it was asked for "
            f"({detail}), which happens when the length is outside every "
            f"bin of the model. See {log_file}."
        )

    if status < 0:
        # subprocess gives a process that a signal stopped the negative
        # of the signal's number.
        try:
            name = signal.Signals(-status).name

        except ValueError:
            name = f"signal {-status}"

        hint = (
            ", which is the limit on the size of a file (ulimit -f), so the "
            "RAW file grew larger than it allows"
            if name == "SIGXFSZ" else ""
        )
        tail = "\n  ".join(text.strip().splitlines()[-8:]) or "(nothing)"

        raise RuntimeError(
            f"ngspice was stopped by {name}{hint}. The end of its output "
            f"({log_file}) is:\n  {tail}"
        )

    if status != 0:
        tail = "\n  ".join(text.strip().splitlines()[-8:])

        raise RuntimeError(
            f"ngspice stopped with exit status {status}. The end of its "
            f"output ({log_file}) is:\n  {tail}"
        )

    problems = _log_problems(log_file)

    if problems:
        raise RuntimeError(
            f"ngspice finished, but its output ({log_file}) says that "
            f"something went wrong:\n  " + "\n  ".join(problems)
        )

    if not Path(raw_file).is_file() or Path(raw_file).stat().st_size == 0:
        raise RuntimeError(
            f"ngspice finished without writing {Path(raw_file).name}. See "
            f"{log_file}."
        )


# The signals that end a run from outside, such as kill or a terminal
# that was closed. Python ends the program on these without running any
# finally block, which would leave ngspice running and writing its RAW
# file, so while ngspice runs we turn them into SystemExit.
_STOP_SIGNALS = tuple(
    getattr(signal, name)
    for name in ("SIGTERM", "SIGHUP")
    if hasattr(signal, name)
)


def _stop(number, frame):
    raise SystemExit(128 + number)


def _catch_stop_signals():
    """
    Turn the stop signals into SystemExit, and return what to restore.
    A signal that is ignored, as nohup does with SIGHUP, stays ignored,
    and Python only takes signals in the main thread.
    """

    previous = {}

    if threading.current_thread() is not threading.main_thread():
        return previous

    for number in _STOP_SIGNALS:
        if signal.getsignal(number) is signal.SIG_DFL:
            previous[number] = signal.signal(number, _stop)

    return previous


def _check_space(device, out_dir):
    """
    Warn when out_dir has less free space than the run needs, as ngspice
    says nothing when a write fails for lack of it.

    The RAW files hold every point of the grid as one 8-byte value for
    each saved vector and the sweep variables, and the table, which is
    written in the same place before it is checked, holds at most one
    4-byte value per point for each of about 34 arrays.
    """

    from .ngspice_deck import QUANTITIES

    def size(count):
        return f"{count / 1e9:.1f} GB" if count >= 1e8 else f"{count / 1e6:.0f} MB"

    points = math.prod(device.shape)
    needed = points * ((len(QUANTITIES) + 5) * 8 + 34 * 4)
    free = shutil.disk_usage(out_dir).free

    if free < needed:
        print(
            f"warning: the RAW files and the table need about "
            f"{size(needed)}, and {out_dir} has {size(free)} free, so the "
            f"run may fail for lack of space.",
            file=sys.stderr,
            flush=True,
        )


def characterise(
    profile,
    device,
    corner,
    *,
    pdk_root=None,
    out_dir=".",
    keep_raw=False,
    jobs=1,
    ngspice=None,
    dtype="float32",
    verbose=True,
):
    """
    Characterise one device of a PDK profile at one corner with ngspice
    and write its table, which is returned as a Path.

    We write the deck of moslut.ngspice_deck into a work folder inside
    `out_dir`, run ngspice on it, build the table from the RAW file and
    check it with database.check(). The table goes to
    out_dir/<profile.table_name(device, corner)>. With jobs above 1 the
    lengths are shared between that many ngspice processes, which run
    at the same time. The RAW files are removed at the end unless
    keep_raw is set, in which case they are moved next to the table.
    When ngspice fails, the work folder keeps the deck and the log of
    the run, and when the table can't be built or doesn't pass its
    checks, it keeps the RAW files and the refused table as well, and
    in both cases the error says where it is. An interrupted run
    leaves nothing behind, unless keep_raw is set.
    """

    from . import pdk as _pdk
    from .ngspice_deck import write_deck

    if not isinstance(profile, _pdk.Profile):
        profile = _pdk.load(profile)

    device = device if isinstance(device, _pdk.Device) else profile.device(device)
    setup = profile.simulator("ngspice")

    # We read these first, so that a wrong device, corner or profile is
    # reported before anything runs.
    meta = profile.table_meta(device, corner, "ngspice")
    setup.section(corner)

    root = profile.local_root(pdk_root)

    if not root.is_dir():
        raise ValueError(f"The PDK folder {root} doesn't exist.")

    program = find_ngspice(ngspice)

    jobs = max(1, min(int(jobs), len(device.L)))

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    table = out_dir / profile.table_name(device, corner)
    stem = table.name[: -len(".npz")]

    _check_space(device, out_dir)

    parts = [
        [float(v) for v in part]
        for part in np.array_split(np.asarray(device.L), jobs)
    ]

    names = [f"part{index + 1}" for index in range(jobs)]

    # The decks are written before the work folder is made, so that a
    # profile the deck writer refuses leaves nothing behind.
    decks = [
        write_deck(
            profile, device, corner, root, f"{name}.raw", lengths=lengths
        )
        for name, lengths in zip(names, parts)
    ]

    work = Path(tempfile.mkdtemp(prefix=f".{stem}-", dir=out_dir))

    raws = [work / f"{name}.raw" for name in names]
    logs = [work / f"{name}.log" for name in names]

    # The table is written in the work folder and moved to its name in
    # out_dir only once it has passed its checks, so a refused table
    # neither replaces an earlier one nor sits where the interface and
    # CornerSet would find it.
    built_table = work / table.name

    def log(message=""):
        if verbose:
            print(message, flush=True)

    log(
        f"Characterising {device.name} of {profile.name} at {corner} with "
        f"ngspice, {len(device.L)} lengths x {len(device.VSB)} body biases "
        f"in {jobs} process{'es' if jobs > 1 else ''}"
    )

    succeeded = False
    simulated = False
    interrupted = False
    processes = []

    handlers = _catch_stop_signals()

    try:
        for name, text, log_file in zip(names, decks, logs):
            deck = work / f"{name}.spice"
            deck.write_text(text, encoding="utf-8")

            with open(log_file, "wb") as handle:
                processes.append(
                    subprocess.Popen(
                        [program, "-b", deck.name],
                        cwd=work,
                        stdout=handle,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,
                    )
                )

        statuses = [process.wait() for process in processes]

        for status, log_file, raw in zip(statuses, logs, raws):
            _check_run(status, log_file, raw)

        simulated = True

        build_lut(
            raw_file=raws,
            output_file=built_table,
            device_type=device.type,
            device_path=setup.device_path(device),
            L=device.L,
            VSB_values=device.VSB,
            VGS=device.VGS,
            VDS=device.VDS,
            meta=meta,
            source=(
                f"ngspice deck written by moslut from the profile "
                f"{profile.path.name}"
            ),
            dtype=dtype,
            verbose=verbose,
        )

        report = database.check(built_table)

        if report.errors:
            raise RuntimeError(
                f"The table {table.name} doesn't pass the check:\n"
                f"{report.format().rstrip()}\n"
            )

        if report.warnings:
            log()
            log(report.format().rstrip())

        if keep_raw:
            # The RAW files of an earlier run of this table, which may
            # have had another number of jobs, would otherwise be left
            # beside the new ones and be given to --from-raw with them.
            for old in out_dir.iterdir():
                if re.fullmatch(rf"{re.escape(stem)}(?:_\d+)?\.raw", old.name):
                    old.unlink()

            for index, raw in enumerate(raws):
                suffix = f"_{index + 1}" if jobs > 1 else ""
                shutil.move(str(raw), str(out_dir / f"{stem}{suffix}.raw"))

        os.replace(built_table, table)

        succeeded = True

    except (ValueError, RuntimeError, OSError) as error:
        # ngspice's own failures name the log, which is in the work
        # folder, while a failure after ngspice finished would otherwise
        # leave the folder unnamed.
        if not simulated:
            raise

        message = f"{error} The deck, the log and the RAW files are in {work}."

        try:
            named = type(error)(message)

        except Exception:
            named = RuntimeError(message)

        raise named from error

    except BaseException:
        interrupted = True

        raise

    finally:
        # An interrupted run leaves no ngspice behind, whether it was
        # Ctrl-C, SIGTERM or SIGHUP that stopped it.
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait()

        if succeeded or (interrupted and not keep_raw):
            shutil.rmtree(work, ignore_errors=True)

        elif interrupted:
            print(
                f"The deck, the log and the RAW files of the interrupted "
                f"run are in {work}.",
                file=sys.stderr,
            )

        elif not simulated:
            # We keep the deck and the log to look at, but not the RAW
            # files of a run that failed, which run to gigabytes, unless
            # we were asked to keep them. Once ngspice has succeeded we
            # keep them in any case, so the table can be built from them
            # again with --from-raw.
            for raw in raws:
                if raw.exists() and not keep_raw:
                    raw.unlink()

        for number, handler in handlers.items():
            signal.signal(number, handler)

    return table


# ----------------------------------------------------------------------
# Validation plot
# ----------------------------------------------------------------------

def plot_validation(built, *, target_vds=1.2, vsb_idx=0, n_curves=5):
    """
    Intrinsic gain against gm/ID, straight from the freshly built
    arrays. A sanity check on the import, not a design plot.
    """

    import matplotlib.pyplot as plt

    arrays = built["arrays"]
    axes = built["axes"]

    with np.errstate(divide="ignore", invalid="ignore"):
        gm_id = arrays["GM"] / np.abs(arrays["ID"])
        gm_gds = arrays["GM"] / arrays["GDS"]

    vds_idx = int(
        np.argmin(np.abs(axes["VDS"] - target_vds))
    )

    length_indices = np.unique(
        np.linspace(
            0,
            len(axes["L"]) - 1,
            n_curves,
        ).astype(int)
    )

    fig, ax = plt.subplots()

    for l_idx in length_indices:
        ax.plot(
            gm_id[l_idx, vsb_idx, vds_idx, :],
            gm_gds[l_idx, vsb_idx, vds_idx, :],
            label=f"L = {axes['L'][l_idx] * 1e6:.3f} um",
        )

    ax.set_xlabel("$g_m/I_D$ [1/V]")
    ax.set_ylabel("$g_m/g_{ds}$")
    ax.set_xlim(5, 25)
    ax.grid(True)
    ax.legend()

    ax.set_title(
        f"$V_{{DS}}$ = {axes['VDS'][vds_idx]:.2f} V, "
        f"$V_{{SB}}$ = {axes['VSB'][vsb_idx]:.2f} V"
    )

    return fig, ax


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------

def _from_raw_main(argv, prog):
    """Build a table from a RAW file that has already been simulated."""

    # The usage line names --from-raw itself, so the program's name is
    # the command's without it.
    parser = argparse.ArgumentParser(
        prog=prog,
        description=(
            "Build a moslut table (.npz) from an ngspice RAW sweep (binary or "
            "ASCII). With --profile, the device, its grid and its "
            "description come from the PDK profile. Otherwise the device "
            "type, --model, --technology and --width describe the table, "
            "as the RAW file doesn't record them, and a RAW file written "
            "without moslut's plot titles is placed on the grid of the "
            "options, which default to what the old GF180MCU decks swept."
        ),
    )

    parser.add_argument(
        "device_type",
        nargs="?",
        choices=("nfet", "pfet"),
        help="the device type, which --profile gives otherwise",
    )

    parser.add_argument(
        "--from-raw",
        "--raw",
        dest="raw",
        nargs="+",
        required=True,
        metavar="RAW",
        help="input ngspice RAW file(s), binary or ASCII",
    )

    parser.add_argument(
        "--out",
        required=True,
        help="output .npz path",
    )

    parser.add_argument(
        "--profile",
        default=None,
        help="the PDK profile the RAW file was simulated from",
    )

    parser.add_argument(
        "--device",
        default=None,
        help="the device of the profile (needed with --profile)",
    )

    parser.add_argument(
        "--model",
        default=None,
        help="the PDK model name (needed without --profile)",
    )

    parser.add_argument(
        "--technology",
        default=None,
        help="the name of the PDK, such as gf180mcu (needed without "
        "--profile)",
    )

    parser.add_argument(
        "--width",
        type=float,
        default=None,
        help="the width the deck simulated, in m (needed without --profile)",
    )

    parser.add_argument(
        "--device-path",
        default="m.xm1.m0",
        help="the name ngspice gave the device's operating point, without "
        "--profile (default: m.xm1.m0, as in the GF180MCU decks)",
    )

    parser.add_argument(
        "--l-min",
        type=float,
        default=280e-9,
        help="shortest length the deck swept, in m (default: 280e-9)",
    )

    parser.add_argument(
        "--l-max",
        type=float,
        default=10e-6,
        help="bound on the length ladder, in m (default: 10e-6)",
    )

    parser.add_argument(
        "--l-multiplier",
        type=float,
        default=1.05,
        help="geometric length step used by the deck (default: 1.05)",
    )

    parser.add_argument(
        "--vsb",
        default=None,
        help=(
            "comma-separated body-bias points in V, in the order the "
            "deck swept them (default 0,0.2,...,1.2)"
        ),
    )

    parser.add_argument(
        "--corner",
        default=None,
        help="the corner the RAW file was simulated at, e.g. typical, ff, ss "
        "(needed with --profile)",
    )

    parser.add_argument(
        "--float32",
        action="store_true",
        help="store as float32, halving the output file",
    )

    parser.add_argument(
        "--plot",
        action="store_true",
        help="show the gm/gds vs gm/ID validation plot when done",
    )

    parser.add_argument(
        "--quiet",
        action="store_true",
    )

    # "--from-raw --help" would otherwise stop at --from-raw, which wants
    # a file before the help is reached, so we take the help first.
    argv = sorted(argv, key=lambda arg: arg not in ("-h", "--help"))

    args = parser.parse_args(argv)

    # --from-raw takes every word up to the next option, so a device
    # type written after the RAW files ends up among them, and we take
    # it back from there.
    types = [
        raw for raw in args.raw
        if raw in ("nfet", "pfet") and not Path(raw).is_file()
    ]

    if args.device_type is None and len(types) == 1:
        args.device_type = types[0]
        args.raw.remove(types[0])

    missing = [raw for raw in args.raw if not Path(raw).is_file()]

    if missing:
        parser.error(f"no RAW file at {', '.join(missing)}")

    try:
        vsb = [float(v) for v in args.vsb.split(",")] if args.vsb else None

    except ValueError:
        parser.error(f"--vsb takes numbers separated by commas, got {args.vsb}")

    options = dict(
        raw_file=args.raw,
        output_file=args.out,
        dtype="float32" if args.float32 else "float64",
        verbose=not args.quiet,
        VSB_values=vsb,
    )

    # A RAW file doesn't record the corner it was simulated at, so we
    # can't take the device's first corner for it.
    if args.profile and not (args.device and args.corner):
        parser.error(
            "--profile needs --device and --corner, as the RAW file doesn't "
            "record the corner"
        )

    if not args.profile and args.device_type is None:
        parser.error("give the device type (nfet or pfet) or --profile")

    # Without a profile, nothing in the RAW file says which PDK, model
    # or width it was simulated with, and a wrong width would move every
    # width that is sized from the table, so we don't assume them.
    if not args.profile:
        needed = [
            option
            for option, value in (
                ("--model", args.model),
                ("--technology", args.technology),
                ("--width", args.width),
            )
            if value is None
        ]

        if needed:
            parser.error(
                f"without --profile, give {', '.join(needed)}, as the RAW "
                f"file doesn't record them"
            )

    try:
        if args.profile:
            from . import pdk as _pdk

            profile = _pdk.load(args.profile)
            device = profile.device(args.device)

            built = build_lut(
                device_type=device.type,
                device_path=profile.simulator("ngspice").device_path(device),
                L=device.L,
                VGS=device.VGS,
                VDS=device.VDS,
                meta=profile.table_meta(device, args.corner, "ngspice"),
                **{
                    **options,
                    "VSB_values": options["VSB_values"] or device.VSB,
                },
            )

        else:
            built = build_lut(
                device_type=args.device_type,
                device_path=args.device_path,
                model=args.model,
                technology=args.technology,
                W_char=args.width,
                L_min=args.l_min,
                L_max=args.l_max,
                L_multiplier=args.l_multiplier,
                corner=args.corner,
                **options,
            )

    except (ValueError, RuntimeError, OSError) as error:
        print(f"{parser.prog}: {error}", file=sys.stderr)

        return 1

    except KeyboardInterrupt:
        print(f"{parser.prog}: interrupted", file=sys.stderr)

        return 130

    if not args.quiet:
        print()
        print(f"Saved LUT: {built['output_file']}")

    if args.plot:
        import matplotlib.pyplot as plt

        plot_validation(built)
        plt.show()

    return 0


def _run(job):
    """Characterise one (device, corner) and report the table it wrote."""

    simulator, profile, device, corner, options = job

    if simulator == "spectre":
        try:
            from . import spectre

        except ImportError as error:
            raise RuntimeError(
                "This version of moslut has no Spectre path."
            ) from error

        return spectre.characterise(
            profile,
            device,
            corner,
            pdk_root=options["pdk_root"],
            out_dir=options["out_dir"],
            keep_raw=options["keep_raw"],
            warn=spectre._print_warning,
        )

    return characterise(profile, device, corner, **options)


def main(argv=None, *, prog=None):
    argv = list(sys.argv[1:] if argv is None else argv)

    # The old way in, which builds a table from a RAW file that has
    # already been simulated, keeps its own options.
    if any(
        arg.split("=", 1)[0] in ("--from-raw", "--raw") for arg in argv
    ):
        return _from_raw_main(argv, prog)

    parser = argparse.ArgumentParser(
        prog=prog,
        description=(
            "Characterise the devices of a PDK profile: write the deck, "
            "run the simulator, and build and check a table for each "
            "device and corner. To build a table from a RAW file that "
            "has already been simulated, use --from-raw RAW (see "
            "\"--from-raw --help\" for its options)."
        ),
    )

    parser.add_argument(
        "profile",
        metavar="PROFILE",
        help="a shipped profile (such as gf180mcu) or a profile's .toml file",
    )

    parser.add_argument(
        "--device",
        action="append",
        metavar="NAME",
        help="a device of the profile, which can be given more than once "
        "(default: every device)",
    )

    parser.add_argument(
        "--corner",
        action="append",
        metavar="NAME",
        help="a corner, which can be given more than once (default: every "
        "corner of each device)",
    )

    parser.add_argument(
        "--simulator",
        choices=("ngspice", "spectre"),
        default="ngspice",
    )

    parser.add_argument(
        "--pdk-root",
        metavar="DIR",
        default=None,
        help="the folder the PDK is installed in (default: the profile's "
        "pdk_root, else $PDK_ROOT)",
    )

    parser.add_argument(
        "--out",
        metavar="DIR",
        default=".",
        help="the folder the tables go to (default: here)",
    )

    parser.add_argument(
        "--keep-raw",
        action="store_true",
        help="keep the RAW files next to the tables",
    )

    parser.add_argument(
        "--jobs",
        type=int,
        default=1,
        metavar="N",
        help="share each sweep between N ngspice processes (default: 1)",
    )

    parser.add_argument(
        "--ngspice",
        metavar="PATH",
        default=None,
        help="the ngspice to run (default: $MOSLUT_NGSPICE, else ngspice on "
        "PATH)",
    )

    parser.add_argument(
        "--quiet",
        action="store_true",
    )

    args = parser.parse_args(argv)

    if args.jobs < 1:
        parser.error("--jobs must be 1 or more")

    from . import pdk as _pdk

    try:
        profile = _pdk.load(args.profile)
        devices = [profile.device(name) for name in args.device or profile.devices]

        jobs = []

        for device in devices:
            corners = args.corner or list(device.corners)

            for corner in corners:
                # This refuses a corner the device or the simulator
                # setup doesn't have before anything runs.
                profile.table_meta(device, corner, args.simulator)
                profile.simulator(args.simulator).section(corner)

                options = dict(
                    pdk_root=args.pdk_root,
                    out_dir=args.out,
                    keep_raw=args.keep_raw,
                )

                if args.simulator == "ngspice":
                    options.update(
                        jobs=args.jobs,
                        ngspice=args.ngspice,
                        verbose=not args.quiet,
                    )

                jobs.append((args.simulator, profile, device, corner, options))

        for job in jobs:
            table = _run(job)

            print(f"Wrote {table}")

    except (ValueError, RuntimeError, OSError) as error:
        print(f"{parser.prog}: {error}", file=sys.stderr)

        return 1

    except KeyboardInterrupt:
        print(f"{parser.prog}: interrupted", file=sys.stderr)

        return 130

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
