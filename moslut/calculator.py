"""
Operating points from whatever is known.

A device at a fixed drain and body bias has three unknowns: the gate
voltage, the length and the width. Any three facts about it pin them
down, and the facts need not be those three voltages and dimensions,
as gm/ID pins the gate as well as VGS does, an intrinsic gain pins the
length once the gate is known, and a capacitance, a transconductance
or a current pins the width. This module takes whatever was given and
works out the rest, the way a gm/ID calculator does.

The width separates out, as every quantity either does not depend on
it (the ratios, the densities, the voltages, fT) or scales with a power
of it (currents, conductances, capacitances and charges, with r_o
inversely). Therefore, the width-independent facts are solved for the
gate and the length first, at the characterised width, and the first
width-dependent fact then scales the device. A second width-dependent
fact is not wasted, as its ratio to the first has no width in it, so
it pins the gate or the length like any other ratio (ID and W together
are a current density, and gm and ID together are gm/ID).

plan() reads the facts in the same way but solves nothing, and says
what each of them sets, or which ones compete and what is missing,
which is what the interface shows under the rows as they are typed.
"""

import numpy as np

from . import plotting
from .lut import MissingQuantity, OperatingPoint


# Conductances and currents. Capacitances and terminal charges are
# recognised by name, so a database carrying more of them needs no
# change here. The noise densities sth and sfl are in A^2/Hz and, like a
# current, they scale with the width at a fixed bias.
_WIDTH_PROPORTIONAL = frozenset(
    {"gm", "gds", "gmb", "id", "isub", "sth", "sfl"}
)

# What the page calls the gate quantities, and their table names.
_ALIASES = {"gm/ID": "gm_id", "V*": "vstar"}

_BIAS_NAMES = {"vgs": "VGS", "vds": "VDS", "vsb": "VSB", "l": "L"}


class ConstraintError(ValueError):
    """
    The facts given cannot fix an operating point, whatever their
    values (too few, too many, or one that is not a fact about the
    device), which is distinct from a value that merely cannot be
    reached.
    """


class MissingFact(ConstraintError, MissingQuantity):
    """
    A fact needs something the table doesn't carry, such as gmb on a
    table without the body effect.

    It is a ConstraintError, as no value of the fact would do any
    better, so the page shows it as it shows the other refusals, and it
    is also a MissingQuantity, so a handler that lets those through
    lets this one through as well.
    """

    @classmethod
    def from_missing(cls, error):
        return cls(
            error.quantity,
            missing=error.missing,
            table=error.table,
            purpose=error.purpose,
            hint=error.hint,
        )

    def __reduce__(self):
        return (
            _rebuild_missing_fact,
            (self.quantity, self.missing, self.table, self.purpose,
             self.hint),
        )


def _rebuild_missing_fact(quantity, missing, table, purpose, hint):
    return MissingFact(
        quantity, missing=missing, table=table, purpose=purpose, hint=hint
    )


def width_exponent(quantity):
    """
    The power of the device width a quantity scales with.

    This is 1 for the extensive quantities, -1 for r_o and 0 for
    everything that does not move with width, and it takes the table's
    lower-case names.
    """

    if quantity == "ro":
        return -1

    if quantity in _WIDTH_PROPORTIONAL:
        return 1

    # cgbo is CGBO * L_eff, so it is proportional to length and not to
# width.
    if quantity.endswith("_w") or quantity == "cgbo":
        return 0

    return 1 if quantity[:1] in ("c", "q") else 0


def width_power(name):
    """width_exponent() for any spelling, the sizing names included."""

    lowered = str(name).lower()

    if lowered in ("w", "w_eff"):
        return 1

    return width_exponent(lowered)


def depends_on_width(quantity, sizing_names=("W", "W_eff", "ID")):
    """
    Whether a quantity, or an expression, moves when the device widens.

    A table quantity answers by its exponent, while an expression is a
    matter of algebra (gm/cgd has no width in it although both halves
    do), so it is probed instead, where every name that scales with
    width is doubled and the expression either moves or does not. Each
    name gets its own constant, so differences do not cancel by
    accident.
    """

    if quantity in sizing_names:
        return True

    if not plotting.is_expression(quantity):
        return width_power(quantity) != 0

    names = plotting.expression_names(quantity)

    base = {name: 1.3 + 0.7 * index for index, name in enumerate(names)}
    wider = {
        name: value * 2.0 ** width_power(name)
        for name, value in base.items()
    }

    before = plotting.evaluate_expression(quantity, base)
    after = plotting.evaluate_expression(quantity, wider)

    if not (np.isfinite(before) and np.isfinite(after)):
        return True

    return not np.isclose(before, after, rtol=1e-9, atol=0.0)


