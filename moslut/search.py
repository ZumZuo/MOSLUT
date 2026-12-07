"""
Design-space search over any evaluation function.

This module is deliberately topology-agnostic: it takes a callable
that maps a point to a result dict and knows nothing about MOSFETs.
That means the same machinery drives a block from moslut.blocks, a
user's own lambda, or MOSLUT.size directly.

Why exhaustive grids rather than a gradient optimiser
-----------------------------------------------------
1. The objective is continuous but not smooth. lookup_by_gmid() is a
   root-find on piecewise-linear interpolants blended across grid
   corners, so every L/VDS/VSB grid plane is a gradient discontinuity.
   Finite-difference gradients jump across those planes and stall.
   That is a property of the data structure, not a tuning problem.

2. The feasible region has hard walls. lookup_by_gmid() raises outside
   the reachable gm/ID range; there is no smooth penalty to
   extrapolate against. A grid handles that with try/except, while a
   gradient method needs a barrier function that distorts the answer.

3. L is genuinely discrete. There are only as many characterised
   lengths as were simulated, and interpolating between them is a
   modelling convenience rather than a manufacturable choice.

4. The table is the product. A designer wants the Pareto front and the
   contour map, not one point. An optimiser returns a single point and
   discards the rest.

The one place a solver is right is one-dimensional constraint
satisfaction along a monotone coordinate, which is what solve_for()
does with brentq.
"""

from itertools import product

import numpy as np
from scipy.optimize import brentq

from .lut import MissingQuantity


# ----------------------------------------------------------------------
# Result table
# ----------------------------------------------------------------------

class DesignTable:
    """
    The outcome of a sweep: the grid that was swept, the point at each
    row, and the result there (or None if evaluation failed).

    Rows stay in grid order and failed rows are kept, so the table
    remains rectangular and grid() can reshape it for a contour plot.
    """

    def __init__(self, variables, points, results):
        self.variables = variables
        self.points = points
        self.results = results

    def __len__(self):
        return len(self.points)

    def __repr__(self):
        return (
            f"DesignTable({len(self)} points over "
            f"{list(self.variables)}, "
            f"{self.n_evaluated} evaluated)"
        )

    @property
    def n_evaluated(self):
        return sum(
            1
            for result in self.results
            if result is not None
        )

    # ------------------------------------------------------------------
    # Access
    # ------------------------------------------------------------------

    def columns(self):
        """Result keys present in every successful row."""

        common = None

        for result in self.results:
            if result is None:
                continue

            keys = {
                key
                for key, value in result.items()
                if isinstance(value, (int, float))
                and not isinstance(value, bool)
            }

            common = keys if common is None else (common & keys)

        return sorted(common or ())

    def column(self, key):
        """
        One result key across all rows, np.nan where unavailable.

        Variable names resolve too, so a sweep variable can be plotted
        against a metric without special-casing.
        """

        if key in self.variables:
            return np.array(
                [point[key] for point in self.points],
                dtype=float,
            )

        values = []

        for result in self.results:
            if result is None or key not in result:
                values.append(np.nan)
                continue

            value = result[key]

            values.append(
                float(value)
                if isinstance(value, (int, float))
                else np.nan
            )

        return np.array(values, dtype=float)

    def rows(self):
        """Iterate merged {**point, **result} dicts for successful rows."""

        for point, result in zip(self.points, self.results):
            if result is not None:
                yield {**point, **result}

    # ------------------------------------------------------------------
    # Reshaping
    # ------------------------------------------------------------------

    def grid(self, key, *, x, y):
        """
        Reshape one key onto a 2-D grid for contour or pcolormesh.

        Returns (X, Y, Z) with Z[j, i] at x[i], y[j]. Requires that x
        and y are the only swept variables, so the table is rectangular.
        """

        for name in (x, y):
            if name not in self.variables:
                raise ValueError(
                    f"'{name}' is not a swept variable. "
                    f"Available: {list(self.variables)}."
                )

        extra = set(self.variables) - {x, y}

        if extra:
            raise ValueError(
                f"grid() needs exactly two swept variables; this "
                f"table also varies {sorted(extra)}. Filter the "
                f"table down or sweep only two variables."
            )

        x_values = np.asarray(self.variables[x], dtype=float)
        y_values = np.asarray(self.variables[y], dtype=float)

        values = self.column(key)

        # points were built in the variables dict's own order.
        order = list(self.variables)

        shape = tuple(
            len(self.variables[name])
            for name in order
        )

        reshaped = values.reshape(shape)

        if order[0] == x:
            reshaped = reshaped.T

        X, Y = np.meshgrid(x_values, y_values)

        return X, Y, reshaped

    # ------------------------------------------------------------------
    # Filtering and selection
    # ------------------------------------------------------------------

    def filter(self, *, constraints=None, predicates=None):
        """
        A new table keeping only rows that satisfy every constraint.

        constraints : dict of result key -> (low, high), either bound
                      None for unbounded.
        predicates  : list of callables result -> bool, for anything
                      not expressible as a range.
        """

        keep = _passes_all(
            self.results,
            constraints,
            predicates,
        )

        return DesignTable(
            dict(self.variables),
            [
                point
                for point, ok in zip(self.points, keep)
                if ok
            ],
            [
                result
                for result, ok in zip(self.results, keep)
                if ok
            ],
        )

    def best(self, objective, *, sense="min"):
        """
        The extreme row by an objective.

        Returns (result, point). objective is a result key or a
        callable result -> float.
        """

        values = _objective_values(self.results, objective)

        finite = np.isfinite(values)

        if not finite.any():
            if not callable(objective) and self.n_evaluated and not (
                _reported(self.results, objective)
            ):
                raise ValueError(f"No row reports {objective}.")

            raise ValueError(
                "No row has a finite objective value."
            )

        if sense == "min":
            index = int(np.nanargmin(np.where(finite, values, np.inf)))
        elif sense == "max":
            index = int(np.nanargmax(np.where(finite, values, -np.inf)))
        else:
            raise ValueError(
                f"sense must be 'min' or 'max', got '{sense}'."
            )

        return self.results[index], self.points[index]

    def feasibility_report(self, constraints):
        """
        How many rows each constraint passes, plus the joint count.

        This is what turns "no feasible design" into "the gain
        constraint is the binding one".
        """

        report = {}

        for key, bounds in (constraints or {}).items():
            report[key] = sum(
                1
                for result in self.results
                if result is not None
                and _within(result.get(key), bounds)
            )

        report["__all__"] = sum(
            _passes_all(self.results, constraints, None)
        )

        report["__evaluated__"] = self.n_evaluated
        report["__points__"] = len(self)

        return report

    def pareto(self, objectives):
        """Non-dominated rows; see pareto_front()."""

        return pareto_front(self, objectives)


