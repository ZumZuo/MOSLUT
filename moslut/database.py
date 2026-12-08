"""
This module defines the table format, which is what a moslut database
must hold, and gives us a way to write a table and a way to check one.

We treat the database as the contract between a simulator and the rest
of this package, as nothing above this module needs to know which
simulator or which Process Design Kit (PDK) produced the numbers, only
that the file follows the conventions below. Therefore, a table built by
moslut's own characterisation, one imported from another tool's files
and one written with write() are the same thing. The format is also
described in docs/table-format.md for someone who is bringing their own
data.

The file
--------
The file is a NumPy .npz archive where the names are case-sensitive,
with the descriptive members in lower case and the numerical ones in
upper case. It must have:

    device_type           "nfet" or "pfet"
    L, VSB, VDS, VGS      the axes, which are 1-D and strictly increasing
    W                     the drawn width the device was simulated at
    ID, GM, GDS           on the grid (len(L), len(VSB), len(VDS),
                          len(VGS)), indexed in that order

Everything else is optional, and a feature that needs an array which
the table doesn't carry says so when it is used. The optional members
are the other grid arrays in QUANTITIES, the geometry that the model
reports back (W_EFF and NF, and L_EFF and CGBO along the length axis)
and the descriptive members in METADATA. A file written here has
"schema" set to 2, while a file without it is a first-generation table
which is read in the same way.

Conventions
-----------
We use SI units throughout, so lengths are in metres, voltages in
volts, currents in amperes, conductances in siemens, capacitances in
farads and charges in coulombs.

Both polarities are stored as positive magnitudes on source-referenced
axes. For a PFET, VGS means V_SG, VDS means V_SD and VSB means V_BS, and
ID, GM, GDS, GMB, VTH and VDSAT are positive exactly as they are for an
NFET.

Currents, conductances, capacitances and charges are those of the whole
device at the width W and not per unit width.

Capacitance can be stored in two forms, and a table may carry either or
both of them:

    parts    This is what a BSIM model reports in ngspice. We have the
             intrinsic matrix C_xy = dQ_x/dV_y (CGG to CBB) with the
             signs that the model gives, where the diagonal entries are
             positive, the gate row's other entries are negative and
             every row sums to zero. Separately from it and as positive
             values, we have the gate overlaps CGDO and CGSO and the
             junction capacitances CAPBD and CAPBS.

    totals   These are the positive capacitances between two
             terminals with the overlap and the junction already
             included, CGG_TOT, CGD_TOT, CGS_TOT, CGB_TOT, CDB_TOT and
             CSB_TOT, which is the form a table may carry when it comes
             from a CSV export or another tool that adds the parts up
             itself. They are moslut's own sums, so CGD_TOT is
             |CGD| + CGDO, CGS_TOT is |CGS| + CGSO, CDB_TOT is
             |CDB| + CAPBD, CSB_TOT is |CSB| + CAPBS and CGG_TOT is
             CGG + CGSO + CGDO.

A total that is stored is used as it is, and one that isn't stored is
assembled from the parts when they are all there. A node total such as
the drain's C_dd or the source's C_ss is not a terminal-to-terminal
capacitance, as it also holds the gate overlap and the other junction,
so it must not be stored as CDB_TOT or CSB_TOT.
"""

from __future__ import annotations

import datetime
import os
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import scales


__all__ = [
    "SCHEMA",
    "AXES",
    "REQUIRED",
    "QUANTITIES",
    "METADATA",
    "Quantity",
    "write",
    "describe",
    "check",
    "check_capacitance_rows",
    "format_description",
    "Report",
]


SCHEMA = 2

# This is the index order of every grid array, and nothing in the
# package reorders it.
AXES = ("L", "VSB", "VDS", "VGS")

AXIS_UNITS = {"L": "m", "VSB": "V", "VDS": "V", "VGS": "V"}

# What each axis is, which the interface shows beside it. The voltages of
# a PFET are stored as magnitudes, so its VGS is the source-gate voltage
# and so on.
AXIS_MEANINGS = {
    "L": "drawn channel length",
    "VSB": "source-bulk voltage (bulk-source on a PFET)",
    "VDS": "drain-source voltage (source-drain on a PFET)",
    "VGS": "gate-source voltage (source-gate on a PFET)",
}


# ----------------------------------------------------------------------
# What a table may carry
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class Quantity:
    """One array on the grid."""

    array: str    # the member's name in the file, such as "GMB"
    unit: str
    group: str
    meaning: str

    @property
    def key(self):
        """The name it is asked for by, as in lut.get("gmb")."""

        return self.array.lower()


def _matrix():
    names = {"G": "gate", "D": "drain", "S": "source", "B": "bulk"}

    return tuple(
        Quantity(
            f"C{row}{column}",
            "F",
            "matrix",
            f"intrinsic dQ_{names[row]}/dV_{names[column]}",
        )
        for row in "GDSB"
        for column in "GDSB"
    )


QUANTITIES = (
    Quantity("ID", "A", "required", "drain current"),
    Quantity("GM", "S", "required", "transconductance"),
    Quantity("GDS", "S", "required", "output conductance"),

    Quantity("GMB", "S", "bias", "body transconductance"),
    Quantity("VTH", "V", "bias", "threshold voltage"),
    Quantity("VOV", "V", "bias", "effective gate overdrive (vgsteff in BSIM)"),
    Quantity("VDSAT", "V", "bias", "the model's saturation voltage"),
    Quantity("VDSEFF", "V", "bias", "the model's effective drain voltage"),
    Quantity("ISUB", "A", "bias", "impact-ionisation substrate current"),
    Quantity("QINV", "C", "bias", "inversion charge"),

    *_matrix(),

    Quantity("QG", "C", "charge", "gate charge"),
    Quantity("QD", "C", "charge", "drain charge"),
    Quantity("QS", "C", "charge", "source charge"),
    Quantity("QB", "C", "charge", "bulk charge"),

    Quantity("CGDO", "F", "extrinsic", "gate-drain overlap capacitance"),
    Quantity("CGSO", "F", "extrinsic", "gate-source overlap capacitance"),
    Quantity("CAPBD", "F", "extrinsic", "drain-bulk junction capacitance"),
    Quantity("CAPBS", "F", "extrinsic", "source-bulk junction capacitance"),

    Quantity("CGG_TOT", "F", "total", "total gate capacitance"),
    Quantity("CGD_TOT", "F", "total", "total gate-drain capacitance"),
    Quantity("CGS_TOT", "F", "total", "total gate-source capacitance"),
    Quantity("CGB_TOT", "F", "total", "total gate-bulk capacitance"),
    Quantity("CDB_TOT", "F", "total", "total drain-bulk capacitance"),
    Quantity("CSB_TOT", "F", "total", "total source-bulk capacitance"),

    Quantity(
        "STH", "A^2/Hz", "noise",
        "thermal noise density of the drain current",
    ),
    Quantity(
        "SFL", "A^2/Hz", "noise",
        "flicker noise density of the drain current at 1 Hz",
    ),
)