# What each role is called where the interface names it.
ROLES = ("gate", "length", "width", "gate or length", "bias")


def role(name):
    """
    What a quantity sets among the facts of calculate(), whatever its
    value, which is how the interface groups and describes them.

    It is "bias" for VDS and VSB, which are given and never solved,
    "gate" for VGS, gm/ID and V*, which set the gate ahead of any other
    fact, as _tally() places them, so that beside L only one of them
    can be given, "length" for L, "width" for a quantity that
    scales with the width, where the first such fact sets the width and
    a second one counts as its ratio to the first, and "gate or length"
    for any other, which doesn't depend on the width and sets the gate,
    or the length when another fact sets the gate. An expression that
    depends on the width can't be a fact at all, and gives None.
    """

    name = str(name)

    if name in ("VDS", "VSB"):
        return "bias"

    if name == "L":
        return "length"

    if name == "VGS" or name in _ALIASES or name in _ALIASES.values():
        return "gate"

    if plotting.is_expression(name):
        return None if depends_on_width(name) else "gate or length"

    return "width" if width_power(name) else "gate or length"


# ----------------------------------------------------------------------
# Reading the table
# ----------------------------------------------------------------------

def _reader(lut, *, L, VDS, VSB, VGS=None, op=None):
    """
    A function from a name to its value at one point.

    Either a gate voltage is given and the table is read there, one
    name at a time, or a whole operating point already solved at a
    gm/ID is given and read from. The bias voltages, the length and
    the characterised effective width are answered in both cases.
    """

    cache = {}

    def read(name):
        bias = _BIAS_NAMES.get(name.lower())

        if bias == "L":
            return L
        if bias == "VDS":
            return VDS
        if bias == "VSB":
            return VSB
        if bias == "VGS":
            return op["VGS"] if op is not None else VGS

        if name.lower() == "w_eff":
            return lut.W_eff

        if op is not None:
            return op[name] if name in op else op[name.lower()]

        if name not in cache:
            cache[name] = float(
                lut.lookup(name, L=L, VDS=VDS, VGS=VGS, VSB=VSB)
            )

        return cache[name]

    return read


class _Fact:
    """
    One width-independent fact: a function of the bias, and its target.

    `gm_id` is set when the fact is gm/ID itself (or V*, which is the
    same thing), so the gate can be solved by the table's own gm/ID
    solve rather than by root-finding on the gate voltage. `position`
    is its place among the facts given, and `pair` names the two size
    facts that a ratio of them was made from.
    """

    def __init__(self, label, evaluate, target, gm_id=None):
        self.label = label
        self.evaluate = evaluate
        self.target = float(target)
        self.gm_id = gm_id
        self.position = None
        self.pair = None

    def residual(self, read):
        try:
            value = float(self.evaluate(read))
        except MissingQuantity:
            # The table lacks it at every point and not only at this
            # one, so we let it through rather than call it unreached.
            raise
        except (ValueError, KeyError, ZeroDivisionError, OverflowError):
            return np.nan

        return value - self.target if np.isfinite(value) else np.nan


def _quantity(read_name):
    return lambda read: read(read_name)


def _expression(expression):
    names = plotting.expression_names(expression)

    return lambda read: plotting.evaluate_expression(
        expression, {name: read(name) for name in names}
    )


def _ratio(name, power, anchor, anchor_power):
    """
    Two width-dependent quantities as one that is not.

    Each is taken to the root of its own width power, which leaves both
    proportional to W itself, so their quotient then has no W in it.
    """

    def evaluate(read):
        return (
            abs(read(name)) ** (1.0 / power)
            / abs(read(anchor)) ** (1.0 / anchor_power)
        )

    return evaluate


# ----------------------------------------------------------------------
# Classifying what was given
# ----------------------------------------------------------------------

