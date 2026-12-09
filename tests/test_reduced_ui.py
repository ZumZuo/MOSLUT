"""
The browser interface on tables that carry less than the full set.

A table needs only ID, gm and gds. Here we serve the interface from two
reduced kinds of table, a minimal one with only those three and a
totals one with gmb, vth and the six stored total capacitances (which
is the shape of a table imported from Spectre), and check that what the
interface can still do gives the numbers the full table gives, and that
what it can't do says which array is missing and from which table.

The reduced tables are built from the same analytic law and on the same
grid as the extended fixture, so everything solved from ID, gm and gds
is compared exactly. A stored total differs from the sum of its
interpolated parts only by rounding, so those are compared to 1e-12.
"""

import re
import base64
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from conftest import (
    MINIMAL_ARRAYS,
    PELGROM,
    TOTALS_ARRAYS,
    reduced_arrays,
    write_lut,
    write_reduced_lut,
)

from moslut import database
from moslut import ui
from moslut.lut import MissingQuantity
from moslut.ui import (
    LABELS,
    Api,
    Handler,
    Session,
    display_label,
    format_value,
)


# ----------------------------------------------------------------------
# Sessions
# ----------------------------------------------------------------------

_MATRIX = ("CGG", "CGD", "CGS", "CGB", "CDB", "CSB")

KEEP = {
    "minimal": MINIMAL_ARRAYS,
    "totals": TOTALS_ARRAYS,
    # Only the model's saturation voltage on top of the minimum, which
    # used to be enough for the page to claim the overlap was included.
    "vdsat": MINIMAL_ARRAYS + ("VDSAT",),
    # The intrinsic matrix with only some of the parts or totals, where
    # some pairs are physical and the rest intrinsic only.
    "overlaps": MINIMAL_ARRAYS + _MATRIX + ("CGDO", "CGSO"),
    "junctions": MINIMAL_ARRAYS + _MATRIX + ("CAPBD", "CAPBS"),
    "cgd_tot": MINIMAL_ARRAYS + _MATRIX + ("CGD_TOT",),
}


def _api(directory, nfet, pfet=None):
    """
    A session over one corner, under the file names the interface
    looks for. "extended" and "base" are the first-generation fixtures,
    with and without the overlap and junction parts, and the rest are
    schema-2 tables with the arrays in KEEP.
    """

    directory.mkdir(parents=True, exist_ok=True)

    for device, kind in (("nfet", nfet), ("pfet", pfet or nfet)):
        path = directory / f"gf180_{device}_3v3_typical.npz"

        if kind in ("extended", "base"):
            write_lut(
                path,
                device_type=device,
                model=f"synthetic_{device}",
                extended=kind == "extended",
                constants=PELGROM[device],
            )
        else:
            write_reduced_lut(
                path, keep=KEEP[kind], device_type=device,
                meta=PELGROM[device],
            )

    return Api(Session(directory, VDD=3.3))


@pytest.fixture
def minimal_api(tmp_path):
    return _api(tmp_path / "minimal", "minimal")


@pytest.fixture
def totals_api(tmp_path):
    return _api(tmp_path / "totals", "totals")


@pytest.fixture
def extended_api(tmp_path):
    return _api(tmp_path / "extended", "extended")


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

def _refusal(lut, name, purpose=None):
    """The message MissingQuantity gives for `name` on this table."""

    with pytest.raises(MissingQuantity) as caught:
        lut.require(name, purpose=purpose)

    return str(caught.value)


def _known(lut, **extra):
    """Calculator rows: gm/ID, L, VDS and VSB, plus whatever is given."""

    rows = {
        "gm/ID": "12",
        "L": f"{lut.L[1]:.6g}",
        "VDS": f"{lut.VDS[2]:.6g}",
        "VSB": "0",
    }
    rows.update(extra)

    return [
        {"var": var, "value": value}
        for var, value in rows.items()
        if value is not None
    ]


def _chart(lut, rows, quantities, device="nfet"):
    base = {
        "gm/ID": "10",
        "L": f"{lut.L[1]:.4g}",
        "VDS": f"{lut.VDS[2]:.4g}",
        "VSB": "0",
    }
    base.update(rows)

    return {
        "charts": [
            {
                "device": device,
                "rows": [
                    {"var": var, "value": value}
                    for var, value in base.items()
                ],
                "quantities": list(quantities),
            }
        ]
    }


def _titles(result):
    return [sec["title"] for sec in result["sections"]]


def _sections(result):
    return {sec["title"]: sec for sec in result["sections"]}


def _rows(section):
    return {row["key"]: row for row in section["rows"]}


def _flatten(result):
    """
    Every row by key, where a key shown twice (cgd in Capacitance and
    in the matrix fold) keeps its first appearance.
    """

    rows = {}

    for sec in result["sections"]:
        for row in sec["rows"]:
            rows.setdefault(row["key"], row)

    return rows


def _series(result):
    return [
        (series["x"], series["y"])
        for panel in result["chart"]["panels"]
        for series in panel["series"]
    ]


def _close(values, reference, rel=1e-12):
    """Two series equal to rounding, with the same gaps."""

    assert [v is None for v in values] == [v is None for v in reference]

    for value, expected in zip(values, reference):
        if value is not None:
            assert value == pytest.approx(expected, rel=rel)


# ----------------------------------------------------------------------
# Start-up
# ----------------------------------------------------------------------

def test_state_starts_on_a_minimal_table(minimal_api):
    state = minimal_api.state({})

    for device in ("nfet", "pfet"):
        panel = state["devices"][device]
        lut = minimal_api.session.lut(device)

        assert panel["extended"] is False

        offered = set(panel["quantities"])

        assert {"gm", "gds", "gm_id", "gm_gds", "ro", "vstar"} <= offered
        assert not offered & {
            "gmb", "vth", "vov", "vdsat", "cgg", "cgd", "cgg_tot", "ft",
            "ft_est", "cgg_w", "gmb_gm",
        }

        # Every quantity the table offers has a span to fill a row with,
        # taken over the mask that V* = 2 ID/gm bounds, as the table has
        # neither vdsat nor vov.
        assert set(lut.available_quantities) <= set(panel["ranges"])
        assert lut.valid_criteria["saturation_from"] == "vstar"

        values = lut.get("gm_gds")[lut.valid]
        values = values[np.isfinite(values)]

        assert panel["ranges"]["gm_gds"] == [
            float(values.min()), float(values.max())
        ]


def test_state_starts_on_a_totals_table(totals_api, minimal_api, extended_api):
    panel = totals_api.state({})["devices"]["nfet"]

    assert panel["extended"] is True

    offered = set(panel["quantities"])

    assert {
        "gmb", "vth", "gmb_gm", "ft", "cgg_tot", "cgs_tot", "cgd_tot",
        "cgb_tot", "cdb_tot", "csb_tot",
    } <= offered
    assert not offered & {"cgg", "cgd", "cgs", "ft_est", "cgg_w", "vov"}

    # The stored total is the extended table's assembled one, so over
    # the same mask the span is the same to the last digit.
    lut = totals_api.session.lut("nfet")
    assembled = extended_api.session.lut("nfet").get("cgg_tot")[lut.valid]
    assembled = assembled[np.isfinite(assembled)]

    assert panel["ranges"]["cgg_tot"] == [
        float(assembled.min()), float(assembled.max())
    ]

    # Both reduced tables take the mask from V*, so whatever they share
    # spans the same values.
    minimal = minimal_api.state({})["devices"]["nfet"]["ranges"]

    for name, span in minimal.items():
        assert panel["ranges"][name] == span, name


@pytest.mark.parametrize(
    "kind, included",
    [
        ("extended", True),
        ("totals", True),
        ("base", False),
        ("minimal", False),
        ("vdsat", False),
        ("overlaps", False),
        ("junctions", False),
        ("cgd_tot", False),
    ],
)
def test_extended_means_the_overlap_and_junction_are_included(
    tmp_path, kind, included
):
    """
    The page reads "extended" as "overlap and junction capacitance
    included", which a table with only vdsat on top must not claim.
    """

    state = _api(tmp_path, kind).state({})

    assert state["devices"]["nfet"]["extended"] is included
    assert state["devices"]["pfet"]["extended"] is included


