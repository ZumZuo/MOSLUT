"""
Turn ngspice RAW sweeps into a canonical LUT .npz.

One parameterised builder serves both device types. The NFET and PFET
characterisation decks are mirror images of each other -- the PFET
sweeps VSG/VSD/VBS with the source at the top rail -- so the only
difference in processing is the sign applied to the gate and drain node
voltages when recovering the sweep axes, and the sign expected on the
body node. Everything downstream is identical, which is why both
databases end up storing positive magnitudes.

The deck is expected to sweep VSB in the outer loop and L in the inner
loop, appending one DC plot per combination:

    plot 0 -> VSB[0], L[0]
    plot 1 -> VSB[0], L[1]
    ...

The RAW file is streamed one plot at a time, so peak memory is set by
the output arrays rather than by the file: a 750 MB binary sweep imports
in well under a second. Binary RAW ('set filetype=binary' in the deck)
is roughly half the size of ASCII and parses far faster; both are
accepted.

We write the table through database.write(), which is the one writer
in the package, so a table built here follows the format described in
moslut/database.py like any other. In addition to what the sweep gives,
we record the simulator from the Command line of the RAW header and the
name and title of the RAW file as the table's source, when the file
gives them.
"""

import argparse
import re
from pathlib import Path

import numpy as np

from . import database
from .ngspice_raw import iter_raw_plots, raw_format

# The charge-conservation check now lives with the table format. We
# keep both names importable from here for the code that used them.
from .database import CAPACITANCE_ROWS, check_capacitance_rows


# Canonical axis order for every stored array.
AXIS_ORDER = database.AXES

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