def _refuse_missing(lut, names, *, quantity=None, purpose=None):
    """
    Raise MissingFact when the table can't give one of `names`, naming
    every array it lacks for them rather than only the first.
    """

    missing = []
    hint = None

    for name in names:
        try:
            lut.require(name)
        except MissingQuantity as error:
            missing += [array for array in error.missing
                        if array not in missing]
            hint = hint or error.hint

    if missing:
        raise MissingFact(
            quantity or str(names[0]).lower(),
            missing=missing,
            table=lut.label,
            purpose=purpose,
            hint=hint,
        )


def _resolve_name(lut, name):
    """The table's spelling of a quantity named on the page."""

    if name in _ALIASES:
        return _ALIASES[name]

    if name in lut.available_quantities:
        return name

    lowered = {quantity.lower(): quantity for quantity in lut.available_quantities}

    if name.lower() in lowered:
        return lowered[name.lower()]

    # A quantity the package knows but this table can't give is refused
    # with the arrays it lacks, and only a name no table could carry
    # gets the plain message.
    if lut.knows(name):
        _refuse_missing(lut, [name])

    raise ConstraintError(f"'{name}' is not a quantity.")


def _check_expression(lut, expression):
    """
    Refuse an expression that reads something the table can't give,
    before any solve, as no gate or length would make it readable.
    """

    text = expression[1:].strip()
    table_names = []

    for name in plotting.expression_names(expression):
        lowered = name.lower()

        if lowered in _BIAS_NAMES or lowered == "w_eff":
            continue

        if lowered == "w":
            raise ConstraintError(
                f"{text} reads the drawn width W, which does not scale "
                f"in proportion with the device as the width offset is "
                f"fixed. Write W_eff, the effective width, in its place."
            )

        if not lut.knows(name):
            raise ConstraintError(
                f"'{name}' in '{text}' is not a quantity."
            )

        table_names.append(name)

    _refuse_missing(lut, table_names, quantity=text,
                    purpose=f"the expression {text}")


def _read_name(lut, name):
    """
    What a given name is, whatever value it is given.

    Returns (kind, table name, power), where kind is "bias" for VDS,
    VSB, VGS and L, "size" for a fact that scales with a power of the
    width, which is then its power, and "fact" for one that doesn't,
    whose power is 0. The table name of an expression is the
    expression itself. A name that can't be a fact about the device
    raises ConstraintError, and one the table can't give raises
    MissingFact.
    """

    if name in ("VDS", "VSB", "VGS", "L"):
        return "bias", name, 0

    if name in ("W", "W_eff"):
        return "size", "W_eff", 1

    if name == "ID":
        return "size", "id", 1

    if plotting.is_expression(name):
        _check_expression(lut, name)

        if depends_on_width(name):
            raise ConstraintError(
                f"'{name[1:].strip()}' changes with the device "
                f"width, so it cannot be held as a fact about the "
                f"bias. A width-free ratio such as gm/cgd_tot can."
            )

        return "fact", name, 0

    table_name = _resolve_name(lut, name)
    power = width_exponent(table_name.lower())

    return ("size" if power else "fact"), table_name, power


def _classify_one(lut, name, value):
    """
    One given fact with its value, as ("bias", value), ("size", (table
    name, power, target, label)) or ("fact", _Fact).
    """

    value = float(value)
    kind, table_name, power = _read_name(lut, name)

    if kind == "bias":
        return kind, value

    if kind == "size":
        if name in ("W", "W_eff"):
            if name == "W":
                value -= lut.dW

            if value <= 0:
                raise ConstraintError(
                    f"W = {value:g} m leaves no effective width."
                )

            return kind, (table_name, power, value, name)

        if value == 0:
            raise ConstraintError(f"{name} must be non-zero.")

        return kind, (table_name, power, abs(value), name)

    if plotting.is_expression(name):
        return kind, _Fact(name[1:].strip(), _expression(name), value)

    gm_id = None

    if table_name == "gm_id":
        if value <= 0:
            raise ConstraintError("gm/ID must be positive.")
        gm_id = value

    elif table_name == "vstar":
        if value <= 0:
            raise ConstraintError("V* must be positive.")
        gm_id = 2.0 / value

    return kind, _Fact(name, _quantity(table_name), value, gm_id=gm_id)


def _place(kind, item, name, position, sorted_into):
    """Put one classified fact where _classify() and plan() keep it."""

    bias, pinned, sizes, facts = sorted_into

    if kind == "bias":
        bias[name] = item

        if name in ("VGS", "L"):
            pinned[name] = position

    elif kind == "size":
        sizes.append((item, position))

    else:
        item.position = position
        facts.append(item)


