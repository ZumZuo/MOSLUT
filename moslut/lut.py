from pathlib import Path
import numpy as np
from scipy.interpolate import RegularGridInterpolator
from scipy.optimize import brentq
from itertools import product

from . import database


class MissingQuantity(ValueError, KeyError):
    """
    A quantity was asked for that the table doesn't carry.

    It is a ValueError, so the interface shows its message like any
    other "this can't be done", and it is also a KeyError, so code that
    reads an operating point with op[name] and catches KeyError still
    works. Handlers that turn a ValueError into "this point can't be
    solved" must let this one through, as no other point would do any
    better.

    quantity  what was asked for, such as "gmb_gm" or "cgd_tot"
    missing   the arrays the table lacks for it, such as ("gmb",)
    table     the table's name, as MOSLUT.label gives it
    purpose   what it was needed for, such as "the gain", when known
    """

    def __init__(self, quantity, *, missing=None, table=None, purpose=None,
                 hint=None):
        self.quantity = quantity
        self.missing = tuple(missing) if missing else (quantity,)
        self.table = table
        self.purpose = purpose
        self.hint = hint

        super().__init__(self._message())

    def _message(self):
        table = f"the {self.table} table" if self.table else "this table"
        missing = _spoken_list(self.missing)

        if self.purpose:
            subject = self.purpose[0].upper() + self.purpose[1:]
            text = f"{subject} needs {missing}, which {table} does not carry."

        elif self.missing == (self.quantity,):
            text = f"{table[0].upper()}{table[1:]} does not carry {missing}."

        else:
            text = (
                f"{self.quantity} needs {missing}, which {table} does not "
                f"carry."
            )

        if self.hint:
            text += f" {self.hint}"

        return text

    def __str__(self):
        # KeyError would put the message in quotes.
        return self.args[0] if self.args else ""

    def __reduce__(self):
        return (
            _rebuild_missing_quantity,
            (self.quantity, self.missing, self.table, self.purpose,
             self.hint),
        )


def _spoken_list(names):
    """("a", "b", "c") -> "a, b and c"."""

    names = list(names)

    if len(names) <= 1:
        return "".join(names)

    return ", ".join(names[:-1]) + " and " + names[-1]


def _rebuild_missing_quantity(quantity, missing, table, purpose, hint):
    return MissingQuantity(
        quantity,
        missing=missing,
        table=table,
        purpose=purpose,
        hint=hint,
    )


class OperatingPoint(dict):
    """
    The dict that lookup_by_gmid() and size() return.

    It behaves as a plain dict, except that asking for a quantity the
    table doesn't carry raises MissingQuantity naming the table, rather
    than a bare KeyError. "in" and get() work as they always do, so code
    can still test for a quantity before reading it.
    """

    def __init__(self, values=(), *, table=None):
        super().__init__(values)
        self.table = table

    def __missing__(self, key):
        lut = self.table

        if lut is not None and isinstance(key, str) and lut.knows(key):
            lut.require(key)

        raise KeyError(key)

    def copy(self):
        return OperatingPoint(self, table=self.table)

    def __reduce__(self):
        return (OperatingPoint, (dict(self),))