# Overlap and junction capacitance. These are NOT part of the
# intrinsic charge matrix: BSIM reports the intrinsic cgd/cgs/cdb/csb
# separately, and the intrinsic cgd correctly falls to zero in
# saturation. The physical terminal capacitance is the sum of the two,
# which is what makes Miller multiplication real.
# Geometry the model reports back. None of these vary with bias, so
# storing them as 4-D arrays would waste tens of megabytes each:
#
#   weff, nf   constant everywhere            -> scalar
#   leff, cgbo vary with the length only      -> 1-D along the L axis
#
# weff matters: it is the width the device physics actually uses, and
# it differs from the drawn width by 2*WINT (20 nm here). Normalising
# current density by the drawn width instead is a systematic error of
# about 0.7%.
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

    # The NFET deck drives the body negative for positive VSB; the
    # PFET deck drives it positive for positive VBS.
    expected_vb = -sign * VSB
    actual_vb = vectors["v(b)"]

    if not np.allclose(actual_vb, expected_vb, atol=1e-9):
        raise ValueError(
            f"Body-bias mismatch in plot {plot_index}: expected "
            f"VB={expected_vb:.3f} V for {body_label}={VSB:.3f} V, "
            f"but got VB={actual_vb[0]:.3f} V. Either the body-bias "
            f"points given here are not the ones the deck swept, or "
            f"the length ladder is not -- the plots are read as one "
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
    # The unique-value checks above cannot see the order, so look at
    # the first drain step directly: the gate must run its whole grid
    # while the drain holds still.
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
            f"{len(vectors['v(g)'])} points; expected "
            f"{expected_points} = {len(VDS)} x {len(VGS)}."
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
    of its first plot, which is the first line of the deck.
    """

    provenance = {}

    command = _raw_command(raw_file)

    if command:
        provenance["simulator"] = command

    # The first line of a deck is a comment, so we leave out the
    # asterisks it starts with. An Xschem netlist puts the schematic's
    # full path there, and as a table may be shared we keep only the
    # file name of any path in it.
    title = (title or "").lstrip("*").strip()
    title = re.sub(r"(?<!\S)(?:[A-Za-z]:)?[\\/]\S*[\\/]([^\\/\s]+)", r"\1", title)

    provenance["source"] = (
        f"{raw_file.name} (title: {title})" if title else raw_file.name
    )

    return provenance


# ----------------------------------------------------------------------
# Builder
# ----------------------------------------------------------------------

def build_lut(
    *,
    raw_file,
    output_file,
    device_type,
    model,
    W_char=2.8e-6,
    L_min=280e-9,
    L_max=10e-6,
    L_multiplier=1.05,
    VSB_values=None,
    technology="gf180mcu",
    corner=None,
    dtype="float64",
    verbose=True,
):
    """
    Read an ngspice RAW sweep, binary or ASCII, and write a canonical
    LUT .npz through database.write().

    The defaults for the width, the length ladder and the body-bias
    points describe the decks in decks/; a deck that sweeps a different
    grid needs the matching values here.

    Parameters
    ----------
    raw_file, output_file : path-like
        The RAW file to read and the table to write, where ".npz" is
        added to an output name that doesn't end in it.

    device_type : {"nfet", "pfet"}
        Selects the sign convention used to recover the sweep axes.

    model : str
        PDK model name, stored as metadata.

    W_char : float
        Device width used in the characterisation deck, in m.

    L_min, L_max, L_multiplier : float
        The geometric length ladder the deck swept.

    VSB_values : array-like, optional
        Body-bias points in increasing order, which is the order the
        deck has to sweep them in.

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

    if VSB_values is None:
        VSB_values = DEFAULT_VSB_VALUES

    raw_file = Path(raw_file)
    output_file = Path(output_file)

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

    VSB = np.atleast_1d(np.asarray(VSB_values, dtype=float))

    # The table stores VSB as an increasing axis and the plots are
    # placed in the order given, so we check this before reading the
    # file rather than have the writer refuse the table at the end.
    if VSB.ndim != 1 or VSB.size == 0 or np.any(np.diff(VSB) <= 0):
        raise ValueError(
            f"The body-bias points must be strictly increasing, got "
            f"{', '.join(f'{value:g}' for value in VSB.ravel())} V. The "
            f"deck has to sweep them in that order too."
        )

    log(f"Reading {raw_file} ({raw_format(raw_file)})")

    plots = iter_raw_plots(raw_file)

    first_plot = next(plots, None)

    if first_plot is None:
        raise ValueError(f"{raw_file} contains no plots.")

    provenance = _raw_provenance(raw_file, first_plot["title"])

    # ------------------------------------------------------------------
    # Axes
    # ------------------------------------------------------------------

    L = make_geometric_axis(L_min, L_max, L_multiplier)

    first = first_plot["vectors"]

    VGS = np.unique(sign * first["v(g)"])
    VDS = np.unique(sign * first["v(d)"])

    # Read with the wrong sign convention, every gate and drain voltage
    # comes out negative. Caught here because the per-plot checks would
    # otherwise report it as something else.
    if VGS[-1] <= 0.0 and VDS[-1] <= 0.0 and (VGS[0] < 0.0 or VDS[0] < 0.0):
        other = "an NFET" if device_type == "pfet" else "a PFET"

        raise ValueError(
            f"Read as {device_type}, {raw_file} has no positive gate or "
            f"drain voltage: the gate runs {VGS[0]:.3f} to "
            f"{VGS[-1]:.3f} V and the drain {VDS[0]:.3f} to "
            f"{VDS[-1]:.3f} V. It looks like {other} sweep."
        )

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
    # Fill, VSB outer and L inner, matching the deck's loop order
    # ------------------------------------------------------------------

    shape = (n_l, n_vsb, n_vds, n_vgs)

    # Which optional quantities did this deck actually record?
    available = set(first)

    wanted = dict(DEVICE_VECTORS)

    for name, vector_name in OPTIONAL_DEVICE_VECTORS.items():
        if vector_name in available:
            wanted[name] = vector_name

    for name, parameter in OPTIONAL_INSTANCE_PARAMETERS.items():
        vector_name = f"@m.xm1.m0[{parameter}]"

        if vector_name in available:
            wanted[name] = vector_name

    for name, parameter in INSTANCE_PARAMETERS.items():
        wanted[name] = f"@m.xm1.m0[{parameter}]"

    missing = [
        name
        for name in sorted(
            set(OPTIONAL_DEVICE_VECTORS)
            | set(OPTIONAL_INSTANCE_PARAMETERS)
        )
        if name not in wanted
    ]

    arrays = {
        name: np.empty(shape, dtype=storage)
        for name in wanted
    }

    geometry = {name: [] for name in GEOMETRY_VECTORS}
    per_length = {name: np.full(n_l, np.nan) for name in LENGTH_VECTORS}

    seen = 0

    for plot_index, plot in enumerate(
        _chain(first_plot, plots)
    ):
        if plot_index >= expected_plots:
            raise ValueError(
                f"The RAW file holds more than the expected "
                f"{expected_plots} plots ({n_l} L values x {n_vsb} "
                f"VSB values). Check L_multiplier: the deck and this "
                f"builder must agree on the length ladder."
            )

        # VSB outer, L inner, matching the deck's loop order.
        vsb_idx, l_idx = divmod(plot_index, n_l)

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

        # Geometry: bias-independent, so one sample per plot is
        # enough, but check the whole vector really is constant.
        for name, vector_name in GEOMETRY_VECTORS.items():
            if vector_name not in vectors:
                continue

            values = vectors[vector_name]

            if not np.allclose(values, values[0], rtol=1e-9):
                raise ValueError(
                    f"Plot {plot_index}: {name} varies with bias "
                    f"({values.min():g} to {values.max():g}), which "
                    f"contradicts it being device geometry."
                )

            geometry[name].append(float(values[0]))

        for name, vector_name in LENGTH_VECTORS.items():
            if vector_name not in vectors:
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
                f"({values.min():g} to {values.max():g}); it is "
                f"expected to be one value for the whole sweep."
            )

        extras[name] = float(values[0])

    for name, values in per_length.items():
        if np.all(np.isnan(values)):
            continue

        if np.any(np.isnan(values)):
            raise ValueError(
                f"{name} was not recorded at every length; "
                f"{int(np.sum(np.isnan(values)))} of {n_l} are "
                f"missing."
            )

        extras[name] = values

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

    # ------------------------------------------------------------------
    # Integrity
    # ------------------------------------------------------------------

    report = check_capacitance_rows(arrays)

    log()
    log("Capacitance-matrix charge conservation")
    log("--------------------------------------")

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
        meta={
            "device_type": device_type,
            "technology": technology,
            "model": model,
            "corner": corner if corner is not None else "unspecified",
            "W": W_char,
            "W_eff": extras.get("W_EFF"),
            "nf": extras.get("NF"),
            **provenance,
        },
        dtype=storage.name,
    )

    log()
    log(f"Saved LUT: {output_file}")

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

