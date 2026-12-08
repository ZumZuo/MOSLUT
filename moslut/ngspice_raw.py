"""
Read ngspice RAW files, ASCII or binary, with multiple appended plots.

The characterisation decks append one DC plot per (VSB, L) combination
to a single file, so every reader here handles a stream of plots rather
than just one.

We prefer iter_raw_plots(), as it yields one plot at a time and never
holds more than a single plot's data, which matters because a full
characterisation RAW runs to gigabytes, while read_raw() is the
convenience wrapper that materialises them all.

Binary is strongly preferred over ASCII for anything large, as the same
sweep is a third of the bytes and, needing no line-by-line text
decoding, parses about forty times faster.
"""

from pathlib import Path

import numpy as np


__all__ = [
    "iter_raw_plots",
    "read_raw",
    "read_ascii_raw",
    "raw_format",
]


_HEADER_ENCODING = "latin-1"


def _decode(raw_line):
    return raw_line.decode(_HEADER_ENCODING)


def _parse_count(text, label, plot_index):
    try:
        return int(text.split(":", 1)[1].strip())
    except (IndexError, ValueError) as error:
        raise ValueError(
            f"Plot {plot_index}: could not read '{label}' from "
            f"header line {text.strip()!r}."
        ) from error


def _read_header(handle, plot_index):
    """
    Consume one plot header.

    Returns (info, mode) where mode is "binary" or "ascii", or
    (None, None) at clean end of file.
    """

    info = {
        "title": None,
        "plotname": None,
        "flags": "real",
        "n_variables": None,
        "n_points": None,
        "names": [],
        "unreported": [],
    }

    # Skip to the next plot's Title line.
    while True:
        position = handle.tell()
        raw_line = handle.readline()

        if not raw_line:
            return None, None

        line = _decode(raw_line)

        if line.startswith("Title:"):
            info["title"] = line.split(":", 1)[1].strip()
            break

        # We tolerate stray blank lines between appended plots, but not
        # unexpected content, as that means the file is not what we think.
        if line.strip():
            handle.seek(position)

            raise ValueError(
                f"Plot {plot_index}: expected a 'Title:' line but "
                f"found {line.strip()[:60]!r}."
            )

    while True:
        raw_line = handle.readline()

        if not raw_line:
            raise ValueError(
                f"Plot {plot_index}: header ended before the data "
                f"section."
            )

        line = _decode(raw_line)
        stripped = line.strip()

        if stripped == "Binary:":
            return info, "binary"

        if stripped == "Values:":
            return info, "ascii"

        if line.startswith("Plotname:"):
            info["plotname"] = line.split(":", 1)[1].strip()

        elif line.startswith("Flags:"):
            info["flags"] = line.split(":", 1)[1].strip()

        elif line.startswith("No. Variables:"):
            info["n_variables"] = _parse_count(
                line, "No. Variables", plot_index
            )

        elif line.startswith("No. Points:"):
            info["n_points"] = _parse_count(
                line, "No. Points", plot_index
            )

        elif stripped == "Variables:":
            if info["n_variables"] is None:
                raise ValueError(
                    f"Plot {plot_index}: 'Variables:' appeared before "
                    f"'No. Variables:'."
                )

            for index in range(info["n_variables"]):
                variable_line = _decode(handle.readline())

                fields = variable_line.split()

                if len(fields) < 2:
                    raise ValueError(
                        f"Plot {plot_index}: malformed variable line "
                        f"{index}: {variable_line.strip()!r}."
                    )

                info["names"].append(fields[1])

                # ngspice marks a vector it could not find with dims=0
                # and writes zeros for it, so we keep a list of these
                # rather than have them read as data.
                if any(field.startswith("dims=") for field in fields[3:]):
                    info["unreported"].append(fields[1])


def _check_header(info, plot_index):
    if info["n_variables"] is None or info["n_points"] is None:
        raise ValueError(
            f"Plot {plot_index}: header is missing 'No. Variables:' "
            f"or 'No. Points:'."
        )

    if len(info["names"]) != info["n_variables"]:
        raise ValueError(
            f"Plot {plot_index}: declared {info['n_variables']} "
            f"variables but the header lists {len(info['names'])}."
        )

    if "complex" in info["flags"].lower():
        raise ValueError(
            f"Plot {plot_index}: complex data is not supported, as the "
            f"characterisation sweeps are DC and therefore real."
        )


