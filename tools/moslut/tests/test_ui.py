"""
The browser interface, exercised through its JSON API.

These run against the synthetic databases, so they need no simulation
data and no network.
"""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from conftest import write_lut

from moslut.ui import (
    BLOCK_FORMS,
    BLOCK_ORDER,
    Api,
    Handler,
    Session,
    _to_si,
    display_label,
    format_value,
    tabulate,
)


@pytest.fixture
def ui_data(tmp_path):
    """A one-corner pair of synthetic databases."""

    for device, model in (
        ("nfet", "synthetic_nfet"),
        ("pfet", "synthetic_pfet"),
    ):
        write_lut(
            tmp_path / f"gf180_{device}_3v3_typical.npz",
            device_type=device,
            model=model,
            extended=True,
        )

    return tmp_path


@pytest.fixture
def api(ui_data):
    return Api(Session(ui_data, VDD=3.3))


@pytest.fixture
def server(api):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.api = api

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    yield f"http://127.0.0.1:{server.server_port}"

    server.shutdown()
    server.server_close()


def flatten(result):
    """All rows of a sectioned result, keyed by quantity."""

    return {
        row["key"]: row
        for sec in result["sections"]
        for row in sec["rows"]
    }


def titles(result):
    return [sec["title"] for sec in result["sections"]]


def post(base, action, payload=None):
    request = urllib.request.Request(
        f"{base}/api/{action}",
        data=json.dumps(payload or {}).encode(),
        headers={"Content-Type": "application/json"},
    )

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read())

    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


# ----------------------------------------------------------------------
# Formatting
# ----------------------------------------------------------------------

def test_format_value_uses_engineering_units():
    assert format_value("gm", 1.5e-3) == "1.5 mS"
    assert format_value("ro", 1.6e6) == "1.6 M\u03a9"
    assert format_value("C_out", 2.04e-12) == "2.04 pF"
    assert format_value("GBW", 1.169e7) == "11.69 MHz"
    assert format_value("VGS", 0.8419) == "0.8419 V"
    assert format_value("SR", 9.79e6) == "9.79 V/µs"
    assert format_value("PM_est", 85.5) == "85.5 deg"
    assert format_value("mirror_error", 0.0612) == "6.120 %"


def test_normalized_quantities_get_readable_units():
    """
    Per-metre quantities are never read that way. 1 A/m is exactly
    1 uA/um and 1 S/m is exactly 1 uS/um, so those two scale by one.
    """

    assert format_value("id_w", 0.67258) == "0.67258 µA/µm"
    assert format_value("gm_w", 10.089) == "10.089 µS/µm"
    assert format_value("gds_w", 0.028401) == "0.028401 µS/µm"
    assert format_value("cgg_w", 2.2035e-9) == "2.2035 fF/µm"
    assert format_value("gds_id", 0.042227) == "0.042227 1/V"
    assert format_value("gm_gds", 355.22) == "355.22"


def test_widths_keep_enough_digits_to_separate_drawn_from_effective():
    """
    The two differ by tens of nanometres on a device tens of microns
    wide; four significant figures would hide that entirely.
    """

    drawn = format_value("W", 1.48687e-4)
    effective = format_value("W_eff", 1.48667e-4)

    assert drawn == "148.687 µm"
    assert effective == "148.667 µm"
    assert drawn != effective

    assert format_value("W_offset", 2e-8) == "20 nm"


def test_very_small_capacitances_still_get_a_prefix():
    # The intrinsic Cgd in saturation lands below femtofarads.
    assert format_value("cgd", -1.508e-19) == "-150.8 zF"


def test_format_value_handles_labelled_keys():
    """Headline tables use keys like 'W (drawn)'."""

    assert format_value("W (drawn)", 1.48687e-4) == "148.687 µm"
    assert format_value("cgg (sized)", 3.3e-13) == "330 fF"

    # The comparison summary labels this way so the unit still resolves.
    assert format_value("W (nfet, drawn)", 2.3161e-5) == "23.161 µm"
    assert format_value("gm (shared)", 5e-4) == "500 µS"


def test_format_value_survives_awkward_input():
    assert format_value("gm", float("nan")) == "-"
    assert format_value("gm", None) == "-"
    assert format_value("topology", "ota_5t") == "ota_5t"
    assert format_value("gm", 0.0) == "0 S"


def test_tabulate_skips_containers_and_privates():
    rows = tabulate(
        {
            "Av": 240.0,
            "devices": {"M1": {}},
            "warnings": [],
            "_hidden": 1.0,
        },
        skip={"warnings"},
    )

    assert [row["key"] for row in rows] == ["Av"]


def test_to_si_converts_engineering_units():
    fields = BLOCK_FORMS["ota_5t"]

    values = _to_si(
        fields,
        {"ID_tail": "20", "CL": "2", "L_in": "1", "input_device": "nfet"},
    )

    assert values["ID_tail"] == pytest.approx(20e-6)
    assert values["CL"] == pytest.approx(2e-12)
    assert values["L_in"] == pytest.approx(1e-6)
    assert values["input_device"] == "nfet"


def test_to_si_maps_yes_no_to_boolean():
    values = _to_si(
        BLOCK_FORMS["source_follower"],
        {"bulk_to_source": "yes"},
    )

    assert values["bulk_to_source"] is True