def test_a_quantity_without_a_span_does_not_stop_the_page(
    minimal_api, monkeypatch
):
    lut = minimal_api.session.lut("nfet")
    real = lut.get

    def get(name, **options):
        if name == "gm_gds":
            lut.require("gmb")

        return real(name, **options)

    monkeypatch.setattr(lut, "get", get)

    panel = minimal_api.state({})["devices"]["nfet"]

    assert "gm_gds" in panel["quantities"]
    assert "gm_gds" not in panel["ranges"]
    assert "gm_id" in panel["ranges"]


# ----------------------------------------------------------------------
# The calculator
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["nfet", "pfet", "both"])
def test_calculator_on_a_minimal_table_gives_the_full_tables_numbers(
    minimal_api, extended_api, device
):
    lut = extended_api.session.lut("nfet")
    payload = {"device": device, "rows": _known(lut, ID="100u")}

    reduced = minimal_api.calculate(payload)
    full = extended_api.calculate(payload)

    assert _titles(reduced) == [
        "Geometry", "Bias", "Operating point", "Design ratios",
        "Per-width densities",
    ]

    reference = _flatten(full)

    for key, row in _flatten(reduced).items():
        assert row["raw"] == reference[key]["raw"], key
        assert row["values"] == reference[key]["values"], key
        assert row.get("ratio") == reference[key].get("ratio"), key

    # The sections that are left out are named, with the table.
    tables = (
        ["nfet", "pfet"] if device == "both" else [device]
    )

    for name in tables:
        label = minimal_api.session.lut(name).label

        assert (
            f"The {label} table carries no vth, vov, vdsat or vdseff and "
            f"no capacitance, so it has nothing to show under Headroom, "
            f"Capacitance and Speed."
        ) in reduced["notes"]

    assert not any("carries no" in note for note in full["notes"])


def test_calculator_on_a_minimal_table_restricts_to_the_valid_region(
    minimal_api,
):
    lut = minimal_api.session.lut("nfet")

    result = minimal_api.calculate(
        {"rows": _known(lut, ID="100u"), "use_valid": True}
    )

    assert _flatten(result)["W"]["raw"][0] > 0


@pytest.mark.parametrize("device", ["nfet", "both"])
def test_calculator_on_a_totals_table_gives_the_full_tables_numbers(
    totals_api, extended_api, device
):
    lut = extended_api.session.lut("nfet")
    payload = {"device": device, "rows": _known(lut, ID="100u")}

    reduced = totals_api.calculate(payload)
    full = extended_api.calculate(payload)

    capacitance = _sections(reduced)["Capacitance"]

    assert [row["key"] for row in capacitance["rows"]] == [
        "cgg_tot", "cgs_tot", "cgd_tot", "cgb_tot", "cdb_tot", "csb_tot",
    ]
    assert capacitance["note"] == (
        "physical: stored as totals, overlap and junction included"
    )

    rows = _flatten(reduced)
    reference = _flatten(full)

    # The same ID, gm and gds give the same solve.
    for key in (
        "W", "W_eff", "VGS", "ID", "gm", "gds", "gmb", "ro", "gm_id",
        "gm_gds", "gmb_gm", "vstar", "id_w", "vth",
    ):
        assert rows[key]["raw"] == reference[key]["raw"], key

    for key in ("cgg_tot", "cgs_tot", "cgd_tot", "cdb_tot", "csb_tot", "ft"):
        _close(rows[key]["raw"], reference[key]["raw"])

    # cgb_tot has no parts rule, and on the extended table it is the
    # magnitude of the intrinsic cgb in the matrix fold.
    _close(
        rows["cgb_tot"]["raw"],
        [abs(value) for value in reference["cgb"]["raw"]],
    )

    assert "Speed" in _titles(reduced)
    assert "ft_est" not in rows
    assert not any("carries no" in note for note in reduced["notes"])


@pytest.mark.parametrize(
    "kind, note",
    [
        ("extended", "physical: intrinsic plus overlap or junction"),
        ("base", "intrinsic only, as these tables have no overlap terms"),
        (
            "totals",
            "physical: stored as totals, overlap and junction included",
        ),
    ],
)
def test_capacitance_note_says_where_the_numbers_come_from(
    tmp_path, kind, note
):
    api = _api(tmp_path, kind)
    lut = api.session.lut("nfet")

    result = api.calculate({"rows": _known(lut, ID="100u")})

    assert _sections(result)["Capacitance"]["note"] == note


def _capacitance(result):
    return _rows(_sections(result)["Capacitance"])


def test_both_devices_on_unequal_tables_are_each_described_by_their_own(
    tmp_path,
):
    """
    An extended NFET beside a first-generation PFET without overlaps:
    each column shows one number for each pair, on the row that says
    what kind of number it is, and the note describes each table.
    """

    api = _api(tmp_path, "extended", "base")
    lut = api.session.lut("nfet")
    rows = _known(lut, ID="100u")

    both = api.calculate({"device": "both", "rows": rows})
    nfet = _capacitance(api.calculate({"device": "nfet", "rows": rows}))
    pfet = _capacitance(api.calculate({"device": "pfet", "rows": rows}))

    section = _sections(both)["Capacitance"]
    capacitance = _rows(section)

    assert list(capacitance) == [
        "cgg_tot", "cgg", "cgs_tot", "cgs", "cgd_tot", "cgd",
        "cdb_tot", "cdb", "csb_tot", "csb",
    ]

    for pair in ("cgg", "cgs", "cgd", "cdb", "csb"):
        total = capacitance[f"{pair}_tot"]
        intrinsic = capacitance[pair]

        assert total["raw"] == [nfet[f"{pair}_tot"]["raw"][0], None]
        assert intrinsic["raw"] == [None, pfet[pair]["raw"][0]]

        # A total over an intrinsic term is not a ratio worth showing.
        assert total["ratio"] == intrinsic["ratio"] == "-"

    assert section["note"] == (
        "NFET: physical, intrinsic plus overlap or junction. "
        "PFET: intrinsic only, without the overlap terms"
    )


def test_both_devices_beside_a_minimal_table(tmp_path):
    api = _api(tmp_path, "minimal", "totals")
    nfet = api.session.lut("nfet")
    pfet = api.session.lut("pfet")
    rows = _known(nfet, ID="100u")

    both = api.calculate({"device": "both", "rows": rows})
    alone = _flatten(api.calculate({"device": "pfet", "rows": rows}))

    section = _sections(both)["Capacitance"]

    assert section["note"] == (
        "NFET: none in its table. PFET: physical, stored as totals"
    )

    for key, row in _rows(section).items():
        assert row["raw"] == [None, alone[key]["raw"][0]], key

    flat = _flatten(both)

    assert flat["gmb"]["raw"] == [None, alone["gmb"]["raw"][0]]
    assert flat["vth"]["raw"] == [None, alone["vth"]["raw"][0]]

    left_out = [note for note in both["notes"] if "carries no" in note]

    assert len(left_out) == 1
    assert nfet.label in left_out[0]
    assert pfet.label not in left_out[0]


def test_also_report_says_what_the_table_lacks(minimal_api):
    lut = minimal_api.session.lut("nfet")

    result = minimal_api.calculate(
        {"rows": _known(lut, ID="100u"), "expressions": "gm/cgd_tot, 2*ID/gm"}
    )

    expressions = result["sections"][0]
    missing, vstar = expressions["rows"]

    assert expressions["title"] == "Expressions"
    assert missing["values"] == ["-"]
    assert missing["raw"] == [None]
    assert expressions["note"] == _refusal(
        lut, "cgd_tot", purpose="the expression gm/cgd_tot"
    )

    # The rest is unaffected.
    assert vstar["raw"][0] == pytest.approx(
        _flatten(result)["vstar"]["raw"][0], rel=1e-12
    )