BY_ARRAY = {quantity.array: quantity for quantity in QUANTITIES}
BY_KEY = {quantity.key: quantity for quantity in QUANTITIES}

REQUIRED = tuple(
    quantity.array for quantity in QUANTITIES if quantity.group == "required"
)

# This is the geometry which varies with the length only, so it has one
# value per entry of L.
PER_LENGTH = {
    "L_EFF": ("m", "effective channel length"),
    "CGBO": ("F", "gate-bulk overlap capacitance, which is CGBO * L_eff"),
}

CAPACITANCE_ROWS = {
    "Gate": ("CGG", "CGD", "CGS", "CGB"),
    "Drain": ("CDG", "CDD", "CDS", "CDB"),
    "Source": ("CSG", "CSD", "CSS", "CSB"),
    "Bulk": ("CBG", "CBD", "CBS", "CBB"),
}

# Here we list each total along with the parts that make it up when it
# isn't stored. The intrinsic terms involved are negative by convention,
# so the physical capacitance is the sum of the magnitudes.
#
# The gate total has three parts. We leave Cgbo out of it as it is
# about 2.8e-20 F on the device this was written against, which is five
# orders of magnitude below the others, and it scales with the length
# rather than the width.
TOTALS_FROM_PARTS = {
    "cgd_tot": ("cgd", "cgdo"),
    "cgs_tot": ("cgs", "cgso"),
    "cdb_tot": ("cdb", "capbd"),
    "csb_tot": ("csb", "capbs"),
    "cgg_tot": ("cgg", "cgso", "cgdo"),
}


# member name -> (the key which write() takes, its type, what it is)
METADATA = {
    "device_type": ("device_type", str, '"nfet" or "pfet"'),
    "technology": ("technology", str, "the PDK the device belongs to"),
    "device": ("device", str, "the device's name as a person would say it"),
    "model": (
        "model", str,
        "the model or subcircuit name the simulator was given",
    ),
    "corner": ("corner", str, "the process corner"),

    "W": ("W", float, "the drawn width the device was simulated at, in m"),
    "W_EFF": ("W_eff", float, "the width the model computes with, in m"),
    "NF": ("nf", float, "the number of fingers"),

    "vdd": ("vdd", float, "the nominal supply for this device, in V"),
    "temperature": (
        "temperature", float,
        "the simulation temperature, in degrees C",
    ),

    "avt": (
        "avt", float,
        "the threshold mismatch coefficient of one device, in V*m",
    ),
    "abeta": (
        "abeta", float,
        "the current-factor mismatch coefficient of one device, in m",
    ),
    "mismatch_dl": (
        "mismatch_dl", float,
        "the length subtracted to get the mismatch area, in m",
    ),
    "mismatch_dw": (
        "mismatch_dw", float,
        "the width subtracted to get the mismatch area, in m",
    ),

    "simulator": ("simulator", str, "the simulator and its version"),
    "source": ("source", str, "where the numbers came from"),
    "profile": ("profile", str, "the PDK profile the table was built from"),
    "profile_sha256": ("profile_sha256", str, "the hash of that profile"),
    "created": (
        "created", str,
        "the date and time the table was written, in UTC",
    ),
    "generator": ("generator", str, "the moslut version that wrote it"),
    "notes": ("notes", str, "anything else worth keeping"),
}

_META_BY_KEY = {
    key.lower(): (member, kind) for member, (key, kind, _) in METADATA.items()
}

_DEVICE_TYPES = ("nfet", "pfet")

# These are the process constants a table may carry, named as DesignKit
# names them.
CONSTANTS = ("avt", "abeta", "mismatch_dl", "mismatch_dw")

PROVENANCE = (
    "simulator",
    "source",
    "profile",
    "profile_sha256",
    "created",
    "generator",
    "notes",
)

# A value outside these bounds is not a MOSFET dimension in metres or a
# bias in volts. They are there to catch the usual slip, which is
# writing micrometres where metres belong, and they are wide enough to
# not rule out any real device.
_LENGTH_BOUNDS = (1e-9, 1e-3)


def _meant_in(kind, values, bounds, unit, order=("u", "n")):
    """
    The sentence that says a value is in SI units, with the value itself
    at the scale that brings it inside `bounds` as the example, such as
    "Lengths are in SI units, so 0.3 um is 0.3e-6." for an L axis that
    starts at 0.3, rather than a fixed example.
    """

    suffix = scales.meant(values, *bounds, order=order)

    if suffix is None:
        return f"{kind} are in SI units."

    return (
        f"{kind} are in SI units, so "
        f"{scales.in_si(values[0], suffix, unit)}."
    )


def _and_list(names, conjunction="and"):
    """Join names as "a", "a and b" or "a, b and c"."""

    names = list(names)

    if len(names) < 2:
        return "".join(names)

    return f"{', '.join(names[:-1])} {conjunction} {names[-1]}"


def _signed_sweep(name, axis):
    """
    Return the reason a VGS or VDS axis that lies wholly at or below
    zero can't be right, or None when it doesn't.
    """

    if name not in ("VGS", "VDS") or not len(axis) or axis[-1] > 0:
        return None

    return (
        f"The {name} axis runs from {_engineering(axis[0], 'V')} to "
        f"{_engineering(axis[-1], 'V')}. Voltages are stored as "
        f"magnitudes for either polarity, so a PFET's signed sweep must "
        f"be negated, and the axis and the arrays along it reversed."
    )
_WIDTH_BOUNDS = (1e-9, 1e-1)
_VOLTAGE_BOUND = 1e3


# ----------------------------------------------------------------------
# Writing
# ----------------------------------------------------------------------