def test_to_si_passes_blanks_through_as_none():
    values = _to_si(BLOCK_FORMS["current_mirror"], {"VDS_out": ""})

    assert values["VDS_out"] is None


# ----------------------------------------------------------------------
# Actions
# ----------------------------------------------------------------------

def test_state_describes_both_devices(api):
    state = api.state({})

    assert state["corners"] == ["typical"]
    assert set(state["devices"]) == {"nfet", "pfet"}
    assert state["devices"]["nfet"]["extended"] is True
    assert set(state["blocks"]) == set(BLOCK_ORDER)

    for name in BLOCK_ORDER:
        assert name in state["block_forms"]

    assert state["constants"]["avt_n"] > 0


def test_operating_point_by_gmid(api):
    lut = api.session.lut("nfet")

    result = api.operating_point(
        {
            "device": "nfet",
            "mode": "gm_id",
            "gm_id": 12.0,
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
            "VSB": 0.0,
        }
    )

    keys = set(flatten(result))

    assert {"VGS", "id_w", "gm_gds", "cgdo"} <= keys

    low, high = result["gmid_range"]
    assert low < 12.0 < high


def test_operating_point_by_vgs(api):
    lut = api.session.lut("nfet")

    result = api.operating_point(
        {
            "device": "nfet",
            "mode": "vgs",
            "VGS": lut.VGS[25],
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
        }
    )

    assert "gm_id" in flatten(result)


def test_size_reports_both_widths_and_their_offset(api):
    lut = api.session.lut("nfet")

    result = api.size(
        {
            "device": "nfet",
            "ID": 100.0,
            "gm_id": 12.0,
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
        }
    )

    rows = flatten(result)

    assert rows["W"]["at"] == "drawn"
    assert rows["W"]["value"].endswith("µm")
    assert rows["W_eff"]["value"].endswith("µm")

    # Stated outright rather than left to be spotted in the last digits.
    assert rows["W_offset"]["value"].endswith("nm")
    assert rows["W_offset"]["raw"] == pytest.approx(lut.dW, rel=1e-9)

    # Formatted throughout, never a raw float.
    for row in rows.values():
        assert "e-" not in row["value"], row["key"]


@pytest.mark.parametrize("name", BLOCK_ORDER)
def test_every_block_runs_from_its_own_defaults(api, name):
    lut = api.session.lut("nfet")

    values = {}

    for field in BLOCK_FORMS[name]:
        values[field["name"]] = field["default"]

    # The synthetic axes are narrower than the real ones.
    for key in list(values):
        if key.startswith("L") and isinstance(values[key], (int, float)):
            values[key] = lut.L[1] * 1e6

    result = api.block({"block": name, "values": values})

    assert result["topology"]
    assert result["sections"]
    assert isinstance(result["warnings"], list)
    assert isinstance(result["assumptions"], list)

    # Grouping must not drop a quantity: the catch-all is folded, not
    # discarded, and nothing reaches the page unlabelled.
    for sec in result["sections"]:
        assert sec["rows"]

        for row in sec["rows"]:
            assert row["label"]
            assert "_" not in row["label"]


def test_unknown_block_is_rejected(api):
    with pytest.raises(ValueError, match="Unknown block"):
        api.block({"block": "flux_capacitor", "values": {}})


def test_compare_returns_both_devices_and_a_ratio(api):
    lut = api.session.lut("nfet")

    result = api.compare(
        {"gm_id": 10.0, "L": lut.L[1] * 1e6, "VDS": lut.VDS[2], "ID": 50.0}
    )

    assert result["rows"]

    for row in result["rows"]:
        assert {"key", "nfet", "pfet", "ratio"} <= set(row)

    summary = {
        (row["key"], row["at"]): row["value"]
        for row in result["summary"]
    }

    assert ("W_ratio", "effective, P/N") in summary

    # The same symbol appears twice, distinguished by its qualifier.
    assert summary[("W", "NFET, drawn")].endswith("µm")
    assert summary[("W", "PFET, drawn")].endswith("µm")
    assert summary[("gm", "identical by construction")].endswith("S")

    # Every quantity gets a typeset symbol, never a raw identifier.
    for row in result["rows"]:
        assert row["label"]
        assert "_" not in row["label"]


def test_matching_returns_a_trade_table(api):
    lut = api.session.lut("nfet")

    result = api.matching(
        {
            "device": "nfet",
            "ID": 20.0,
            "gm_id": 10.0,
            "VDS": lut.VDS[2],
            "target": 50.0,
        }
    )

    assert result["headline"]
    assert len(result["table"]) == len(lut.L)

    # Units live in the column headers now, so the cells are bare
    # numbers and the columns carry the symbol, unit and qualifier.
    assert result["table"][0]["L"].replace(".", "").isdigit()

    columns = {c["key"]: c for c in result["columns"]}

    assert set(columns) == {"L", "W", "sigma", "gain", "area"}
    assert columns["L"]["unit"] == "µm"
    assert columns["W"]["note"] == "drawn"
    assert columns["area"]["unit"] == "µm²"

    # "sigma" and "gain" were bare words; they now name what they are.
    assert "sub" in columns["sigma"]["label"]
    assert "sub" in columns["gain"]["label"]


