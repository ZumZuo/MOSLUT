"""
This module reads SPICE3 rawfiles (the Nutmeg format) as Spectre writes
them with rawfmt=nutbin, and the ASCII form nutascii as well, for the
Spectre path in moslut.spectre.

A file holds one or more plots, and each plot has a header of text
lines followed by its values. The header gives the plot's name, its
flags, the number of variables N and of points P and one line per
variable, and then "Binary:" is followed by exactly N * P float64 values
(point by point), or "Values:" by the same values written as text.
Spectre writes "Title:" and "Date:" once at the top of the file, while
ngspice writes them for every plot along with a "Command:" line, and we
accept both.

The research for this path found that every real Spectre file is
big-endian, while ngspice writes the byte order of the machine it runs
on. We therefore don't assume the order and instead decode the first
plot both ways and keep the order in which the values are of a
plausible size, as values decoded in the wrong order have almost random
exponents. When both orders pass, which can happen with very few
values, we keep the one whose sweep runs one way, and we check that the
plot name's range "(a -> b)" starts at the sweep's first value when it
gives one (where a may carry a scale factor, as in "200m" or "200 mV").
We refuse a file where neither order passes.

We read the plots one after another from the byte counts in their
headers, rather than searching the file for "Binary:", as the binary
data may contain those bytes by chance. A file that ends before its
last plot is complete is refused with a message that says so, which is
what a run interrupted half way through, or a copy that didn't finish,
leaves behind. A file compressed with gzip is read as it is, and one
whose compressed stream is cut short or damaged is refused in the same
way, with a message that names it.

This reader is separate from moslut.ngspice_raw, which reads ngspice's
own RAW files in the machine's byte order, as the two formats differ in
the header and in the byte order, and we didn't want a change for
Spectre to move anything on the ngspice side.
"""

from __future__ import annotations

import gzip
import io
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np


__all__ = ["Plot", "read", "iter_plots", "open_raw"]


_ENCODING = "latin-1"

# A plot's values must be finite and smaller than this to count as
# plausible when we work out the byte order. Garbage decoded in the
# wrong order is almost always far outside it.
_PLAUSIBLE = 1e30
_TINY = 1e-60

# The start of a plot name's range "(a -> b)", which may be followed by
# a unit or by a scale factor, as in "(0 s -> 5 ns)" or "(200m -> 1.8)".
_RANGE = re.compile(
    r"=\s*\(\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(\S*?)\s*->"
)

# Spectre's scale factors, which are case-sensitive (m is milli and M
# is mega).
_SCALE = {
    "T": 1e12, "G": 1e9, "M": 1e6, "K": 1e3, "k": 1e3, "c": 1e-2,
    "m": 1e-3, "u": 1e-6, "\u00b5": 1e-6, "n": 1e-9, "p": 1e-12,
    "f": 1e-15, "a": 1e-18,
}


@dataclass
class Plot:
    """One plot of a rawfile."""

    name: str
    flags: str
    variables: List[str]
    units: List[str]
    data: np.ndarray  # shape (points, variables)
    title: str = ""
    date: str = ""
    byte_order: str = ""
    index: int = 0
    extra: Dict[str, str] = field(default_factory=dict)

    @property
    def points(self):
        return self.data.shape[0]

    def __contains__(self, name):
        return name in self.variables

    def get(self, name):
        """
        The values of the variable `name`. A name may appear more than
        once in a plot (Spectre does this), and we accept it only when
        every copy holds the same values.
        """

        where = [i for i, v in enumerate(self.variables) if v == name]

        if not where:
            raise KeyError(
                f"Plot '{self.name}' has no variable '{name}'. It has: "
                f"{', '.join(self.variables)}."
            )

        first = self.data[:, where[0]]

        for other in where[1:]:
            if not np.array_equal(first, self.data[:, other], equal_nan=True):
                raise ValueError(
                    f"Plot '{self.name}' has '{name}' more than once with "
                    f"different values."
                )

        return first


def open_raw(path):
    """Open a rawfile for reading, uncompressing it if it is gzip."""

    path = Path(path)

    with open(path, "rb") as handle:
        magic = handle.read(2)

    if magic == b"\x1f\x8b":
        return gzip.open(path, "rb")

    return open(path, "rb")


def _value(line):
    return line.split(":", 1)[1].strip()


def _count(line, what, where):
    try:
        value = int(_value(line))

    except (IndexError, ValueError):
        raise ValueError(
            f"{where}: could not read {what} from {line.strip()!r}."
        ) from None

    if value < 0:
        raise ValueError(f"{where}: {what} is negative.")

    return value