def _as_axis(name, values):
    axis = np.atleast_1d(np.asarray(values, dtype=float))

    if axis.ndim != 1 or axis.size == 0:
        raise ValueError(
            f"The {name} axis must be a non-empty 1-D sequence, got an "
            f"array of shape {np.shape(values)}."
        )

    if not np.all(np.isfinite(axis)):
        raise ValueError(f"The {name} axis contains NaN or infinity.")

    if axis.size > 1 and not np.all(np.diff(axis) > 0):
        raise ValueError(
            f"The {name} axis must be strictly increasing. Sort it, and "
            f"reorder the arrays along that dimension to match."
        )

    if name == "L":
        low, high = _LENGTH_BOUNDS

        if axis[0] < low or axis[-1] > high:
            raise ValueError(
                f"The L axis runs from {axis[0]:g} to {axis[-1]:g}, which "
                f"is not a channel length in metres. "
                + _meant_in(
                    "Lengths", [axis[0], axis[-1]], scales.LENGTHS, "m",
                )
            )

    elif np.max(np.abs(axis)) > _VOLTAGE_BOUND:
        top = float(np.max(np.abs(axis)))

        raise ValueError(
            f"The {name} axis reaches {top:g}, which is not a bias in "
            f"volts. "
            + _meant_in("Voltages", [top], (0, _VOLTAGE_BOUND), "V", ("m",))
        )

    # A VGS axis may start below zero and a VSB axis may hold a forward
    # body bias, but a drain sweep that never rises above zero can only
    # be the signed sweep of a PFET.
    if name == "VDS" and _signed_sweep(name, axis):
        raise ValueError(_signed_sweep(name, axis))

    return axis


def _clean_meta(meta):
    """
    We take the meta keys in any case and return {member name: value}
    after checking each one.
    """

    members = {}
    seen = set()

    for key, value in meta.items():
        if str(key).lower() in seen:
            raise ValueError(f"'{key}' was given twice in meta.")

        seen.add(str(key).lower())

        if value is None:
            continue

        known = _META_BY_KEY.get(str(key).lower())

        if known is None:
            raise ValueError(
                f"'{key}' is not something a table records. The names "
                f"are: {', '.join(k for k, _, _ in METADATA.values())}. "
                f"Free text goes in 'notes'."
            )

        member, kind = known

        if kind is float:
            try:
                number = float(value)

            except (TypeError, ValueError) as error:
                raise ValueError(
                    f"'{key}' must be a number, got {value!r}."
                ) from error

            if not np.isfinite(number):
                raise ValueError(f"'{key}' must be finite, got {value!r}.")

            members[member] = number

        else:
            members[member] = str(value)

    for required in ("device_type", "W"):
        if required not in members:
            raise ValueError(
                f"meta must give '{required}', which is "
                f"{METADATA[required][2]}."
            )

    device_type = members["device_type"].strip().lower()

    if device_type not in _DEVICE_TYPES:
        raise ValueError(
            f"device_type must be 'nfet' or 'pfet', not "
            f"'{members['device_type']}'."
        )

    members["device_type"] = device_type

    low, high = _WIDTH_BOUNDS

    for name in ("W", "W_EFF"):
        if name in members and not low <= members[name] <= high:
            raise ValueError(
                f"{name}={members[name]:g} is not a device width in "
                f"metres. "
                + _meant_in("Widths", [members[name]], scales.WIDTHS, "m")
            )

    if "NF" in members and members["NF"] < 1:
        raise ValueError(f"nf={members['NF']:g} must be at least 1.")

    if "vdd" in members and not 0 < members["vdd"] <= _VOLTAGE_BOUND:
        raise ValueError(
            f"vdd={members['vdd']:g} is not a supply voltage in volts."
        )

    return members


def write(path, *, axes, arrays, meta, dtype="float32"):
    """
    Write a database.

    Parameters
    ----------
    path : path-like
        The file to write, which normally ends in .npz. We write it
        under another name first and rename it once it is complete, so
        an interrupted write doesn't leave half a file behind.

    axes : dict
        "L" in metres and "VSB", "VDS" and "VGS" in volts, which make
        up the grid. Each one is 1-D and strictly increasing, and the
        voltages are source-referenced magnitudes for either polarity.

    arrays : dict
        Array name -> values on the grid, of shape (len(L), len(VSB),
        len(VDS), len(VGS)). "ID", "GM" and "GDS" are required and the
        other names are those in QUANTITIES. "L_EFF" and "CGBO" take
        one value per length. The names are matched without regard to
        case.

    meta : dict
        "device_type" ("nfet" or "pfet") and "W" (the drawn width in
        metres) are required. The other keys are those in METADATA,
        which are technology, device, model, corner, W_eff, nf, vdd and
        temperature, the mismatch constants avt, abeta, mismatch_dl and
        mismatch_dw, and the provenance fields simulator, source,
        profile, profile_sha256 and notes, while created and generator
        are filled in when they are not given.

    dtype : {"float32", "float64"}
        The storage precision of the grid arrays. float32 halves the
        file and the memory it takes once loaded, and it still carries
        about seven significant digits. The axes and the geometry are
        float64 whatever this is.

    Returns
    -------
    pathlib.Path
        The file that was written.

    We check the structure here, which covers the names, the shapes,
    the monotonic axes and the plausibility of the units, and a table
    that fails is not written. Whether the numbers themselves look
    right is left to check().
    """

    path = Path(path)

    storage = np.dtype(dtype)

    if storage not in (np.dtype("float64"), np.dtype("float32")):
        raise ValueError(
            f"dtype must be 'float64' or 'float32', got '{dtype}'."
        )

    given_axes = {}

    for name, values in axes.items():
        if str(name).upper() in given_axes:
            raise ValueError(f"The {str(name).upper()} axis was given twice.")

        given_axes[str(name).upper()] = values

    absent = [name for name in AXES if name not in given_axes]
    unknown = [name for name in given_axes if name not in AXES]

    if absent or unknown:
        faults = []

        if absent:
            faults.append(
                f"{_and_list(absent)} "
                f"{'is' if len(absent) == 1 else 'are'} missing"
            )

        if unknown:
            faults.append(
                f"{_and_list(unknown)} "
                f"{'is not an axis' if len(unknown) == 1 else 'are not axes'}"
            )

        raise ValueError(
            f"axes must hold exactly {_and_list(AXES)}, where "
            f"{' and '.join(faults)}."
        )

    grid = {name: _as_axis(name, given_axes[name]) for name in AXES}
    shape = tuple(len(grid[name]) for name in AXES)

    members = _clean_meta(meta)

    data = {}

    for name, values in arrays.items():
        member = str(name).upper()

        if member in data:
            raise ValueError(f"'{member}' was given more than once.")

        if member in PER_LENGTH:
            values = np.asarray(values, dtype=float)

            if values.shape != (shape[0],):
                raise ValueError(
                    f"{member} has shape {values.shape}, but it takes "
                    f"one value per length, so ({shape[0]},)."
                )

            data[member] = values
            continue

        if member not in BY_ARRAY:
            raise ValueError(
                f"'{name}' is not an array a table carries. The names "
                f"are: {', '.join(BY_ARRAY)}, and per length "
                f"{', '.join(PER_LENGTH)}."
            )

        values = np.asarray(values)

        if values.shape != shape:
            raise ValueError(
                f"{member} has shape {values.shape}, but the axes make "
                f"the grid {shape}. Arrays are indexed "
                f"[{', '.join(AXES)}]."
            )

        if not np.issubdtype(values.dtype, np.number) or np.iscomplexobj(
            values
        ):
            raise ValueError(f"{member} must hold real numbers.")

        data[member] = values.astype(storage, copy=False)

    missing = [name for name in REQUIRED if name not in data]

    if missing:
        raise ValueError(
            f"A table needs {_and_list(REQUIRED)}, and "
            f"{_and_list(missing)} {'is' if len(missing) == 1 else 'are'} "
            f"missing."
        )

    # The time of day is there so that of two tables written on the same
    # day, moslut.corners can tell which is the newer.
    members.setdefault(
        "created",
        datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
    )

    if "generator" not in members:
        from . import __version__

        members["generator"] = f"moslut {__version__}"

    path.parent.mkdir(parents=True, exist_ok=True)

    # numpy appends ".npz" to a name that lacks it but not to an open
    # file, so we write through a handle to keep the name as it was
    # given.
    partial = path.with_name(path.name + ".partial")

    try:
        with partial.open("wb") as handle:
            np.savez_compressed(
                handle,
                schema=SCHEMA,
                **members,
                **grid,
                **data,
            )

        os.replace(partial, path)

    finally:
        if partial.exists():
            partial.unlink()

    return path