def _chart(lut, rows, quantities=("gm_gds",), **extra):
    """A chart payload: the operating point as table rows."""

    base = {
        "gm/ID": "10",
        "L": f"{lut.L[1]:.4g}, {lut.L[2]:.4g}",
        "VDS": f"{lut.VDS[2]:.4g}",
        "VSB": "0",
    }

    base.update(rows)

    return {
        "device": "nfet",
        "rows": [{"var": var, "value": value} for var, value in base.items()],
        "quantities": list(quantities),
        **extra,
    }


@pytest.mark.parametrize(
    "rows",
    [
        # The range is the sweep: one per variable.
        {"gm/ID": "5:25"},
        {"gm/ID": "", "V*": "100m:400m"},
        {"gm/ID": "", "VGS": "0:2"},
        {"L": "{L1}:{L2}"},
        {"VDS": "{VDS1}:{VDS3}"},
        {"VSB": "0:0.4"},
    ],
    ids=["gm_id", "vstar", "vgs", "length", "drain", "body"],
)
def test_plots_render_to_png(api, rows):
    lut = api.session.lut("nfet")

    fill = {
        "L1": f"{lut.L[1]:.4g}",
        "L2": f"{lut.L[2]:.4g}",
        "VDS1": f"{lut.VDS[1]:.4g}",
        "VDS3": f"{lut.VDS[3]:.4g}",
    }

    rows = {key: value.format(**fill) for key, value in rows.items()}

    result = api.plot({"charts": [_chart(lut, rows)]})

    import base64

    png = base64.b64decode(result["png"])

    assert png.startswith(b"\x89PNG")
    assert len(png) > 4000
    assert result["chart"]["panels"]


def test_plot_needs_exactly_one_range(api):
    lut = api.session.lut("nfet")

    with pytest.raises(ValueError, match="Nothing is swept"):
        api.plot({"charts": [_chart(lut, {"L": f"{lut.L[1]:.4g}"})]})

    with pytest.raises(ValueError, match="both ranges"):
        api.plot({"charts": [_chart(lut, {
            "L": f"{lut.L[1]:.4g}",
            "VDS": f"{lut.VDS[1]:.4g}:{lut.VDS[3]:.4g}",
            "VSB": "0:0.4",
        })]})

    with pytest.raises(ValueError, match="only one of them"):
        api.plot({"charts": [_chart(lut, {"gm/ID": "5:25", "VGS": "1"})]})


def test_plot_reads_spice_suffixes_and_refuses_a_bare_length(api):
    lut = api.session.lut("nfet")

    rows = {
        "gm/ID": "5:25",
        "L": f"{lut.L[1] * 1e6:.4g}u",
        "VDS": f"{lut.VDS[2] * 1e3:.4g}m",
    }

    assert api.plot({"charts": [_chart(lut, rows)]})["chart"]["panels"]

    # A length of "2" is two metres, which is never what was meant.
    with pytest.raises(ValueError, match="did you mean"):
        api.plot({"charts": [_chart(lut, {**rows, "L": "2"})]})


def test_plot_charts_carry_their_own_operating_point(api):
    """
    One chart sweeps V* while another sweeps the gate voltage -- the
    ADT layout, where Plot 2D reads VSTAR and the rest read VGS.
    """

    lut = api.session.lut("nfet")

    result = api.plot({
        "columns": "2",
        "charts": [
            _chart(lut, {"gm/ID": "", "VGS": "0:2", "L": f"{lut.L[1]:.4g}"},
                   quantities=["gm"]),
            _chart(lut, {"gm/ID": "", "V*": "100m:400m", "ID": "10u",
                         "L": f"{lut.L[1]:.4g}"},
                   quantities=["W"]),
        ],
    })

    first, second = result["chart"]["panels"]

    assert "GS" in first["xlabel"]
    assert "V<sup>*</sup>" in second["xlabel"]


def test_plot_holds_a_current_density_and_solves_the_gate(api):
    """
    ID and W together fix ID/W_eff, which pins the gate as gm/ID would.
    With L swept the gate is solved at every length; with VGS swept the
    length is solved instead, so L itself can be drawn on the y axis.
    """

    lut = api.session.lut("nfet")

    rows = {
        "gm/ID": "",
        "ID": "20u",
        "W": "3.5u",
        "VDS": f"{lut.VDS[2]:.4g}",
        "VSB": "0",
        "L": f"{lut.L[1]:.4g}:{lut.L[-2]:.4g}",
    }

    result = api.plot({"charts": [_chart(lut, rows, quantities=["VGS"])]})
    panel = result["chart"]["panels"][0]

    assert "L" in panel["xlabel"]
    assert "GS" in panel["ylabel"]

    gates = [v for v in panel["series"][0]["y"] if v is not None]
    assert len(gates) > 10

    inverse = api.plot({"charts": [_chart(
        lut,
        {**rows, "L": "", "VGS": f"{lut.VGS[10]:.4g}:{lut.VGS[-10]:.4g}"},
        quantities=["L"],
    )]})
    panel = inverse["chart"]["panels"][0]

    assert "GS" in panel["xlabel"]
    assert panel["ylabel"].startswith("L")

    # Three things fixing the gate is one too many.
    with pytest.raises(ValueError, match="too many"):
        api.plot({"charts": [_chart(lut, {**rows, "gm/ID": "10"})]})