def _anchor(sizes, facts):
    """
    The first size fact, which sets the width, where each of the others
    joins the width-independent facts as its ratio to the first, as
    that ratio has no width in it.
    """

    if not sizes:
        return None

    anchor_name, anchor_power, anchor_target, anchor_label = sizes[0][0]

    for (name, power, target, label), position in sizes[1:]:
        fact = _Fact(
            f"{label} with {anchor_label}",
            _ratio(name, power, anchor_name, anchor_power),
            target ** (1.0 / power)
            / anchor_target ** (1.0 / anchor_power),
            # ID and W together are a current density, gm and ID
            # together are gm/ID, where the latter solves as one.
            gm_id=(
                target / anchor_target
                if (name, anchor_name) == ("gm", "id")
                else anchor_target / target
                if (name, anchor_name) == ("id", "gm")
                else None
            ),
        )

        fact.position = position
        fact.pair = (anchor_label, label)
        facts.append(fact)

    return sizes[0][0]


def _classify(lut, given):
    """
    Split the given facts into biases, width-independent facts and the
    width anchor.

    Returns (bias, facts, anchor, pinned), where bias maps VDS, VSB, VGS
    and L to values, facts are the _Fact list, anchor is (name, power,
    target, label) or None, and pinned maps a given VGS or L to its
    place among the facts given.
    """

    sorted_into = ({}, {}, [], [])
    bias, pinned, sizes, facts = sorted_into

    for position, (name, value) in enumerate(given):
        kind, item = _classify_one(lut, name, value)
        _place(kind, item, name, position, sorted_into)

    for name in ("VDS", "VSB"):
        if name not in bias:
            raise ConstraintError(f"{name} needs a value.")

    anchor = _anchor(sizes, facts)

    return bias, facts, anchor, pinned


def _gate_first(facts):
    """
    The two facts that fix the gate and the length when neither is
    given, with the one that the gate is solved from first, which is
    gm/ID, V* or gm with ID when one of them is given, as the table's
    own solve then finds the gate.
    """

    return sorted(facts, key=lambda fact: fact.gm_id is None)


_COUNTS = ("no", "one", "two", "three", "four", "five", "six")


def _count_word(count):
    return _COUNTS[count] if count < len(_COUNTS) else str(count)


def _tally(pinned, facts):
    """
    How the facts stand against the gate and the length, which they
    have to fix between them, before anything is solved.

    `pinned` maps a given VGS or L to its place among the facts given,
    and `facts` are the width-independent facts, each with its own
    place. Returns a dict with "status", which is "ok", "too many" or
    "too few", and for too many also "competing" (the labels that
    compete, in the order they were given), "slot" (what they compete
    for, "gate", "length" or "gate and length"), "extra" (how many too
    many there are) and, for the gate or the length, "keep_one" (the
    labels among them of which only one should be given).
    """

    count = len(pinned) + len(facts)

    # Each fact goes with what it sets on its own, the gate for VGS,
    # gm/ID and V*, the length for L, and either for any other, which
    # then sets whichever of the two is left.
    entries = sorted(
        [(at, name, name == "VGS") for name, at in pinned.items()]
        + [(fact.position, fact.label, fact.gm_id is not None)
           for fact in facts]
    )

    gate = [label for _, label, sets_gate in entries if sets_gate]
    free = [
        label for _, label, sets_gate in entries
        if not sets_gate and label != "L"
    ]
    everything = [label for _, label, _ in entries]

    # Two facts that each fix gm/ID (gm/ID, V*, or gm with ID) say the
    # same thing twice, so they can't fix the length between them as
    # well, and the length would then be met everywhere or nowhere.
    alike = [
        fact.label
        for fact in sorted(facts, key=lambda fact: fact.position)
        if fact.gm_id is not None
    ]

    if len(alike) > 1:
        if count == len(alike):
            # Nothing else is given, so all but one of them are too
            # many, even though the length would then still be free.
            competing, slot, extra = alike, "gate", len(alike) - 1

        elif count == 3:
            # Two of them and one other fact, so one of the two is too
            # many. A VGS is named with them, as it sets the gate as
            # well, while an L or any other fact sets the length.
            competing, slot, extra = gate, "gate", 1

        else:
            # Four facts or more, which are all named, as the gate and
            # the length take two of them.
            competing, slot, extra = everything, "gate and length", count - 2

        return {
            "status": "too many",
            "competing": competing,
            "slot": slot,
            "extra": extra,
            "keep_one": alike if slot == "gate" else [],
        }

    if count < 2:
        return {"status": "too few"}

    if count == 2:
        return {"status": "ok"}

    extra = count - 2

    if extra > 1:
        competing, slot = everything, "gate and length"

    elif len(gate) > 1:
        competing, slot = gate, "gate"

    elif "L" in pinned:
        if gate:
            competing = [label for label in everything if label not in gate]
            slot = "length"
        else:
            competing, slot = free, "gate"

    else:
        competing, slot = free, ("length" if gate else "gate and length")

    return {
        "status": "too many",
        "competing": competing,
        "slot": slot,
        "extra": extra,
        "keep_one": competing if slot != "gate and length" else [],
    }