def test_also_report_points_a_totals_table_at_its_total(
    totals_api, extended_api
):
    lut = totals_api.session.lut("nfet")
    rows = _known(lut, ID="100u")

    result = totals_api.calculate(
        {"rows": rows, "expressions": "gm/cgd, gm/cgd_tot"}
    )
    intrinsic, total = result["sections"][0]["rows"]

    assert intrinsic["raw"] == [None]
    assert result["sections"][0]["note"] == (
        _refusal(lut, "cgd", purpose="the expression gm/cgd")
    )

    full = extended_api.calculate({"rows": rows, "expressions": "gm/cgd_tot"})

    _close(total["raw"], full["sections"][0]["rows"][0]["raw"])


def test_also_report_names_each_table_that_lacks_it(tmp_path):
    api = _api(tmp_path, "minimal", "totals")
    nfet = api.session.lut("nfet")

    result = api.calculate(
        {
            "device": "both",
            "rows": _known(nfet, ID="100u"),
            "expressions": "gm/cgd_tot",
        }
    )

    expressions = result["sections"][0]
    (row,) = expressions["rows"]

    assert row["raw"][0] is None
    assert row["raw"][1] > 0
    assert expressions["note"] == _refusal(
        nfet, "cgd_tot", purpose="the expression gm/cgd_tot"
    )


def test_also_report_says_when_a_name_is_not_a_quantity(extended_api):
    """
    On any table, a name that is no quantity at all gives "-" and says
    so, rather than "-" alone, and the rest of the report is unchanged.
    """

    lut = extended_api.session.lut("nfet")
    rows = _known(lut, ID="100u")

    plain = extended_api.calculate({"rows": rows})
    result = extended_api.calculate({"rows": rows, "expressions": "gm/nosuch"})

    expressions = result["sections"][0]

    assert expressions["rows"][0]["raw"] == [None]
    assert expressions["note"] == "'nosuch' in 'gm/nosuch' is not a quantity."
    assert result["sections"][1:] == plain["sections"]


# ----------------------------------------------------------------------
# What a row or a trace may name
# ----------------------------------------------------------------------

def test_a_calculator_row_the_table_lacks_names_the_table(minimal_api):
    lut = minimal_api.session.lut("nfet")

    with pytest.raises(MissingQuantity) as caught:
        minimal_api.calculate({"rows": _known(lut, gmb="10u")})

    assert str(caught.value) == _refusal(lut, "gmb")

    # A derived quantity names what it is made from.
    with pytest.raises(MissingQuantity) as caught:
        minimal_api.calculate({"rows": _known(lut, ft="1G")})

    assert str(caught.value) == _refusal(lut, "ft")

    # And so does an expression row.
    with pytest.raises(MissingQuantity) as caught:
        minimal_api.calculate(
            {"rows": _known(lut, **{"gm/ID": None, "=VGS - vth": "0.2",
                                    "ID": "10u"})}
        )

    assert str(caught.value) == _refusal(
        lut, "vth", purpose="the expression VGS - vth"
    )


def test_a_calculator_row_that_is_no_quantity_says_so(minimal_api):
    lut = minimal_api.session.lut("nfet")

    with pytest.raises(ValueError, match="a row can set") as caught:
        minimal_api.calculate({"rows": _known(lut, nosuch="1")})

    assert not isinstance(caught.value, MissingQuantity)

    with pytest.raises(ValueError) as caught:
        minimal_api.calculate(
            {"rows": _known(lut, **{"gm/ID": None, "=gm/nosuch": "1",
                                    "ID": "10u"})}
        )

    assert str(caught.value) == "'nosuch' in 'gm/nosuch' is not a quantity."
    assert not isinstance(caught.value, MissingQuantity)


def test_the_matching_rows_name_the_table(minimal_api):
    lut = minimal_api.session.lut("nfet")

    with pytest.raises(MissingQuantity) as caught:
        minimal_api.matching(
            {
                "device": "nfet",
                "rows": _known(lut, L=None, ID="20u", gmb="10u"),
                "target": "50",
            }
        )

    assert str(caught.value) == _refusal(lut, "gmb")


@pytest.mark.parametrize(
    "quantity, name, purpose",
    [
        ("gmb", "gmb", None),
        ("ft", "ft", None),
        ("=VGS - vth", "vth", "the expression VGS - vth"),
        ("=gm/cgd_tot", "cgd_tot", "the expression gm/cgd_tot"),
    ],
)
def test_a_trace_the_table_lacks_names_the_table(
    minimal_api, quantity, name, purpose
):
    lut = minimal_api.session.lut("nfet")

    with pytest.raises(MissingQuantity) as caught:
        minimal_api.plot(_chart(lut, {"gm/ID": "5:25"}, [quantity]))

    assert str(caught.value) == _refusal(lut, name, purpose)


def test_a_trace_of_an_intrinsic_term_points_at_the_total(totals_api):
    lut = totals_api.session.lut("nfet")

    with pytest.raises(MissingQuantity) as caught:
        totals_api.plot(_chart(lut, {"gm/ID": "5:25"}, ["cgg"]))

    # The pointer at the total comes from the table's own require().
    assert str(caught.value) == _refusal(lut, "cgg")
    assert str(caught.value).endswith(
        "It does carry cgg_tot, which includes the overlap or the junction."
    )


def test_a_trace_that_is_no_quantity_says_so(minimal_api):
    lut = minimal_api.session.lut("nfet")

    for quantity, message in (
        ("nothing", "'nothing' is not a quantity."),
        ("=gm/nothing", "'nothing' in 'gm/nothing' is not a quantity."),
        ("GM", "'GM' is not a quantity. Did you mean 'gm'?"),
    ):
        with pytest.raises(ValueError) as caught:
            minimal_api.plot(_chart(lut, {"gm/ID": "5:25"}, [quantity]))

        assert str(caught.value) == message
        assert not isinstance(caught.value, MissingQuantity)


def test_an_x_axis_row_the_table_lacks_names_the_table(totals_api):
    lut = totals_api.session.lut("nfet")

    with pytest.raises(MissingQuantity) as caught:
        totals_api.plot(
            _chart(lut, {"gm/ID": "", "vdsat": "100m:1"}, ["gm"])
        )

    assert str(caught.value) == _refusal(lut, "vdsat")

    with pytest.raises(ValueError, match="a row can set") as caught:
        totals_api.plot(_chart(lut, {"gm/ID": "", "zzz": "1:2"}, ["gm"]))

    assert not isinstance(caught.value, MissingQuantity)

    # What the table does carry goes on the axis.
    result = totals_api.plot(
        _chart(lut, {"gm/ID": "", "cgg_tot": "1f:100f"}, ["gm"])
    )

    assert "gg" in result["chart"]["panels"][0]["xlabel"]


def test_each_device_is_held_to_its_own_table(tmp_path):
    api = _api(tmp_path, "minimal", "totals")
    nfet = api.session.lut("nfet")

    # The PFET carries gmb and draws it.
    drawn = api.plot(_chart(nfet, {"gm/ID": "5:25"}, ["gmb"], device="pfet"))

    assert drawn["chart"]["panels"]

    for device in ("nfet", "both"):
        with pytest.raises(MissingQuantity) as caught:
            api.plot(_chart(nfet, {"gm/ID": "5:25"}, ["gmb"], device=device))

        assert str(caught.value) == _refusal(nfet, "gmb")

    # A row may put on the axis what the chart's own device carries,
    # even when the NFET doesn't.
    result = api.plot(
        _chart(nfet, {"gm/ID": "", "cgg_tot": "1f:100f"}, ["gm"],
               device="pfet")
    )

    assert result["chart"]["panels"]

    with pytest.raises(MissingQuantity) as caught:
        api.plot(
            _chart(nfet, {"gm/ID": "", "cgg_tot": "1f:100f"}, ["gm"],
                   device="both")
        )

    assert str(caught.value) == _refusal(nfet, "cgg_tot")