def test_plot_sweeps_a_current_at_a_held_width(api):
    """
    ID at a held W is a current density at every point, so ID can be
    swept like a bias: the gate is solved along it, and ID itself is
    read back onto the axis with a prefix.
    """

    lut = api.session.lut("nfet")

    rows = {
        "gm/ID": "",
        "W": "3.5u",
        "ID": "100n:100u",
        "L": f"{lut.L[1]:.4g}",
        "VDS": f"{lut.VDS[2]:.4g}",
        "VSB": "0",
    }

    result = api.plot({"charts": [_chart(lut, rows, quantities=["VGS"])]})
    panel = result["chart"]["panels"][0]

    assert panel["xlabel"].startswith("I<sub>D</sub>")
    assert "GS" in panel["ylabel"]

    gates = [v for v in panel["series"][0]["y"] if v is not None]
    assert len(gates) > 10
    assert gates[-1] > gates[0]

    # A current alone is a density at the characterized width, so the
    # same sweep works with no W row at all.
    alone = api.plot({"charts": [_chart(lut, {**rows, "W": ""}, quantities=["VGS"])]})

    assert alone["chart"]["panels"][0]["xlabel"].startswith("I<sub>D</sub>")

    # A width alone says nothing about the gate.
    with pytest.raises(ValueError, match="needs ID held"):
        api.plot({"charts": [_chart(lut, {**rows, "ID": "", "W": "1u:10u"})]})


def test_plot_reports_the_characterized_device_as_ID(api):
    """
    "As characterised" is a device -- the one the deck simulated -- so
    ID and W are its current and width whenever nothing else is sized,
    and "id" is not offered a second time beside them.
    """

    lut = api.session.lut("nfet")

    result = api.plot({"charts": [_chart(
        lut, {"gm/ID": "5:25", "L": f"{lut.L[1]:.4g}"}, quantities=["ID", "W"],
    )]})

    panel = result["chart"]["panels"][0]
    labels = [s["label"] for s in panel["series"]]

    assert any("I<sub>D</sub>" in label for label in labels)

    # Not just labelled: the characterized device's current and width
    # are real numbers on every point, and the width is the deck's.
    for series in panel["series"]:
        values = [v for v in series["y"] if v is not None]
        assert values, series["label"]

    widths = [s for s in panel["series"] if s["label"] == "W"]
    assert widths and all(
        abs(v - lut.W * 1e6) < 1e-6 for v in widths[0]["y"] if v is not None
    )

    offered = api.state({})["devices"]["nfet"]["quantities"]

    assert "ID" in offered and "id" not in offered


def test_plot_puts_a_quantity_on_the_x_axis_from_a_row(api):
    """
    A row naming a quantity, with a range, is the x axis; the gate is
    what moves underneath it when nothing pins the gate.
    """

    lut = api.session.lut("nfet")

    result = api.plot({"charts": [_chart(
        lut,
        {"gm/ID": "", "L": f"{lut.L[1]:.4g}", "gm_gds": "1:1e6"},
        quantities=["ro"],
    )]})

    panel = result["chart"]["panels"][0]

    assert "g<sub>m</sub>/g<sub>ds</sub>" in panel["xlabel"]

    with pytest.raises(ValueError, match="can only be swept"):
        api.plot({"charts": [_chart(
            lut, {"gm/ID": "5:25", "L": f"{lut.L[1]:.4g}", "gm_gds": "300"},
        )]})


def test_plot_draws_an_expression(api):
    """
    "=gm/cgd" is the feed-forward zero, which no single quantity
    names. It must evaluate in SI, read names case-insensitively, and
    label itself with its own text.
    """

    lut = api.session.lut("nfet")

    # The synthetic model's cgd is exactly zero, so the feed-forward
    # zero gm/cgd is NaN everywhere on it; V* = 2*ID/gm and the
    # overdrive are finite on any model with a gm.
    result = api.plot({"charts": [
        _chart(lut, {"gm/ID": "5:25", "L": f"{lut.L[1]:.4g}"},
               quantities=["=2*id/gm", "=VGS - VTH"]),
    ]})

    panel = result["chart"]["panels"][0]
    labels = [series["label"] for series in panel["series"]]

    assert any("2*id/gm" in label for label in labels)
    assert any("VTH" in label for label in labels)

    for series in panel["series"]:
        assert any(value is not None for value in series["y"])

    with pytest.raises(ValueError, match="not a quantity"):
        api.plot({"charts": [
            _chart(lut, {"gm/ID": "5:25", "L": f"{lut.L[1]:.4g}"},
                   quantities=["=gm/nothing"]),
        ]})

    with pytest.raises(ValueError, match="not one of"):
        api.plot({"charts": [
            _chart(lut, {"gm/ID": "5:25", "L": f"{lut.L[1]:.4g}"},
                   quantities=["=__import__('os')"]),
        ]})