def _count_message(bias, facts, standing):
    """What calculate() says for a tally that isn't "ok", or None."""

    if standing["status"] == "ok":
        return None

    if standing["status"] == "too many":
        competing = standing["competing"]
        keep_one = standing["keep_one"]
        extra = _count_word(standing["extra"])

        if standing["slot"] == "gate and length":
            message = (
                f"{_spoken(competing)} are {_count_word(len(competing))} "
                f"facts, but only the gate and the length are free to "
                f"satisfy them, which is {extra} too many."
            )
        else:
            together = "both" if len(competing) == 2 else "all"
            which = "them" if keep_one == competing else _spoken(keep_one)
            message = (
                f"{_spoken(competing)} {together} set the "
                f"{standing['slot']}, which is {extra} too many, so give "
                f"only one of {which}."
            )

        if any(fact.pair for fact in facts):
            message += (
                " Two size quantities count as one fact (their ratio), "
                "so ID and W together fix the current density."
            )

        return message

    if "L" in bias:
        return (
            "The gate is not set: give gm/ID, V* or VGS, or any "
            "width-independent quantity such as gm/gds or fT, or two "
            "size quantities, such as ID and W, whose ratio fixes the "
            "current density."
        )

    if "VGS" in bias or facts:
        return (
            "L is not set: give it, or a second width-independent "
            "quantity (gm/gds, fT, ...) or a second size quantity (ID "
            "with W, gm with cgg_tot, ...) and the length is solved from it."
        )

    return (
        "Neither the gate nor the length is set: give two of L, VGS, "
        "gm/ID, V*, or any width-independent quantity such as gm/gds."
    )


def _count_check(bias, facts, pinned):
    """Exactly two facts between the gate and the length, or say why."""

    message = _count_message(bias, facts, _tally(pinned, facts))

    if message is not None:
        raise ConstraintError(message)


def _spoken(names):
    """["a", "b", "c"] -> "a, b and c"."""

    names = list(names)

    if len(names) <= 1:
        return "".join(names)

    return f"{', '.join(names[:-1])} and {names[-1]}"