def _read_binary_block(handle, info, plot_index):
    n_points = info["n_points"]
    n_variables = info["n_variables"]

    expected = n_points * n_variables * 8

    payload = handle.read(expected)

    if len(payload) != expected:
        raise ValueError(
            f"Plot {plot_index}: expected {expected} bytes of binary "
            f"data ({n_points} points x {n_variables} variables x 8) "
            f"but only {len(payload)} were available. The file is "
            f"truncated."
        )

    # ngspice writes point-major, which is every variable for point 0,
    # then every variable for point 1, and so on.
    table = np.frombuffer(
        payload,
        dtype="<f8",
    ).reshape(n_points, n_variables)

    # Copy per column so each vector owns its memory and the payload
    # buffer can be released.
    return {
        name: np.ascontiguousarray(table[:, index])
        for index, name in enumerate(info["names"])
    }


def _read_ascii_block(handle, info, plot_index):
    n_points = info["n_points"]
    n_variables = info["n_variables"]

    table = np.empty((n_points, n_variables), dtype=float)

    def truncated(point):
        return ValueError(
            f"Plot {plot_index}: the file ends inside point {point} of "
            f"{n_points}. The file is truncated."
        )

    for point in range(n_points):
        # A point is its index and first value on one line, then one
        # value per line, then (as ngspice writes it) an empty line
        # before the next point.
        raw_line = handle.readline()

        while raw_line and not raw_line.strip():
            raw_line = handle.readline()

        if not raw_line:
            raise truncated(point)

        first = _decode(raw_line).split()

        if len(first) < 2:
            raise ValueError(
                f"Plot {plot_index}: malformed value line at point "
                f"{point}: {' '.join(first)!r}."
            )

        try:
            index = int(first[0])
            table[point, 0] = float(first[1])

        except ValueError as error:
            raise ValueError(
                f"Plot {plot_index}: malformed value line at point "
                f"{point}: {' '.join(first)!r}."
            ) from error

        if index != point:
            raise ValueError(
                f"Plot {plot_index}: expected point index {point} but "
                f"found {first[0]}."
            )

        for variable in range(1, n_variables):
            raw_line = handle.readline()

            if not raw_line:
                raise truncated(point)

            value = _decode(raw_line).strip()

            try:
                table[point, variable] = float(value)

            except ValueError as error:
                raise ValueError(
                    f"Plot {plot_index}: point {point} has {value!r} "
                    f"where the value of variable {variable} should "
                    f"be."
                ) from error

    return {
        name: np.ascontiguousarray(table[:, index])
        for index, name in enumerate(info["names"])
    }


def raw_format(path):
    """
    Report whether a RAW file is "binary" or "ascii".
    """

    with Path(path).open("rb") as handle:
        _, mode = _read_header(handle, 0)

    if mode is None:
        raise ValueError(f"{path} contains no plots.")

    return mode


def iter_raw_plots(path):
    """
    Yield each plot in an ngspice RAW file, one at a time.

    Detects ASCII versus binary per plot, so a file written with
    'set filetype=binary' and one written as ASCII both work.

    Yields
    ------
    dict
        "title", "plotname", "flags", "n_points", "n_variables",
        "vectors", which maps each vector name to a 1-D array, and
        "unreported", the names that ngspice flagged with dims= because
        it had no such vector, which it fills with zeros.
    """

    path = Path(path)

    with path.open("rb") as handle:
        plot_index = 0

        while True:
            info, mode = _read_header(handle, plot_index)

            if info is None:
                return

            _check_header(info, plot_index)

            if mode == "binary":
                vectors = _read_binary_block(handle, info, plot_index)
            else:
                vectors = _read_ascii_block(handle, info, plot_index)

            yield {
                "title": info["title"],
                "plotname": info["plotname"],
                "flags": info["flags"],
                "n_points": info["n_points"],
                "n_variables": info["n_variables"],
                "vectors": vectors,
                "unreported": list(info["unreported"]),
            }

            plot_index += 1


def read_raw(path):
    """
    Read every plot in an ngspice RAW file into a list.

    This holds the whole file in memory, so for characterisation-sized
    files we use iter_raw_plots() instead.
    """

    return list(iter_raw_plots(path))


def read_ascii_raw(path):
    """
    Backwards-compatible alias for read_raw().

    This is kept as the original parser was ASCII-only, while the reader
    now detects the format itself.
    """

    return read_raw(path)