def _header(handle, where):
    """
    Read one plot's header, up to and including "Binary:" or "Values:".
    Returns None at a clean end of file.
    """

    info = {"variables": [], "units": [], "extra": {}}
    in_variables = False
    started = False

    while True:
        raw = handle.readline()

        if not raw:
            if started:
                raise ValueError(
                    f"{where}: the file ends inside a plot header, so it is "
                    f"truncated."
                )

            return None

        line = raw.decode(_ENCODING).rstrip("\r\n")

        if not line.strip():
            continue

        started = True
        key = line.split(":", 1)[0].strip().lower() if ":" in line else ""

        if in_variables and line[:1] in ("\t", " ") and key not in (
            "binary", "values",
        ):
            fields = [f for f in re.split(r"\t+|\s+", line.strip()) if f]

            if len(fields) >= 2:
                info["variables"].append(fields[1])
                info["units"].append(fields[2] if len(fields) > 2 else "")
                continue

        if key == "title":
            info["title"] = _value(line)

        elif key == "date":
            info["date"] = _value(line)

        elif key == "plotname":
            info["name"] = _value(line)

        elif key == "flags":
            info["flags"] = _value(line).lower()

        elif key == "no. variables":
            info["n_variables"] = _count(line, "No. Variables", where)

        elif key == "no. points":
            info["n_points"] = _count(line, "No. Points", where)

        elif key == "variables":
            in_variables = True
            rest = line.split(":", 1)[1].strip()

            if rest:
                fields = [f for f in re.split(r"\t+|\s+", rest) if f]

                if len(fields) >= 2:
                    info["variables"].append(fields[1])
                    info["units"].append(fields[2] if len(fields) > 2 else "")

        elif key in ("binary", "values"):
            info["mode"] = key
            return info

        elif key:
            info["extra"][key] = _value(line)

        else:
            raise ValueError(f"{where}: unexpected header line {line!r}.")


def _decode(buffer, order, count):
    return np.frombuffer(buffer, dtype=np.dtype(f"{order}f8"), count=count)


def _score(values):
    """
    The share of the finite, non-zero values whose size is plausible,
    which is close to 1 for real data and far below it for data decoded
    in the wrong byte order, whose exponents are then almost random. We
    leave NaN and infinity out, as a simulator may write them at a point
    that didn't converge (and in the wrong order they are tiny numbers
    that fail anyway), unless they are most of the values, which only
    a damaged file gives.
    """

    finite = np.isfinite(values)

    if values.size and np.mean(finite) < 0.5:
        return 0.0

    size = np.abs(values[finite & (values != 0)])

    if size.size == 0:
        return 1.0

    return float(np.mean((size > _TINY) & (size < _PLAUSIBLE)))


def _starts(name):
    """
    The first value of the sweep as the plot name gives it, which is an
    empty list when it doesn't give one. A letter after the number may
    be a scale factor ("200m" or "200 mV") or a unit ("0 s"), and as we
    can't always tell which ("1 m" could be either), we give the value
    both ways and accept either of them.
    """

    match = _RANGE.search(name or "")

    if not match:
        return []

    try:
        value = float(match.group(1))

    except ValueError:
        return []

    scale = _SCALE.get(match.group(2)[:1])

    return [value] if scale is None else [value, value * scale]


def _starts_at(first, starts):
    return not starts or any(
        np.isclose(first, start, rtol=1e-6, atol=1e-12) for start in starts
    )


def _ordered(values, n_variables, name):
    """True when the sweep runs one way and starts where the name says."""

    sweep = values.reshape(-1, n_variables)[:, 0]

    if sweep.size > 1:
        step = np.diff(sweep)

        if not (np.all(step >= 0) or np.all(step <= 0)):
            return False

    return not sweep.size or bool(_starts_at(sweep[0], _starts(name)))


def _byte_order(buffer, info, where):
    """Work out the byte order of a plot from its values."""

    count = len(buffer) // 8
    n_variables = info["n_variables"]
    name = info.get("name", "")

    decoded = {">": _decode(buffer, ">", count), "<": _decode(buffer, "<", count)}

    if np.array_equal(decoded[">"], decoded["<"], equal_nan=True):
        return ">"

    candidates = [
        order for order, values in decoded.items() if _score(values) >= 0.99
    ]

    if len(candidates) == 2:
        # Both look plausible, which happens with very few values, so we
        # ask which one has an ordered sweep, and then which simulator
        # wrote the file (ngspice writes a Command line, Spectre doesn't).
        ordered = [
            order for order in candidates
            if _ordered(decoded[order], n_variables, name)
        ]
        candidates = ordered or candidates

        if len(candidates) == 2:
            return "<" if "command" in info["extra"] else ">"

    if not candidates:
        raise ValueError(
            f"{where}: the values are not plausible in either byte order, "
            f"so this is not a rawfile we can read, or it is damaged."
        )

    order = candidates[0]
    starts = _starts(name)
    first = decoded[order][0] if count else None

    if first is not None and not _starts_at(first, starts):
        raise ValueError(
            f"{where}: the sweep starts at {first:g}, but the plot name "
            f"says {' or '.join(f'{start:g}' for start in starts)}, so the "
            f"file is damaged."
        )

    return order