# ----------------------------------------------------------------------
# Constraint helpers
# ----------------------------------------------------------------------

def _reported(results, key):
    """
    Whether any evaluated row has `key` at all. A block leaves a metric
    out when its table can't give it, and then no row reports it, which
    is worth saying rather than counting every row as failing.
    """

    return any(
        result is not None and key in result
        for result in results
    )


def _within(value, bounds):
    if value is None:
        return False

    if not isinstance(value, (int, float)):
        return False

    if not np.isfinite(value):
        return False

    low, high = bounds

    if low is not None and value < low:
        return False

    if high is not None and value > high:
        return False

    return True


def _passes_all(results, constraints, predicates):
    """Boolean list, one entry per row."""

    keep = []

    for result in results:
        if result is None:
            keep.append(False)
            continue

        ok = all(
            _within(result.get(key), bounds)
            for key, bounds in (constraints or {}).items()
        )

        if ok and predicates:
            ok = all(
                predicate(result)
                for predicate in predicates
            )

        keep.append(ok)

    return keep


def _objective_values(results, objective):
    values = []

    for result in results:
        if result is None:
            values.append(np.nan)
            continue

        if callable(objective):
            try:
                value = objective(result)
            except MissingQuantity:
                raise
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                value = np.nan
        else:
            value = result.get(objective, np.nan)

        values.append(
            float(value)
            if isinstance(value, (int, float))
            else np.nan
        )

    return np.array(values, dtype=float)


def _describe_constraints(constraints):
    parts = []

    for key, (low, high) in (constraints or {}).items():
        if low is not None and high is not None:
            parts.append(f"{low:g}<={key}<={high:g}")
        elif low is not None:
            parts.append(f"{key}>={low:g}")
        elif high is not None:
            parts.append(f"{key}<={high:g}")

    return parts


# ----------------------------------------------------------------------
# Sweeping
# ----------------------------------------------------------------------