# ----------------------------------------------------------------------
# Plots
# ----------------------------------------------------------------------

SWEEPS = {
    "gm_id": {"gm/ID": "5:25"},
    "vgs": {"gm/ID": "", "VGS": "0.3:2"},
    "width": {"gm/ID": "5:25", "W": "10u"},
    "length": {"gm/ID": "10", "L": "{L0}:{L3}"},
}


def _sweep(lut, name):
    return {
        key: value.format(L0=f"{lut.L[0]:.4g}", L3=f"{lut.L[-1]:.4g}")
        for key, value in SWEEPS[name].items()
    }


@pytest.mark.parametrize("device", ["nfet", "both"])
@pytest.mark.parametrize("sweep", list(SWEEPS))
@pytest.mark.parametrize("kind", ["minimal", "totals"])
def test_plots_on_a_reduced_table_give_the_full_tables_curves(
    tmp_path, kind, sweep, device
):
    full = _api(tmp_path / "full", "extended")
    reduced = _api(tmp_path / kind, kind)
    lut = full.session.lut("nfet")

    payload = _chart(
        lut, _sweep(lut, sweep), ["gm_gds", "=2*ID/gm", "gm"], device=device
    )

    assert _series(reduced.plot(payload)) == _series(full.plot(payload))


@pytest.mark.parametrize(
    "quantities",
    [["cgg_tot", "cgd_tot"], ["ft"], ["=gm/cgd_tot"]],
    ids=["totals", "ft", "expression"],
)
@pytest.mark.parametrize("sweep", list(SWEEPS))
def test_capacitance_plots_on_a_totals_table(
    totals_api, extended_api, sweep, quantities
):
    lut = extended_api.session.lut("nfet")
    payload = _chart(lut, _sweep(lut, sweep), quantities)

    reduced = _series(totals_api.plot(payload))
    full = _series(extended_api.plot(payload))

    assert len(reduced) == len(full)

    for (x, y), (x_full, y_full) in zip(reduced, full):
        assert x == x_full
        _close(y, y_full)


@pytest.mark.parametrize(
    "kind, lacking", [("minimal", "gmb"), ("totals", "vdsat")]
)
def test_contour_map_on_a_reduced_table(tmp_path, kind, lacking):
    api = _api(tmp_path, kind)
    lut = api.session.lut("nfet")

    rows = {"gm/ID": "5:20", "L": f"{lut.L[0]:.4g}:{lut.L[-1]:.4g}"}

    result = api.plot(_chart(lut, rows, ["gm_gds"]))

    assert base64.b64decode(result["png"]).startswith(b"\x89PNG")

    with pytest.raises(MissingQuantity) as caught:
        api.plot(_chart(lut, rows, [lacking]))

    assert str(caught.value) == _refusal(lut, lacking)


def test_a_chart_with_nothing_swept_says_what_the_table_lacks(minimal_api):
    lut = minimal_api.session.lut("nfet")
    rows = {"ID": "100u"}

    with pytest.raises(MissingQuantity) as caught:
        minimal_api.plot(_chart(lut, rows, ["gm", "gmb"]))

    assert str(caught.value) == _refusal(lut, "gmb")

    # An expression trace is what was asked for as much as a plain one,
    # so it is refused in the same way, swept or not.
    with pytest.raises(MissingQuantity) as caught:
        minimal_api.plot(_chart(lut, rows, ["gm", "=gm/cgd_tot"]))

    assert str(caught.value) == _refusal(
        lut, "cgd_tot", purpose="the expression gm/cgd_tot"
    )


def test_an_also_report_expression_still_degrades(minimal_api):
    lut = minimal_api.session.lut("nfet")

    result = minimal_api.calculate({
        "device": "nfet",
        "rows": _known(lut, ID="100u"),
        "expressions": "gm/cgd_tot",
    })

    assert result["sections"][0]["note"] == _refusal(
        lut, "cgd_tot", purpose="the expression gm/cgd_tot"
    )
    assert result["sections"][0]["rows"][0]["values"] == ["-"]


def test_an_expression_names_every_array_the_table_lacks(minimal_api):
    lut = minimal_api.session.lut("nfet")
    expected = (
        "The expression gmb/cgg needs cgg and gmb, which the "
        f"{lut.label} table does not carry."
    )

    # As a plain chart trace, swept and not.
    for rows in ({"ID": "100u"}, {"gm/ID": "5:20"}):
        with pytest.raises(MissingQuantity) as caught:
            minimal_api.plot(_chart(lut, rows, ["=gmb/cgg"]))

        assert str(caught.value) == expected
        assert caught.value.missing == ("cgg", "gmb")

    # As a calculator row.
    with pytest.raises(MissingQuantity) as caught:
        minimal_api.calculate({
            "device": "nfet",
            "rows": _known(lut, **{"=gmb/cgg": "0.1"}),
        })

    assert str(caught.value) == expected

    # As an "Also report" expression, which gives its note instead.
    result = minimal_api.calculate({
        "device": "nfet",
        "rows": _known(lut, ID="100u"),
        "expressions": "gmb/cgg",
    })

    assert result["sections"][0]["note"] == expected


# ----------------------------------------------------------------------
# Matching
# ----------------------------------------------------------------------

@pytest.mark.parametrize("device", ["nfet", "pfet"])
@pytest.mark.parametrize("kind", ["minimal", "totals"])
def test_matching_on_a_reduced_table_gives_the_full_tables_answer(
    tmp_path, kind, device
):
    full = _api(tmp_path / "full", "extended")
    reduced = _api(tmp_path / kind, kind)
    lut = full.session.lut("nfet")

    payload = {
        "device": device,
        "rows": _known(lut, L=None, ID="20u"),
        "target": "50",
    }

    assert reduced.matching(payload) == full.matching(payload)


# ----------------------------------------------------------------------
# A missing array is not a point that can't be solved
# ----------------------------------------------------------------------

def _lacking(table, *args, **kwargs):
    table.require("gmb", purpose="the test")


def test_matching_lets_a_missing_array_through(minimal_api, monkeypatch):
    lut = minimal_api.session.lut("nfet")

    monkeypatch.setattr(ui.calculator, "calculate", _lacking)

    with pytest.raises(MissingQuantity, match="The test needs gmb"):
        minimal_api.matching(
            {
                "device": "nfet",
                "rows": _known(lut, L=None, ID="20u"),
                "target": "50",
            }
        )


def test_matching_lets_missing_pelgrom_data_through(minimal_api, monkeypatch):
    lut = minimal_api.session.lut("nfet")

    def sigma(kit, **kwargs):
        raise MissingQuantity("avt", table=lut.label, purpose="the mismatch")

    monkeypatch.setattr(ui, "sigma_id_rel", sigma)

    with pytest.raises(MissingQuantity, match="The mismatch needs avt"):
        minimal_api.matching(
            {
                "device": "nfet",
                "rows": _known(lut, L=None, ID="20u"),
                "target": "50",
            }
        )


def test_a_listed_calculation_lets_a_missing_array_through(
    minimal_api, monkeypatch
):
    """
    Each column's error is prefixed with its heading, but a missing
    array is the same for every column and keeps its own message.
    """

    lut = minimal_api.session.lut("nfet")

    monkeypatch.setattr(ui.calculator, "calculate", _lacking)

    with pytest.raises(MissingQuantity) as caught:
        minimal_api.calculate(
            {
                "device": "both",
                "rows": _known(lut, L=f"{lut.L[1]:.6g}, {lut.L[2]:.6g}"),
            }
        )

    assert str(caught.value) == _refusal(lut, "gmb", purpose="the test")