def plan(lut, given):
    """
    What each given fact sets, read as calculate() reads it but without
    solving anything, so that the page can say it while the facts are
    being typed.

    A fact that can't be one, such as a quantity the table can't give,
    is noted in "problems" and left out, and the rest are still read,
    so the page can say what they set as well as what is wrong. A fact
    whose value is wrong (a current of zero, say) is noted as well but
    kept, as what it sets doesn't depend on its value.

    Returns a dict
        "status"    : "ok", "too many" or "too few", for the facts that
                      are left, as calculate() counts them
        "message"   : what calculate() raises for that status, or None
        "problems"  : [(name, message)], in the order given, with a
                      missing VDS or VSB last
        "gate", "length" : the labels that set each
        "together"  : two labels that set the gate and the length
                      between them, when neither is solved by the
                      gm/ID solve (see "by_gm_id")
        "width"     : the label that sets the width, or None
        "needs"     : for too few, "gate", "length" or "gate and length"
        "competing", "slot", "extra" : for too many, as the labels that
                      compete, what for and how many too many
        "keep_one"  : for too many in the gate or the length, the labels
                      among "competing" of which only one should be
                      given, which are all of them unless VGS competes
                      with two facts that each fix gm/ID
        "pairs"     : {label: (first, second)} for the facts that are
                      the ratio of two size facts, as typed
        "by_gm_id"  : the labels of the facts that are solved by the
                      table's own gm/ID solve, which are gm/ID, V* and
                      gm with ID (in either order)
        "entries"   : every label that sets the gate or the length, in
                      the order given

    The labels are the names given, apart from an expression, which is
    labelled without its "=", and the ratio of two size facts, which is
    labelled "W with ID" as calculate() labels it.
    """

    problems = []
    sorted_into = ({}, {}, [], [])
    bias, pinned, sizes, facts = sorted_into

    for position, (name, value) in enumerate(given):
        try:
            _read_name(lut, name)

        except ValueError as error:
            # ConstraintError and MissingFact are ValueErrors, and so is
            # an expression that doesn't parse.
            problems.append((name, str(error)))
            continue

        try:
            kind, item = _classify_one(lut, name, value)

        except (ValueError, TypeError) as error:
            problems.append((name, str(error)))
            kind, item = _classify_one(lut, name, 1.0)

        _place(kind, item, name, position, sorted_into)

    for name in ("VDS", "VSB"):
        if name not in bias:
            problems.append((name, f"{name} needs a value."))

    anchor = _anchor(sizes, facts)
    standing = _tally(pinned, facts)

    planned = {
        "status": standing["status"],
        "message": _count_message(bias, facts, standing),
        "problems": problems,
        "gate": ["VGS"] if "VGS" in bias else [],
        "length": ["L"] if "L" in bias else [],
        "together": [],
        "width": anchor[3] if anchor is not None else None,
        "needs": None,
        "competing": standing.get("competing", []),
        "slot": standing.get("slot"),
        "extra": standing.get("extra", 0),
        "keep_one": standing.get("keep_one", []),
        "pairs": {
            fact.label: fact.pair for fact in facts if fact.pair
        },
        "by_gm_id": [
            fact.label for fact in facts if fact.gm_id is not None
        ],
        "entries": [
            label for _, label in sorted(
                [(at, name) for name, at in pinned.items()]
                + [(fact.position, fact.label) for fact in facts]
            )
        ],
    }

    # The roles follow the branches of _calculate().
    if standing["status"] == "ok":
        if "VGS" in bias and "L" in bias:
            pass

        elif "L" in bias:
            planned["gate"] = [facts[0].label]

        elif "VGS" in bias:
            planned["length"] = [facts[0].label]

        else:
            inner, outer = _gate_first(facts)

            if inner.gm_id is None:
                planned["together"] = [inner.label, outer.label]
            else:
                planned["gate"] = [inner.label]
                planned["length"] = [outer.label]

    elif standing["status"] == "too few":
        if facts:
            planned["gate"] = [facts[0].label]

        planned["needs"] = (
            "gate" if "L" in bias
            else "length" if "VGS" in bias or facts
            else "gate and length"
        )

    return planned


# ----------------------------------------------------------------------
# Root finding over the table's own grid
# ----------------------------------------------------------------------

def _roots(residual, grid, xtol):
    """
    Every crossing of zero along a grid, refined between neighbours.

    Returns the roots and the span of the residual seen, so a target
    out of reach can be reported against what is reachable.
    """

    from scipy.optimize import brentq

    values = [residual(x) for x in grid]
    finite = [value for value in values if np.isfinite(value)]

    roots = []

    for index in range(len(grid) - 1):
        a, b = values[index], values[index + 1]

        if not (np.isfinite(a) and np.isfinite(b)):
            continue

        if a == 0.0:
            roots.append(float(grid[index]))
        elif a * b < 0.0:
            roots.append(
                float(brentq(residual, grid[index], grid[index + 1],
                             xtol=xtol))
            )

    if values and np.isfinite(values[-1]) and values[-1] == 0.0:
        roots.append(float(grid[-1]))

    span = (min(finite), max(finite)) if finite else None

    return roots, span


class Unreached(ValueError):
    """
    A fact whose value the table doesn't reach, where `label` and
    `target` are the fact and its value, `span` is the (low, high) the
    table does reach (or None when the fact can't be evaluated at all)
    and `where` says where it was looked for, so that the interface can
    say it again in the scale the value was typed in.
    """

    def __init__(self, label, target, span, where):
        self.label = label
        self.target = target
        self.span = span
        self.where = where

        if span is None:
            message = f"{label} cannot be evaluated {where}."
        else:
            message = (
                f"{label} = {target:.4g} is not reached {where}, as the "
                f"table spans {span[0]:.4g} to {span[1]:.4g} there."
            )

        super().__init__(message)

    def __reduce__(self):
        return (
            Unreached, (self.label, self.target, self.span, self.where),
        )