def test_corners_reports_an_envelope(api):
    lut = api.session.lut("nfet")

    result = api.corners(
        {
            "block": "current_mirror",
            "values": {
                "device": "nfet",
                "ID_in": 20.0,
                "gm_id": 10.0,
                "L": lut.L[1] * 1e6,
                "ratio": 2.0,
                "VDS_out": lut.VDS[2],
                "VSB": 0.0,
            },
        }
    )

    assert result["corners"] == ["typical"]
    assert result["sections"]
    assert result["failures"] == {}

    for sec in result["sections"]:
        for row in sec["rows"]:
            assert {"min", "max", "nominal", "spread"} <= set(row)


def test_missing_databases_give_a_useful_message(tmp_path):
    session = Session(tmp_path, VDD=3.3)

    with pytest.raises(ValueError, match="No database pairs found"):
        session.corners()


# ----------------------------------------------------------------------
# Over HTTP
# ----------------------------------------------------------------------

def test_page_is_served(server):
    with urllib.request.urlopen(server + "/", timeout=30) as response:
        page = response.read().decode()

    assert response.status == 200
    assert "<title>MOS LUT</title>" in page
    assert "Times New Roman" in page


def test_api_round_trip_over_http(server):
    status, body = post(server, "state")

    assert status == 200
    assert body["corners"] == ["typical"]


def test_library_errors_become_400_with_the_message(server):
    status, body = post(
        server,
        "operating_point",
        {"device": "nfet", "mode": "gm_id", "gm_id": 999.0,
         "L": 0.5, "VDS": 1.0},
    )

    assert status == 400
    assert "gm/ID" in body["error"]
    assert "traceback" not in body


def test_unknown_action_is_404(server):
    status, body = post(server, "definitely_not_an_action")

    assert status == 404
    assert "Unknown action" in body["error"]


def test_private_attributes_are_not_reachable(server):
    status, _ = post(server, "_to_si")

    assert status == 404


def test_non_callable_attributes_are_not_reachable(server):
    """A data attribute is not an action, and must not 500 with a trace."""

    status, body = post(server, "session")

    assert status == 404
    assert "traceback" not in body


def test_unknown_path_is_404(server):
    try:
        urllib.request.urlopen(server + "/secrets", timeout=30)
        assert False, "should have raised"
    except urllib.error.HTTPError as error:
        assert error.code == 404


# ----------------------------------------------------------------------
# Width annotation
# ----------------------------------------------------------------------

def test_tabulate_annotates_without_breaking_the_unit_lookup():
    rows = tabulate(
        {"id": 1.87e-6},
        annotate={"id": "at W = 2.800 um"},
    )

    assert rows[0]["key"] == "id"
    assert rows[0]["label"] == "I<sub>D</sub>"
    assert rows[0]["at"] == "at W = 2.800 um"

    # The value still formats from the base key.
    assert rows[0]["value"] == "1.87 µA"


def test_tabulate_accepts_the_list_form_for_repeated_keys():
    """A comparison needs the same symbol twice, once per device."""

    rows = tabulate(
        [
            ("W", 2.3e-5, "NFET, drawn"),
            ("W", 9.9e-5, "PFET, drawn"),
        ]
    )

    assert [row["label"] for row in rows] == ["W", "W"]
    assert [row["at"] for row in rows] == ["NFET, drawn", "PFET, drawn"]
    assert rows[0]["value"].endswith("µm")


def test_display_labels_are_symbols_with_subscripts():
    assert display_label("VGS") == "V<sub>GS</sub>"
    assert display_label("vth") == "V<sub>TH</sub>"
    assert display_label("cgg") == "C<sub>gg</sub>"
    assert display_label("qb") == "Q<sub>B</sub>"
    assert display_label("gm_id") == "g<sub>m</sub>/I<sub>D</sub>"
    assert display_label("W_eff") == "W<sub>eff</sub>"
    assert display_label("f_3db") == "f<sub>3dB</sub>"
    assert display_label("cgd_tot") == "C<sub>gd,total</sub>"
    assert display_label("vstar") == "V*"


def test_every_matrix_entry_and_charge_has_a_label():
    for row in "gdsb":
        for column in "gdsb":
            assert display_label(f"c{row}{column}") == (
                f"C<sub>{row}{column}</sub>"
            )

        assert display_label(f"q{row}") == f"Q<sub>{row.upper()}</sub>"


def test_unknown_keys_still_render_as_a_symbol():
    # The fallback splits on the first underscore. It does not know
    # that "gm" is itself a symbol, which is why the common keys are
    # listed explicitly rather than left to it.
    assert display_label("gm_future") == "gm<sub>future</sub>"
    assert display_label("some_new_thing") == "some<sub>new,thing</sub>"
    assert display_label("solo") == "solo"


def test_every_key_a_block_returns_has_a_label(api):
    """
    A result key with no entry falls back to underscore splitting,
    which is fine, but a key that renders as a bare identifier is not.
    """

    lut = api.session.lut("nfet")

    result = api.block(
        {
            "block": "ota_5t",
            "values": {
                "input_device": "nfet", "ID_tail": 20.0, "CL": 2.0,
                "gm_id_in": 15.0, "L_in": lut.L[1] * 1e6,
                "gm_id_load": 10.0, "L_load": lut.L[1] * 1e6,
                "gm_id_tail": 10.0, "L_tail": lut.L[2] * 1e6,
                "V_tail": 0.30,
            },
        }
    )

    for row in flatten(result).values():
        assert row["label"], row["key"]

        # No label is a bare snake_case identifier: an underscore
        # surviving into the label means the key fell through
        # unhandled.
        assert "_" not in row["label"], row["key"]