def test_a_missing_array_reaches_the_page_as_a_400(minimal_api):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.api = minimal_api

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    lut = minimal_api.session.lut("nfet")

    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/plot",
        data=json.dumps(_chart(lut, {"gm/ID": "5:25"}, ["gmb"])).encode(),
        headers={"Content-Type": "application/json"},
    )

    try:
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=60)

        with caught.value:
            assert caught.value.code == 400
            assert json.loads(caught.value.read()) == {
                "error": _refusal(lut, "gmb")
            }

    finally:
        server.shutdown()
        server.server_close()


# ----------------------------------------------------------------------
# Labels and units
# ----------------------------------------------------------------------

def test_every_array_a_table_can_carry_has_a_label_and_a_unit():
    for quantity in database.QUANTITIES:
        key = quantity.key

        assert key in LABELS, key
        assert "_" not in re.sub(r"\$[^$]*\$", "", display_label(key)), key

        # A bare number means the key fell through without a unit.
        assert format_value(key, 1.234e-3) != "0.001234", key


def test_labels_and_units_of_the_schema_2_arrays():
    assert display_label("cgb_tot") == "$C_{gb,total}$"
    assert display_label("sth") == "$S_{th}$"
    assert display_label("sfl") == "$S_{fl}$"

    assert format_value("cgb_tot", 7.24e-15) == "7.24 fF"
    assert format_value("sth", 1.106e-23) == "1.106e-23 A²/Hz"
    assert format_value("sfl", 3.5e-18) == "3.5e-18 A²/Hz"


def test_noise_densities_have_a_section_of_their_own(tmp_path):
    L = 0.3e-6 * 1.8 ** np.arange(4)
    VSB = np.linspace(0.0, 1.0, 3)
    VDS = np.linspace(0.2, 3.0, 5)
    VGS = np.linspace(0.0, 3.3, 41)

    arrays = reduced_arrays(L=L, VSB=VSB, VDS=VDS, VGS=VGS)

    # 4kT(2/3)gm, and a flicker density that falls with the current.
    arrays["STH"] = 4.0 * 1.380649e-23 * 300.0 * (2.0 / 3.0) * arrays["GM"]
    arrays["SFL"] = 1e-25 * arrays["GM"] ** 2 / np.maximum(arrays["ID"], 1e-12)

    for device in ("nfet", "pfet"):
        database.write(
            tmp_path / f"gf180_{device}_3v3_typical.npz",
            axes={"L": L, "VSB": VSB, "VDS": VDS, "VGS": VGS},
            arrays={
                name: arrays[name]
                for name in MINIMAL_ARRAYS + ("STH", "SFL")
            },
            meta={
                "device_type": device,
                "technology": "synthetic",
                "model": f"synthetic_{device}",
                "corner": "typical",
                "W": 2.0e-6,
                "W_eff": 2.0e-6,
                "nf": 1.0,
                "vdd": 3.3,
            },
            dtype="float64",
        )

    api = Api(Session(tmp_path, VDD=3.3))
    lut = api.session.lut("nfet")

    result = api.calculate({"rows": _known(lut)})
    noise = _sections(result)["Noise"]

    op = lut.lookup_by_gmid(
        12.0, L=float(f"{lut.L[1]:.6g}"), VDS=float(f"{lut.VDS[2]:.6g}"),
    )

    for key in ("sth", "sfl"):
        row = _rows(noise)[key]

        assert row["raw"] == [op[key]]
        assert row["values"][0].endswith(" A²/Hz")


def _lacking_fact(table, *args, **kwargs):
    raise ui.calculator.MissingFact.from_missing(
        MissingQuantity("gmb", table=table.label)
    )


def test_matching_names_a_missing_fact_without_the_sweep_note(
    minimal_api, monkeypatch,
):
    # MissingFact is a ConstraintError as well, and the note that L is
    # supplied by the sweep belongs to the other refusals only.
    lut = minimal_api.session.lut("nfet")

    monkeypatch.setattr(ui.calculator, "calculate", _lacking_fact)

    with pytest.raises(MissingQuantity) as caught:
        minimal_api.matching(
            {
                "device": "nfet",
                "rows": _known(lut, L=None, ID="20u"),
                "target": "50",
            }
        )

    assert "supplied by the sweep" not in str(caught.value)
    assert str(caught.value) == (
        f"The {lut.label} table does not carry gmb."
    )


# ----------------------------------------------------------------------
# Tables with only some of the capacitance parts
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "kind, note",
    [
        ("extended", "physical: intrinsic plus overlap or junction"),
        ("totals", "physical: stored as totals, overlap and junction included"),
        ("overlaps",
         "physical: intrinsic plus overlap or junction, except cdb and csb, "
         "which are intrinsic only"),
        ("junctions",
         "physical: intrinsic plus overlap or junction, except cgg, cgs and "
         "cgd, which are intrinsic only"),
        ("cgd_tot",
         "physical: intrinsic plus overlap or junction, except cgg, cgs, cdb "
         "and csb, which are intrinsic only"),
    ],
)
def test_the_capacitance_note_says_which_pairs_are_physical(
    tmp_path, kind, note
):
    """
    The note is the table's own judgement of each pair, the one the
    blocks and moslut check use, so a table with only some of the parts
    is not called physical over rows that are intrinsic only.
    """

    api = _api(tmp_path, kind)
    lut = api.session.lut("nfet")

    result = api.calculate(
        {"device": "nfet", "rows": _known(lut, ID="100u")}
    )

    (capacitance,) = [
        sec for sec in result["sections"] if sec["title"] == "Capacitance"
    ]

    assert capacitance["note"] == note


# ----------------------------------------------------------------------
# Tables of different widths
# ----------------------------------------------------------------------

def test_each_column_is_at_its_own_tables_width(tmp_path):
    for device, W in (("nfet", 2e-6), ("pfet", 10e-6)):
        write_reduced_lut(
            tmp_path / f"gf180_{device}_3v3_typical.npz",
            keep=TOTALS_ARRAYS,
            device_type=device,
            W=W,
        )

    api = Api(Session(tmp_path, VDD=3.3))
    lut = api.session.lut("nfet")

    result = api.calculate({"device": "both", "rows": _known(lut)})
    at = "the characterised W = 2 µm (NFET), 10 µm (PFET)"

    assert at in result["notes"][0]

    sections = {sec["title"]: sec for sec in result["sections"]}

    assert sections["Capacitance"]["note"].endswith(at)

    # Two columns at two widths are not compared for what scales with
    # the width, but they are for what doesn't.
    rows = {
        row["key"]: row
        for sec in result["sections"] for row in sec["rows"]
    }

    assert rows["gm"]["ratio"] == "-"
    assert rows["gm_id"]["ratio"] != "-"


def test_equal_widths_keep_one_width_and_the_ratio(totals_api):
    lut = totals_api.session.lut("nfet")

    result = totals_api.calculate({"device": "both", "rows": _known(lut)})
    width = f"{lut.W * 1e6:.3g} µm"

    assert f"the characterised W = {width}, where" in result["notes"][0]

    rows = {
        row["key"]: row
        for sec in result["sections"] for row in sec["rows"]
    }

    assert rows["gm"]["ratio"] != "-"


# ----------------------------------------------------------------------
# What the page offers
# ----------------------------------------------------------------------

def test_each_device_offers_what_its_own_tables_carry(tmp_path):
    api = _api(tmp_path, "minimal", "totals")
    devices = api.state({})["devices"]

    assert "cgg_tot" in devices["pfet"]["quantities"]
    assert "gmb" in devices["pfet"]["quantities"]
    assert "cgg_tot" not in devices["nfet"]["quantities"]


def test_a_device_offers_what_any_corner_carries(tmp_path):
    for corner, keep in (("typical", MINIMAL_ARRAYS), ("ss", TOTALS_ARRAYS)):
        for device in ("nfet", "pfet"):
            write_reduced_lut(
                tmp_path / f"gf180_{device}_3v3_{corner}.npz",
                keep=keep,
                device_type=device,
                corner=corner,
            )

    api = Api(Session(tmp_path, VDD=3.3))
    state = api.state({})

    assert state["nominal"] == "typical"

    quantities = state["devices"]["nfet"]["quantities"]

    assert "cgg_tot" in quantities and "gmb" in quantities

    # The nominal table's own come first, in its order.
    nominal = [
        q for q in api.session.lut("nfet").available_quantities if q != "id"
    ]

    assert quantities[:len(nominal)] == nominal