def _reach(fact, span, where):
    """The Unreached error for a fact, from the span of its residual."""

    if span is not None:
        span = tuple(bound + fact.target for bound in span)

    return Unreached(fact.label, fact.target, span, where)


class _Point:
    """A solved gate: either a gm/ID or a gate voltage, at one length."""

    def __init__(self, lut, *, L, VDS, VSB, use_valid, gm_id=None, VGS=None):
        self.L = L

        if gm_id is not None:
            self.op = lut.lookup_by_gmid(
                gm_id, L=L, VDS=VDS, VSB=VSB, use_valid=use_valid
            )
            self.VGS = self.op["VGS"]
            self.read = _reader(lut, L=L, VDS=VDS, VSB=VSB, op=self.op)
        else:
            self.op = None
            self.VGS = VGS
            self.read = _reader(lut, L=L, VDS=VDS, VSB=VSB, VGS=VGS)


def _solve_gate(lut, fact, *, L, VDS, VSB, use_valid, notes, coarse=False):
    """The gate at one length that meets one fact."""

    if fact.gm_id is not None:
        return _Point(lut, L=L, VDS=VDS, VSB=VSB, use_valid=use_valid,
                      gm_id=fact.gm_id)

    def residual(VGS):
        return fact.residual(
            _reader(lut, L=L, VDS=VDS, VSB=VSB, VGS=VGS)
        )

    grid = lut.VGS[::4] if coarse else lut.VGS

    roots, span = _roots(residual, np.asarray(grid, dtype=float), 1e-7)

    if not roots:
        raise _reach(fact, span, f"at L = {L * 1e6:.4g} µm over the "
                                 f"characterised gate range")

    if len(roots) > 1 and notes is not None:
        notes.append(
            f"{fact.label} = {fact.target:.4g} is met at more than one "
            f"gate voltage ({', '.join(f'{v:.3f} V' for v in roots)}), "
            f"and the lowest is used. Pin VGS to choose another."
        )

    return _Point(lut, L=L, VDS=VDS, VSB=VSB, use_valid=use_valid,
                  VGS=roots[0])


def _solve_length(lut, residual_at, label, notes, grid):
    roots, span = _roots(residual_at, grid, 1e-12)

    if not roots:
        raise label(span)

    if len(roots) > 1:
        notes.append(
            f"More than one length fits "
            f"({', '.join(f'{L * 1e6:.4g} µm' for L in roots)}), "
            f"and the shortest is used. Pin L to choose another."
        )

    return roots[0]


# ----------------------------------------------------------------------
# The calculator
# ----------------------------------------------------------------------

def calculate(lut, given, *, use_valid=False):
    """
    The operating point a set of facts describes.

    Parameters
    ----------
    lut : MOSLUT
    given : list of (name, value)
        Names as the page offers them: VDS, VSB, VGS, L, gm/ID, V*, ID,
        W, any table quantity, or an expression written "=gm/cgd".
        Values in SI units. VDS and VSB are required, and the remaining
        facts must fix the gate, the length and (optionally) the width.

    Returns
    -------
    dict
        "op"          : every quantity, extensive ones at the width the
                        facts imply, plus W, W_eff, ID and area
        "solved"      : the names worked out rather than given
        "width_given" : False when the device is the characterised one
        "notes"       : remarks on the solve, such as a second root

        "op" holds only what this table can give, and reading a
        quantity it can't give from it raises MissingQuantity.

    Raises
    ------
    MissingFact
        when a fact needs an array the table doesn't carry, which is
        checked before any solve. It is a ConstraintError and a
        MissingQuantity at once.
    ConstraintError
        when the facts can't fix a point whatever their values.
    ValueError
        when a value is out of the table's reach.
    """

    try:
        return _calculate(lut, given, use_valid=use_valid)

    except MissingFact:
        raise

    except MissingQuantity as error:
        # The facts are checked before the solve, so this is only a
        # safety net. An array the table lacks is missing at every
        # point, so no value of the facts would do any better and we
        # refuse it the same way.
        raise MissingFact.from_missing(error) from error