# ----------------------------------------------------------------------
# Reading the description of a table without its data
# ----------------------------------------------------------------------

def _read_header(handle):
    version = np.lib.format.read_magic(handle)

    if version == (1, 0):
        shape, _, dtype = np.lib.format.read_array_header_1_0(handle)
    else:
        shape, _, dtype = np.lib.format.read_array_header_2_0(handle)

    return shape, dtype


# These are what reading a damaged or unreadable archive raises, as
# opposed to a mistake in moslut. describe(), check() and `moslut info`
# all catch this one set.
UNREADABLE = (OSError, EOFError, zipfile.BadZipFile, zlib.error)


def _not_a_table(path, reason):
    return ValueError(f"{path} is not a moslut table: {reason}")


def unreadable(path, error):
    """
    Return the ValueError that says the file at `path` can't be read,
    naming the file, for an `error` in UNREADABLE.
    """

    # An OSError names the file itself, which we do once in front.
    reason = (
        getattr(error, "strerror", None)
        or str(error).rstrip(".")
        or type(error).__name__
    )

    if str(path) in reason:
        return ValueError(f"{reason}.")

    return ValueError(f"{path} cannot be read: {reason}.")


def describe(path):
    """
    Describe a table without loading its data.

    We only read the small members, which are the descriptive ones, the
    axes and the geometry, and for each grid array we only read its
    header. This takes milliseconds even on a 550 MB file, so MOSLUT
    uses it to refuse a malformed file before loading any of its data,
    and `moslut info` prints what it gives.

    Returns
    -------
    dict
        "path", "schema" and "size_bytes", then the descriptive members
        under the keys that write() takes ("device_type", "technology",
        "device", "model", "corner", "W", "W_eff", "nf", "vdd" and
        "temperature"), which are None where the table doesn't say.
        "constants" and "provenance" hold only what is recorded. "axes"
        and "shape" give the grid, "arrays" the grid arrays that moslut
        knows in file order, "per_length" the geometry along the length
        axis and "dtype" the storage type of the grid arrays. "unused"
        lists the members that moslut doesn't read, and "defects" what
        is wrong with the file's structure.

    A file that is not a table at all, or that can't be read, raises
    ValueError naming the file. A table with a defect that can still be
    described is returned with the defect listed, and MOSLUT refuses to
    load such a file.
    """

    path = Path(path)

    if path.is_dir():
        raise _not_a_table(path, "it is a directory, not a table file.")

    if not path.is_file():
        raise FileNotFoundError(f"No file at {path}.")

    try:
        archive = zipfile.ZipFile(path)

    except zipfile.BadZipFile as error:
        raise _not_a_table(path, "it is not an .npz archive.") from error

    except UNREADABLE as error:
        raise unreadable(path, error) from error

    headers = {}
    small = {}

    with archive:
        for entry in archive.namelist():
            if not entry.endswith(".npy"):
                continue

            name = entry[: -len(".npy")]

            try:
                with archive.open(entry) as handle:
                    shape, dtype = _read_header(handle)

                headers[name] = (shape, dtype)

                # The scalars and the 1-D members are the description,
                # so they are all we read here, and we never load a
                # pickled object.
                if len(shape) <= 1 and not dtype.hasobject:
                    with archive.open(entry) as handle:
                        small[name] = np.lib.format.read_array(
                            handle,
                            allow_pickle=False,
                        )

            except (ValueError, *UNREADABLE) as error:
                raise _not_a_table(
                    path,
                    f"its member '{name}' cannot be read ({error}).",
                ) from error

    for name in ("device_type", *AXES, "W", *REQUIRED):
        if name not in headers:
            raise _not_a_table(path, f"it has no '{name}'.")

    defects = []

    def text(member):
        if member not in small or small[member].ndim != 0:
            return None

        value = small[member].item()

        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")

        return str(value)

    def number(member):
        if member not in small or small[member].ndim != 0:
            return None

        try:
            return float(small[member])

        except (TypeError, ValueError):
            defects.append(f"'{member}' is not a number.")
            return None

    info = {
        "path": path,
        "size_bytes": path.stat().st_size,
        "schema": 1,
    }

    if "schema" in small:
        try:
            info["schema"] = int(small["schema"])

        except (TypeError, ValueError):
            defects.append("'schema' is not an integer.")

    if info["schema"] > SCHEMA:
        defects.append(
            f"it is schema {info['schema']}, which is newer than the "
            f"schema {SCHEMA} that this version of moslut reads."
        )

    for member, (key, kind, _) in METADATA.items():
        if key in CONSTANTS or key in PROVENANCE:
            continue

        info[key] = text(member) if kind is str else number(member)

    if info["device_type"] is not None:
        info["device_type"] = info["device_type"].strip().lower()

    if info["device_type"] not in _DEVICE_TYPES:
        defects.append(
            f"device_type must be 'nfet' or 'pfet', not "
            f"{info['device_type']!r}."
        )

    # MOSLUT reads these three as numbers, so one that isn't a single
    # number is a defect rather than something we leave out.
    for member in ("W", "W_EFF", "NF"):
        if member in headers and info[METADATA[member][0]] is None:
            defects.append(f"{member} is not a single number.")

    if info["W"] is not None and not info["W"] > 0:
        defects.append(f"W is {info['W']:g}, but a width must be positive.")

    info["constants"] = {}

    for key in CONSTANTS:
        value = number(key)

        if value is not None:
            info["constants"][key] = value

    info["provenance"] = {}

    for key in PROVENANCE:
        value = text(key)

        if value is not None:
            info["provenance"][key] = value

    axes = {}

    for name in AXES:
        if name in small and small[name].ndim == 1:
            axes[name] = np.asarray(small[name], dtype=float)
        else:
            defects.append(f"the {name} axis is not 1-D.")
            axes[name] = np.zeros(0)
            continue

        # MOSLUT refuses these too, and listing them here lets check()
        # and `moslut info` say so with the file's name.
        if not len(axes[name]):
            defects.append(f"the {name} axis is empty.")
        elif not np.all(np.isfinite(axes[name])):
            defects.append(f"the {name} axis holds NaN or infinity.")
        elif not np.all(np.diff(axes[name]) > 0):
            defects.append(f"the {name} axis is not strictly increasing.")

    info["axes"] = axes
    info["shape"] = tuple(len(axes[name]) for name in AXES)

    arrays = []
    per_length = []
    unused = []
    dtypes = set()

    for name, (shape, dtype) in headers.items():
        if name in BY_ARRAY:
            arrays.append(name)
            dtypes.add(dtype)

            if tuple(shape) != info["shape"]:
                defects.append(
                    f"{name} has shape {tuple(shape)}, but the axes make "
                    f"the grid {info['shape']}."
                )

            if dtype.kind not in "fiu":
                defects.append(f"{name} holds {dtype}, not real numbers.")

        elif name in PER_LENGTH:
            per_length.append(name)

            if tuple(shape) != info["shape"][:1]:
                defects.append(
                    f"{name} has shape {tuple(shape)}, but it takes one "
                    f"value per length, so {info['shape'][:1]}."
                )

        elif name not in METADATA and name not in AXES and name != "schema":
            unused.append(name)

    info["arrays"] = arrays
    info["per_length"] = per_length
    info["unused"] = unused

    info["dtype"] = (
        str(dtypes.pop()) if len(dtypes) == 1
        else "mixed" if dtypes
        else None
    )

    info["defects"] = defects

    return info