# ----------------------------------------------------------------------
# Blocks and corners on reduced tables
# ----------------------------------------------------------------------

def _block_values(api, name):
    lut = api.session.lut("nfet")
    forms = api.session.describe()["block_forms"]
    values = {field["name"]: field["default"] for field in forms[name]}

    # The synthetic axes are narrower than the real ones.
    for key in list(values):
        if key.startswith("L") and isinstance(values[key], (int, float)):
            values[key] = lut.L[1] * 1e6

    return values


@pytest.mark.parametrize("name", ui.BLOCK_ORDER)
@pytest.mark.parametrize("kind", ["minimal", "totals"])
def test_every_block_runs_on_a_reduced_table(tmp_path, kind, name):
    api = _api(tmp_path, kind)

    result = api.block({"block": name, "values": _block_values(api, name)})

    assert result["topology"]
    assert result["sections"]

    if kind == "minimal":
        # Each warning that says what a table lacks names the table.
        lacking = [
            text for text in result["warnings"]
            if "carries no" in text or "lacks" in text
        ]

        assert all(
            "synthetic_nfet (typical)" in text
            or "synthetic_pfet (typical)" in text
            for text in lacking
        )


@pytest.mark.parametrize("kind", ["minimal", "totals"])
def test_the_corners_view_gives_the_blocks_warnings(tmp_path, kind):
    api = _api(tmp_path, kind)

    block = api.block(
        {"block": "ota_5t", "values": _block_values(api, "ota_5t")}
    )
    corners = api.corners(
        {"block": "ota_5t", "values": _block_values(api, "ota_5t")}
    )

    assert corners["warnings"] == block["warnings"]

    if kind == "minimal":
        assert corners["warnings"]


def test_the_corners_view_says_which_corners_a_row_is_missing_at(tmp_path):
    for corner, keep in (("typical", MINIMAL_ARRAYS), ("ss", TOTALS_ARRAYS)):
        for device in ("nfet", "pfet"):
            write_reduced_lut(
                tmp_path / f"gf180_{device}_3v3_{corner}.npz",
                keep=keep,
                device_type=device,
                corner=corner,
            )

    api = Api(Session(tmp_path, VDD=3.3))
    result = api.corners(
        {"block": "ota_5t", "values": _block_values(api, "ota_5t")}
    )

    rows = {
        row["key"]: row
        for sec in result["sections"] for row in sec["rows"]
    }

    # The nominal table has no capacitance, but ss does, so the row is
    # there and says it is not at typical.
    assert rows["GBW"]["missing"] == ["typical"]
    assert rows["Av"]["missing"] == []

    # Only ss gives GBW, so its one value is named as ss's rather than
    # as that of all the corners.
    assert rows["GBW"]["min_corner"] == rows["GBW"]["max_corner"] == "ss"
    assert any(text.startswith("typical: ") for text in result["warnings"])


# ----------------------------------------------------------------------
# A table's name from its file is text, not markup
# ----------------------------------------------------------------------

_MARKUP = """nfet<img src=x onerror="alert('&')">"""


def test_a_tables_name_reaches_the_page_as_text(tmp_path):
    for device in ("nfet", "pfet"):
        write_reduced_lut(
            tmp_path / f"gf180_{device}_3v3_typical.npz",
            keep=MINIMAL_ARRAYS,
            device_type=device,
            meta={"device": _MARKUP},
        )

    api = Api(Session(tmp_path, VDD=3.3))
    lut = api.session.lut("nfet")

    assert lut.label == f"{_MARKUP} (typical)"

    escaped = """nfet&lt;img src=x onerror="alert('&amp;')"&gt;"""

    block = api.block(
        {"block": "ota_5t", "values": _block_values(api, "ota_5t")}
    )
    corners = api.corners(
        {"block": "ota_5t", "values": _block_values(api, "ota_5t")}
    )
    calculated = api.calculate(
        {"device": "nfet", "rows": _known(lut, ID="100u"),
         "expressions": "gmb/gm"}
    )

    texts = (
        block["warnings"]
        + corners["warnings"]
        + calculated["notes"]
        + [sec["note"] or "" for sec in calculated["sections"]]
    )

    assert any(escaped in text for text in texts)
    assert not any("<img" in text for text in texts)


def test_the_page_escapes_what_comes_from_a_file():
    from moslut.ui_page import PAGE

    # The corners, the models and the failures name files and tables.
    assert "${r.corners.map(escapeHtml)" in PAGE
    assert "names.map(escapeHtml)" in PAGE
    assert "${escapeHtml(technology)}" in PAGE
    assert "${STATE.technology}" not in PAGE
    assert "STATE.notes.map(escapeHtml)" in PAGE
    assert "${escapeHtml(c)}</b>: ${escapeHtml(m)}" in PAGE
    assert 'value="${escapeHtml(o)}"' in PAGE
    assert "html + messages(r)" in PAGE


# ----------------------------------------------------------------------
# A request the interface can't serve is a 400 with a plain message
# ----------------------------------------------------------------------

def _post(api, action, payload):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.api = api

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/{action}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )

    try:
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=60)

        with caught.value:
            return caught.value.code, json.loads(caught.value.read())["error"]

    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("quantity", ["ID", "W", "W_eff", "=ID/gm"])
def test_a_map_of_a_size_without_a_size_is_a_400(extended_api, quantity):
    lut = extended_api.session.lut("nfet")
    rows = {"gm/ID": "5:20", "L": f"{lut.L[0]:.4g}:{lut.L[-1]:.4g}"}

    code, error = _post(extended_api, "plot", _chart(lut, rows, [quantity]))

    assert code == 400
    assert error.startswith("A map of ")
    assert "needs the device sized" in error


def test_a_map_of_a_size_draws_once_the_device_is_sized(extended_api):
    lut = extended_api.session.lut("nfet")
    rows = {
        "gm/ID": "5:20",
        "L": f"{lut.L[0]:.4g}:{lut.L[-1]:.4g}",
        "ID": "10u",
    }

    result = extended_api.plot(_chart(lut, rows, ["W"]))

    assert result["png"]


def test_an_unknown_corner_is_a_400(extended_api):
    lut = extended_api.session.lut("nfet")

    code, error = _post(
        extended_api,
        "calculate",
        {"device": "nfet", "rows": _known(lut), "corner": "ss"},
    )

    assert code == 400
    assert error == "No corner 'ss'. The corners are: typical."


def test_an_unknown_block_on_the_corners_view_is_a_400(extended_api):
    code, error = _post(extended_api, "corners", {"block": "nope"})

    assert code == 400
    assert error.startswith("Unknown block 'nope'.")


# ----------------------------------------------------------------------
# What the interface takes from the tables
# ----------------------------------------------------------------------

def _pair(directory, name="t_{device}.npz", **meta):
    directory.mkdir(parents=True, exist_ok=True)

    for device in ("nfet", "pfet"):
        write_reduced_lut(
            directory / name.format(device=device),
            keep=MINIMAL_ARRAYS,
            device_type=device,
            meta=meta,
        )

    return directory


def test_vdd_comes_from_the_tables_unless_given(tmp_path):
    _pair(tmp_path, vdd=1.8)

    session = ui.Session(tmp_path)

    assert session.VDD == 1.8
    assert session.describe()["VDD_from"] == "tables"
    assert session.kit().VDD == 1.8

    given = ui.Session(tmp_path, VDD=1.5)

    assert given.VDD == 1.5
    assert given.describe()["VDD_from"] == "given"


