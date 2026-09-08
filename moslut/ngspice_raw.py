from pathlib import Path

import numpy as np


def read_ascii_raw(path):
    """
    Read all real-valued plots from an ngspice ASCII RAW file.

    Parameters
    ----------
    path : str or Path
        Path to the ngspice ASCII RAW file.

    Returns
    -------
    plots : list[dict]
        Each element is one ngspice plot.

        plots[i]["vectors"] is a dictionary mapping vector names
        to NumPy arrays.

        Additional header information is stored in the other keys.
    """

    path = Path(path)

    with path.open("r") as f:
        lines = f.readlines()

    plots = []
    i = 0

    while i < len(lines):

        # Find beginning of next plot
        while i < len(lines) and not lines[i].startswith("Title:"):
            i += 1

        if i >= len(lines):
            break

        title = lines[i].split(":", 1)[1].strip()
        i += 1

        plotname = None
        n_variables = None
        n_points = None

        # Read header until Variables:
        while i < len(lines):
            stripped = lines[i].strip()

            if stripped.startswith("Plotname:"):
                plotname = stripped.split(":", 1)[1].strip()

            elif stripped.startswith("No. Variables:"):
                n_variables = int(stripped.split(":", 1)[1])

            elif stripped.startswith("No. Points:"):
                n_points = int(stripped.split(":", 1)[1])

            elif stripped == "Variables:":
                i += 1
                break

            i += 1

        if n_variables is None or n_points is None:
            raise ValueError("Incomplete ngspice RAW header")

        # Read variable definitions
        variable_names = []

        for _ in range(n_variables):
            fields = lines[i].split()

            if len(fields) < 3:
                raise ValueError(
                    f"Invalid variable definition: {lines[i]!r}"
                )

            variable_names.append(fields[1])
            i += 1

        # Find Values:
        while i < len(lines) and lines[i].strip() != "Values:":
            i += 1

        if i >= len(lines):
            raise ValueError("Could not find Values section")

        i += 1

        # Read numerical data
        data = np.empty(
            (n_points, n_variables),
            dtype=float,
        )

        for point in range(n_points):

            # Skip blank lines
            while i < len(lines) and not lines[i].strip():
                i += 1

            fields = lines[i].split()
            i += 1

            point_index = int(fields[0])

            if point_index != point:
                raise ValueError(
                    f"Expected point {point}, "
                    f"found {point_index}"
                )

            data[point, 0] = float(fields[1])

            for var in range(1, n_variables):
                while i < len(lines) and not lines[i].strip():
                    i += 1

                fields = lines[i].split()
                i += 1

                data[point, var] = float(fields[0])

        vectors = {
            name: data[:, j]
            for j, name in enumerate(variable_names)
        }

        plots.append(
            {
                "title": title,
                "plotname": plotname,
                "vectors": vectors,
            }
        )

    return plots