def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(
        prog=prog,
        description=(
            "Build a MOS LUT .npz from an ngspice RAW sweep (binary or "
            "ASCII). The grid options default to what the decks in "
            "decks/ sweep."
        ),
    )

    parser.add_argument(
        "device_type",
        choices=("nfet", "pfet"),
    )

    parser.add_argument(
        "--raw",
        required=True,
        help="input ngspice RAW file, binary or ASCII",
    )

    parser.add_argument(
        "--out",
        required=True,
        help="output .npz path",
    )

    parser.add_argument(
        "--model",
        default=None,
        help="PDK model name (default: <device_type>_03v3)",
    )

    parser.add_argument(
        "--technology",
        default="gf180mcu",
    )

    parser.add_argument(
        "--width",
        type=float,
        default=2.8e-6,
        help="characterisation width in m (default: 2.8e-6)",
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
        help="corner name recorded as metadata, e.g. typical, ff, ss",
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

    args = parser.parse_args(argv)

    built = build_lut(
        raw_file=args.raw,
        output_file=args.out,
        device_type=args.device_type,
        model=args.model or f"{args.device_type}_03v3",
        technology=args.technology,
        W_char=args.width,
        L_min=args.l_min,
        L_max=args.l_max,
        L_multiplier=args.l_multiplier,
        VSB_values=(
            [float(v) for v in args.vsb.split(",")]
            if args.vsb
            else None
        ),
        corner=args.corner,
        dtype="float32" if args.float32 else "float64",
        verbose=not args.quiet,
    )

    if args.plot:
        import matplotlib.pyplot as plt

        plot_validation(built)
        plt.show()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