def test_vdd_is_the_largest_vds_when_nothing_gives_it(tmp_path):
    for device in ("nfet", "pfet"):
        write_lut(
            tmp_path / f"gf180_{device}_3v3_typical.npz",
            device_type=device,
            model=f"synthetic_{device}",
        )

    session = ui.Session(tmp_path)
    state = session.describe()

    # write_lut sweeps VDS to 3 V and records no supply.
    assert state["VDD"] == 3.0
    assert session.kit().VDD == 3.0
    assert state["VDD_from"] == "VDS"
    assert any("largest VDS" in note for note in state["notes"])


def test_tables_that_disagree_on_vdd_need_it_given(tmp_path):
    for device, vdd in (("nfet", 1.8), ("pfet", 3.3)):
        write_reduced_lut(
            tmp_path / f"t_{device}.npz",
            keep=MINIMAL_ARRAYS,
            device_type=device,
            meta={"vdd": vdd},
        )

    with pytest.raises(ValueError, match="different supplies.*--vdd"):
        _ = ui.Session(tmp_path).VDD

    assert ui.Session(tmp_path, VDD=1.8).VDD == 1.8


def test_form_defaults_are_fractions_of_vdd_and_follow_the_lengths():
    # On the first-generation tables (L from 0.28 um) at 3.3 V, the
    # defaults are the ones the interface always had.
    forms = ui.block_forms(3.3, [0.28e-6, 9.86e-6])
    defaults = {
        (block, field["name"]): field["default"]
        for block, fields in forms.items()
        for field in fields
    }

    assert defaults["common_source", "V_out_dc"] == 1.65
    assert defaults["current_mirror", "VDS_out"] == 1.2
    assert defaults["source_follower", "VDS"] == 1.5
    assert defaults["source_follower", "VSB"] == 0.4
    assert defaults["differential_pair", "VDS"] == 1.2
    assert defaults["cascode_stage", "VDS_in"] == 0.4
    assert defaults["cascode_stage", "VDS_cas"] == 1.0
    assert defaults["ota_5t", "V_tail"] == 0.3
    assert defaults["ota_5t", "L_in"] == 1.0
    assert defaults["ota_5t", "L_tail"] == 2.0

    low = ui.block_forms(1.8, [0.15e-6, 0.5e-6])
    low = {
        (block, field["name"]): field["default"]
        for block, fields in low.items()
        for field in fields
    }

    assert low["common_source", "V_out_dc"] == 0.9
    assert low["ota_5t", "L_in"] == 0.5
    # 7 times the shortest length is past the longest, so it stops there.
    assert low["ota_5t", "L_tail"] == 0.5

    # 9 % of 1.8 V is 0.15 V, below the 0.2 V of V* of a tail at
    # gm/ID = 10, so the tail node is kept at V* + 50 mV instead, which
    # is what the blocks take when they are given none.
    for block in ("ota_5t", "telescopic_ota"):
        assert defaults[block, "V_tail"] == 0.3
        assert low[block, "V_tail"] == 0.25

    # The module's forms keep only the fractions, so no supply is
    # assumed in them.
    for fields in ui.BLOCK_FORMS.values():
        for field in fields:
            if "fraction" in field or "multiple" in field:
                assert field["default"] is None


def test_a_length_default_at_an_end_of_the_tables_stays_inside_them():
    # 7 times 0.3 um is past the longest length of 1.7496 um, which four
    # figures would round to 1.75 um, outside the table.
    low, high = 0.3e-6, 0.3e-6 * 1.8 ** 3

    forms = ui.block_forms(3.3, [low, high])
    lengths = [
        field["default"]
        for fields in forms.values()
        for field in fields
        if "multiple" in field
    ]

    assert 1.7496 in lengths

    for um in lengths:
        assert low <= um * 1e-6 <= high


def test_every_block_runs_at_its_defaults_on_a_table_of_short_lengths(
    tmp_path,
):
    _pair(tmp_path)

    api = ui.Api(ui.Session(tmp_path))
    forms = api.state({})["block_forms"]

    for name in ui.BLOCK_ORDER:
        values = {field["name"]: field["default"] for field in forms[name]}

        assert api.block({"block": name, "values": values})["sections"]


def test_the_ota_at_its_defaults_keeps_its_tail_saturated_at_1v8(tmp_path):
    # A pair swept to a 1.8 V supply, as a core device of most PDKs
    # would be, from the same law as the other tables.
    axes = {
        "L": 0.15e-6 * 1.6 ** np.arange(8),
        "VSB": np.linspace(0.0, 0.6, 4),
        "VDS": np.linspace(0.05, 1.8, 36),
        "VGS": np.linspace(0.0, 1.8, 91),
    }
    arrays = reduced_arrays(**axes)

    for device in ("nfet", "pfet"):
        database.write(
            tmp_path / f"low_{device}.npz",
            axes=axes,
            arrays={name: arrays[name] for name in TOTALS_ARRAYS},
            meta={
                "device_type": device, "technology": "low",
                "corner": "typical", "W": 2e-6, "vdd": 1.8,
            },
        )

    api = Api(Session(tmp_path))
    forms = api.state({})["block_forms"]

    values = {field["name"]: field["default"] for field in forms["ota_5t"]}

    assert values["V_tail"] == 0.25

    result = api.block({"block": "ota_5t", "values": values})
    shown = _flatten(result)

    assert not any("M5" in text for text in result["warnings"])
    assert shown["V_icm"]["raw"] >= shown["ICMR_min"]["raw"]


def test_the_state_gives_only_what_the_tables_record(tmp_path):
    _pair(tmp_path, technology="sky130", device="nfet_01v8", vdd=1.8)

    state = ui.Session(tmp_path).describe()

    assert state["technology"] == "sky130"
    assert state["VDD"] == 1.8

    nfet = state["devices"]["nfet"]

    assert nfet["device"] == "nfet_01v8"
    assert nfet["corner"] == "typical"
    assert "temperature" not in nfet
    assert None not in nfet.values()


def test_the_interface_names_no_particular_pdk():
    from pathlib import Path

    from moslut import ui_page

    for module in (ui, ui_page):
        # A comment may cite a measurement, but the code may not assume
        # a process or its supply.
        code = [
            line for line in Path(module.__file__).read_text(encoding="utf-8").splitlines()
            if not line.strip().startswith(("#", "//"))
        ]

        assert not any("gf180" in line.lower() for line in code), module
        assert not any("3.3" in line for line in code), module


def test_several_technologies_are_chosen_with_technology(tmp_path):
    _pair(tmp_path, "a_{device}.npz", technology="sky130")
    _pair(tmp_path, "b_{device}.npz", technology="gf180mcu")

    with pytest.raises(ValueError, match="gf180mcu, sky130.*--technology"):
        ui.Session(tmp_path).corners()

    session = ui.Session(tmp_path, technology="gf180mcu")

    assert session.describe()["technology"] == "gf180mcu"
    assert session.kit().nmos.path.name == "b_nfet.npz"


def test_two_devices_of_one_kind_need_a_folder_each_in_the_interface(
    tmp_path,
):
    for device in ("nfet_03v3", "nfet_06v0", "pfet_03v3"):
        write_reduced_lut(
            tmp_path / f"x_{device}.npz", keep=MINIMAL_ARRAYS,
            device_type=device[:4], meta={"device": device, "model": device},
        )

    # moslut ui has no option for the devices, so the message can't send
    # the user to the devices= of corners.load().
    with pytest.raises(ValueError) as caught:
        ui.Session(tmp_path).corners()

    message = str(caught.value)

    assert message.endswith(
        "are of 2 nfet devices (nfet_03v3 and nfet_06v0). moslut ui takes "
        "one device of each kind, so keep the tables of each device in a "
        "folder of its own."
    )
    assert "devices=" not in message


def test_a_damaged_file_is_a_note_not_a_failure(tmp_path):
    _pair(tmp_path)
    (tmp_path / "half.npz").write_bytes(b"PK\x03\x04 cut short")

    state = ui.Session(tmp_path).describe()

    assert state["corners"] == ["typical"]
    assert any("half.npz" in note for note in state["notes"])