def sweep_design(
    evaluate,
    *,
    variables,
    on_error="record",
    progress=False,
):
    """
    Evaluate a design function over the Cartesian product of variables.

    Parameters
    ----------
    evaluate : callable
        Takes the variable names as keyword arguments, returns a result
        dict.

    variables : dict
        Name -> 1-D array of candidate values. Insertion order defines
        the grid axis order, which grid() relies on.

    on_error : {"record", "skip", "raise"}
        "record" (default) keeps the row with a None result, which
        preserves rectangularity so grid() can reshape and np.nan marks
        the unreachable region. "skip" drops the row and breaks
        grid(). "raise" propagates.

        A MissingQuantity always propagates, as the table lacks that
        array at every point and not only at this one.

    Returns
    -------
    DesignTable
    """

    if not variables:
        raise ValueError(
            "sweep_design() needs at least one variable."
        )

    if on_error not in ("record", "skip", "raise"):
        raise ValueError(
            f"on_error must be 'record', 'skip' or 'raise', "
            f"got '{on_error}'."
        )

    names = list(variables)

    grids = [
        np.atleast_1d(np.asarray(variables[name]))
        for name in names
    ]

    total = int(np.prod([len(values) for values in grids]))

    points = []
    results = []

    for index, combination in enumerate(product(*grids)):
        point = {
            name: (
                float(value)
                if np.isscalar(value) or value.ndim == 0
                else value
            )
            for name, value in zip(names, combination)
        }

        try:
            result = evaluate(**point)

        except MissingQuantity:
            raise

        except ValueError:
            if on_error == "raise":
                raise

            if on_error == "skip":
                continue

            result = None

        points.append(point)
        results.append(result)

        if progress and (index + 1) % max(1, total // 20) == 0:
            print(
                f"  swept {index + 1}/{total}",
                flush=True,
            )

    return DesignTable(
        {
            name: np.asarray(values)
            for name, values in zip(names, grids)
        },
        points,
        results,
    )


# ----------------------------------------------------------------------
# Optimisation
# ----------------------------------------------------------------------

def optimise(
    evaluate,
    *,
    variables,
    objective,
    sense="min",
    constraints=None,
    predicates=None,
    on_error="record",
    progress=False,
    refine=None,
):
    """
    Sweep, apply constraints, and return the best feasible design.

    Returns
    -------
    dict
        "best"            : the winning result dict
        "point"           : the winning variable values
        "objective_value" : the objective at the winner
        "table"           : the full DesignTable
        "feasible"        : the constrained DesignTable
        "n_points"        : grid size
        "n_evaluated"     : rows that produced a result
        "n_feasible"      : rows passing every constraint
        "feasibility"     : per-constraint pass counts
        "refined"         : whether the 1-D refinement ran
    """

    table = sweep_design(
        evaluate,
        variables=variables,
        on_error=on_error,
        progress=progress,
    )

    feasible = table.filter(
        constraints=constraints,
        predicates=predicates,
    )

    report = table.feasibility_report(constraints)

    if len(feasible) == 0:
        details = ", ".join(
            f"no row reports {key}"
            if report["__evaluated__"] and not _reported(table.results, key)
            else f"{text} passes {report[key]}/{report['__points__']}"
            for key, text in zip(
                (constraints or {}),
                _describe_constraints(constraints),
            )
        )

        raise ValueError(
            f"No feasible design in {report['__points__']} points "
            f"({report['__evaluated__']} evaluated successfully)"
            + (f": {details}, all together 0" if details else ".")
        )

    best, point = feasible.best(objective, sense=sense)

    outcome = {
        "best": best,
        "point": point,
        "objective_value": (
            objective(best)
            if callable(objective)
            else best.get(objective)
        ),
        "table": table,
        "feasible": feasible,
        "n_points": len(table),
        "n_evaluated": table.n_evaluated,
        "n_feasible": len(feasible),
        "feasibility": report,
        "refined": False,
    }

    if refine:
        outcome.update(
            _refine(evaluate, outcome, refine)
        )

    return outcome


def _refine(evaluate, outcome, refine):
    """Slide one variable to land exactly on an active constraint."""

    variable = refine["variable"]
    key = refine["key"]
    target = refine["target"]

    fixed = {
        name: value
        for name, value in outcome["point"].items()
        if name != variable
    }

    if key not in outcome["best"]:
        raise ValueError(
            f"The best design does not report {key}, so it can't be "
            f"refined to {key} = {target:g}."
        )

    bracket = refine.get("bracket")

    if bracket is None:
        centre = outcome["point"][variable]
        span = refine.get("span", 0.2)

        bracket = (
            centre * (1.0 - span),
            centre * (1.0 + span),
        )

    try:
        solved = solve_for(
            evaluate,
            variable=variable,
            key=key,
            target=target,
            bracket=bracket,
            fixed=fixed,
        )

    except MissingQuantity:
        raise

    except ValueError:
        return {"refined": False}

    return {
        "best": solved["result"],
        "point": {**fixed, variable: solved["value"]},
        "objective_value": solved["result"].get(
            refine.get("objective", key)
        ),
        "refined": True,
    }


def solve_for(
    evaluate,
    *,
    variable,
    key,
    target,
    bracket,
    fixed=None,
    xtol=1e-9,
):
    """
    Find the variable value that puts one result key exactly on target.

    This is the one place a solver beats a grid: a single monotone
    coordinate with a scalar target, e.g. "what gm/ID gives exactly
    GBW = 10.00 MHz at this length".

    Returns
    -------
    dict
        "value", "result", "residual"
    """

    fixed = dict(fixed or {})

    low, high = bracket

    def reading(result, value):
        if key not in result:
            raise ValueError(
                f"The result at {variable} = {value:g} does not report "
                f"{key}."
            )

        return result[key]

    def residual(value):
        result = evaluate(**{**fixed, variable: value})

        return reading(result, value) - target

    residual_low = residual(low)
    residual_high = residual(high)

    if residual_low * residual_high > 0:
        raise ValueError(
            f"'{key}' does not cross {target:g} for {variable} in "
            f"[{low:g}, {high:g}]: the residual is "
            f"{residual_low:+.4g} at {low:g} and "
            f"{residual_high:+.4g} at {high:g}. Widen the bracket."
        )

    value = float(
        brentq(
            residual,
            low,
            high,
            xtol=xtol,
        )
    )

    result = evaluate(**{**fixed, variable: value})

    return {
        "value": value,
        "result": result,
        "residual": float(reading(result, value) - target),
    }


# ----------------------------------------------------------------------
# Pareto fronts
# ----------------------------------------------------------------------

def pareto_indices(values, senses):
    """
    Indices of non-dominated rows.

    values : (n, k) array of objective values
    senses : sequence of "min"/"max", one per column

    A naive O(n^2) sweep, which is fast enough for the grid sizes this
    module produces and far easier to audit than Kung's algorithm.
    """

    values = np.asarray(values, dtype=float)

    if values.ndim != 2:
        raise ValueError(
            f"values must be 2-D, got shape {values.shape}."
        )

    if len(senses) != values.shape[1]:
        raise ValueError(
            f"{len(senses)} senses for {values.shape[1]} objectives."
        )

    # Normalise to a pure minimisation problem.
    signs = np.array(
        [
            -1.0 if sense == "max" else 1.0
            for sense in senses
        ]
    )

    scores = values * signs

    usable = np.all(np.isfinite(scores), axis=1)

    keep = []

    for i in range(len(scores)):
        if not usable[i]:
            continue

        dominated = False

        for j in range(len(scores)):
            if i == j or not usable[j]:
                continue

            if np.all(scores[j] <= scores[i]) and np.any(
                scores[j] < scores[i]
            ):
                dominated = True
                break

        if not dominated:
            keep.append(i)

    return keep


def pareto_front(table, objectives):
    """
    A new DesignTable holding only the non-dominated rows.

    objectives : dict of result key -> "min"/"max", e.g.
                 {"power": "min", "GBW": "max"}

    Rows are sorted ascending by the first objective, so the result
    can be handed straight to a plot or iterated with rows().
    """

    if not objectives:
        raise ValueError(
            "pareto_front() needs at least one objective."
        )

    keys = list(objectives)

    # Without this a key that no row reports leaves every row out, and
    # the front comes back empty without saying why.
    if table.n_evaluated:
        for key in keys:
            if key not in table.variables and not _reported(
                table.results, key
            ):
                raise ValueError(
                    f"No row reports {key}, so there is no front on it."
                )

    values = np.column_stack(
        [table.column(key) for key in keys]
    )

    keep = pareto_indices(
        values,
        [objectives[key] for key in keys],
    )

    keep.sort(key=lambda index: values[index, 0])

    return DesignTable(
        dict(table.variables),
        [table.points[index] for index in keep],
        [table.results[index] for index in keep],
    )