class MOSLUT:
    """
    MOS transistor lookup table.

    Canonical LUT axis order:
        (L, VSB, VDS, VGS)

    SI units are used internally:
        L, W            : m
        VSB,VDS,VGS,VTH : V
        ID              : A
        GM,GDS,GMB      : S
        Capacitance     : F

    The table only has to carry ID, GM and GDS on the grid, and the
    format is described in moslut/database.py. Everything else is
    loaded when it is there, has() says whether a quantity can be given
    and require() raises MissingQuantity when it can't.
    """

    AXIS_NAMES = ("L", "VSB", "VDS", "VGS")

    # These are the quantities a first-generation table always carried,
    # in the order that the package has listed them since. None of them
    # is required any more apart from id, gm and gds, and the order is
    # kept so that the lists the interface shows don't change.
    BASE_QUANTITIES = {
        "id": "ID",
        "gm": "GM",
        "gds": "GDS",
        "gmb": "GMB",
        "vth": "VTH",
        "vov": "VOV",

        "cgg": "CGG",
        "cgd": "CGD",
        "cgs": "CGS",
        "cgb": "CGB",

        "cdg": "CDG",
        "cdd": "CDD",
        "cds": "CDS",
        "cdb": "CDB",

        "csg": "CSG",
        "csd": "CSD",
        "css": "CSS",
        "csb": "CSB",

        "cbg": "CBG",
        "cbd": "CBD",
        "cbs": "CBS",
        "cbb": "CBB",

        "qg": "QG",
        "qd": "QD",
        "qs": "QS",
        "qb": "QB",
    }

    # Each derived quantity with the quantities it is computed from. A
    # derived quantity is offered only when the table carries all of
    # them, so a table without gmb has no gmb_gm and one without the
    # intrinsic cgg has no cgg_w or ft_est.
    DERIVED = {
        "gm_id": ("gm", "id"),
        "gm_gds": ("gm", "gds"),
        "gds_id": ("gds", "id"),
        "id_w": ("id",),
        "gm_w": ("gm",),
        "gds_w": ("gds",),
        "ro": ("gds",),
        "vstar": ("id", "gm"),
        "cgg_w": ("cgg",),
        "ft_est": ("gm", "cgg"),
        "gmb_gm": ("gmb", "gm"),
    }

    # What each derived quantity is, as (unit, meaning, formula), which
    # the interface shows beside the quantity and in its glossary, with
    # ft, which is derived from the total gate capacitance. The formula
    # is the one _derive() takes, written as a designer writes it, and
    # the tests hold this to DERIVED, so that nothing is derived without
    # a description.
    DERIVED_MEANINGS = {
        "gm_id": ("1/V", "transconductance efficiency", "gm/ID"),
        "gm_gds": ("", "intrinsic gain", "gm/gds"),
        "gds_id": ("1/V", "output conductance per unit of current", "gds/ID"),
        "id_w": (
            "A/m", "current density, where 1 A/m is 1 \u00b5A/\u00b5m",
            "ID/W_eff",
        ),
        "gm_w": (
            "S/m", "transconductance per unit of width", "gm/W_eff",
        ),
        "gds_w": (
            "S/m", "output conductance per unit of width", "gds/W_eff",
        ),
        "ro": ("\u03a9", "small-signal output resistance", "1/gds"),
        "vstar": (
            "V", "the inversion level written as a voltage", "2 ID/gm",
        ),
        "cgg_w": (
            "F/m", "intrinsic gate capacitance per unit of width",
            "cgg/W_eff",
        ),
        "ft_est": (
            "Hz", "transit frequency from the intrinsic gate capacitance, "
            "which leaves out the overlaps", "gm/(2\u03c0 cgg)",
        ),
        "gmb_gm": ("", "body transconductance over gm", "gmb/gm"),
        "ft": (
            "Hz", "transit frequency, with the overlaps",
            "gm/(2\u03c0 cgg_tot)",
        ),
    }

    # The six total capacitances, which are positive and include the
    # overlap and the junction terms. Each one is either stored in the
    # table or assembled from the parts in database.TOTALS_FROM_PARTS.
    TOTALS = ("cgg_tot", "cgd_tot", "cgs_tot", "cgb_tot", "cdb_tot",
              "csb_tot")

    # The terminal capacitances, each named by its intrinsic term, whose
    # total is the same name with "_tot".
    TERMINAL_PAIRS = ("cgg", "cgd", "cgs", "cgb", "cdb", "csb")

    # Recorded only by the extended characterisation deck. A v0
    # database lacks them, so they are loaded when present and the
    # quantities derived from them are offered only then.
    OPTIONAL_QUANTITIES = {
        "cgdo": "CGDO",
        "cgso": "CGSO",
        "capbd": "CAPBD",
        "capbs": "CAPBS",
        "qinv": "QINV",
        "isub": "ISUB",
        "vdsat": "VDSAT",
        "vdseff": "VDSEFF",
    }

    # The terminal totals of two parts, the intrinsic term and its
    # overlap or junction, taken from database.TOTALS_FROM_PARTS so the
    # two can't drift apart. Only the tests still read it.
    TOTAL_CAPACITANCES = {
        total: parts
        for total, parts in database.TOTALS_FROM_PARTS.items()
        if len(parts) == 2
    }

    # Thresholds used by compute_valid().
    #
    #   id_w_floor        : A/m. 1e-3 A/m == 1 nA/um. Below this the
    #                       compact model is reporting numerical noise
    #                       rather than a current a designer can use.
    #   vov_floor         : V. Minimum VDS required even when vgsteff
    #                       collapses towards zero in weak inversion.
    #   saturation_margin : V. Extra VDS headroom demanded on top of
    #                       max(vov, vov_floor).
    DEFAULT_VALID_CRITERIA = {
        "id_w_floor": 1e-3,
        "vov_floor": 0.05,
        "saturation_margin": 0.0,
    }

    # Keys that size() has already rescaled from the characterisation
    # width to the sized width, so they must not be rescaled again.
    SCALED_BY_SIZE = frozenset(
        {
            "gm",
            "gds",
            "ro",
            "ID",
            "W",
            "W_eff",
        }
    )

    def __init__(self, path):
        self.path = Path(path)

        if not self.path.is_file():
            raise FileNotFoundError(
                f"No database at {self.path}. The databases are built "
                "from a PDK's device models and are not distributed "
                "with moslut, so build them with \"moslut characterise "
                "<profile>\" (see docs/ngspice.md), or try the interface "
                "on synthetic tables with \"moslut ui --demo\"."
            )

        # We let the format module judge the structure first, as it
        # reads only the headers and the small members, so a file that
        # isn't a table or is malformed is refused before we load any
        # of its data.
        description = database.describe(self.path)

        if description["defects"]:
            raise ValueError(
                f"{self.path.name} cannot be loaded: "
                + " ".join(description["defects"])
            )

        self.schema = description["schema"]

        self.device_type = description["device_type"]
        self.technology = description["technology"]
        self.model = description["model"]
        self.device = description["device"] or description["model"]
        self.corner = description["corner"] or "unspecified"

        self.vdd = description["vdd"]
        self.temperature = description["temperature"]

        self.constants = dict(description["constants"])
        self.provenance = dict(description["provenance"])

        with np.load(self.path) as data:
            self.L = np.asarray(data["L"], dtype=float)
            self.VSB = np.asarray(data["VSB"], dtype=float)
            self.VDS = np.asarray(data["VDS"], dtype=float)
            self.VGS = np.asarray(data["VGS"], dtype=float)

            # The axes stay float64 so grid comparisons are exact, but
            # the bulk arrays keep whatever precision they were stored
            # at. A float32 database is half the size both on disk and
            # in memory, which is what makes a five-corner set
            # practical, and float32 still carries about seven
            # significant digits, which is far beyond the compact
            # model's own accuracy.
            loaded = set()

            for attribute in description["arrays"]:
                setattr(self, attribute, np.asarray(data[attribute]))
                loaded.add(attribute)

            self.W = float(data["W"])

            # Geometry the model reports back, when the deck saved it.
            #
            # W_eff is the width the device physics actually uses, and
            # it differs from the drawn width by 2*WINT per device
            # (20 nm here, and 2*nf*WINT for a folded device), so
            # normalising a current density by the drawn width instead
            # gives a systematic error of about 0.7% on this technology.
            self.W_eff = (
                float(data["W_EFF"])
                if "W_EFF" in data.files
                else self.W
            )

            self.nf = (
                float(data["NF"]) if "NF" in data.files else 1.0
            )

            # The width lost to the drawn-to-effective offset, which is
            # additive and bias-independent, so a sized device's drawn
            # width is its effective width plus this.
            self.dW = self.W - self.W_eff

            self.L_eff = (
                np.asarray(data["L_EFF"], dtype=float)
                if "L_EFF" in data.files
                else None
            )

            # cgbo = CGBO * L_eff, which scales with the length rather
            # than the width, which is why it must never be width-scaled.
            self.CGBO_L = (
                np.asarray(data["CGBO"], dtype=float)
                if "CGBO" in data.files
                else None
            )

        # The arrays of the extended characterisation deck that this
        # table carries. No package code reads it any more, only the
        # tests of the extended deck, while has() is the general
        # question.
        self.present_optional = {
            quantity: attribute
            for quantity, attribute in self.OPTIONAL_QUANTITIES.items()
            if attribute in loaded
        }

        # Every primitive this database actually carries, which is
        # what the blocks and the gm/ID solver iterate. The order is
        # that of the first-generation tables, then the extended deck,
        # then everything else the format knows.
        order = list(self.BASE_QUANTITIES) + list(self.OPTIONAL_QUANTITIES)
        order += [
            quantity.key
            for quantity in database.QUANTITIES
            if quantity.key not in order
        ]

        self.primitives = {
            key: database.BY_KEY[key].array
            for key in order
            if database.BY_KEY[key].array in loaded
        }

        self.dtype = self.ID.dtype

        self._derived_cache = {}
        self._interpolators = {}
        self._corner_cache = {}

        self._valid = None

        self.valid_criteria = dict(
            self.DEFAULT_VALID_CRITERIA
        )

        self._validate()

    @classmethod
    def load(cls, path):
        return cls(path)

    @property
    def label(self):
        """The table's name as messages give it, with its corner."""

        name = self.device or self.model or self.path.stem

        if self.corner and self.corner != "unspecified":
            return f"{name} ({self.corner})"

        return name

    def __repr__(self):
        return (
            f"MOSLUT({self.device_type} {self.label}, "
            f"{len(self.primitives)} quantities, {self.path.name})"
        )

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def _validate(self):
        expected_shape = (
            len(self.L),
            len(self.VSB),
            len(self.VDS),
            len(self.VGS),
        )

        arrays = {
            name: getattr(self, attr)
            for name, attr in self.primitives.items()
        }

        for name, array in arrays.items():
            if array.shape != expected_shape:
                raise ValueError(
                    f"{name} has shape {array.shape}, "
                    f"expected {expected_shape} "
                    f"for axes (L, VSB, VDS, VGS)."
                )

        for name, axis in (
            ("L", self.L),
            ("VSB", self.VSB),
            ("VDS", self.VDS),
            ("VGS", self.VGS),
        ):
            if axis.ndim != 1:
                raise ValueError(f"{name} axis must be 1-D.")

            if len(axis) == 0:
                raise ValueError(f"{name} axis is empty.")

            if len(axis) > 1 and not np.all(np.diff(axis) > 0):
                raise ValueError(
                    f"{name} axis must be strictly increasing."
                )

        if self.W <= 0:
            raise ValueError(
                f"Characterisation width W must be positive, got {self.W}."
            )

    def _check_bounds(self, *, L, VSB, VDS, VGS):
        values = {
            "L": (L, self.L),
            "VSB": (VSB, self.VSB),
            "VDS": (VDS, self.VDS),
            "VGS": (VGS, self.VGS),
        }

        for name, (value, axis) in values.items():
            lo = axis[0]
            hi = axis[-1]

            if value < lo or value > hi:
                raise ValueError(
                    f"{name}={value:g} is outside LUT range "
                    f"[{lo:g}, {hi:g}]."
                )

    # ------------------------------------------------------------------
    # Quantities
    # ------------------------------------------------------------------

    @property
    def available_quantities(self):
        derived = [
            quantity
            for quantity in sorted(self.DERIVED)
            if self.has(quantity)
        ]

        # A total that is stored is already among the primitives.
        extras = sorted(
            name for name in self.available_totals
            if name not in self.primitives
        )

        if self.has("ft"):
            extras.append("ft")

        return tuple(list(self.primitives) + derived + extras)

    @property
    def available_totals(self):
        """
        The total capacitances this database can offer, as name ->
        the parts it is assembled from, or None when it is stored.

        A stored total is used as it is. Otherwise a total needs its
        intrinsic term and its overlap or junction partner, so a v0
        database offers none of them.
        """

        totals = {}

        for name in self.TOTALS:
            if name in self.primitives:
                totals[name] = None
                continue

            parts = database.TOTALS_FROM_PARTS.get(name)

            if parts and all(part in self.primitives for part in parts):
                totals[name] = parts

        return totals

    # ------------------------------------------------------------------
    # What the table can give
    # ------------------------------------------------------------------

    def knows(self, quantity):
        """
        True when `quantity` is something a table can carry or derive,
        whether or not this one does.
        """

        quantity = str(quantity).lower()

        return (
            quantity in database.BY_KEY
            or quantity in self.DERIVED
            or quantity in self.TOTALS
            or quantity == "ft"
        )

    def has(self, quantity):
        """
        True when this table can give `quantity`, either because it
        carries the array or because it carries everything the
        quantity is computed from.
        """

        quantity = str(quantity).lower()

        if quantity in self.primitives:
            return True

        if quantity in self.DERIVED:
            return all(self.has(part) for part in self.DERIVED[quantity])

        if quantity in self.TOTALS:
            return quantity in self.available_totals

        if quantity == "ft":
            return self.has("gm") and self.has("cgg_tot")

        return False

    def missing_for(self, quantity):
        """
        The arrays this table lacks for `quantity`, which is an empty
        tuple when it has() it.
        """

        quantity = str(quantity).lower()

        if self.has(quantity):
            return ()

        if quantity in self.DERIVED:
            missing = []

            for part in self.DERIVED[quantity]:
                for name in self.missing_for(part):
                    if name not in missing:
                        missing.append(name)

            return tuple(missing)

        if quantity in self.TOTALS:
            parts = database.TOTALS_FROM_PARTS.get(quantity)

            if parts:
                return tuple(
                    part for part in parts if part not in self.primitives
                )

            return (quantity,)

        if quantity == "ft":
            return self.missing_for("gm") + self.missing_for("cgg_tot")

        return (quantity,)

    def capacitance_form(self, pair):
        """
        How this table gives the terminal capacitance `pair`, one of
        TERMINAL_PAIRS. It is "stored" when the table stores the total,
        "assembled" when the total is assembled from the intrinsic term
        and its overlap or junction, "intrinsic" when there is only the
        intrinsic term, and None when the table has neither.

        The gate-bulk capacitance has no overlap or junction that a
        table carries (Cgbo is tiny and scales with the length), so an
        intrinsic cgb is the whole of it, which we report as
        "assembled". This is the one place that answers the question,
        so that the blocks, the interface and check() all agree.
        """

        pair = str(pair).lower()

        if pair not in self.TERMINAL_PAIRS:
            raise ValueError(
                f"'{pair}' is not a terminal capacitance. They are: "
                f"{', '.join(self.TERMINAL_PAIRS)}."
            )

        total = f"{pair}_tot"

        if total in self.primitives:
            return "stored"

        if total in self.available_totals:
            return "assembled"

        if pair in self.primitives:
            return "assembled" if pair == "cgb" else "intrinsic"

        return None

    def gives_physical_capacitance(self, *pairs):
        """
        True when the table gives every one of the terminal capacitances
        `pairs` with its overlap and junction included, stored or
        assembled.
        """

        return all(
            self.capacitance_form(pair) in ("stored", "assembled")
            for pair in pairs
        )

    @property
    def saturation_from(self):
        """
        What the validity mask takes as the saturation voltage, which is
        "vdsat" when the table has it, else "vov", else "vstar".
        """

        if "vdsat" in self.primitives:
            return "vdsat"

        if "vov" in self.primitives:
            return "vov"

        return "vstar"

    def _saturation_note(self):
        """
        Say which saturation voltage the validity mask used, for the
        messages of the solver, as a refusal on a table without vdsat
        comes from a stricter boundary than the model's own.
        """

        if self.saturation_from == "vov":
            return (
                ", with saturation taken from the overdrive vov as the "
                "table has no vdsat"
            )

        if self.saturation_from == "vstar":
            return (
                ", with saturation taken from V* = 2 ID/gm as the table "
                "has neither vdsat nor vov, which is stricter than vdsat "
                "in strong inversion"
            )

        return ""

    def _mask_applied(self, use_valid):
        if not use_valid:
            return ""

        return f" (validity mask applied{self._saturation_note()})"

    def require(self, *quantities, purpose=None):
        """
        Raise MissingQuantity unless this table can give every one of
        `quantities`. `purpose` says what they are needed for, such as
        "the Miller capacitance", and goes into the message.

        A name that no table could carry raises a plain ValueError, as
        that is a mistake in the request rather than something this
        table lacks.
        """

        for quantity in quantities:
            if not self.knows(quantity):
                raise ValueError(
                    f"Unknown quantity '{quantity}'. "
                    f"Available: {', '.join(self.available_quantities)}"
                )

            if self.has(quantity):
                continue

            name = str(quantity).lower()
            hint = None

            # A total can come in two ways, so we say both.
            total = "cgg_tot" if name == "ft" else name

            if total in self.TOTALS and total not in self.available_totals:
                parts = database.TOTALS_FROM_PARTS.get(total)

                hint = (
                    f"A table can store {total.upper()} itself"
                    + (
                        f", or the parts {_spoken_list(parts)} that make "
                        f"it up."
                        if parts else "."
                    )
                )

            # An intrinsic term asked of a table that has only the total,
            # as an imported one may, is most likely the total that was
            # meant, so we say the table has that.
            elif (
                name in self.TERMINAL_PAIRS
                and f"{name}_tot" in self.available_totals
            ):
                hint = (
                    f"It does carry {name}_tot, which includes the overlap "
                    f"or the junction."
                )

            raise MissingQuantity(
                name,
                missing=self.missing_for(name),
                table=self.label,
                purpose=purpose,
                hint=hint,
            )

    def _derive(self, quantity, value):
        """
        Compute a derived quantity or an assembled total from `value`,
        which returns the inputs by name, either as arrays on the grid
        or as numbers at one point. The caller has already checked that
        the table has() the quantity.
        """

        if quantity in self.TOTALS:
            # The intrinsic off-diagonal terms are negative by
            # convention, so the physical capacitance is the sum of
            # the magnitudes.
            return sum(
                abs(value(part))
                for part in self.available_totals[quantity]
            )

        if quantity == "ft":
            total = value("cgg_tot")

            return np.where(
                total > 0,
                value("gm") / (2.0 * np.pi * total),
                np.nan,
            )

        if quantity == "gm_id":
            return value("gm") / np.abs(value("id"))

        if quantity == "gm_gds":
            return value("gm") / value("gds")

        if quantity == "gds_id":
            return value("gds") / np.abs(value("id"))

        if quantity == "id_w":
            return np.abs(value("id")) / self.W_eff

        if quantity == "gm_w":
            return value("gm") / self.W_eff

        if quantity == "gds_w":
            return value("gds") / self.W_eff

        if quantity == "ro":
            return 1.0 / value("gds")

        if quantity == "vstar":
            return 2.0 * np.abs(value("id")) / value("gm")

        if quantity == "cgg_w":
            return value("cgg") / self.W_eff

        if quantity == "ft_est":
            cgg = value("cgg")

            return np.where(
                cgg > 0,
                value("gm") / (2.0 * np.pi * cgg),
                np.nan,
            )

        if quantity == "gmb_gm":
            return value("gmb") / value("gm")

        raise ValueError(f"Unknown quantity '{quantity}'.")

    def get(self, quantity, *, keep=True):
        """
        The array of `quantity` on the whole grid. A derived quantity is
        computed once and kept, unless keep is False, which is for a
        one-off use of a large table.
        """

        quantity = quantity.lower()

        if quantity in self.primitives:
            return getattr(
                self,
                self.primitives[quantity],
            )

        if quantity in self._derived_cache:
            return self._derived_cache[quantity]

        self.require(quantity)

        with np.errstate(
            divide="ignore",
            invalid="ignore",
        ):
            values = self._derive(quantity, self.get)

        if keep:
            self._derived_cache[quantity] = values

        return values

    # ------------------------------------------------------------------
    # Validity mask
    # ------------------------------------------------------------------

    def compute_valid(
        self,
        *,
        id_w_floor=None,
        vov_floor=None,
        saturation_margin=None,
    ):
        """
        Build a boolean mask of physically trustworthy grid points.

        A point is kept when the device carries a current density worth
        believing and is also far enough into saturation that gds is
        meaningful.

        The raw LUT reaches down to |ID| ~ 1e-20 A, which is numerical
        noise rather than device behaviour, and roughly 56% of the GF180
        3.3 V grid survives the default criteria.

        The mask is never applied automatically, so to opt in we pass
        use_valid=True to lookup_by_gmid()/size().
        """

        criteria = dict(self.valid_criteria)

        if id_w_floor is not None:
            criteria["id_w_floor"] = float(id_w_floor)

        if vov_floor is not None:
            criteria["vov_floor"] = float(vov_floor)

        if saturation_margin is not None:
            criteria["saturation_margin"] = float(
                saturation_margin
            )

        # VDS varies along axis 2 of (L, VSB, VDS, VGS).
        vds = self.VDS[None, None, :, None]

        # The model's own saturation voltage is the honest boundary
        # when the deck recorded it, and vgsteff is the square-law proxy
        # for databases that did not. A table with neither (an imported
        # one, for instance) still has V* = 2 ID/gm, which we use as the
        # last resort. It is about 2nU_T in weak inversion and equals
        # the overdrive only for a square-law device, so with velocity
        # saturation it exceeds both the overdrive and vdsat, and the
        # mask is then stricter than the model's own would be.
        criteria["saturation_from"] = self.saturation_from

        if self.saturation_from == "vdsat":
            boundary = self.VDSAT
        elif self.saturation_from == "vov":
            boundary = self.VOV
        else:
            with np.errstate(divide="ignore", invalid="ignore"):
                boundary = self.get("vstar")

        vds_required = (
            np.maximum(
                boundary,
                criteria["vov_floor"],
            )
            + criteria["saturation_margin"]
        )

        with np.errstate(
            divide="ignore",
            invalid="ignore",
        ):
            mask = (
                (self.get("id_w") > criteria["id_w_floor"])
                & (vds > vds_required)
                & np.isfinite(self.GM)
                & (self.GM > 0)
            )

        return mask, criteria

    def set_valid_criteria(
        self,
        *,
        id_w_floor=None,
        vov_floor=None,
        saturation_margin=None,
    ):
        """
        Rebuild the validity mask with new thresholds.
        """

        mask, criteria = self.compute_valid(
            id_w_floor=id_w_floor,
            vov_floor=vov_floor,
            saturation_margin=saturation_margin,
        )

        self.valid_criteria = criteria
        self._valid = mask

        # Solved corners depend on the mask.
        self._corner_cache.clear()

        return mask

    @property
    def valid(self):
        if self._valid is None:
            mask, criteria = self.compute_valid()

            self._valid = mask
            self.valid_criteria = criteria

        return self._valid

    @valid.setter
    def valid(self, mask):
        mask = np.asarray(mask, dtype=bool)

        expected_shape = (
            len(self.L),
            len(self.VSB),
            len(self.VDS),
            len(self.VGS),
        )

        if mask.shape != expected_shape:
            raise ValueError(
                f"Validity mask has shape {mask.shape}, "
                f"expected {expected_shape} "
                f"for axes (L, VSB, VDS, VGS)."
            )

        self._valid = mask
        self.valid_criteria = {"source": "user-supplied"}

        self._corner_cache.clear()

    # ------------------------------------------------------------------
    # Interpolation
    # ------------------------------------------------------------------

    def _get_interpolator(self, quantity):
        quantity = quantity.lower()

        if quantity not in self._interpolators:
            self._interpolators[quantity] = (
                RegularGridInterpolator(
                    (
                        self.L,
                        self.VSB,
                        self.VDS,
                        self.VGS,
                    ),
                    self.get(quantity),
                    bounds_error=True,
                )
            )

        return self._interpolators[quantity]

    def lookup(
        self,
        quantity,
        *,
        L,
        VDS,
        VGS,
        VSB=0.0,
    ):
        """
        Interpolate a MOS quantity at one operating point.

        Primitive quantities are interpolated directly, while derived
        quantities are calculated from the interpolated primitive
        quantities to preserve mathematical consistency.
        """

        quantity = quantity.lower()

        self._check_bounds(
            L=L,
            VSB=VSB,
            VDS=VDS,
            VGS=VGS,
        )

        # --------------------------------------------------------------
        # Primitive quantities: interpolate directly from the LUT
        # --------------------------------------------------------------

        if quantity in self.primitives:

            interpolator = self._get_interpolator(quantity)

            return float(
                interpolator(
                    (L, VSB, VDS, VGS)
                )
            )

        # --------------------------------------------------------------
        # Derived quantities: we derive each one after interpolating,
        # from the interpolated inputs it needs and nothing else
        # --------------------------------------------------------------

        self.require(quantity)

        def value(name):
            number = self.lookup(name, L=L, VSB=VSB, VDS=VDS, VGS=VGS)

            # We add the parts of a total as plain floats, as the package
            # did before, since from Python 3.12 sum() rounds those more
            # carefully than NumPy scalars and the last digit would move.
            if quantity in self.TOTALS:
                return number

            return np.float64(number)

        with np.errstate(divide="ignore", invalid="ignore"):
            return float(self._derive(quantity, value))

    def _axis_weights(self, axis, value, name):
        """
        Return interpolation indices and weights for one LUT axis.

        Examples
        --------
        Exact grid point:
            [(i, 1.0)]

        Between two grid points:
            [(i0, 1-t), (i1, t)]
        """

        if value < axis[0] or value > axis[-1]:
            raise ValueError(
                f"{name}={value:g} is outside LUT range "
                f"[{axis[0]:g}, {axis[-1]:g}]."
            )

        # Exact/sufficiently-close grid point
        close = np.where(
            np.isclose(
                axis,
                value,
                rtol=1e-12,
                atol=1e-15,
            )
        )[0]

        if len(close):
            return [(int(close[0]), 1.0)]

        hi = np.searchsorted(axis, value)
        lo = hi - 1

        t = (
            (value - axis[lo])
            / (axis[hi] - axis[lo])
        )

        return [
            (lo, 1.0 - t),
            (hi, t),
        ]


    def _corner_gmid_curve(
        self,
        l_idx,
        vsb_idx,
        vds_idx,
        use_valid,
    ):
        """
        gm/ID along VGS at one corner, plus the usable-point mask.
        """

        ID_curve = np.abs(
            self.ID[
                l_idx,
                vsb_idx,
                vds_idx,
                :,
            ]
        )

        GM_curve = self.GM[
            l_idx,
            vsb_idx,
            vds_idx,
            :,
        ]

        with np.errstate(
            divide="ignore",
            invalid="ignore",
        ):
            GM_ID_curve = GM_curve / ID_curve

        valid = (
            np.isfinite(GM_ID_curve)
            & np.isfinite(ID_curve)
            & np.isfinite(GM_curve)
            & (ID_curve > 0)
        )

        if use_valid:
            valid = valid & self.valid[
                l_idx,
                vsb_idx,
                vds_idx,
                :,
            ]

        return ID_curve, GM_curve, GM_ID_curve, valid

    def _corner_op_by_gmid(
        self,
        gm_id,
        l_idx,
        vsb_idx,
        vds_idx,
        *,
        use_valid=False,
    ):
        """
        Solve gm/ID = target along VGS at one exact LUT corner.

        No interpolation in L, VSB or VDS occurs here, as only 1-D
        interpolation along VGS is used.

        All of the primitive LUT quantities are then evaluated at the
        solved VGS, so that capacitances and charges follow the same
        constant-gm/ID operating point.

        With use_valid=True the search is restricted to grid points
        passing self.valid, which narrows the reachable gm/ID range.
        """

        cache_key = (
            round(float(gm_id), 12),
            l_idx,
            vsb_idx,
            vds_idx,
            bool(use_valid),
        )

        cached = self._corner_cache.get(cache_key)

        if cached is not None:
            return dict(cached)

        corner = self._solve_corner_op_by_gmid(
            gm_id,
            l_idx,
            vsb_idx,
            vds_idx,
            use_valid,
        )

        # We bound the cache, as design sweeps can request many targets.
        if len(self._corner_cache) > 100_000:
            self._corner_cache.clear()

        self._corner_cache[cache_key] = corner

        return dict(corner)

    def _solve_corner_op_by_gmid(
        self,
        gm_id,
        l_idx,
        vsb_idx,
        vds_idx,
        use_valid,
    ):
        # --------------------------------------------------------------
        # gm/ID curve used to locate the operating point
        # --------------------------------------------------------------

        (
            ID_curve,
            GM_curve,
            GM_ID_curve,
            valid,
        ) = self._corner_gmid_curve(
            l_idx,
            vsb_idx,
            vds_idx,
            use_valid,
        )

        if np.count_nonzero(valid) < 2:
            raise ValueError(
                "Not enough valid gm/ID points at "
                f"L={self.L[l_idx] * 1e6:.4f} um, "
                f"VSB={self.VSB[vsb_idx]:.3f} V, "
                f"VDS={self.VDS[vds_idx]:.3f} V"
                f"{self._mask_applied(use_valid)}."
            )

        # --------------------------------------------------------------
        # Find a VGS interval where gm/ID crosses the target
        # --------------------------------------------------------------

        brackets = []

        for i in range(len(self.VGS) - 1):

            if not (
                valid[i]
                and valid[i + 1]
            ):
                continue

            y0 = GM_ID_curve[i] - gm_id
            y1 = GM_ID_curve[i + 1] - gm_id

            if np.isclose(
                y0,
                0.0,
                rtol=0.0,
                atol=1e-12,
            ):
                VGS = self.VGS[i]
                break

            if y0 * y1 < 0:
                brackets.append(
                    (
                        self.VGS[i],
                        self.VGS[i + 1],
                    )
                )

        else:
            if not brackets:
                finite_gmid = GM_ID_curve[valid]

                raise ValueError(
                    f"gm/ID={gm_id:.3g} 1/V is not "
                    f"available at LUT corner "
                    f"L={self.L[l_idx] * 1e6:.4f} um, "
                    f"VSB={self.VSB[vsb_idx]:.3f} V, "
                    f"VDS={self.VDS[vds_idx]:.3f} V. "
                    f"Available range "
                    f"{'over valid points only' if use_valid else 'over all grid points'} "
                    f"is approximately "
                    f"{np.min(finite_gmid):.3g} to "
                    f"{np.max(finite_gmid):.3g} 1/V"
                    f"{self._saturation_note() if use_valid else ''}."
                )

            # If numerical noise creates multiple crossings,
            # use the highest-VGS crossing.
            vgs_lo, vgs_hi = brackets[-1]

            def objective(vgs):
                ID = np.interp(
                    vgs,
                    self.VGS,
                    ID_curve,
                )

                GM = np.interp(
                    vgs,
                    self.VGS,
                    GM_curve,
                )

                return GM / ID - gm_id

            VGS = brentq(
                objective,
                vgs_lo,
                vgs_hi,
            )

        # --------------------------------------------------------------
        # Evaluate all of the primitive LUT quantities at this VGS
        # --------------------------------------------------------------

        corner = {
            "VGS": float(VGS),
        }

        for quantity, attribute in self.primitives.items():

            array = getattr(
                self,
                attribute,
            )

            curve = array[
                l_idx,
                vsb_idx,
                vds_idx,
                :
            ]

            value = np.interp(
                VGS,
                self.VGS,
                curve,
            )

            # gm/ID design uses magnitude of drain current.
            if quantity == "id":
                value = abs(value)

            corner[quantity] = float(value)

        return corner
    

    # ------------------------------------------------------------------
    # Inverse gm/ID lookup
    # ------------------------------------------------------------------

    def _corner_indices(self, *, L, VDS, VSB):
        """
        Bracketing (index, weight) triples for one design point.
        """

        return list(
            product(
                self._axis_weights(self.L, L, "L"),
                self._axis_weights(self.VSB, VSB, "VSB"),
                self._axis_weights(self.VDS, VDS, "VDS"),
            )
        )

    def gmid_range(
        self,
        *,
        L,
        VDS,
        VSB=0.0,
        use_valid=False,
    ):
        """
        Reachable gm/ID interval at a design point.

        Returns (gm_id_min, gm_id_max) as the intersection over the
        bracketing LUT corners: the largest of the corner minima and
        the smallest of the corner maxima. Only targets inside this
        interval can be solved at every corner, which is what
        lookup_by_gmid() requires.
        """

        lows = []
        highs = []

        for (
            (l_idx, _),
            (vsb_idx, _),
            (vds_idx, _),
        ) in self._corner_indices(
            L=L,
            VDS=VDS,
            VSB=VSB,
        ):

            _, _, GM_ID_curve, valid = self._corner_gmid_curve(
                l_idx,
                vsb_idx,
                vds_idx,
                use_valid,
            )

            if np.count_nonzero(valid) < 2:
                raise ValueError(
                    "Not enough valid gm/ID points at "
                    f"L={self.L[l_idx] * 1e6:.4f} um, "
                    f"VSB={self.VSB[vsb_idx]:.3f} V, "
                    f"VDS={self.VDS[vds_idx]:.3f} V"
                    f"{self._mask_applied(use_valid)}."
                )

            reachable = GM_ID_curve[valid]

            lows.append(float(np.min(reachable)))
            highs.append(float(np.max(reachable)))

        return max(lows), min(highs)

    def lookup_by_gmid(
        self,
        gm_id,
        *,
        L,
        VDS,
        VSB=0.0,
        use_valid=False,
    ):
        """
        Find an operating point at a target gm/ID.

        The target gm/ID is solved independently at each surrounding
        (L, VSB, VDS) LUT corner, and those operating points are then
        interpolated across L, VSB and VDS.

        This treats gm/ID as the design coordinate rather than
        interpolating voltage-domain curves first.

        With use_valid=True the solve is restricted to grid points
        passing self.valid, and the reachable interval at a given
        design point is given by gmid_range().
        """

        if gm_id <= 0:
            raise ValueError(
                "gm/ID must be positive."
            )

        corners = self._corner_indices(
            L=L,
            VDS=VDS,
            VSB=VSB,
        )

        # Quantities to interpolate between constant-gm/ID
        # operating points.
        accumulated = {
            "VGS": 0.0,
            **{
                quantity: 0.0
                for quantity in self.primitives
            },
        }

        total_weight = 0.0

        for corner_number, (
            (l_idx, l_weight),
            (vsb_idx, vsb_weight),
            (vds_idx, vds_weight),
        ) in enumerate(corners, start=1):

            weight = (
                l_weight
                * vsb_weight
                * vds_weight
            )

            try:
                corner = self._corner_op_by_gmid(
                    gm_id,
                    l_idx,
                    vsb_idx,
                    vds_idx,
                    use_valid=use_valid,
                )

            except ValueError as error:
                # A single unreachable corner makes the whole
                # interpolation unreachable, as dropping it and
                # renormalising would silently return a neighbouring
                # corner's answer, so we report it instead.
                low, high = self.gmid_range(
                    L=L,
                    VDS=VDS,
                    VSB=VSB,
                    use_valid=use_valid,
                )

                raise ValueError(
                    f"gm/ID={gm_id:.4g} 1/V cannot be solved for "
                    f"L={L * 1e6:.4f} um, VSB={VSB:.3f} V, "
                    f"VDS={VDS:.3f} V: it failed at corner "
                    f"{corner_number} of {len(corners)} "
                    f"(L={self.L[l_idx] * 1e6:.4f} um, "
                    f"VSB={self.VSB[vsb_idx]:.3f} V, "
                    f"VDS={self.VDS[vds_idx]:.3f} V). "
                    f"gm/ID reachable at every bracketing corner is "
                    f"{low:.4g} to {high:.4g} 1/V. "
                    f"Underlying cause: {error}"
                ) from error

            for quantity in accumulated:
                accumulated[quantity] += (
                    weight
                    * corner[quantity]
                )

            total_weight += weight

        # This should be exactly 1, but normalise defensively.
        for quantity in accumulated:
            accumulated[quantity] /= total_weight

        VGS = accumulated["VGS"]

        result = OperatingPoint(
            {
                "L": float(L),
                "VSB": float(VSB),
                "VDS": float(VDS),
                "VGS": float(VGS),
            },
            table=self,
        )

        def value(name):
            return np.float64(accumulated[name])

        # The design ratios come first and then the capacitance and
        # speed quantities, in the order the package has always given
        # them, and each one only when the table carries its inputs.
        with np.errstate(divide="ignore", invalid="ignore"):
            for quantity in (
                "gm_id", "id_w", "gm_gds", "gds_id", "ro", "vstar",
                "gm_w", "gds_w", "gmb_gm",
            ):
                if self.has(quantity):
                    result[quantity] = float(self._derive(quantity, value))

            if "cgg" in self.primitives:
                result["cgg"] = float(accumulated["cgg"])

            for quantity in ("cgg_w", "ft_est"):
                if self.has(quantity):
                    result[quantity] = float(self._derive(quantity, value))

            # We also expose every primitive quantity directly.
            #
            # This gives:
            #   op["cgd"], op["cgs"], op["vth"], op["vov"], ...
            #   op["qg"], op["qd"], ...
            for quantity in self.primitives:
                result[quantity] = float(
                    accumulated[quantity]
                )

            # And the physical terminal capacitances, either stored or
            # assembled from the overlap and junction halves.
            # Everything that advertises itself in available_quantities
            # must be present here, otherwise a plot that reads
            # op[quantity] falls over.
            for name, parts in self.available_totals.items():
                if parts is not None:
                    result[name] = float(
                        self._derive(name, lambda part: accumulated[part])
                    )

            if self.has("ft"):
                result["ft"] = float(
                    self._derive("ft", lambda name: np.float64(result[name]))
                )

        return result

    # ------------------------------------------------------------------
    # Device sizing
    # ------------------------------------------------------------------

    def size(
        self,
        *,
        ID,
        gm_id,
        L,
        VDS,
        VSB=0.0,
        use_valid=False,
    ):
        """
        Size a MOSFET for desired drain current and gm/ID.

        Width scaling warning
        ---------------------
        Only ID, gm, gds and ro in the returned dict are scaled to the
        sized width. Every other entry inherited from lookup_by_gmid()
        (the capacitance matrix, the charges, gmb and the lower-case
        "id") is still expressed at the characterisation width, which
        is reported as "W_char".

        Two widths are returned, where "W_eff" is the effective width
        the device physics uses and is what the current density solved
        for, and "W" is the drawn width to lay out, which is W_eff plus
        the process offset (20 nm on this technology, and 2*nf*WINT in
        general). The primitives should be scaled by the effective
        ratio, which is what scale_to_width() does.

        We use moslut.design.scale_to_width() (or cap()) to convert
        them rather than reading them directly, as mixing the two
        silently gives answers that are wrong by the width ratio, which
        is routinely a factor of 50 or more.
        """

        if ID == 0:
            raise ValueError(
                "ID must be non-zero."
            )

        op = self.lookup_by_gmid(
            gm_id,
            L=L,
            VDS=VDS,
            VSB=VSB,
            use_valid=use_valid,
        )

        ID_abs = abs(ID)

        # id_w is the current per effective width, so this solves for
        # the effective width, and the drawn width to lay out is that
        # plus the process offset.
        W_eff = ID_abs / op["id_w"]
        W = W_eff + self.dW

        gm = op["gm_id"] * ID_abs

        gds = gm / op["gm_gds"]
        ro = 1.0 / gds

        return OperatingPoint(
            {
                **op,
                "ID": ID_abs,
                "W": W,
                "W_eff": W_eff,
                "W_char": float(self.W),
                "W_char_eff": float(self.W_eff),
                "nf": float(self.nf),
                "gm": gm,
                "gds": gds,
                "ro": ro,
            },
            table=self,
        )