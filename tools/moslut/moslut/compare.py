"""
NFET versus PFET comparison.

Complementary devices are almost never interchangeable: at the same
current and the same inversion level they have the same gm by
construction, and differ in width, capacitance, speed and intrinsic
gain. These helpers put both devices on one axis so the trade is
visible rather than inferred.
"""

import numpy as np


DEFAULT_QUANTITIES = (
    "id_w",
    "gm_gds",
    "VGS",
    "vstar",
    "cgg_w",
    "ft_est",
    "gmb_gm",
    "gds_id",
)


def compare_by_gmid(
    kit,
    quantity,
    *,
    L,
    VDS,
    VSB=0.0,
    gm_id_min=5.0,
    gm_id_max=25.0,
    points=200,
    use_valid=False,
):
    """
    Sweep one quantity against gm/ID for both devices.

    Returns
    -------
    dict
        "gm_id"        : the sweep axis, 1/V
        "nfet", "pfet" : the quantity, np.nan where unreachable
        "ratio"        : nfet / pfet
        plus the bias the sweep was taken at
    """

    gm_id_values = np.linspace(
        gm_id_min,
        gm_id_max,
        points,
    )

    curves = {}

    for name in ("nfet", "pfet"):
        lut = kit.device(name)

        values = []

        for gm_id in gm_id_values:
            try:
                op = lut.lookup_by_gmid(
                    gm_id,
                    L=L,
                    VDS=VDS,
                    VSB=VSB,
                    use_valid=use_valid,
                )

            except ValueError:
                values.append(np.nan)
                continue

            values.append(float(op[quantity]))

        curves[name] = np.array(values, dtype=float)

    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = curves["nfet"] / curves["pfet"]

    return {
        "quantity": quantity,
        "gm_id": gm_id_values,
        "nfet": curves["nfet"],
        "pfet": curves["pfet"],
        "ratio": ratio,
        "L": float(L),
        "VDS": float(VDS),
        "VSB": float(VSB),
    }


def compare_at(
    kit,
    *,
    gm_id,
    L,
    VDS,
    VSB=0.0,
    quantities=None,
    use_valid=False,
):
    """
    Both devices at one design point, quantity by quantity.

    Returns
    -------
    dict
        quantity -> {"nfet", "pfet", "ratio"}, plus "_op_nfet" and
        "_op_pfet" holding the full operating points.
    """

    if quantities is None:
        quantities = DEFAULT_QUANTITIES

    operating_points = {
        name: kit.device(name).lookup_by_gmid(
            gm_id,
            L=L,
            VDS=VDS,
            VSB=VSB,
            use_valid=use_valid,
        )
        for name in ("nfet", "pfet")
    }

    comparison = {}

    for quantity in quantities:
        n_value = float(operating_points["nfet"][quantity])
        p_value = float(operating_points["pfet"][quantity])

        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = (
                n_value / p_value
                if p_value != 0.0
                else np.nan
            )

        comparison[quantity] = {
            "nfet": n_value,
            "pfet": p_value,
            "ratio": float(ratio),
        }

    comparison["_op_nfet"] = operating_points["nfet"]
    comparison["_op_pfet"] = operating_points["pfet"]

    return comparison


def matched_current(
    kit,
    *,
    ID,
    gm_id,
    L,
    VDS,
    VSB=0.0,
    use_valid=False,
):
    """
    Size both devices for the same current and the same gm/ID.

    Note that gm is then the SAME for the two devices, because
    gm = (gm/ID) * ID and both inputs are fixed. That is the whole
    insight: at matched current and matched inversion level the
    complementary devices differ only in width, capacitance, speed and
    intrinsic gain -- never in transconductance.

    The equality holds to the accuracy of the gm/ID root-find rather
    than bit-for-bit; the measured relative difference is around
    1e-13, and it is reported as "gm_mismatch_rel".

    Returns
    -------
    dict
        "nfet", "pfet"   : the full size() results
        "gm"             : the shared transconductance, S
        "gm_mismatch_rel": solver residual between the two, ~1e-13
        "W_ratio"        : drawn W_pfet / W_nfet
        "W_ratio_eff"    : effective ratio, equals the id_w ratio
        "cgg_ratio", "ft_ratio", "gain_ratio", "area_ratio"
    """

    sized = {
        name: kit.device(name).size(
            ID=ID,
            gm_id=gm_id,
            L=L,
            VDS=VDS,
            VSB=VSB,
            use_valid=use_valid,
        )
        for name in ("nfet", "pfet")
    }

    n = sized["nfet"]
    p = sized["pfet"]

    return {
        "nfet": n,
        "pfet": p,
        "ID": float(abs(ID)),
        "gm_id": float(gm_id),
        "L": float(L),
        # The same for both by construction; see the docstring.
        "gm": float(n["gm"]),
        "gm_mismatch_rel": float(
            abs(n["gm"] - p["gm"]) / n["gm"]
        ),
        "W_ratio": float(p["W"] / n["W"]),
        # Current scales with effective width, and the two devices
        # have opposite width offsets, so the effective ratio is the
        # one that equals the current-density ratio.
        "W_ratio_eff": float(p["W_eff"] / n["W_eff"]),
        "cgg_ratio": float(
            p["cgg_w"] * p["W_eff"] / (n["cgg_w"] * n["W_eff"])
        ),
        "ft_ratio": float(p["ft_est"] / n["ft_est"]),
        "gain_ratio": float(p["gm_gds"] / n["gm_gds"]),
        "area_ratio": float(p["W"] / n["W"]),
    }


def complementary_width_ratio(
    kit,
    *,
    gm_id,
    L,
    VDS,
    VSB=0.0,
    use_valid=False,
):
    """
    How much wider the PFET must be for the same current and gm/ID.

    Equals id_w(nfet) / id_w(pfet), which is the number reached for
    constantly when balancing a complementary stage.
    """

    densities = {
        name: kit.device(name).lookup_by_gmid(
            gm_id,
            L=L,
            VDS=VDS,
            VSB=VSB,
            use_valid=use_valid,
        )["id_w"]
        for name in ("nfet", "pfet")
    }

    return float(densities["nfet"] / densities["pfet"])


def compare_table(
    kit,
    *,
    gm_id_values,
    L,
    VDS,
    VSB=0.0,
    quantities=None,
    use_valid=False,
):
    """
    A printable row per gm/ID, each holding both devices and the ratio.
    """

    if quantities is None:
        quantities = DEFAULT_QUANTITIES

    rows = []

    for gm_id in gm_id_values:
        try:
            comparison = compare_at(
                kit,
                gm_id=gm_id,
                L=L,
                VDS=VDS,
                VSB=VSB,
                quantities=quantities,
                use_valid=use_valid,
            )

        except ValueError:
            continue

        row = {"gm_id": float(gm_id)}

        for quantity in quantities:
            row[f"{quantity}_n"] = comparison[quantity]["nfet"]
            row[f"{quantity}_p"] = comparison[quantity]["pfet"]
            row[f"{quantity}_ratio"] = comparison[quantity]["ratio"]

        rows.append(row)

    if not rows:
        raise ValueError(
            f"None of the {len(gm_id_values)} requested gm/ID values "
            f"could be solved for both devices at "
            f"L={L * 1e6:.4f} um, VDS={VDS:.3f} V."
        )

    return rows