# ----------------------------------------------------------------------
# Checking
# ----------------------------------------------------------------------

def check_capacitance_rows(
    arrays,
    *,
    tolerance=None,
    absolute_floor=1e-21,
):
    """
    Check charge conservation, which requires every row of the
    intrinsic capacitance matrix to sum to zero.

    We return a dict of row name -> {"absolute", "relative", "ok"} for
    each row whose four entries are all in `arrays`. The relative figure
    ignores terms below 1e-18 F as they are numerical noise rather than
    capacitance.

    The tolerance defaults to ten thousand times the epsilon of the
    storage dtype, so a float32 database is judged against the round-off
    of float32 rather than that of float64.

    A row is flagged only when it fails both tests. Relative residuals
    a few orders above the float64 epsilon show up wherever the four
    terms nearly cancel, and on the GF180 data this was written against
    the source row reaches 2.6e-12 relative at an absolute residual of
    1.5e-29 F. That is twelve orders below a femtofarad, so it is
    round-off rather than a modelling or an import error. Requiring the
    absolute residual to be meaningful as well keeps the check sensitive
    to real corruption without raising false alarms.
    """

    report = {}

    for name, keys in CAPACITANCE_ROWS.items():
        if not all(key in arrays for key in keys):
            continue

        terms = [arrays[key] for key in keys]

        row_tolerance = tolerance

        if row_tolerance is None:
            # We calibrate to the storage precision, as a float32
            # database can't cancel better than its own epsilon, which
            # is about 1.2e-7, so a float64 tolerance would flag every
            # row.
            row_tolerance = 1e4 * np.finfo(terms[0].dtype).eps

        row_sum = sum(terms)

        scale = np.maximum.reduce([np.abs(term) for term in terms])

        meaningful = scale > 1e-18

        if np.any(meaningful):
            relative = float(
                np.max(np.abs(row_sum[meaningful]) / scale[meaningful])
            )
        else:
            relative = 0.0

        absolute = float(np.max(np.abs(row_sum)))

        report[name] = {
            "absolute": absolute,
            "relative": relative,
            "ok": bool(
                relative <= row_tolerance or absolute <= absolute_floor
            ),
        }

    return report


@dataclass
class Report:
    """
    What check() found.

    info      describe()'s account of the file, or None when the file
              could not be described at all
    offers    (feature, available, detail) for each thing a table can
              be asked for
    problems  (severity, message), where the severity is one of
              "error", "warning" and "note". An error means that the
              table can't be used, a warning that some of its numbers
              look wrong, and a note is only for information.
    """

    path: Path
    info: dict | None = None
    offers: list = field(default_factory=list)
    problems: list = field(default_factory=list)

    @property
    def ok(self):
        """True when there are no errors, whatever the warnings."""

        return not self.errors

    @property
    def errors(self):
        return [
            text for severity, text in self.problems if severity == "error"
        ]

    @property
    def warnings(self):
        return [
            text for severity, text in self.problems if severity == "warning"
        ]

    @property
    def notes(self):
        return [
            text for severity, text in self.problems if severity == "note"
        ]

    def format(self):
        """The report as text, which is what `moslut check` prints."""

        lines = []

        if self.info is not None:
            lines.extend(format_description(self.info))
            lines.append("")

        if self.offers:
            lines.append("What it offers")

            for feature, available, detail in self.offers:
                mark = "yes" if available else "no "

                lines.append(
                    f"  {mark}  {feature}" + (f": {detail}" if detail else "")
                )

            lines.append("")

        for heading, entries in (
            ("Errors", self.errors),
            ("Looks wrong", self.warnings),
            ("Notes", self.notes),
        ):
            if not entries:
                continue

            lines.append(heading)

            for entry in entries:
                lines.append(f"  - {entry}")

            lines.append("")

        if not self.errors and not self.warnings:
            lines.append("Nothing looks wrong.")

        return "\n".join(lines).rstrip() + "\n"

    def __str__(self):
        return self.format()