def test_size_reports_everything_at_the_sized_width(api):
    """
    A sizing result is about one device. Quantities inherited at the
    characterization width are scaled here rather than reported raw:
    a drain current of 1.87 uA beside a request for 100 uA is not
    information.
    """

    lut = api.session.lut("nfet")

    ID = 100e-6

    result = api.size(
        {
            "device": "nfet",
            "ID": ID * 1e6,
            "gm_id": 12.0,
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
        }
    )

    rows = flatten(result)

    # The lower-case id is gone entirely; there is one current, and it
    # is the one that was asked for.
    assert "id" not in rows
    assert rows["ID"]["raw"] == pytest.approx(ID, rel=1e-9)

    sized = api.session.lut("nfet").size(
        ID=ID,
        gm_id=12.0,
        L=lut.L[1],
        VDS=lut.VDS[2],
    )

    ratio = sized["W_eff"] / lut.W_eff

    # Capacitance and charge are scaled by the width ratio.
    assert rows["qg"]["raw"] == pytest.approx(
        sized["qg"] * ratio,
        rel=1e-9,
    )

    # Nothing is annotated any more, because nothing is at the wrong
    # width.
    assert not any(row["at"].startswith("at W") for row in rows.values())


def test_size_groups_and_folds_the_bulk(api):
    lut = api.session.lut("nfet")

    result = api.size(
        {
            "device": "nfet",
            "ID": 100.0,
            "gm_id": 12.0,
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
        }
    )

    names = titles(result)

    assert names[:3] == ["Geometry", "Bias", "Operating point"]
    assert "Design ratios" in names
    assert "Capacitance" in names

    folded = {
        sec["title"] for sec in result["sections"] if sec["collapsed"]
    }

    # The 16-entry matrix and the charges are reference material, not
    # a sizing readout.
    assert "Intrinsic charge matrix" in folded
    assert "Terminal charges" in folded

    # The sections a designer reads are open.
    for sec in result["sections"]:
        if sec["title"] in ("Geometry", "Operating point", "Capacitance"):
            assert not sec["collapsed"]


def test_size_capacitance_section_is_physical(api):
    """The headline capacitances include overlap, not just intrinsic."""

    lut = api.session.lut("nfet")

    result = api.size(
        {
            "device": "nfet",
            "ID": 100.0,
            "gm_id": 12.0,
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
        }
    )

    by_section = {sec["title"]: sec for sec in result["sections"]}

    physical = {
        row["key"]: row["raw"]
        for row in by_section["Capacitance"]["rows"]
    }

    intrinsic = {
        row["key"]: row["raw"]
        for row in by_section["Intrinsic charge matrix"]["rows"]
    }

    # In saturation the intrinsic gate-drain term is negligible while
    # the physical one is not.
    assert physical["cgd"] > 10.0 * abs(intrinsic["cgd"])


def test_size_note_states_the_scaling_that_was_applied(api):
    lut = api.session.lut("nfet")

    result = api.size(
        {
            "device": "nfet",
            "ID": 100.0,
            "gm_id": 12.0,
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
        }
    )

    note = result["note"]

    assert "at the sized width" in note
    assert f"{lut.W * 1e6:.3f} um" in note


def test_operating_point_folds_the_absolute_values(api):
    """
    No width has been chosen, so the ratios and densities are the
    answer and the absolute values are reference material.
    """

    lut = api.session.lut("nfet")

    result = api.operating_point(
        {
            "device": "nfet",
            "mode": "gm_id",
            "gm_id": 12.0,
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
        }
    )

    open_sections = [
        sec["title"] for sec in result["sections"] if not sec["collapsed"]
    ]

    assert "Design ratios" in open_sections
    assert "Per-width densities" in open_sections

    absolute = [
        sec for sec in result["sections"] if sec["collapsed"]
    ]

    assert len(absolute) == 1
    assert f"{lut.W * 1e6:.3f} um" in absolute[0]["title"]

    # The absolute current lives there, not in an open section.
    assert {"id", "gm", "cgg"} <= {
        row["key"] for row in absolute[0]["rows"]
    }


def test_small_voltages_get_a_prefix_not_four_decimals():
    """
    A 2.2 mV offset rendered as "0.0022 V" is technically right and
    practically useless.
    """

    assert format_value("sigma_offset", 0.0021757) == "2.176 mV"
    assert format_value("sigma_vth_in", 0.00178) == "1.78 mV"

    # Bias voltages stay in volts, where four decimals is right.
    assert format_value("VGS", 0.7377) == "0.7377 V"
    assert format_value("V_out_dc", 2.3598) == "2.3598 V"


def test_page_has_no_javascript_style_css_escapes():
    """
    CSS escapes are \\25B8; the \\u25B8 form is JavaScript's. CSS reads
    the \\u as a literal "u", so the hex digits render as text.
    """

    from moslut.ui_page import PAGE

    style = PAGE[PAGE.index("<style>"):PAGE.index("</style>")]

    assert "\\u" not in style

    # The disclosure markers are literal characters, so there is
    # nothing to escape wrongly.
    assert 'content: "▸";' in style
    assert 'content: "▾";' in style