def _calculate(lut, given, *, use_valid):
    bias, facts, anchor, pinned = _classify(lut, given)
    _count_check(bias, facts, pinned)

    VDS, VSB = bias["VDS"], bias["VSB"]
    notes = []
    solved = []

    if "VGS" in bias and "L" in bias:
        point = _Point(lut, L=bias["L"], VDS=VDS, VSB=VSB,
                       use_valid=use_valid, VGS=bias["VGS"])

    elif "L" in bias:
        point = _solve_gate(lut, facts[0], L=bias["L"], VDS=VDS, VSB=VSB,
                            use_valid=use_valid, notes=notes)
        solved.append("VGS")

    elif "VGS" in bias:
        fact = facts[0]
        VGS = bias["VGS"]

        def residual(L):
            return fact.residual(
                _reader(lut, L=L, VDS=VDS, VSB=VSB, VGS=VGS)
            )

        L = _solve_length(
            lut, residual,
            lambda span: _reach(fact, span, f"at VGS = {VGS:.3f} V over "
                                            f"the characterised lengths"),
            notes, np.asarray(lut.L, dtype=float),
        )

        point = _Point(lut, L=L, VDS=VDS, VSB=VSB, use_valid=use_valid,
                       VGS=VGS)
        solved.append("L")

    else:
        # The gate is solved at every length from the fact that pins it
        # best (gm/ID by the table's own solve), and the length from the
        # other one.
        inner, outer = _gate_first(facts)

        coarse = inner.gm_id is None
        grid = np.asarray(lut.L if not coarse else lut.L[::2], dtype=float)

        def residual(L):
            try:
                point = _solve_gate(lut, inner, L=L, VDS=VDS, VSB=VSB,
                                    use_valid=use_valid, notes=None,
                                    coarse=coarse)
            except MissingQuantity:
                raise
            except ValueError:
                return np.nan

            return outer.residual(point.read)

        L = _solve_length(
            lut, residual,
            lambda span: _reach(outer, span,
                                f"with {inner.label} = {inner.target:.4g} "
                                f"at any characterised length"),
            notes, grid,
        )

        point = _solve_gate(lut, inner, L=L, VDS=VDS, VSB=VSB,
                            use_valid=use_valid, notes=notes)
        solved += ["VGS", "L"]

    op = _operating_point(lut, point, VDS=VDS, VSB=VSB)

    # -- the width ----------------------------------------------------
    if anchor is not None:
        name, power, target, label = anchor
        reference = abs(op[name]) if name != "W_eff" else lut.W_eff

        if not np.isfinite(reference) or reference <= 0:
            raise ValueError(
                f"{label} is zero at this bias, so it cannot set the "
                f"width. Size by another quantity."
            )

        ratio = (target / reference) ** (1.0 / power)

        # A width that was typed is not one that was worked out, whether
        # it set the size itself or stood beside a current as a density.
        if not {"W", "W_eff"} & {name for name, _ in given}:
            solved.append("W")
    else:
        ratio = 1.0

    sized = {
        key: (
            value * ratio ** width_exponent(key.lower())
            if isinstance(value, float) and width_exponent(key.lower())
            else value
        )
        for key, value in op.items()
    }

    sized["W_eff"] = lut.W_eff * ratio
    sized["W"] = sized["W_eff"] + lut.dW
    sized["ID"] = abs(sized["id"])
    sized["area"] = sized["W"] * sized["L"]
    sized["W_char"] = float(lut.W)

    return {
        "op": OperatingPoint(sized, table=lut),
        "solved": solved,
        "width_given": anchor is not None,
        "notes": notes,
    }


def _operating_point(lut, point, *, VDS, VSB):
    """
    Every quantity the table can give, at a solved point.

    lookup_by_gmid() returns only those, and available_quantities lists
    only those, so a reduced table gives a shorter report rather than
    one with gaps in it.
    """

    if point.op is not None:
        return {key: float(value) for key, value in point.op.items()}

    op = {
        quantity: float(
            lut.lookup(quantity, L=point.L, VDS=VDS, VGS=point.VGS, VSB=VSB)
        )
        for quantity in lut.available_quantities
    }

    op.update(L=float(point.L), VGS=float(point.VGS),
              VDS=float(VDS), VSB=float(VSB))

    return op