def _engineering(value, unit):
    """Turn 12.3e-6 with "m" into "12.3 um"."""

    # Adding zero turns -0.0, which a PFET's VGS axis starts at, into 0.
    value = float(value) + 0.0

    if value == 0 or not np.isfinite(value):
        return f"{value:g} {unit}"

    for scale, prefix in (
        (1.0, ""),
        (1e-3, "m"),
        (1e-6, "u"),
        (1e-9, "n"),
        (1e-12, "p"),
        (1e-15, "f"),
        (1e-18, "a"),
    ):
        if abs(value) >= scale:
            return f"{value / scale:.4g} {prefix}{unit}"

    return f"{value:g} {unit}"


def format_description(info):
    """Turn describe()'s dict into the lines that `moslut info` prints."""

    name = info["device"] or info["model"] or "unnamed device"

    identity = [info["device_type"] or "?", name]

    if info["model"] and info["model"] != name:
        identity.append(f"(model {info['model']})")

    if info["technology"]:
        identity.append(f"in {info['technology']}")

    identity.append(f"at corner {info['corner'] or 'unspecified'}")

    size = info["size_bytes"] / 1e6

    lines = [
        str(info["path"]),
        "  " + " ".join(identity),
        f"  schema {info['schema']}, {size:.3g} MB"
        + (f", stored as {info['dtype']}" if info["dtype"] else ""),
    ]

    if info["W"] is not None:
        width = f"  W = {_engineering(info['W'], 'm')}"

        if info["W_eff"] is not None:
            width += f" drawn, {_engineering(info['W_eff'], 'm')} effective"

        if info["nf"] is not None:
            width += f", nf = {info['nf']:g}"

        lines.append(width)

    facts = []

    if info["vdd"] is not None:
        facts.append(f"VDD = {info['vdd']:g} V")

    if info["temperature"] is not None:
        facts.append(f"T = {info['temperature']:g} C")

    for key, unit in (
        ("avt", "V*m"),
        ("abeta", "m"),
        ("mismatch_dl", "m"),
        ("mismatch_dw", "m"),
    ):
        if key in info["constants"]:
            facts.append(f"{key} = {info['constants'][key]:.4g} {unit}")

    if facts:
        lines.append("  " + ", ".join(facts))

    for key, value in info["provenance"].items():
        lines.append(f"  {key}: {value}")

    points = int(np.prod(info["shape"])) if info["shape"] else 0

    lines.append("")
    lines.append(
        "Grid: "
        + " x ".join(str(n) for n in info["shape"])
        + f" = {points:,} points"
    )

    for axis in AXES:
        values = info["axes"][axis]

        if len(values) == 0:
            lines.append(f"  {axis:<4}   0")
            continue

        unit = AXIS_UNITS[axis]

        span = (
            _engineering(values[0], unit)
            if len(values) == 1
            else f"{_engineering(values[0], unit)} to "
            f"{_engineering(values[-1], unit)}"
        )

        lines.append(f"  {axis:<4}{len(values):4d}   {span}")

    carried = [BY_ARRAY[name].key for name in info["arrays"]]
    carried += [name.lower() for name in info["per_length"]]

    lines.append("")
    lines.append(f"Carries {len(carried)} quantities")

    row = "  "

    for key in carried:
        if len(row) + len(key) + 1 > 72:
            lines.append(row.rstrip())
            row = "  "

        row += key + " "

    if row.strip():
        lines.append(row.rstrip())

    if info["unused"]:
        lines.append("")
        lines.append("Not read by moslut: " + ", ".join(info["unused"]))

    return lines


# The terminal capacitances that the bandwidth of a stage needs, named
# by their intrinsic term.
_TERMINAL_PAIRS = ("cgs", "cgd", "cdb", "csb")

_SATURATION_DETAIL = {
    "vdsat": "from the model's vdsat",
    "vov": "from the model's overdrive vov, as there is no vdsat",
    "vstar": "from V* = 2 ID/gm, as there is neither vdsat nor vov",
}


def _offers(lut):
    """
    Return (feature, available, detail) for what this table can be
    asked for.
    """

    def has(*keys):
        return all(lut.has(key) for key in keys)

    rows = [
        (
            "sizing by gm/ID, gain, output resistance, current density",
            True,
            "",
        ),
        (
            "body effect (gmb), for the source follower, the cascode and "
            "the telescopic OTA",
            has("gmb"),
            "" if has("gmb") else "no gmb",
        ),
        (
            "threshold voltage, for common-mode range limits",
            has("vth"),
            "" if has("vth") else "no vth",
        ),
    ]

    rows.append(
        (
            "saturation mask (use_valid)",
            True,
            _SATURATION_DETAIL[lut.saturation_from],
        )
    )

    capacitance = "terminal capacitances, for Miller effect, poles and bandwidth"

    # lut.capacitance_form() is the one judge of whether a terminal
    # capacitance includes its overlap or junction, so that check() says
    # what the blocks and the interface say about the same table.
    forms = {pair: lut.capacitance_form(pair) for pair in _TERMINAL_PAIRS}

    physical = [
        f"{pair}_tot" for pair, form in forms.items()
        if form in ("stored", "assembled")
    ]
    intrinsic = [pair for pair, form in forms.items() if form == "intrinsic"]
    absent = [f"{pair}_tot" for pair, form in forms.items() if form is None]

    if lut.gives_physical_capacitance(*_TERMINAL_PAIRS):
        stored = [form == "stored" for form in forms.values()]

        if all(stored):
            detail = "stored as totals"
        elif any(stored):
            detail = (
                "partly stored as totals and partly assembled from the "
                "intrinsic matrix, the overlaps and the junctions"
            )
        else:
            detail = (
                "assembled from the intrinsic matrix, the overlaps and "
                "the junctions"
            )

        rows.append((capacitance, True, detail))

    elif intrinsic and not physical:
        detail = (
            "only the intrinsic matrix without the overlap or junction "
            "terms, so bandwidths come out optimistic"
        )

        # A table from plain BSIM3 cards has only part of the matrix,
        # with no cdb or csb, and the blocks then leave out the
        # bandwidths that need them rather than give an optimistic one.
        if absent:
            detail += (
                f", and there is no {_and_list(absent, 'or')}, so the "
                f"blocks leave out those that need "
                f"{'it' if len(absent) == 1 else 'them'}"
            )

        rows.append((capacitance, False, detail))

    elif physical:
        detail = _and_list(physical)

        if intrinsic:
            detail += (
                f", while {_and_list(intrinsic)} "
                f"{'is' if len(intrinsic) == 1 else 'are'} intrinsic "
                f"only, so the bandwidths that use "
                f"{'it' if len(intrinsic) == 1 else 'them'} come out "
                f"optimistic"
            )

        if absent:
            detail += f", and there is no {_and_list(absent, 'or')}"

        rows.append((capacitance, False, detail))

    else:
        rows.append(
            (capacitance, False, f"no {_and_list(absent, 'or')}")
        )

    if has("ft"):
        rows.append(
            (
                "transit frequency fT",
                True,
                "gm over the total gate capacitance",
            )
        )
    elif has("ft_est"):
        rows.append(
            (
                "transit frequency fT",
                False,
                "only ft_est, from the intrinsic gate capacitance",
            )
        )
    else:
        rows.append(("transit frequency fT", False, "no gate capacitance"))

    constants = lut.constants

    if constants.get("avt") is not None and constants.get("abeta") is not None:
        rows.append(
            ("mismatch (Pelgrom coefficients)", True, "recorded in the table")
        )
    else:
        rows.append(
            (
                "mismatch (Pelgrom coefficients)",
                False,
                "none recorded, but they can be given to DesignKit",
            )
        )

    rows.append(
        (
            "supply voltage",
            lut.vdd is not None,
            f"{lut.vdd:g} V" if lut.vdd is not None else "none recorded",
        )
    )

    return rows