# ----------------------------------------------------------------------
# Grouping
# ----------------------------------------------------------------------

def test_classify_orders_groups_and_keeps_everything():
    from moslut.ui import classify

    keys = ["power", "Av", "GBW", "W_in", "V_out_dc", "not_a_real_key"]

    groups = classify(keys)

    titles = [title for title, _, _ in groups]

    # Gain first, then frequency, then where it sits, then what it costs.
    assert titles.index("Gain") < titles.index("Frequency")
    assert titles.index("Frequency") < titles.index("Bias")

    # Nothing is lost: the unrecognised key lands in a folded catch-all.
    assert ("Other", ["not_a_real_key"], True) in groups

    placed = [key for _, members, _ in groups for key in members]
    assert sorted(placed) == sorted(keys)


@pytest.mark.parametrize("name", BLOCK_ORDER)
def test_no_block_quantity_falls_into_the_catch_all(api, name):
    """
    Every quantity a block reports has a home. A key in "Other" means
    the grouping table needs extending, not that the reader should
    hunt for it.
    """

    lut = api.session.lut("nfet")

    values = {f["name"]: f["default"] for f in BLOCK_FORMS[name]}

    for key in list(values):
        if key.startswith("L") and isinstance(values[key], (int, float)):
            values[key] = lut.L[1] * 1e6

    result = api.block({"block": name, "values": values})

    assert "Other" not in titles(result)


def test_corner_envelope_is_grouped_like_a_block(api):
    lut = api.session.lut("nfet")

    result = api.corners(
        {
            "block": "ota_5t",
            "values": {
                "input_device": "nfet", "ID_tail": 20.0, "CL": 2.0,
                "gm_id_in": 15.0, "L_in": lut.L[1] * 1e6,
                "gm_id_load": 10.0, "L_load": lut.L[1] * 1e6,
                "gm_id_tail": 10.0, "L_tail": lut.L[2] * 1e6,
                "V_tail": 0.30,
            },
        }
    )

    names = [sec["title"] for sec in result["sections"]]

    assert "Gain" in names
    assert "Other" not in names


def test_compare_quantities_are_grouped(api):
    lut = api.session.lut("nfet")

    result = api.compare(
        {
            "gm_id": 10.0,
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
            "ID": 50.0,
        }
    )

    names = [sec["title"] for sec in result["groups"]]

    assert "Per-width densities" in names
    assert "Other" not in names

    # The flat list is still there for anything that wants it.
    assert len(result["rows"]) == sum(
        len(sec["rows"]) for sec in result["groups"]
    )


def test_area_uses_a_squared_sign():
    assert format_value("area", 1.1e-10) == "110.000 µm²"
    assert "um2" not in format_value("area", 1.1e-10)


# ----------------------------------------------------------------------
# Saying what a number refers to
# ----------------------------------------------------------------------

def test_folded_sizing_sections_state_their_width(api):
    """
    The folds sit far below the note at the top of the tab. Each one
    repeats the width so a reader who scrolls straight to the charge
    matrix is not left guessing.
    """

    lut = api.session.lut("nfet")

    result = api.size(
        {
            "device": "nfet",
            "ID": 100.0,
            "gm_id": 12.0,
            "L": lut.L[1] * 1e6,
            "VDS": lut.VDS[2],
        }
    )

    folded = [sec for sec in result["sections"] if sec["collapsed"]]

    assert folded

    for sec in folded:
        assert sec["note"], sec["title"]
        assert "sized width" in sec["note"]


def test_blocks_name_their_matched_pairs(api):
    """
    A five-transistor OTA that lists M1, M3 and M5 must say that M2
    and M4 are their matched partners.
    """

    lut = api.session.lut("nfet")

    result = api.block(
        {
            "block": "ota_5t",
            "values": {
                "input_device": "nfet", "ID_tail": 20.0, "CL": 2.0,
                "gm_id_in": 15.0, "L_in": lut.L[1] * 1e6,
                "gm_id_load": 10.0, "L_load": lut.L[1] * 1e6,
                "gm_id_tail": 10.0, "L_tail": lut.L[2] * 1e6,
                "V_tail": 0.30,
            },
        }
    )

    labels = result["device_labels"]

    assert labels["M1"]["instances"] == "M1, M2"
    assert labels["M3"]["instances"] == "M3, M4"
    assert labels["M5"]["instances"] == "M5"

    assert labels["M1"]["count"] == 2
    assert labels["M5"]["count"] == 1

    for meta in labels.values():
        assert meta["role"]


@pytest.mark.parametrize("name", BLOCK_ORDER)
def test_every_sized_device_has_a_role(api, name):
    lut = api.session.lut("nfet")

    values = {f["name"]: f["default"] for f in BLOCK_FORMS[name]}

    for key in list(values):
        if key.startswith("L") and isinstance(values[key], (int, float)):
            values[key] = lut.L[1] * 1e6

    result = api.block({"block": name, "values": values})

    assert set(result["device_labels"]) == set(result["devices"])

    for meta in result["device_labels"].values():
        assert meta["role"]
        assert meta["instances"]