def _old_and_new(directory):
    """
    The first-generation pair that GF180MCU tables were once saved as,
    and the pair moslut characterise writes now, of the same devices.
    """

    directory.mkdir(parents=True, exist_ok=True)

    for device in ("nfet", "pfet"):
        write_lut(
            directory / f"gf180_{device}_3v3_typical.npz",
            device_type=device,
            model=f"{device}_03v3",
            technology="gf180mcu",
            corner="unspecified",
        )
        write_reduced_lut(
            directory / f"gf180mcu_{device}_03v3_typical.npz",
            keep=MINIMAL_ARRAYS,
            device_type=device,
            corner="typical",
            meta={
                "device": f"{device}_03v3", "model": f"{device}_03v3",
                "technology": "gf180mcu", "W": 2e-6,
            },
        )


def test_the_tables_set_aside_fold_into_one_line(tmp_path):
    folder = tmp_path / "data"
    _old_and_new(folder)
    (folder / "half.npz").write_bytes(b"PK\x03\x04 cut short")

    state = ui.Session(folder).describe()

    assert state["set_aside"]["summary"] == (
        "2 older tables in data were set aside"
    )
    assert state["set_aside"]["notes"] == [
        f"gf180_{device}_3v3_typical.npz was set aside for "
        f"gf180mcu_{device}_03v3_typical.npz, a newer table of the same "
        f"device ({device}_03v3) at the same corner (typical)."
        for device in ("nfet", "pfet")
    ]
    assert state["set_aside"]["advice"] == (
        "Only the tables they were set aside for are used, and moving them "
        "out of data removes this line."
    )

    # The other notes stay where they were, such as a file that is not
    # a table.
    assert not any("set aside" in note for note in state["notes"])
    assert any("half.npz" in note for note in state["notes"])


def test_tables_set_aside_for_ones_as_new_are_not_called_older(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()

    for name in ("a_{device}.npz", "b_{device}.npz"):
        for device in ("nfet", "pfet"):
            path = folder / name.format(device=device)
            write_reduced_lut(
                path, keep=MINIMAL_ARRAYS, device_type=device,
                meta={"created": "2026-12-07T09:30:00Z", "vdd": 3.3},
            )
            os.utime(path, (1_796_000_000, 1_796_000_000))

    state = ui.Session(folder).describe()

    assert state["set_aside"]["summary"] == (
        "2 tables in tables were set aside"
    )
    assert state["notes"] == []


def test_nothing_set_aside_gives_no_line(tmp_path):
    _pair(tmp_path)

    assert ui.Session(tmp_path).describe()["set_aside"] is None


def test_the_page_folds_the_tables_set_aside_and_escapes_them():
    from moslut.ui_page import PAGE

    start = PAGE.index("async function boot(")
    boot = PAGE[start:PAGE.index("\n}\n", start)]

    assert '<details class="aside"><summary>' in boot
    assert "${escapeHtml(STATE.set_aside.summary)}" in boot
    assert (
        "STATE.set_aside.notes.map(n => `<div>${escapeHtml(n)}</div>`)"
        in boot
    )
    assert "${escapeHtml(STATE.set_aside.advice)}" in boot
    assert "STATE.notes.map(escapeHtml)" in boot


def test_missing_mismatch_data_is_null_in_the_state_and_said_on_the_page(
    tmp_path, monkeypatch,
):
    from moslut.ui_page import PAGE

    _pair(tmp_path)

    session = ui.Session(tmp_path)
    kit = session.kit()

    for key in ("avt_n", "avt_p", "abeta_n", "abeta_p"):
        monkeypatch.setattr(kit, key, None, raising=False)

    state = session.describe()

    assert state["constants"]["avt_n"] is None
    assert state["constants"]["abeta_p"] is None

    assert "no mismatch data" in PAGE
    assert "mismatchText(STATE.constants)" in PAGE


def test_the_matching_tab_gives_the_missing_pelgrom_message(tmp_path):
    # Tables that record no Pelgrom constants, as the SKY130 profile
    # builds them.
    _pair(tmp_path)

    api = ui.Api(ui.Session(tmp_path))
    lut = api.session.lut("nfet")

    status, error = _post(
        api,
        "matching",
        {"device": "nfet", "rows": _known(lut, L=None, ID="20u"),
         "target": "50"},
    )

    assert status == 400, error
    assert error.startswith(
        f"The current mismatch needs avt and abeta, which the {lut.label} "
        f"table does not carry."
    )

    # The page has no way to give them to DesignKit, so it says how to
    # get them into the tables instead.
    assert "DesignKit" not in error
    assert "add avt and abeta to the device in its profile" in error


def test_the_blocks_say_how_the_page_gets_pelgrom_constants(tmp_path):
    _pair(tmp_path)

    api = ui.Api(ui.Session(tmp_path))
    values = _block_values(api, "ota_5t")

    for result in (
        api.block({"block": "ota_5t", "values": values}),
        api.corners({"block": "ota_5t", "values": values}),
    ):
        lost = [text for text in result["warnings"] if "sigma_offset" in text]

        assert lost
        assert not any("DesignKit" in text for text in lost)
        assert all(
            "the interface takes them only from the tables" in text
            for text in lost
        )


def test_the_pages_default_length_comes_from_the_tables():
    # A table whose lengths stop short of 1 um used to fail the first
    # Calculate and draw an empty first chart, as both rows said 1u.
    from moslut.ui_page import PAGE

    assert '{var: "L", value: "1u"}' not in PAGE
    assert '{var: "L", value: d.L}' in PAGE
    assert '{var: "L", value: DEFAULT_L}' in PAGE
    assert "DEFAULT_L = d.L;" in PAGE
    assert "Math.max(n.L.min, p.L.min)" in PAGE


def test_the_header_and_footer_give_each_devices_own_figures():
    # A profile may give each device its own width and grid, and the
    # header and footer used to give the NFET's for both.
    from moslut.ui_page import PAGE

    assert "perDevice(lengths(n), lengths(p))" in PAGE
    assert "perDevice(drains(n), drains(p))" in PAGE
    assert "perDevice(celsius(n), celsius(p))" in PAGE
    assert "W drawn ${um(n.W)} (NFET) and ${um(p.W)} (PFET)" in PAGE

    # Both A_VT values carry their unit.
    assert 'pText + " mV&middot;&micro;m"' in PAGE

    # A table that records no technology is read as "unspecified",
    # which the header leaves out rather than name.
    assert 'STATE.technology === "unspecified" ? ""' in PAGE


def test_a_legend_label_is_one_piece_of_text():
    # With every span of the legend a flex box, "g<sub>m</sub>/g<sub>ds</sub>"
    # came apart into a flex item per text node and subscript.
    from moslut.ui_page import PAGE

    assert ".chart .legend > span { display: inline-flex;" in PAGE
    assert ".chart .legend span {" not in PAGE
    assert '"}"></i><span>${s.label}</span></span>`' in PAGE


@pytest.mark.parametrize("kind", ["extended", "base", "minimal"])
def test_the_notes_of_the_page_are_joined_without_semicolons(tmp_path, kind):
    # Short error messages may keep one, but the notes beside a result
    # are sentences, which join their clauses with commas and "and".
    api = _api(tmp_path, kind)
    lut = api.session.lut("nfet")

    # No size given, so the notes say which width the values are at.
    report = api.calculate({"device": "both", "rows": _known(lut)})

    notes = list(report["notes"]) + [
        sec["note"] for sec in report["sections"] if sec.get("note")
    ]
    notes.append(
        api.matching({
            "device": "nfet",
            "rows": _known(lut, L=None, ID="20u"),
            "target": "50",
        })["note"]
    )

    assert any("characterised W" in note for note in notes)
    assert [note for note in notes if ";" in note] == []
