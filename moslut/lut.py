from pathlib import Path
import numpy as np
from scipy.interpolate import RegularGridInterpolator
from scipy.optimize import brentq
from itertools import product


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
    """

    AXIS_NAMES = ("L", "VSB", "VDS", "VGS")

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

    DERIVED_QUANTITIES = {
        "gm_id",
        "gm_gds",
        "gds_id",
        "id_w",
        "gm_w",
        "gds_w",
        "ro",
        "vstar",
        "cgg_w",
        "ft_est",
        "gmb_gm",
    }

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

    # Physical terminal capacitance = intrinsic + overlap/junction.
    # BSIM reports the two separately and the intrinsic gate-drain term
    # correctly collapses to zero in saturation, so without the overlap
    # part Miller multiplication vanishes entirely.
    TOTAL_CAPACITANCES = {
        "cgd_tot": ("cgd", "cgdo"),
        "cgs_tot": ("cgs", "cgso"),
        "cdb_tot": ("cdb", "capbd"),
        "csb_tot": ("csb", "capbs"),
    }

    # The total gate capacitance is the intrinsic Cgg plus BOTH
    # overlaps, and it is the right denominator for a transit
    # frequency. It is assembled separately because it has three
    # parts, not two. Cgbo is omitted: at 2.8e-20 F it is five orders
    # below the others and it scales with length rather than width.
    GATE_TOTAL = ("cgg", "cgso", "cgdo")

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
    # width to the sized width. Rescaling them again would be wrong.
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
                "with moslut; scripts/run_corners.sh builds them (see "
                "Characterisation in the README)."
            )

        with np.load(self.path) as data:
            self.device_type = str(data["device_type"].item())
            self.technology = str(data["technology"].item())
            self.model = str(data["model"].item())

            self.corner = (
                str(data["corner"].item())
                if "corner" in data.files
                else "unspecified"
            )

            self.L = np.asarray(data["L"], dtype=float)
            self.VSB = np.asarray(data["VSB"], dtype=float)
            self.VDS = np.asarray(data["VDS"], dtype=float)
            self.VGS = np.asarray(data["VGS"], dtype=float)

            # Axes stay float64 so grid comparisons are exact, but
            # the bulk arrays keep whatever precision they were stored
            # at. A float32 database is half the size on disk AND in
            # memory, which is what makes a five-corner set practical;
            # float32 still carries about seven significant digits,
            # far beyond the compact model's own accuracy.
            for quantity, attribute in self.BASE_QUANTITIES.items():
                if attribute not in data.files:
                    raise ValueError(
                        f"{self.path.name} is missing the required "
                        f"array '{attribute}' ({quantity})."
                    )

                setattr(self, attribute, np.asarray(data[attribute]))

            self.W = float(data["W"])

            # Geometry the model reports back, when the deck saved it.
            #
            # W_eff is the width the device physics actually uses; it
            # differs from the drawn width by 2*WINT per device (20 nm
            # here, and 2*nf*WINT for a folded device). Normalising a
            # current density by the drawn width instead is a
            # systematic error of about 0.7% on this technology.
            self.W_eff = (
                float(data["W_EFF"])
                if "W_EFF" in data.files
                else self.W
            )

            self.nf = (
                float(data["NF"]) if "NF" in data.files else 1.0
            )

            # Width lost to the drawn-to-effective offset. Additive and
            # bias-independent, so a sized device's drawn width is its
            # effective width plus this.
            self.dW = self.W - self.W_eff

            self.L_eff = (
                np.asarray(data["L_EFF"], dtype=float)
                if "L_EFF" in data.files
                else None
            )

            # cgbo = CGBO * L_eff: it scales with LENGTH, not width,
            # which is why it must never be width-scaled.
            self.CGBO_L = (
                np.asarray(data["CGBO"], dtype=float)
                if "CGBO" in data.files
                else None
            )

            # Optional quantities, present only in extended databases.
            self.present_optional = {}

            for quantity, attribute in self.OPTIONAL_QUANTITIES.items():
                if attribute in data.files:
                    setattr(
                        self,
                        attribute,
                        np.asarray(data[attribute]),
                    )

                    self.present_optional[quantity] = attribute

        # Every primitive this database actually carries. Blocks and
        # the gm/ID solver iterate this rather than BASE_QUANTITIES, so
        # an extended database exposes its extra quantities everywhere
        # a base one exposes its own.
        self.primitives = {
            **self.BASE_QUANTITIES,
            **self.present_optional,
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
        extras = sorted(self.available_totals)

        if "cgg_tot" in self.available_totals:
            extras.append("ft")

        return tuple(
            list(self.primitives)
            + sorted(self.DERIVED_QUANTITIES)
            + extras
        )

    @property
    def available_totals(self):
        """
        Total-capacitance keys this database can offer.

        Each needs both its intrinsic term and its overlap or junction
        partner, so a v0 database offers none of them.
        """

        totals = {
            name: parts
            for name, parts in self.TOTAL_CAPACITANCES.items()
            if all(part in self.primitives for part in parts)
        }

        if all(part in self.primitives for part in self.GATE_TOTAL):
            totals["cgg_tot"] = self.GATE_TOTAL

        return totals

    def get(self, quantity):
        quantity = quantity.lower()

        if quantity in self.primitives:
            return getattr(
                self,
                self.primitives[quantity],
            )

        if quantity in self._derived_cache:
            return self._derived_cache[quantity]

        with np.errstate(
            divide="ignore",
            invalid="ignore",
        ):
            if quantity in self.available_totals:
                # Off-diagonal intrinsic terms carry a negative sign by
                # convention; the physical capacitance is the sum of
                # the magnitudes.
                values = sum(
                    np.abs(self.get(part))
                    for part in self.available_totals[quantity]
                )

            elif quantity == "ft" and "cgg_tot" in self.available_totals:
                total = self.get("cgg_tot")

                values = np.where(
                    total > 0,
                    self.GM / (2.0 * np.pi * total),
                    np.nan,
                )

            elif quantity == "gm_id":
                values = self.GM / np.abs(self.ID)

            elif quantity == "gm_gds":
                values = self.GM / self.GDS

            elif quantity == "gds_id":
                values = self.GDS / np.abs(self.ID)

            elif quantity == "id_w":
                values = np.abs(self.ID) / self.W_eff

            elif quantity == "gm_w":
                values = self.GM / self.W_eff

            elif quantity == "gds_w":
                values = self.GDS / self.W_eff

            elif quantity == "ro":
                values = 1.0 / self.GDS

            elif quantity == "vstar":
                values = 2.0 * np.abs(self.ID) / self.GM

            elif quantity == "cgg_w":
                values = self.CGG / self.W_eff

            elif quantity == "ft_est":
                values = np.where(
                    self.CGG > 0,
                    self.GM / (2.0 * np.pi * self.CGG),
                    np.nan,
                )

            elif quantity == "gmb_gm":
                values = self.GMB / self.GM

            else:
                available = ", ".join(
                    self.available_quantities
                )
                raise ValueError(
                    f"Unknown quantity '{quantity}'. "
                    f"Available: {available}"
                )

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
        believing AND is far enough into saturation that gds is
        meaningful.

        The raw LUT reaches down to |ID| ~ 1e-20 A, which is numerical
        noise rather than device behaviour. Roughly 56% of the GF180
        3.3 V grid survives the default criteria.

        The mask is never applied automatically. Pass use_valid=True to
        lookup_by_gmid()/size() to opt in.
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
        # when the deck recorded it; vgsteff is the square-law proxy
        # for databases that did not.
        if "vdsat" in self.primitives:
            boundary = self.VDSAT
            criteria["saturation_from"] = "vdsat"
        else:
            boundary = self.VOV
            criteria["saturation_from"] = "vov"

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

        Primitive quantities are interpolated directly.
        Derived quantities are calculated from the interpolated
        primitive quantities to preserve mathematical consistency.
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
        # Derived quantities: derive AFTER interpolation
        # --------------------------------------------------------------

        ID = self.lookup(
            "id",
            L=L,
            VSB=VSB,
            VDS=VDS,
            VGS=VGS,
        )

        GM = self.lookup(
            "gm",
            L=L,
            VSB=VSB,
            VDS=VDS,
            VGS=VGS,
        )

        GDS = self.lookup(
            "gds",
            L=L,
            VSB=VSB,
            VDS=VDS,
            VGS=VGS,
        )

        GMB = self.lookup(
            "gmb",
            L=L,
            VSB=VSB,
            VDS=VDS,
            VGS=VGS,
        )

        CGG = self.lookup(
            "cgg",
            L=L,
            VSB=VSB,
            VDS=VDS,
            VGS=VGS,
        )

        if quantity in self.available_totals:
            return sum(
                abs(self.lookup(part, L=L, VSB=VSB, VDS=VDS, VGS=VGS))
                for part in self.available_totals[quantity]
            )

        if quantity == "ft" and "cgg_tot" in self.available_totals:
            total = self.lookup("cgg_tot", L=L, VSB=VSB, VDS=VDS, VGS=VGS)

            return GM / (2.0 * np.pi * total) if total > 0 else np.nan

        if quantity == "id_w":
            return abs(ID) / self.W_eff

        elif quantity == "gm_id":
            return GM / abs(ID)

        elif quantity == "gm_gds":
            return GM / GDS

        elif quantity == "gds_id":
            return GDS / abs(ID)

        elif quantity == "ro":
            return 1.0 / GDS

        elif quantity == "vstar":
            return 2.0 * abs(ID) / GM

        elif quantity == "gm_w":
            return GM / self.W_eff

        elif quantity == "gds_w":
            return GDS / self.W_eff

        elif quantity == "cgg_w":
            return CGG / self.W_eff

        elif quantity == "ft_est":
            if CGG <= 0:
                return np.nan

            return GM / (2.0 * np.pi * CGG)

        elif quantity == "gmb_gm":
            return GMB / GM

        raise ValueError(
            f"Unknown quantity '{quantity}'. "
            f"Available: {', '.join(self.available_quantities)}"
        )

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

        No interpolation in L, VSB or VDS occurs here.
        Only 1-D interpolation along VGS is used.

        All primitive LUT quantities are then evaluated at the
        solved VGS so that capacitances and charges follow the
        same constant-gm/ID operating point.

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

        # Bound the cache; design sweeps can request many targets.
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
                f"{' (validity mask applied)' if use_valid else ''}."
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
                    f"{np.max(finite_gmid):.3g} 1/V."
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
        # Evaluate ALL primitive LUT quantities at this VGS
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
                    f"{' (validity mask applied)' if use_valid else ''}."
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

        The target gm/ID is solved independently at each
        surrounding (L, VSB, VDS) LUT corner. Those operating
        points are then interpolated across L, VSB and VDS.

        This treats gm/ID as the design coordinate rather than
        interpolating voltage-domain curves first.

        With use_valid=True the solve is restricted to grid points
        passing self.valid. See gmid_range() for the reachable
        interval at a given design point.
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
                # interpolation unreachable. Dropping it and
                # renormalising would silently return a neighbouring
                # corner's answer, so report instead.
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

        ID = accumulated["id"]
        GM = accumulated["gm"]
        GDS = accumulated["gds"]
        GMB = accumulated["gmb"]

        CGG = accumulated["cgg"]

        actual_gm_id = GM / ID

        result = {
            "L": float(L),
            "VSB": float(VSB),
            "VDS": float(VDS),
            "VGS": float(VGS),

            # Core design quantities
            "gm_id": float(actual_gm_id),

            "id_w": float(ID / self.W_eff),

            "gm_gds": float(GM / GDS),

            "gds_id": float(GDS / ID),

            "ro": float(1.0 / GDS),

            "vstar": float(2.0 * ID / GM),

            "gm_w": float(GM / self.W_eff),

            "gds_w": float(GDS / self.W_eff),

            "gmb_gm": float(GMB / GM),

            # Capacitance / speed quantities
            "cgg": float(CGG),

            "cgg_w": float(CGG / self.W_eff),

            "ft_est": float(GM / (2.0 * np.pi * CGG))
            if CGG > 0
            else np.nan,
        }

        # Also expose every primitive quantity directly.
        #
        # This gives:
        #   op["cgd"], op["cgs"], op["vth"], op["vov"], ...
        #   op["qg"], op["qd"], ...
        for quantity in self.primitives:
            result[quantity] = float(
                accumulated[quantity]
            )

        # And the physical terminal capacitances, when the database
        # carries the overlap and junction halves. Everything that
        # advertises itself in available_quantities must be present
        # here, or a plot that reads op[quantity] falls over.
        for name, parts in self.available_totals.items():
            result[name] = float(
                sum(abs(accumulated[part]) for part in parts)
            )

        if "cgg_tot" in self.available_totals:
            cgg_total = result["cgg_tot"]

            result["ft"] = (
                float(GM / (2.0 * np.pi * cgg_total))
                if cgg_total > 0
                else np.nan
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
        sized width. Every other entry inherited from
        lookup_by_gmid() -- the capacitance matrix, the charges, gmb,
        and the lower-case "id" -- is still expressed at the
        characterisation width, which is reported as "W_char".

        Two widths are returned. "W_eff" is the effective width the
        device physics uses and is what the current density solved
        for; "W" is the drawn width to lay out, which is W_eff plus
        the process offset (20 nm on this technology, and 2*nf*WINT in
        general). Scale primitives by the EFFECTIVE ratio, which is
        what scale_to_width() does.

        Use moslut.design.scale_to_width() (or cap()) to convert them
        rather than reading them directly. Mixing the two silently
        produces answers wrong by the width ratio, which is routinely
        a factor of 50 or more.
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

        # id_w is current per EFFECTIVE width, so this solves for the
        # effective width; the drawn width to lay out is that plus the
        # process offset.
        W_eff = ID_abs / op["id_w"]
        W = W_eff + self.dW

        gm = op["gm_id"] * ID_abs

        gds = gm / op["gm_gds"]
        ro = 1.0 / gds

        return {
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
        }