def _read_binary(handle, info, where, order):
    complex_ = "complex" in info.get("flags", "real")

    if complex_:
        raise ValueError(
            f"{where}: plot '{info.get('name', '')}' is complex (an AC "
            f"analysis), and moslut reads only real DC plots."
        )

    count = info["n_variables"] * info["n_points"]
    size = 8 * count
    buffer = handle.read(size)

    if len(buffer) < size:
        raise ValueError(
            f"{where}: plot '{info.get('name', '')}' should have {size} bytes "
            f"of values but the file ends after {len(buffer)}, so it is "
            f"truncated (the run may have stopped, or the copy may not have "
            f"finished)."
        )

    if order is None:
        order = _byte_order(buffer, info, where)

    values = _decode(buffer, order, count).astype(float)

    return values.reshape(info["n_points"], info["n_variables"]), order


def _read_ascii(handle, info, where):
    n_variables = info["n_variables"]
    n_points = info["n_points"]
    values = np.empty((n_points, n_variables))

    for point in range(n_points):
        for variable in range(n_variables):
            raw = handle.readline()

            if not raw:
                raise ValueError(
                    f"{where}: plot '{info.get('name', '')}' ends at point "
                    f"{point} of {n_points}, so the file is truncated."
                )

            fields = raw.decode(_ENCODING).split()

            if variable == 0 and len(fields) == 2:
                fields = fields[1:]

            if len(fields) != 1 or "," in fields[0]:
                raise ValueError(
                    f"{where}: could not read a real value from line "
                    f"{raw.decode(_ENCODING).strip()!r}."
                )

            values[point, variable] = float(fields[0])

    return values


def iter_plots(path):
    """
    Yield the plots of the rawfile at `path` one at a time, which may be
    gzip-compressed.
    """

    path = Path(path)

    # A gzip file that was cut short, by a copy that didn't finish say,
    # makes the gzip module raise EOFError (or BadGzipFile when a byte
    # is wrong) part way through, so we turn these into our own message
    # that names the file.
    try:
        yield from _plots(path)

    except (EOFError, zlib.error, gzip.BadGzipFile) as error:
        raise ValueError(
            f"{path.name}: the gzip file is truncated or damaged ({error}), "
            f"so the run may have stopped or the copy may not have finished."
        ) from error


def _plots(path):
    order = None
    title = ""
    date = ""

    with open_raw(path) as raw:
        handle = io.BufferedReader(raw) if not hasattr(raw, "peek") else raw
        index = 0

        while True:
            where = f"{path.name}, plot {index}"
            info = _header(handle, where)

            if info is None:
                break

            title = info.get("title", title)
            date = info.get("date", date)

            for key in ("name", "n_variables", "n_points"):
                if key not in info:
                    raise ValueError(f"{where}: the header has no {key}.")

            if len(info["variables"]) != info["n_variables"]:
                raise ValueError(
                    f"{where}: the header lists {len(info['variables'])} "
                    f"variables but says there are {info['n_variables']}."
                )

            if info["mode"] == "binary":
                data, order = _read_binary(handle, info, where, order)

            else:
                data = _read_ascii(handle, info, where)

            yield Plot(
                name=info["name"],
                flags=info.get("flags", "real"),
                variables=info["variables"],
                units=info["units"],
                data=data,
                title=title,
                date=date,
                byte_order=order if info["mode"] == "binary" else "ascii",
                index=index,
                extra=info["extra"],
            )

            index += 1

    if index == 0:
        raise ValueError(f"{path} has no plots, so it is not a rawfile.")


def read(path) -> List[Plot]:
    """Read every plot of the rawfile at `path`."""

    return list(iter_plots(path))


def write(path, plots, *, title="", date="", byte_order=">", ascii=False,
          compress: Optional[bool] = None):
    """
    Write `plots`, a list of (name, variables, units, data) with data of
    shape (points, variables), as a rawfile laid out as Spectre lays it
    out. We use this to make the files the tests read, and it is not
    needed to use moslut.
    """

    path = Path(path)
    out = io.BytesIO()
    out.write(f"Title: {title}\nDate: {date}\n".encode(_ENCODING))

    for name, variables, units, data in plots:
        data = np.asarray(data, dtype=float)
        out.write(
            (
                f"Plotname: {name}\nFlags: real\n"
                f"No. Variables: {len(variables)}\n"
                f"No. Points: {data.shape[0]}\n"
            ).encode(_ENCODING)
        )

        for i, (variable, unit) in enumerate(zip(variables, units)):
            lead = "Variables:\t" if i == 0 else "\t\t"
            out.write(f"{lead}{i}\t{variable}\t{unit}\n".encode(_ENCODING))

        if ascii:
            out.write(b"Values:\n")

            for point, row in enumerate(data):
                for i, value in enumerate(row):
                    lead = f"{point}" if i == 0 else ""
                    out.write(f"{lead}\t{float(value)!r}\n".encode(_ENCODING))

        else:
            out.write(b"Binary:\n")
            out.write(data.astype(f"{byte_order}f8").tobytes())

    if compress is None:
        compress = path.suffix == ".gz"

    payload = out.getvalue()

    if compress:
        payload = gzip.compress(payload)

    path.write_bytes(payload)

    return path