def test_prose_symbols_are_typeset_but_identifiers_are_not():
    from moslut.ui import typeset

    assert typeset("f_3dB = 1 / (2π · R_out · C_out)") == (
        "f<sub>3dB</sub> = 1 / (2π · R<sub>out</sub> · C<sub>out</sub>)"
    )

    assert typeset("pass VSB_in=0") == "pass VSB<sub>in</sub>=0"

    # Python identifiers contain underscores too and must survive.
    for text in (
        "use moslut.design.scale_to_width()",
        "pass use_valid=True",
        "see sigma_id_rel",
        "run scripts/run_corners.sh",
    ):
        assert typeset(text) == text


def test_block_prose_reaches_the_page_typeset(api):
    lut = api.session.lut("nfet")

    result = api.block(
        {
            "block": "ota_5t",
            "values": {
                "input_device": "nfet", "ID_tail": 20.0, "CL": 2.0,
                "gm_id_in": 15.0, "L_in": lut.L[1] * 1e6,
                "gm_id_load": 10.0, "L_load": lut.L[1] * 1e6,
                "gm_id_tail": 10.0, "L_tail": lut.L[2] * 1e6,
                "V_tail": 0.30,
            },
        }
    )

    joined = " ".join(result["assumptions"])

    # The single-pole assumption is an equation, set as one.
    assert "f<sub>3dB</sub>" in joined
    assert "2π" in joined

    # And no assumption still reads as source code.
    assert "2*pi" not in joined
    assert "sqrt(" not in joined


# ----------------------------------------------------------------------
# The characterised-width note
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "quantity, depends",
    [
        ("gm", True),
        ("ro", True),
        ("cgd", True),
        ("ID", True),
        ("W", True),
        ("gm_gds", False),
        ("vstar", False),
        ("cgg_w", False),
        ("ft_est", False),
        # gm/cgd has no width in it although both halves do.
        ("=gm/cgd", False),
        ("=gm*cgd", True),
        ("=gm - gds", True),
        ("=VGS - vth", False),
        ("=2*ID/gm", False),
        ("=sqrt(gm*gds)", True),
    ],
)
def test_width_dependence_of_quantities_and_expressions(quantity, depends):
    from moslut.ui import _depends_on_width

    assert _depends_on_width(quantity) is depends


def test_unsized_chart_names_the_width_dependent_traces(api):
    lut = api.session.lut("nfet")

    result = api.plot({
        "charts": [
            _chart(lut, {"gm/ID": "5:25"}, quantities=("gm", "vstar")),
        ],
    })

    (panel,) = result["chart"]["panels"]

    # gm is at the characterised width and scales with it; V* has no
    # width in it and is not mentioned.
    assert "g<sub>m</sub>" in panel["note"]
    assert "∝ W" in panel["note"]
    assert f"{lut.W * 1e6:.3g}" in panel["note"]
    assert "V<sup>*</sup>" not in panel["note"]
    assert result["notes"] == [panel["note"]]


def test_width_independent_chart_carries_no_note(api):
    lut = api.session.lut("nfet")

    result = api.plot({
        "charts": [_chart(lut, {"gm/ID": "5:25"}, quantities=("gm_gds",))],
    })

    assert result["chart"]["panels"][0]["note"] is None
    assert result["notes"] == []


@pytest.mark.parametrize(
    "rows",
    [
        {"gm/ID": "5:25", "W": "10u"},
        {"gm/ID": "5:25", "ID": "100u"},
        {"gm/ID": "10", "ID": "100u", "W": "10u", "L": ""},
    ],
    ids=["width held", "current held", "density"],
)
def test_sized_chart_carries_no_note(api, rows):
    lut = api.session.lut("nfet")

    chart = _chart(lut, rows, quantities=("gm",))

    if "L" in rows and not rows["L"]:
        chart["rows"].append({"var": "VGS", "value": f"0.5:{lut.VGS[-1]:.3g}"})
        chart["rows"] = [r for r in chart["rows"] if r["var"] != "gm/ID"]

    result = api.plot({"charts": [chart]})

    assert result["chart"]["panels"][0]["note"] is None


def test_note_lands_on_its_own_panel_in_a_stack(api):
    lut = api.session.lut("nfet")

    result = api.plot({
        "charts": [
            _chart(lut, {"gm/ID": "5:25"}, quantities=("gm_gds",)),
            _chart(lut, {"gm/ID": "5:25"}, quantities=("ro",)),
        ],
    })

    first, second = result["chart"]["panels"]

    assert first["note"] is None
    assert "r<sub>o</sub>" in second["note"]
    assert "∝ 1/W" in second["note"]


def test_both_devices_note_states_each_width_once(api):
    lut = api.session.lut("nfet")

    chart = _chart(lut, {"gm/ID": "5:25"}, quantities=("gm",))
    chart["device"] = "both"

    (panel,) = api.plot({"charts": [chart]})["chart"]["panels"]

    assert panel["note"].count("W =") == 1


def test_length_sweep_draws_no_grid_markers(api):
    lut = api.session.lut("nfet")

    result = api.plot({
        "charts": [
            _chart(
                lut,
                {"gm/ID": "10", "L": f"{lut.L[0]:.4g}:{lut.L[-1]:.4g}"},
                quantities=("gm_gds",),
            ),
        ],
    })

    kinds = {s["kind"] for s in result["chart"]["panels"][0]["series"]}

    assert kinds == {"line"}