def _fraction(mask):
    return float(np.count_nonzero(mask)) / mask.size if mask.size else 0.0


def _percent(fraction):
    return f"{fraction * 100:.3g} %"


def _wrong_way(values, axis, usable, rising):
    """
    Return the share of neighbouring grid points along `axis` at which
    `values` moves against its expected direction by more than one part
    in a thousand. Only the pairs with both points in `usable` are
    counted.
    """

    if values.shape[axis] < 2:
        return 0.0

    first = [slice(None)] * values.ndim
    second = [slice(None)] * values.ndim

    first[axis] = slice(None, -1)
    second[axis] = slice(1, None)

    first = tuple(first)
    second = tuple(second)

    low = values[first]
    high = values[second]

    both = usable[first] & usable[second]

    counted = np.count_nonzero(both)

    if counted == 0:
        return 0.0

    step = high - low if rising else low - high

    against = step < -1e-3 * np.maximum(np.abs(low), np.abs(high))

    return float(np.count_nonzero(against & both)) / counted


# Boltzmann's constant over the electron charge, in V/K.
_KT_OVER_Q_PER_KELVIN = 8.617333262e-5


def _value_checks(lut, problems):
    """Append what looks wrong with the numbers themselves."""

    def error(text):
        problems.append(("error", text))

    def warn(text):
        problems.append(("warning", text))

    def note(text):
        problems.append(("note", text))

    for key in lut.primitives:
        bad = ~np.isfinite(lut.get(key))

        if np.any(bad):
            warn(
                f"{key} is NaN or infinite at {_percent(_fraction(bad))} of "
                f"the grid, and so is anything interpolated near those "
                f"points."
            )

    with np.errstate(invalid="ignore", divide="ignore"):
        current = np.asarray(lut.get("id"), dtype=float)
        gm = np.asarray(lut.get("gm"), dtype=float)
        gds = np.asarray(lut.get("gds"), dtype=float)

        finite = np.isfinite(current) & np.isfinite(gm) & np.isfinite(gds)

        # --------------------------------------------------------------
        # The sign convention
        # --------------------------------------------------------------

        negative = _fraction(finite & (current < 0))

        if negative > 0.5:
            warn(
                f"ID is negative at {_percent(negative)} of the grid. Both "
                f"polarities are stored as positive magnitudes, so this "
                f"looks like the signed current of a PFET."
            )
        elif negative > 0.01:
            warn(
                f"ID is negative at {_percent(negative)} of the grid, "
                f"while it is stored as a positive magnitude."
            )

        magnitude = np.abs(current)

        peak = float(np.max(magnitude[finite])) if np.any(finite) else 0.0

        # A sweep that failed can leave zeros behind, and nothing can be
        # sized from a table without any current.
        if peak == 0:
            error(
                "ID is zero or not finite at every point of the grid, so "
                "nothing can be sized from this table."
            )

        # A PFET's signed sweep makes ID look as if it ran the wrong way
        # along these axes, so we say what is wrong with them instead.
        signed = {}

        for name in ("VGS", "VDS"):
            reason = _signed_sweep(name, getattr(lut, name))

            if reason:
                signed[name] = reason
                warn(reason)

        # These are the points where the device carries a current that
        # is worth judging. We make the floor relative to the largest
        # current so that it holds whatever the width is.
        on = finite & (magnitude > 1e-6 * peak) & (peak > 0)

        # The share is of the points that carry current, as the warning
        # says, and not of the whole grid.
        carrying = np.count_nonzero(on)

        for values, label in ((gm, "gm"), (gds, "gds")):
            below = (
                np.count_nonzero(on & (values <= 0)) / carrying
                if carrying
                else 0.0
            )

            if below > 0.02:
                warn(
                    f"{label} is zero or negative at {_percent(below)} of "
                    f"the points that carry current, while it is expected "
                    f"to be positive for either polarity."
                )

        # --------------------------------------------------------------
        # The units
        # --------------------------------------------------------------

        density = peak / lut.W_eff if lut.W_eff > 0 else 0.0

        if density > 2e4:
            warn(
                f"The largest current is {density * 1e-3:.3g} mA per um "
                f"of width, which is more than a MOSFET carries. ID may "
                f"not be in amperes, or W may not be in metres."
            )
        elif 0 < density < 1e-2:
            warn(
                f"The largest current is {density * 1e3:.3g} nA per um of "
                f"width, which is far below what a device biased up to "
                f"its supply carries. ID may not be in amperes, or W may "
                f"not be in metres."
            )

        # gm/ID can't exceed q/kT, which is 38.7 1/V at 300 K, as the
        # subthreshold slope factor is at least one. If it does, then gm
        # and ID are in different units or don't belong to the same
        # sweep. When the table doesn't give its temperature we take
        # -40 C, where the limit is at its highest.
        celsius = lut.temperature if lut.temperature is not None else -40.0
        ceiling = 1.0 / (_KT_OVER_Q_PER_KELVIN * (273.15 + celsius))

        if np.any(on):
            highest = float(np.max((gm / magnitude)[on]))

            if highest > 1.05 * ceiling:
                warn(
                    f"gm/ID reaches {highest:.4g} 1/V, which is above the "
                    f"{ceiling:.3g} 1/V that q/kT allows"
                    + (
                        f" at {lut.temperature:g} C"
                        if lut.temperature is not None
                        else " even at -40 C"
                    )
                    + ". gm and ID are in different units, or they are "
                    "not from the same sweep."
                )

        # --------------------------------------------------------------
        # The orientation. A transposed array has the right shape
        # whenever two axes are the same length, and nothing else would
        # notice it.
        # --------------------------------------------------------------

        for axis, name, rising, expected in (
            (3, "VGS", True, "rise with the gate voltage"),
            (2, "VDS", True, "rise with the drain voltage"),
            (1, "VSB", False, "fall as the body bias grows"),
        ):
            share = _wrong_way(magnitude, axis, on, rising)

            if share > 0.05 and name not in signed:
                warn(
                    f"ID does not {expected} at {_percent(share)} of the "
                    f"neighbouring grid points along {name}. The arrays "
                    f"may be indexed in another order than "
                    f"[{', '.join(AXES)}], or the {name} axis may be "
                    f"reversed."
                )

        # --------------------------------------------------------------
        # The capacitances
        # --------------------------------------------------------------

        matrix = {
            BY_KEY[key].array: lut.get(key)
            for key in lut.primitives
            if BY_KEY[key].group == "matrix"
        }

        for row, entry in check_capacitance_rows(matrix).items():
            if not entry["ok"]:
                warn(
                    f"The {row.lower()} row of the capacitance matrix "
                    f"does not sum to zero (the residual is "
                    f"{entry['absolute']:.3g} F, or "
                    f"{entry['relative']:.3g} of the largest term), so "
                    f"charge is not conserved. The intrinsic matrix is "
                    f"stored with the model's own signs."
                )

        # We only judge the signs of the diagonal and of the gate row.
        # The other off-diagonal terms (cds and csd among them) do
        # change sign with the bias in a real model, so they tell us
        # nothing about the convention.
        expected_signs = {
            "CGG": 1, "CDD": 1, "CSS": 1, "CBB": 1,
            "CGD": -1, "CGS": -1, "CGB": -1,
        }

        for name, sign in expected_signs.items():
            if name not in matrix:
                continue

            values = matrix[name]
            sized = np.abs(values) > 1e-18

            if not np.any(sized):
                continue

            wrong = np.count_nonzero(sized & (sign * values < 0))

            if wrong > 0.95 * np.count_nonzero(sized):
                warn(
                    f"{name.lower()} is "
                    f"{'negative' if sign > 0 else 'positive'} almost "
                    f"everywhere, while in the intrinsic matrix dQ/dV it "
                    f"is {'positive' if sign > 0 else 'negative'}. If "
                    f"these are positive terminal capacitances that "
                    f"already include the overlap, store them as the "
                    f"_TOT arrays instead."
                )

        for key in lut.primitives:
            if BY_KEY[key].group not in ("total", "extrinsic"):
                continue

            values = lut.get(key)
            below = _fraction(np.isfinite(values) & (values < 0))

            if below > 0.01:
                warn(
                    f"{key} is negative at {_percent(below)} of the grid, "
                    f"while it is a physical capacitance and is stored "
                    f"as a positive value."
                )

        for key, label in (("gmb", "gmb"), ("vth", "The threshold")):
            if key not in lut.primitives:
                continue

            below = _fraction(on & (lut.get(key) < 0))

            if below > 0.5 * _fraction(on):
                warn(
                    f"{label} is negative at most of the points that "
                    f"carry current, while both polarities are stored as "
                    f"positive magnitudes."
                )

    # ------------------------------------------------------------------
    # The grid
    # ------------------------------------------------------------------

    for name in AXES:
        axis = getattr(lut, name)

        if len(axis) == 1:
            note(
                f"{name} has the single value "
                f"{_engineering(axis[0], AXIS_UNITS[name])}, so every "
                f"query must be made at exactly that value."
            )

    if len(lut.VGS) > 1:
        step = float(np.max(np.diff(lut.VGS)))

        if step > 0.0251:
            note(
                f"The VGS grid steps by up to {step * 1e3:.3g} mV. ID is "
                f"interpolated linearly between grid points, which is "
                f"coarse in weak inversion (where ID is exponential) for "
                f"steps above about 25 mV."
            )

    if lut.corner == "unspecified":
        note("No process corner is recorded.")


def check(path):
    """
    Report what a table offers and what looks wrong with it.

    The file is loaded in full, so for a large table this takes as long
    as loading it does and needs the same memory.

    Returns
    -------
    Report
        .ok is False when the table can't be used at all. .warnings
        lists what looks wrong with its numbers, which covers the
        units, the signs, transposed axes and a capacitance matrix that
        doesn't conserve charge. .offers says which features are
        supported by the arrays that the table carries. str(report) is
        the text that `moslut check` prints.
    """

    from .lut import MOSLUT

    path = Path(path)
    report = Report(path=path)

    try:
        report.info = describe(path)

    except ValueError as error:
        report.problems.append(("error", str(error)))
        return report

    except UNREADABLE as error:
        report.problems.append(("error", str(unreadable(path, error))))
        return report

    for defect in report.info["defects"]:
        report.problems.append(("error", f"{path.name}: {defect}"))

    if report.info["unused"]:
        report.problems.append(
            (
                "note",
                "These members are not read by moslut: "
                + ", ".join(report.info["unused"])
                + ".",
            )
        )

    if not report.ok:
        return report

    try:
        lut = MOSLUT(path)

    except ValueError as error:
        report.problems.append(("error", str(error)))
        return report

    except UNREADABLE as error:
        # The headers can read well while the data under them is
        # damaged, which only shows once the arrays are loaded.
        report.problems.append(("error", str(unreadable(path, error))))
        return report

    report.offers = _offers(lut)

    _value_checks(lut, report.problems)

    return report
