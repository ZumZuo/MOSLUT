"""
The browser interface, exercised through its JSON API.

These run against the synthetic databases, so they need no simulation
data and no network.
"""

import errno
import http.client
import json
import math
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

import numpy as np
import pytest

from conftest import PELGROM, write_lut

from moslut import scales, ui
from moslut.ui import (
    BLOCK_FORMS,
    BLOCK_ORDER,
    MAX_REQUEST_BYTES,
    Api,
    Handler,
    Session,
    _to_si,
    display_label,
    format_value,
    main,
    tabulate,
)
from moslut.ui_page import PAGE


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
            constants=PELGROM[device],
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
        # The error holds the response open until it is closed.
        with error:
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
    assert format_value("PM_est", 85.5) == "85.5°"
    assert format_value("mirror_error", 0.0612) == "6.120 %"


def test_normalised_quantities_get_readable_units():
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


def test_widths_take_four_figures_as_everything_else():
    # The user, 2026-12-09, chose four significant figures for the widths
    # as well, where the drawn and effective widths of a wide device may
    # then read the same.
    assert format_value("W", 1.48687e-4) == "148.7 µm"
    assert format_value("W_eff", 8.78318e-6) == "8.783 µm"
    assert format_value("W_offset", 2e-8) == "20 nm"


def test_lengths_and_widths_are_never_in_mm():
    # The user, 2026-12-09: "keep widths in µm, never mm", so a very wide
    # device reads in whole µm rather than in exponent form, on a result
    # and on a chart's axis.
    from moslut import plotting

    assert format_value("W", 669.17e-6) == "669.2 µm"
    assert format_value("W", 12.85e-3) == "12850 µm"
    assert format_value("L", 280e-9) == "280 nm"
    assert plotting._si_prefix("W", [1e-6, 2e-3])[1] == "\\mu "


def test_a_value_takes_the_larger_prefix_from_three_tenths_of_it():
    """
    Every result steps up to the larger prefix at 0.3 of it, so 300 fF
    is 0.3 pF and 948.2 nm is 0.9482 µm, while 299 fF and 280 nm keep
    the smaller one, and a table never has 948.2 nm beside 8.803 µm.
    """

    assert format_value("cgg_tot", 300e-15) == "0.3 pF"
    assert format_value("cgg_tot", 299e-15) == "299 fF"
    assert format_value("L", 948.2e-9) == "0.9482 µm"
    assert format_value("L", 280e-9) == "280 nm"
    assert format_value("C_out", 2.0284e-12) == "2.028 pF"
    assert format_value("G_out", 604.8e-9) == "0.6048 µS"
    assert format_value("ID", 1e-4) == "100 µA"


def test_very_small_capacitances_still_get_a_prefix():
    # The intrinsic Cgd in saturation lands below femtofarads.
    assert format_value("cgd", -1.508e-19) == "-150.8 zF"


def test_format_value_handles_labelled_keys():
    """Headline tables use keys like 'W (drawn)'."""

    assert format_value("W (drawn)", 1.48687e-4) == "148.7 µm"
    assert format_value("cgg (sized)", 3.3e-13) == "0.33 pF"

    # The comparison summary labels this way so the unit still resolves.
    assert format_value("W (nfet, drawn)", 2.3161e-5) == "23.16 µm"
    assert format_value("gm (shared)", 5e-4) == "0.5 mS"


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


@pytest.mark.parametrize("name", BLOCK_ORDER)
def test_every_block_runs_from_its_own_defaults(api, name):
    lut = api.session.lut("nfet")

    values = {}

    for field in api.session.describe()["block_forms"][name]:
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

    # The page calls them the tables, and starts each sentence with a
    # capital unless it starts with a symbol (v<sub>n,in</sub>, say).
    for text in result["warnings"] + result["assumptions"]:
        assert "LUT" not in text
        assert not text[0].islower() or "<sub>" in text.split()[0]

    # Grouping must not drop a quantity: the catch-all is folded, not
    # discarded, and nothing reaches the page unlabelled.
    for sec in result["sections"]:
        assert sec["rows"]

        for row in sec["rows"]:
            assert row["label"]
            assert "_" not in re.sub(r"\$[^$]*\$", "", row["label"])


def test_unknown_block_is_rejected(api):
    with pytest.raises(ValueError, match="Unknown block"):
        api.block({"block": "flux_capacitor", "values": {}})


def test_a_form_marks_the_fields_its_block_cannot_do_without(api):
    """
    A field the block has no default for is marked required, so the
    page refuses it blank, and a block field's unit is given as the page
    writes it.
    """

    forms = api.session.describe()["block_forms"]
    fields = {field["name"]: field for field in forms["current_mirror"]}

    assert fields["ID_in"]["required"] is True
    assert fields["VDS_out"]["required"] is False
    assert fields["ID_in"]["unit_label"] == "µA"
    assert fields["L"]["unit_label"] == "µm"


@pytest.mark.parametrize("action", ["block", "corners"])
def test_a_blank_field_a_block_needs_is_refused_by_its_name(api, action):
    """
    A blank is refused in the words of the form rather than left to the
    block, which would fail on a missing keyword, and the refusal names
    the field, which the page puts the message under.
    """

    values = {
        field["name"]: field["default"]
        for field in api.session.describe()["block_forms"]["differential_pair"]
    }

    with pytest.raises(ValueError, match=(
        r"^Tail current needs a value, a number in µA\.$"
    )) as caught:
        getattr(api, action)({
            "block": "differential_pair", "values": {**values, "ID_tail": ""},
        })

    assert caught.value.field == "ID_tail"

    # A unit of the wrong kind names the field, as a value out of range
    # does, and the error carries the field it belongs to.
    with pytest.raises(ValueError, match=(
        r"^Tail current is a current, so its unit is A, not V\.$"
    )) as caught:
        api.block({
            "block": "differential_pair", "values": {**values, "ID_tail": "40mV"},
        })

    assert caught.value.field == "ID_tail"

    with pytest.raises(ValueError, match=(
        r"^Inversion: V\* is a voltage, so its unit is V, not A\.$"
    )) as caught:
        api.block({
            "block": "differential_pair",
            "values": {**values, "gm_id": "150mA", "gm_id_by": "V*"},
        })

    assert caught.value.field == "gm_id"


def test_a_block_field_takes_a_prefix_or_its_unit_in_si_units(api):
    """
    A plain number in a block field is in the field's own unit, and one
    with a prefix or the SI unit is in SI units, so all of these are
    40 µA, 2 µm and 1 pF.
    """

    fields = BLOCK_FORMS["ota_5t"]

    for typed in ("40", "40u", "40uA", "0.04mA", "40e-6A", 40.0):
        values = _to_si(fields, {"ID_tail": typed})
        assert values["ID_tail"] == pytest.approx(40e-6)

    for typed in ("2", "2u", "2um", "2000n"):
        assert _to_si(fields, {"L_in": typed})["L_in"] == pytest.approx(2e-6)

    for typed in ("1", "1p", "1pF", "1000f", "1000fF"):
        assert _to_si(fields, {"CL": typed})["CL"] == pytest.approx(1e-12)

    # The mirror's ratio has no unit, and V is volts either way.
    mirror = BLOCK_FORMS["current_mirror"]
    assert _to_si(mirror, {"ratio": "2"})["ratio"] == 2.0
    assert _to_si(mirror, {"VDS_out": "360mV"})["VDS_out"] == pytest.approx(0.36)

    with pytest.raises(ValueError, match=r"^Mirror ratio is a ratio, so it takes no unit, not A\.$"):
        _to_si(mirror, {"ratio": "2A"})

    with pytest.raises(ValueError, match=r"^'40x' is not a number"):
        _to_si(fields, {"ID_tail": "40x"})

    # A length outside the tables is quoted as it was typed.
    with pytest.raises(ValueError, match=r"^Input length = 2mm is outside the lengths"):
        _to_si(fields, {"L_in": "2mm"}, api.session.kit())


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

    # Nothing swept is not an error any more: it is a set of values.
    assert "values" in api.plot(
        {"charts": [_chart(lut, {"gm/ID": "10", "L": f"{lut.L[1]:.4g}"})]}
    )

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

    # A length of "1" is a metre, which is never what was meant, and
    # the same digits in micrometres are inside the table.
    with pytest.raises(
        ValueError, match=re.escape("Did you mean 1u (1 µm)?"),
    ):
        api.plot({"charts": [_chart(lut, {**rows, "L": "1"})]})

    # Two metres are as far out, but 2 um is past the table's longest
    # length, so the message says what the table holds instead.
    with pytest.raises(ValueError) as caught:
        api.plot({"charts": [_chart(lut, {**rows, "L": "2"})]})

    assert "Did you mean" not in str(caught.value)
    assert str(caught.value).endswith(
        "which puts it outside the lengths the table holds, "
        f"{lut.L[0] * 1e9:.3g}n to {math.floor(lut.L[-1] * 1e8) / 100:.3g}u."
    )


def test_plot_charts_carry_their_own_operating_point(api):
    """
    One chart sweeps V* while another sweeps the gate voltage, each
    from its own rows.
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
    assert "V^*" in second["xlabel"]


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
    assert panel["ylabel"].startswith("$L$")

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

    assert panel["xlabel"].startswith("$I_D$")
    assert "GS" in panel["ylabel"]

    gates = [v for v in panel["series"][0]["y"] if v is not None]
    assert len(gates) > 10
    assert gates[-1] > gates[0]

    # A current alone is a density at the characterised width, so the
    # same sweep works with no W row at all.
    alone = api.plot({"charts": [_chart(lut, {**rows, "W": ""}, quantities=["VGS"])]})

    assert alone["chart"]["panels"][0]["xlabel"].startswith("$I_D$")

    # A width alone says nothing about the gate.
    with pytest.raises(ValueError, match="needs ID held"):
        api.plot({"charts": [_chart(lut, {**rows, "ID": "", "W": "1u:10u"})]})


def test_plot_sweeps_a_width_at_a_held_current(api):
    """
    W swept with ID held is the device of that current at each width,
    so W is read back onto the axis as swept and ID stays where it is
    held, where the characterised device would report its own width and
    a current that falls as W grows.
    """

    lut = api.session.lut("nfet")

    rows = {
        "gm/ID": "",
        "ID": "10u",
        "W": "1u:100u",
        "L": f"{lut.L[1]:.4g}",
        "VDS": f"{lut.VDS[2]:.4g}",
        "VSB": "0",
    }

    result = api.plot({"charts": [_chart(lut, rows, quantities=["ID"])]})
    panel = result["chart"]["panels"][0]
    current = panel["series"][0]
    widths = [x for x in current["x"] if x is not None]

    assert panel["xlabel"].startswith("$W$")
    assert len(widths) > 10
    assert widths[0] < 2 and widths[-1] > 50
    assert all(
        abs(y - 10) < 1e-6 for y in current["y"] if y is not None
    )


def test_plot_reports_the_characterised_device_as_ID(api):
    """
    "As characterised" is a device (the one the deck simulated), so
    ID and W are its current and width whenever nothing else is sized,
    and "id" is not offered a second time beside them.
    """

    lut = api.session.lut("nfet")

    result = api.plot({"charts": [_chart(
        lut, {"gm/ID": "5:25", "L": f"{lut.L[1]:.4g}"}, quantities=["ID", "W"],
    )]})

    panel = result["chart"]["panels"][0]
    labels = [s["label"] for s in panel["series"]]

    assert any("$I_D$" in label for label in labels)

    # Not just labelled: the characterised device's current and width
    # are real numbers on every point, and the width is the deck's.
    for series in panel["series"]:
        values = [v for v in series["y"] if v is not None]
        assert values, series["label"]

    widths = [s for s in panel["series"] if s["label"] == "$W$"]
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

    assert "$g_m/g_{ds}$" in panel["xlabel"]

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
    # zero gm/cgd is NaN everywhere on it, while V* = 2*ID/gm and the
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

    with pytest.raises(ValueError, match="No pair of tables found") as caught:
        session.corners()

    message = str(caught.value)

    assert "moslut characterise" in message
    assert "docs/ngspice.md" in message
    assert "--demo" in message
    assert "gf180" not in message and "run_corners" not in message


# ----------------------------------------------------------------------
# Over HTTP
# ----------------------------------------------------------------------

def test_page_is_served(server):
    with urllib.request.urlopen(server + "/", timeout=30) as response:
        page = response.read().decode()

    assert response.status == 200
    assert "<title>MOSLUT</title>" in page
    assert "Times New Roman" in page


def test_api_round_trip_over_http(server):
    status, body = post(server, "state")

    assert status == 200
    assert body["corners"] == ["typical"]


def test_library_errors_become_400_with_the_message(server):
    status, body = post(
        server,
        "calculate",
        {"device": "nfet", "rows": [
            {"var": "gm/ID", "value": "999"}, {"var": "L", "value": "0.5u"},
            {"var": "VDS", "value": "1"}, {"var": "VSB", "value": "0"},
        ]},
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
        raise AssertionError("should have raised")
    except urllib.error.HTTPError as error:
        with error:
            assert error.code == 404


def raw_request(base, method, path, headers, body=None):
    """
    One request with exactly the headers given, which urllib will not
    send: it fills in Host and Content-Length itself.
    """

    address = urlsplit(base)

    connection = http.client.HTTPConnection(
        address.hostname, address.port, timeout=30
    )

    try:
        connection.putrequest(
            method, path, skip_host=True, skip_accept_encoding=True
        )

        for name, value in headers.items():
            connection.putheader(name, value)

        connection.endheaders(body)

        response = connection.getresponse()

        return response.status, response.read().decode()

    finally:
        connection.close()


def own_host(base):
    return urlsplit(base).netloc


@pytest.mark.parametrize(
    "host",
    ["evil.example", "evil.example:8765", "127.0.0.1.evil.example",
     "evil.localhost", "[::1", ""],
)
def test_requests_addressed_to_another_name_are_refused(server, host):
    """
    The name in Host is the one the browser looked up. A page that
    points its own name at 127.0.0.1 gets here, but not under ours.
    """

    status, body = raw_request(server, "GET", "/", {"Host": host})

    assert status == 403
    assert "MOSLUT" not in body

    status, body = raw_request(
        server,
        "POST",
        "/api/state",
        {"Host": host, "Content-Length": "0"},
    )

    assert status == 403
    assert "corners" not in body
    assert "127.0.0.1 or localhost" in json.loads(body)["error"]


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "http://evil.example:8765", "null",
     "http://127.0.0.1.evil.example"],
)
def test_requests_from_another_site_are_refused(server, origin):
    """A page elsewhere can aim a request here, but not hide its Origin."""

    status, body = raw_request(
        server,
        "POST",
        "/api/state",
        {
            "Host": own_host(server),
            "Origin": origin,
            "Content-Length": "0",
        },
    )

    assert status == 403
    assert "corners" not in body


@pytest.mark.parametrize("name", ["127.0.0.1", "localhost", "LOCALHOST"])
def test_requests_from_this_machine_are_answered(server, name):
    port = urlsplit(server).port

    status, body = raw_request(
        server,
        "POST",
        "/api/state",
        {
            "Host": f"{name}:{port}",
            "Origin": f"http://{name}:{port}",
            "Content-Length": "0",
        },
    )

    assert status == 200
    assert json.loads(body)["corners"] == ["typical"]

    # A client that is not a browser sends neither header, and is
    # already on this machine to have connected at all.
    status, _ = raw_request(
        server, "POST", "/api/state", {"Content-Length": "0"}
    )

    assert status == 200


def test_internal_errors_keep_the_traceback_in_the_terminal(
    server, api, capsys
):
    def broken(payload):
        return 1 / 0

    api.broken = broken

    status, body = post(server, "broken")

    assert status == 500
    assert set(body) == {"error"}
    assert "ZeroDivisionError" in body["error"]
    assert "terminal" in body["error"]
    assert "Traceback" not in body["error"]
    assert "test_ui.py" not in body["error"]

    printed = capsys.readouterr().err

    assert "'broken' failed" in printed
    assert "Traceback (most recent call last)" in printed
    assert "ZeroDivisionError" in printed


@pytest.mark.parametrize("length", ["-1", "many"])
def test_content_length_that_is_not_a_size_is_refused(server, length):
    status, body = raw_request(
        server,
        "POST",
        "/api/state",
        {"Host": own_host(server), "Content-Length": length},
    )

    assert status == 400
    assert "Content-Length" in json.loads(body)["error"]


def test_oversized_request_is_refused_before_it_is_read(server):
    # Nothing follows the headers: were the server to wait for the body
    # it was promised, this would time out rather than answer.
    status, body = raw_request(
        server,
        "POST",
        "/api/state",
        {
            "Host": own_host(server),
            "Content-Length": str(MAX_REQUEST_BYTES + 1),
        },
    )

    assert status == 413
    assert "larger than" in json.loads(body)["error"]


@pytest.mark.parametrize("body", ["[1, 2]", '"state"', "3"])
def test_request_body_must_be_an_object(server, body):
    status, answer = raw_request(
        server,
        "POST",
        "/api/state",
        {"Host": own_host(server), "Content-Length": str(len(body))},
        body.encode(),
    )

    assert status == 400
    assert "JSON object" in json.loads(answer)["error"]


def test_port_already_in_use_is_explained(server, ui_data, capsys):
    port = urlsplit(server).port

    code = main(
        ["--port", str(port), "--data", str(ui_data), "--no-browser"]
    )

    assert code == 1

    captured = capsys.readouterr()

    assert f"Port {port} is already in use" in captured.err
    assert f"--port {port + 1}" in captured.err
    assert "Traceback" not in captured.err


def test_the_port_is_asked_for_alone_on_windows(monkeypatch):
    # On Windows SO_REUSEADDR lets a socket bind a port that another one
    # is listening on, so the interface started on a port in use, and the
    # test above waited on it for ever. Linux has no SO_EXCLUSIVEADDRUSE,
    # so we stand another option in for it, which we can read back.
    from moslut import ui

    monkeypatch.setattr(ui, "os", types.SimpleNamespace(name="nt"))
    monkeypatch.setattr(
        ui.socket, "SO_EXCLUSIVEADDRUSE", socket.SO_KEEPALIVE, raising=False
    )

    server = ui._listen(0)

    try:
        options = server.socket.getsockopt

        assert not options(socket.SOL_SOCKET, socket.SO_REUSEADDR)
        assert options(socket.SOL_SOCKET, socket.SO_KEEPALIVE)

    finally:
        server.server_close()


@pytest.mark.parametrize("system, explained", [("nt", True), ("posix", False)])
def test_a_port_that_windows_refuses_is_explained_there(
    ui_data, monkeypatch, capsys, system, explained
):
    # Windows refuses a port that it keeps for its own use with EACCES,
    # while elsewhere EACCES means a port that only root may take, which
    # is not one in use.
    from moslut import ui

    def refused(port):
        raise PermissionError(errno.EACCES, "forbidden")

    monkeypatch.setattr(ui, "os", types.SimpleNamespace(name=system))
    monkeypatch.setattr(ui, "_listen", refused)
    arguments = ["--port", "8765", "--data", str(ui_data), "--no-browser"]

    if not explained:
        with pytest.raises(PermissionError):
            main(arguments)

        return

    assert main(arguments) == 1
    assert "Port 8765 is already in use" in capsys.readouterr().err


def test_address_is_printed_at_once_when_the_output_is_piped(tmp_path):
    """
    Python buffers output that is not going to a terminal, so the
    start-up lines of `moslut-ui > log &` stayed in the buffer for as
    long as the server ran, and were lost when it was killed.
    """

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    process = subprocess.Popen(
        [
            sys.executable, "-m", "moslut.ui",
            "--no-browser",
            "--port", str(port),
            "--data", str(tmp_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    lines = queue.Queue()

    def read():
        for line in process.stdout:
            lines.put(line)

    threading.Thread(target=read, daemon=True).start()

    printed = []
    deadline = time.monotonic() + 60.0

    try:
        while not any("Ctrl+C" in line for line in printed):
            remaining = deadline - time.monotonic()

            assert remaining > 0.0, (
                f"no start-up lines within a minute; got {printed}"
            )

            try:
                printed.append(lines.get(timeout=remaining))

            except queue.Empty:
                pass

    finally:
        process.terminate()
        process.wait(timeout=10.0)
        process.stdout.close()

    printed = "".join(printed)

    assert f"http://127.0.0.1:{port}/" in printed

    # An empty directory: the terminal says so and what to do about it.
    assert "No pair of tables found" in printed
    assert "moslut characterise" in printed
    assert "docs/ngspice.md" in printed
    assert "run_corners" not in printed
    assert "gf180" not in printed


def test_page_escapes_the_error_text_it_shows():
    """
    An error quotes what was typed, and the page sets it as markup.
    Whether the browser then shows the text or runs it is decided by
    these two lines, which no test here can render.
    """

    assert "${escapeHtml(error.message)}" in PAGE
    assert "${escapeHtml(e.message)}" in PAGE
    assert "${error.message}" not in PAGE
    assert "${e.message}" not in PAGE


# ----------------------------------------------------------------------
# Width annotation
# ----------------------------------------------------------------------

def test_tabulate_annotates_without_breaking_the_unit_lookup():
    rows = tabulate(
        {"id": 1.87e-6},
        annotate={"id": "at W = 2.800 um"},
    )

    assert rows[0]["key"] == "id"
    assert rows[0]["label"] == "$I_{D}$"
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
    # In the LaTeX that the page sets with KaTeX.
    assert display_label("VGS") == "$V_{GS}$"
    assert display_label("vth") == "$V_{TH}$"
    assert display_label("cgg") == "$C_{gg}$"
    assert display_label("qb") == "$Q_{B}$"
    assert display_label("gm_id") == "$g_{m}/I_{D}$"
    assert display_label("W_eff") == "$W_{eff}$"
    assert display_label("f_3db") == "$f_{3dB}$"
    assert display_label("cgd_tot") == "$C_{gd,total}$"
    assert display_label("vstar") == "$V^{*}$"


def test_every_matrix_entry_and_charge_has_a_label():
    for row in "gdsb":
        for column in "gdsb":
            assert display_label(f"c{row}{column}") == (
                f"$C_{{{row}{column}}}$"
            )

        assert display_label(f"q{row}") == f"$Q_{{{row.upper()}}}$"


def test_unknown_keys_still_render_as_a_symbol():
    # The fallback splits on the first underscore. It does not know
    # that "gm" is itself a symbol, which is why the common keys are
    # listed explicitly rather than left to it.
    assert display_label("gm_future") == "$gm_{future}$"
    assert display_label("some_new_thing") == "$some_{new,thing}$"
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
        assert "_" not in re.sub(r"\$[^$]*\$", "", row["label"]), row["key"]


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

    forms = api.session.describe()["block_forms"]
    values = {f["name"]: f["default"] for f in forms[name]}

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


def test_area_uses_a_squared_sign():
    assert format_value("area", 1.1e-10) == "110.000 µm²"
    assert "um2" not in format_value("area", 1.1e-10)


# ----------------------------------------------------------------------
# Saying what a number refers to
# ----------------------------------------------------------------------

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

    forms = api.session.describe()["block_forms"]
    values = {f["name"]: f["default"] for f in forms[name]}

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

    # The symbols and the operators between them are one equation.
    assert typeset("f_3dB = 1 / (2π · R_out · C_out)") == (
        "$f_{3dB} = 1 / (2π · R_{out} · C_{out})$"
    )

    assert typeset("pass VSB_in=0") == "pass $VSB_{in}=0$"

    # Python identifiers contain underscores too and must survive.
    for text in (
        "use moslut.design.scale_to_width()",
        "pass use_valid=True",
        "see sigma_id_rel",
        "run scripts/run_corners.sh",
    ):
        assert typeset(text) == text


def test_the_node_warnings_name_the_quantities_as_the_result_rows_do(tmp_path):
    from conftest import TOTALS_ARRAYS, write_reduced_lut

    from moslut.ui import LABELS, typeset

    # Tables of totals, as the Spectre path builds them, where the node
    # rule warns that the nodes rest on an upper estimate.
    for device in ("nfet", "pfet"):
        write_reduced_lut(
            tmp_path / f"t_{device}.npz", keep=TOTALS_ARRAYS,
            device_type=device,
        )

    api = Api(Session(tmp_path))
    form = api.state({})["block_forms"]["ota_5t"]
    result = api.block(
        {
            "block": "ota_5t",
            "values": {field["name"]: field["default"] for field in form},
        }
    )

    (warning,) = [
        text for text in result["warnings"] if "upper estimate" in text
    ]

    for key in ("C_out", "f_3db", "C_mirror", "f_p_mirror", "PM_est"):
        assert key not in warning
        assert LABELS[key] in warning

    assert typeset("C_x and f_p2") == f"{LABELS['C_x']} and {LABELS['f_p2']}"
    assert typeset("the smaller C_sg") == "the smaller $C_{sg}$"
    assert typeset("ft_in divides gm") == f"{LABELS['ft_in']} divides gm"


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
    assert "f_{3dB}" in joined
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

    # gm is at the characterised width and scales with it, while V* has
    # no width in it and is not mentioned.
    assert "$g_m$" in panel["note"]
    assert "∝ W" in panel["note"]
    assert f"{lut.W * 1e6:.3g} µm, where $g_m$ ∝ W." in panel["note"]
    assert "\u2014" not in panel["note"]
    assert "V^" not in panel["note"]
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
    assert "$r_o$" in second["note"]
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


# ----------------------------------------------------------------------
# A bias outside the tables
#
# Every point of a chart held at such a bias fails, so the chart used to
# come out as an empty frame with nothing to say why.
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "row, value",
    [("L", "20u"), ("VDS", "3.2"), ("VSB", "1.5")],
)
def test_a_held_bias_outside_the_table_is_refused_as_the_calculator_does(
    api, row, value,
):
    lut = api.session.lut("nfet")

    with pytest.raises(ValueError) as plotted:
        api.plot({"charts": [_chart(lut, {"gm/ID": "5:25", row: value})]})

    with pytest.raises(ValueError) as calculated:
        api.calculate({"device": "nfet", "rows": _known(lut, **{row: value})})

    assert f"{row} = {value} is outside the " in str(plotted.value)
    assert str(plotted.value) == str(calculated.value)


def test_a_held_gate_or_listed_length_outside_the_table_is_refused(api):
    lut = api.session.lut("nfet")

    with pytest.raises(
        ValueError,
        match=r"^VGS = 4 is outside the VGS the table holds, 0 to 3\.3\.$",
    ):
        api.plot({"charts": [_chart(
            lut, {"gm/ID": "", "VGS": "4", "VDS": "0.2:3"},
        )]})

    # The one of a list that is outside is quoted as it was typed, and
    # the range is written in its scale.
    with pytest.raises(
        ValueError,
        match=r"^L = 20u is outside the lengths the table holds, 0\.3u to ",
    ):
        api.plot({"charts": [_chart(
            lut, {"gm/ID": "5:25", "L": f"{lut.L[1]:.4g},20u"},
        )]})


def test_a_sweep_is_refused_only_when_it_misses_the_table(api):
    lut = api.session.lut("nfet")

    with pytest.raises(
        ValueError,
        match=r"^VDS = 3\.5:5 is outside the VDS the table holds, 0\.2 to 3\.$",
    ):
        api.plot({"charts": [_chart(lut, {"gm/ID": "10", "VDS": "3.5:5"})]})

    # One that runs past an end draws the part inside the table, as the
    # page fills a row with the span rounded to three figures.
    result = api.plot({"charts": [_chart(lut, {"gm/ID": "10", "VDS": "0:3.3"})]})
    drawn = [
        y for series in result["chart"]["panels"][0]["series"]
        for y in series["y"] if y is not None
    ]

    assert drawn
    assert result["notes"] == []


def test_a_bias_outside_one_of_both_tables_names_that_table(tmp_path):
    for device, lengths in (("nfet", 4), ("pfet", 3)):
        write_lut(
            tmp_path / f"t_{device}.npz",
            device_type=device,
            model=f"synthetic_{device}",
            n_l=lengths,
        )

    api = Api(Session(tmp_path, VDD=3.3))
    nfet = api.session.lut("nfet")
    pfet = api.session.lut("pfet")

    chart = _chart(nfet, {"gm/ID": "5:25", "L": f"{nfet.L[-1]:.6g}"})

    # The NFET alone has that length.
    assert api.plot({"charts": [chart]})["chart"]["panels"]

    with pytest.raises(ValueError) as caught:
        api.plot({"charts": [{**chart, "device": "both"}]})

    # It is the PFET's own range, with a suffix for each end, as the
    # length was typed in metres.
    assert str(caught.value) == (
        f"PFET: L = {nfet.L[-1]:.6g} is outside the lengths the table "
        f"holds, {scales.span(pfet.L[0], pfet.L[-1])}."
    )


def test_a_chart_with_no_point_solved_says_so(api):
    lut = api.session.lut("nfet")

    # The synthetic law never reaches a gm/ID of 31.
    empty = _chart(lut, {"gm/ID": "31:40"})

    result = api.plot({"charts": [empty]})

    assert len(result["notes"]) == 1
    assert result["notes"][0].startswith("Nothing is drawn")

    # With a chart that draws beside it, the note says which chart.
    result = api.plot({
        "charts": [_chart(lut, {"gm/ID": "5:25"}), empty],
    })

    assert len(result["notes"]) == 1
    assert result["notes"][0].startswith("Chart 2: Nothing is drawn")


def test_the_gm_id_by_length_map_needs_its_bias_and_checks_it(api):
    lut = api.session.lut("nfet")
    lengths = f"{lut.L[0]:.4g}:{lut.L[-1]:.4g}"

    # It used to fall back on VDS = 1.2 V, which a table may not reach.
    for row in ("VDS", "VSB"):
        with pytest.raises(ValueError, match=f"The {row} row needs a value"):
            api.plot({"charts": [_chart(
                lut, {"gm/ID": "5:20", "L": lengths, row: ""},
            )]})

    with pytest.raises(ValueError, match=r"^VDS = 3\.2 is outside the VDS"):
        api.plot({"charts": [_chart(
            lut, {"gm/ID": "5:20", "L": lengths, "VDS": "3.2"},
        )]})

    drawn = api.plot({"charts": [_chart(lut, {"gm/ID": "5:20", "L": lengths})]})

    assert drawn["notes"] == []

    empty = api.plot({"charts": [_chart(lut, {"gm/ID": "31:40", "L": lengths})]})

    assert empty["notes"][0].startswith("Nothing is drawn")


# ----------------------------------------------------------------------
# The calculator
# ----------------------------------------------------------------------


def _rows(**values):
    return [{"var": var, "value": value} for var, value in values.items()]


def _known(lut, **extra):
    """Bias rows for the synthetic table, plus whatever else is known."""

    rows = {
        "gm/ID": "12",
        "L": f"{lut.L[1]:.6g}",
        "VDS": f"{lut.VDS[2]:.6g}",
        "VSB": "0",
    }
    rows.update(extra)

    return _rows(**{k: v for k, v in rows.items() if v is not None})


def test_calculator_sizes_like_the_old_size_tab(api):
    lut = api.session.lut("nfet")

    result = api.calculate({"rows": _known(lut, ID="100u")})
    rows = flatten(result)

    sized = lut.size(ID=100e-6, gm_id=12.0, L=float(f"{lut.L[1]:.6g}"),
                     VDS=float(f"{lut.VDS[2]:.6g}"))

    assert rows["W"]["raw"][0] == pytest.approx(sized["W"], rel=1e-6)
    assert rows["W"]["at"] == "solved"
    assert rows["VGS"]["at"] == "solved"
    assert rows["ID"]["at"] == "given"
    assert rows["gm_id"]["at"] == "given"

    # The lower-case id is the same current again, so it is not repeated.
    assert "id" not in rows

    assert titles(result)[:3] == ["Geometry", "Bias", "Operating point"]

    for row in rows.values():
        assert "e-" not in row["values"][0], row["key"]
        assert "_" not in re.sub(r"\$[^$]*\$", "", row["label"]), row["key"]


def test_calculator_sizes_by_capacitance(api):
    lut = api.session.lut("nfet")

    result = api.calculate({"rows": _known(lut, cgg="50f")})
    rows = flatten(result)

    assert rows["W"]["at"] == "solved"

    # The intrinsic matrix holds the cgg that was given, so its fold
    # opens rather than hiding the number asked about.
    matrix = {sec["title"]: sec for sec in result["sections"]}[
        "Intrinsic charge matrix"
    ]

    assert not matrix["collapsed"]
    given = {row["key"]: row for row in matrix["rows"]}["cgg"]
    assert given["at"] == "given"
    assert given["raw"][0] == pytest.approx(50e-15, rel=1e-9)


def test_calculator_capacitance_section_is_physical(api):
    lut = api.session.lut("nfet")

    result = api.calculate({"rows": _known(lut, ID="100u")})
    by_section = {sec["title"]: sec for sec in result["sections"]}

    physical = {
        r["key"].replace("_tot", ""): r["raw"][0]
        for r in by_section["Capacitance"]["rows"]
    }
    intrinsic = {
        r["key"]: r["raw"][0]
        for r in by_section["Intrinsic charge matrix"]["rows"]
    }

    assert physical["cgd"] > 10.0 * abs(intrinsic["cgd"])


def test_calculator_without_a_size_says_so(api):
    lut = api.session.lut("nfet")

    result = api.calculate({"rows": _known(lut)})

    assert any("characterised W" in note for note in result["notes"])

    # It names the physical gate capacitance as one that would size the
    # device, as sizing by the intrinsic cgg gives a device whose gate
    # capacitance is larger than asked for.
    (unsized,) = [note for note in result["notes"] if "No size" in note]
    assert "(ID, W, gm, cgg_tot, ...)" in unsized

    by_section = {sec["title"]: sec for sec in result["sections"]}

    assert "characterised W" in by_section["Operating point"]["note"]
    assert by_section["Design ratios"]["note"] == "independent of width"
    assert by_section["Geometry"]["note"] is None


def test_calculator_both_devices_side_by_side(api):
    lut = api.session.lut("nfet")

    result = api.calculate(
        {"device": "both", "rows": _known(lut, ID="50u")}
    )

    assert result["columns"] == ["NFET", "PFET"]
    assert result["ratio"] == "N/P"

    rows = flatten(result)

    # Same current, same gm/ID: the same gm, whatever else differs.
    assert float(rows["gm"]["ratio"]) == pytest.approx(1.0, rel=1e-6)
    assert len(rows["W"]["values"]) == 2


def test_calculator_list_gives_a_column_per_value(api):
    lut = api.session.lut("nfet")

    lengths = f"{lut.L[1]:.6g}, {lut.L[2]:.6g}"
    result = api.calculate({"rows": _known(lut, L=lengths)})

    assert len(result["columns"]) == 2
    assert all(column.startswith("L = ") for column in result["columns"])
    assert result["ratio"] is None

    L_row = flatten(result)["L"]
    assert L_row["raw"][0] < L_row["raw"][1]


def test_calculator_reports_expressions(api):
    lut = api.session.lut("nfet")

    result = api.calculate(
        {"rows": _known(lut, ID="100u"), "expressions": "2*ID/gm, gm/cgg"}
    )

    first = result["sections"][0]

    assert first["title"] == "Expressions"
    vstar = flatten(result)["vstar"]["raw"][0]
    assert first["rows"][0]["raw"][0] == pytest.approx(vstar, rel=1e-6)


def test_calculator_refuses_a_range(api):
    lut = api.session.lut("nfet")

    with pytest.raises(ValueError, match="Plots tab"):
        api.calculate({"rows": _known(lut, ID="1u:10u")})


def test_calculator_two_lists_refused(api):
    lut = api.session.lut("nfet")

    with pytest.raises(ValueError, match="only one row can"):
        api.calculate({"rows": _known(lut, L=f"{lut.L[1]:.6g}, "
                                            f"{lut.L[2]:.6g}",
                                       ID="1u, 2u")})


def test_matching_takes_rows(api):
    lut = api.session.lut("nfet")

    rows = _known(lut, L=None, ID="20u")
    result = api.matching({"device": "nfet", "rows": rows, "target": "50"})

    assert result["headline"]
    assert len(result["table"]) == len(lut.L)

    columns = {c["key"]: c for c in result["columns"]}

    assert set(columns) == {"L", "W", "gm_id", "sigma", "gain", "area"}
    assert columns["L"]["unit"] == "µm"
    assert columns["W"]["note"] == "drawn"
    assert "_{D}" in columns["sigma"]["label"]

    # Held at one current and gm/ID, the width follows the length.
    widths = [float(row["W"]) for row in result["table"]]
    assert widths == sorted(widths)

    # A budget left blank, or typed with a unit other than %, names the
    # field, while 2% is 2 %.
    with pytest.raises(ValueError, match=r"^Mismatch budget needs a value"):
        api.matching({"device": "nfet", "rows": rows, "target": ""})

    with pytest.raises(ValueError, match=(
        r"^Mismatch budget is a percentage, so its unit is %, not V\.$"
    )):
        api.matching({"device": "nfet", "rows": rows, "target": "2V"})

    assert api.matching({"device": "nfet", "rows": rows, "target": "2%"}) == (
        api.matching({"device": "nfet", "rows": rows, "target": "2"})
    )

    # A budget no length meets is refused with σ(ID)/ID as the rows
    # write it, with no raw underscore.
    with pytest.raises(ValueError, match=r"^No length reaches σ\(ID\)/ID ≤ 1e-06 %"):
        api.matching({"device": "nfet", "rows": rows, "target": "1e-6"})


def test_matching_accepts_vstar_and_refuses_a_length(api):
    lut = api.session.lut("nfet")

    rows = _known(lut, L=None, ID="20u")
    rows[0] = {"var": "V*", "value": f"{2 / 12:.6g}"}

    result = api.matching({"device": "nfet", "rows": rows, "target": "50"})
    assert float(result["table"][0]["gm_id"]) == pytest.approx(12.0, rel=1e-2)

    with pytest.raises(ValueError, match="leave L out"):
        api.matching({"device": "nfet", "rows": _known(lut, ID="20u"),
                      "target": "50"})


def test_plot_with_nothing_swept_reports_values(api):
    lut = api.session.lut("nfet")

    chart = _chart(lut, {"L": f"{lut.L[1]:.4g}", "ID": "100u"},
                   quantities=("gm", "=2*ID/gm"))

    result = api.plot({"charts": [chart]})

    (values,) = result["values"]

    assert values["sections"][0]["title"] == "Expressions"
    assert flatten(values)["W"]["at"] == "solved"


def test_block_inversion_takes_vstar():
    fields = BLOCK_FORMS["differential_pair"]

    by_gmid = _to_si(fields, {"gm_id": "12.5"})
    by_vstar = _to_si(fields, {"gm_id": "160m", "gm_id_by": "V*"})

    assert by_gmid["gm_id"] == pytest.approx(12.5)
    assert by_vstar["gm_id"] == pytest.approx(12.5)

    with pytest.raises(ValueError) as caught:
        _to_si(fields, {"gm_id": "160", "gm_id_by": "V*"})

    assert str(caught.value) == (
        "Inversion: V* = 160 is 160 V, as a value without a prefix is in V, "
        "and a prefix such as m (milli) scales it. Did you mean 160m "
        "(160 mV)?"
    )


def test_a_block_form_holds_v_star_to_what_the_tables_reach(api):
    kit = api.session.kit()
    fields = BLOCK_FORMS["differential_pair"]
    low = 2.0 / max(
        float(np.nanmax(lut.get("gm_id"))) for lut in (kit.nmos, kit.pmos)
    )

    # Five volts is past the supply, and five millivolts past the
    # highest gm/ID, so no scale is offered, only the range.
    with pytest.raises(ValueError) as caught:
        _to_si(fields, {"gm_id": "5", "gm_id_by": "V*"}, kit)

    assert str(caught.value) == (
        f"Inversion: V* = 5 is outside the V* the tables reach, "
        f"{math.ceil(low * 1e4) / 10:.3g}m to 3.3."
    )

    assert _to_si(fields, {"gm_id": "150m", "gm_id_by": "V*"}, kit)[
        "gm_id"
    ] == pytest.approx(2.0 / 0.15)


def test_a_block_form_holds_its_lengths_and_biases_in_its_own_units(api):
    kit = api.session.kit()
    lut = kit.nmos

    with pytest.raises(ValueError) as caught:
        api.block({"block": "ota_5t", "values": {"L_in": "20"}})

    assert str(caught.value) == (
        f"Input length = 20 µm is outside the lengths the tables hold, "
        f"{lut.L[0] * 1e6:.3g} µm to "
        f"{math.floor(lut.L[-1] * 1e8) / 100:.3g} µm."
    )

    with pytest.raises(ValueError) as caught:
        api.block({"block": "source_follower", "values": {"VSB": "1.5"}})

    assert str(caught.value) == (
        f"Body bias = 1.5 V is outside the VSB the tables hold, 0 V to "
        f"{lut.VSB[-1]:.3g} V."
    )

    # The corners take the same form.
    with pytest.raises(ValueError, match=r"^Input length = 20 µm"):
        api.corners({"block": "ota_5t", "values": {"L_in": "20"}})


# ----------------------------------------------------------------------
# The demonstration device
# ----------------------------------------------------------------------

def test_the_demo_pair_is_a_synthetic_schema_2_table(tmp_path):
    from moslut import database
    from moslut.lut import MOSLUT
    from moslut.synthetic import write_demo

    paths = write_demo(tmp_path)

    for device, path in paths.items():
        info = database.describe(path)

        assert info["schema"] == 2
        assert info["device_type"] == device
        assert info["technology"] == "synthetic"
        assert info["vdd"] == 3.3
        assert info["defects"] == []
        assert "not a real process" in info["provenance"]["notes"]
        assert 1e-9 < info["constants"]["avt"] < 2e-8
        assert {"GMB", "CGDO", "CAPBD", "VDSAT"} <= set(info["arrays"])

    lut = MOSLUT.load(paths["nfet"])

    assert lut.has("cgd_tot")


def test_the_demo_pair_has_a_triode_region_and_a_weaker_pfet(tmp_path):
    from moslut.lut import MOSLUT
    from moslut.synthetic import DEMO_PFET_CURRENT_FACTOR, write_demo

    paths = write_demo(tmp_path)
    nfet = MOSLUT.load(paths["nfet"])
    pfet = MOSLUT.load(paths["pfet"])

    # A device driven hard carries 80 % of its saturation current at
    # VDS = 0.1 V without a triode region, and now carries far less.
    def current(lut, VDS):
        return lut.lookup("id", L=nfet.L[3], VDS=VDS, VGS=3.3, VSB=0.0)

    assert current(nfet, 0.1) < 0.1 * current(nfet, 3.3)
    assert current(nfet, 0.3) < current(nfet, 1.0) < current(nfet, 2.0)

    # The table's saturation voltage is where the current levels off.
    vdsat = nfet.lookup("vdsat", L=nfet.L[3], VDS=1.0, VGS=3.3, VSB=0.0)
    beyond = current(nfet, vdsat + 0.5) / current(nfet, vdsat)

    assert 1.0 < beyond < 1.1

    # At the same inversion level and in saturation, the PFET carries
    # the smaller current density its lower mobility gives.
    n = nfet.lookup_by_gmid(10, L=1e-6, VDS=1.2)
    p = pfet.lookup_by_gmid(10, L=1e-6, VDS=1.2)

    assert p["id_w"] / n["id_w"] == pytest.approx(
        DEMO_PFET_CURRENT_FACTOR, rel=0.02,
    )
    assert p["ft"] < n["ft"]


def test_the_triode_law_is_consistent_and_saturates_to_the_tests_law():
    import numpy as np

    from moslut import synthetic

    grid = {
        "L": np.array([0.3e-6, 1e-6]),
        "VSB": np.array([0.0, 0.5]),
        "VDS": np.linspace(0.05, 3.3, 66),
        "VGS": np.linspace(0.0, 3.3, 67),
    }

    def law(**shifts):
        shifted = {
            name: axis + shifts.get(name, 0.0) for name, axis in grid.items()
        }

        return synthetic.build_arrays(
            **shifted, extended=True, triode=True, current_factor=0.4,
        )

    plain = synthetic.build_arrays(**grid)
    triode = law()

    # gm and gds are the derivatives of ID, which a central difference
    # of 1 uV gives to well within the tolerance.
    step = 1e-6

    for name, array in (("VGS", "GM"), ("VDS", "GDS")):
        slope = (
            law(**{name: step})["ID"] - law(**{name: -step})["ID"]
        ) / (2.0 * step)

        assert np.allclose(slope, triode[array], rtol=1e-5, atol=1e-18)

    # Well past the saturation voltage it is the tests' law, scaled.
    saturated = grid["VDS"][None, None, :, None] > triode["VDSAT"] + 0.3
    saturated = np.broadcast_to(saturated, plain["ID"].shape)

    assert saturated.any()
    assert np.allclose(
        triode["ID"][saturated], 0.4 * plain["ID"][saturated], rtol=1e-3,
    )


def test_demo_serves_the_synthetic_pair(monkeypatch, capsys):
    from moslut import ui

    seen = {}

    class Server(ThreadingHTTPServer):
        def serve_forever(self, *args, **kwargs):
            # We look at it in place of serving it, as the temporary
            # folder is gone once serve() returns.
            seen["state"] = state = self.api.state({})
            seen["block"] = self.api.block(
                {
                    "block": "ota_5t",
                    "values": {
                        field["name"]: field["default"]
                        for field in state["block_forms"]["ota_5t"]
                    },
                }
            )

            raise KeyboardInterrupt

    monkeypatch.setattr(ui, "ThreadingHTTPServer", Server)

    assert main(["--demo", "--no-browser", "--port", "0"]) == 0

    state = seen["state"]

    assert state["demo"] is True
    assert state["technology"] == "synthetic"
    assert state["VDD"] == 3.3
    assert state["VDD_from"] == "tables"
    assert state["devices"]["nfet"]["device"] == "demo_nfet"
    assert "not a real process" in state["devices"]["nfet"]["notes"]
    assert seen["block"]["sections"]

    printed = capsys.readouterr().out

    assert "synthetic demonstration devices, not a real process" in printed
    assert "technology: synthetic, VDD 3.3 V" in printed
    assert "Synthetic demonstration device, not a real process" in PAGE


def test_the_demo_folder_is_removed_when_the_server_stops(monkeypatch):
    import gc
    import warnings
    from pathlib import Path

    from moslut import ui

    seen = {}

    class Server(ThreadingHTTPServer):
        def serve_forever(self, *args, **kwargs):
            seen["data_dir"] = Path(self.api.state({})["data_dir"])
            seen["there"] = seen["data_dir"].is_dir()

            raise KeyboardInterrupt

    monkeypatch.setattr(ui, "ThreadingHTTPServer", Server)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)

        assert main(["--demo", "--no-browser", "--port", "0"]) == 0

        gc.collect()

    assert seen["there"]
    assert not seen["data_dir"].exists()

    # It used to be left to the garbage collector, which warns.
    assert [
        str(warning.message) for warning in caught
        if issubclass(warning.category, ResourceWarning)
    ] == []


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM and SIGHUP stop a POSIX process")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_the_demo_folder_is_removed_when_the_server_is_killed(tmp_path, name):
    # kill and a closed terminal end the server without a
    # KeyboardInterrupt, and they used to leave the folder in the
    # temporary directory.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    process = subprocess.Popen(
        [
            sys.executable, "-m", "moslut.ui",
            "--demo", "--no-browser", "--port", str(port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=dict(os.environ, TMPDIR=str(tmp_path)),
    )

    try:
        printed = []

        for line in process.stdout:
            printed.append(line)

            if "Ctrl+C" in line:
                break

        assert [path.name[:12] for path in tmp_path.iterdir()] == [
            "moslut-demo-"
        ], printed

        process.send_signal(getattr(signal, name))
        process.wait(timeout=30.0)

    finally:
        if process.poll() is None:
            process.kill()
            process.wait()

        process.stdout.close()

    assert process.returncode == 128 + getattr(signal, name)
    assert list(tmp_path.iterdir()) == []


def test_the_cli_passes_demo_and_technology_to_the_interface(monkeypatch):
    from moslut import cli, ui

    given = {}

    def serve(**kwargs):
        given.update(kwargs)

    monkeypatch.setattr(ui, "serve", serve)

    assert cli.main(
        ["ui", "--demo", "--technology", "sky130", "--no-browser"]
    ) == 0

    assert given["demo"] is True
    assert given["technology"] == "sky130"
    assert given["VDD"] is None


# ----------------------------------------------------------------------
# The points of the last round of checks
# ----------------------------------------------------------------------

def test_a_chart_without_a_trace_is_left_out_and_the_others_drawn(api):
    lut = api.session.lut("nfet")
    drawn = _chart(lut, {"gm/ID": "5:25"})
    empty = _chart(lut, {"gm/ID": "5:25"}, quantities=())

    result = api.plot({"charts": [drawn, empty]})

    assert len(result["chart"]["panels"]) == 1
    assert result["left_out"] == [
        "Chart 2 has no trace, so it is left out. Press Plot beside a "
        "quantity, or type an expression, to draw it."
    ]

    with pytest.raises(ValueError, match=r"^Chart 1 has no trace\."):
        api.plot({"charts": [empty]})

    # The + button and the Guide say the traces don't come with it.
    assert "with this one's rows and without its traces" in PAGE


def test_the_rows_of_a_chart_don_t_offer_gm_id_and_v_star_twice():
    assert 'const twins = ["gm_id", "vstar"];' in PAGE
    assert '["width", "sets the width"]' in PAGE
    assert "sets the size" not in PAGE


def test_the_chart_tabs_are_named_for_a_reader():
    assert 'aria-label="Chart ${i + 1}" aria-pressed="${i === CURRENT}"' in PAGE
    assert 'aria-label="Add a chart"' in PAGE
    assert "height: 30px;" in PAGE


def test_the_common_source_load_is_named_in_words_and_hides_what_it_doesnt_use(api):
    form = {f["name"]: f for f in api.state({})["block_forms"]["common_source"]}

    assert form["load"]["labels"]["current_source"] == "current source"
    assert form["gm_id_load"]["when"] == {"load": ["current_source", "diode"]}
    assert form["V_out_dc"]["when"] == {"load": ["current_source", "resistive"]}

    values = {name: f["default"] for name, f in form.items()}
    result = api.block({"block": "common_source", "values": values})
    configuration = result["sections"][0]
    assert configuration["rows"][0]["value"] == "current source"

    # The input device's width and length are named as such.
    geometry = next(s for s in result["sections"] if s["title"] == "Geometry")
    assert [row["key"] for row in geometry["rows"]] == ["W_in", "L_in", "area"]

    # A load field the load needs is refused by its name, as is the
    # output of a resistive load, while a diode load needs no output.
    del values["gm_id_load"]
    with pytest.raises(ValueError, match=r"^Load inversion needs a value\.$") as caught:
        api.block({"block": "common_source", "values": values})
    assert caught.value.field == "gm_id_load"

    del values["V_out_dc"]
    with pytest.raises(ValueError, match=r"^Output DC needs a value, a number in V\.$"):
        api.block({"block": "common_source",
                   "values": {**values, "load": "resistive"}})

    assert api.block({"block": "common_source", "values": {
        **values, "load": "diode", "gm_id_load": 10.0,
    }})["sections"]


def test_the_device_headings_and_the_tables_of_a_result():
    assert (
        '.panel h4 .role::before, .fold summary .role::before '
        '{ content: "\\00b7  "; }' in PAGE
    )
    assert "\\2014" not in PAGE
    assert "table.calc, table.env { table-layout: fixed; }" in PAGE
    assert '<th class="num">spread</th>' in PAGE


def test_a_block_is_set_out_by_device_as_the_operating_point_is():
    """
    A block's form has a heading for what the whole block takes and one
    for each device, named as its result names it, and each device of
    the result folds away on its own, as the charge matrix does on the
    Operating point tab.
    """

    for name, groups in ui.BLOCK_GROUPS.items():
        fields = [f["name"] for f in ui.BLOCK_FORMS[name]]
        named = [n for _, names in groups for n in names]

        assert sorted(named) == sorted(fields), name
        assert groups[0][0] is None, name

    assert "STATE.block_groups" in PAGE
    assert "group.hidden = fields.length > 0" in PAGE
    assert '<details class="fold"><summary>${meta.instances || instance}${role}' in PAGE


def test_the_footer_names_the_corner_its_widths_are_at():
    assert "` at the nominal corner, ${escapeHtml(STATE.nominal)}`" in PAGE


def test_a_zero_size_is_not_said_to_be_a_slip_of_the_scale(api):
    lut = api.session.lut("nfet")
    rows = [
        {"var": "VDS", "value": f"{lut.VDS[2]:.4g}"}, {"var": "VSB", "value": "0"},
        {"var": "gm/ID", "value": "10"}, {"var": "L", "value": f"{lut.L[1]:.4g}"},
        {"var": "ID", "value": "0"},
    ]

    message = api.plan({"device": "nfet", "rows": rows})["problems"][0]["message"]

    assert message.startswith("ID = 0 is outside the currents")
    assert "prefix" not in message


def test_a_refusal_that_names_a_field_carries_it_to_the_page():
    # The server sends the field, and the page puts the message under it.
    import inspect

    assert 'self._send_error(400, str(error), getattr(error, "field", None))' in (
        inspect.getsource(Handler)
    )
    assert "if (body.field) error.field = body.field;" in PAGE
    assert 'serverProblem("block-form", e);' in PAGE
    assert 'serverProblem("corner-form", e);' in PAGE


def test_a_block_tab_without_tables_says_so_rather_than_naming_an_empty_block():
    assert 'if (noBlock("block-pick", "block-out")) return;' in PAGE
    assert 'if (noBlock("corner-pick", "corner-out")) return;' in PAGE


def test_the_page_carries_katex_and_serves_only_its_own_files():
    """
    The equations are set with KaTeX, which the package carries with its
    licence, so the page needs no internet, and the server gives only
    the files of moslut/static, of the kinds it knows.
    """

    assert '<script src="static/katex/katex.min.js"></script>' in PAGE
    assert '<link rel="stylesheet" href="static/katex/katex.min.css">' in PAGE

    assert ui._static_file("katex/katex.min.js") is not None
    assert ui._static_file("katex/LICENSE") is None
    assert ui._static_file("../ui.py") is None
    assert ui._static_file("katex/missing.js") is None

    fonts = ui.STATIC / "katex" / "fonts"
    assert all(path.suffix == ".woff2" for path in fonts.iterdir())
    assert (ui.STATIC / "katex" / "LICENSE").read_text().startswith(
        "The MIT License"
    )


def test_an_equation_is_one_piece_of_latex():
    # The symbols of an equation, with its numbers, operators and
    # brackets, are one equation, while a symbol in a sentence stays
    # alone, and a stretch whose brackets don't pair is left as it is.
    joined = ui._joined_math

    assert joined("$g_{m}$/$I_{D}$") == "$g_{m}/I_{D}$"
    assert joined("the $g_{m}$ of M2") == "the $g_{m}$ of M2"
    assert joined("$V_{tail}$ = 0.300 V.") == "$V_{tail} = 0.300$ V."
    assert joined("GBW/$A_{v}$, which is $1/(2π R_{out} C_{out})$.") == (
        "GBW/$A_{v}$, which is $1/(2π R_{out} C_{out})$."
    )
    assert joined("|rail - $V_{out,DC}$|/$I_{D}$") == (
        "|rail - $V_{out,DC}$|/$I_{D}$"
    )

    # And every reply of the server has its equations joined.
    assert ui._as_equations({"a": ["$g_{m}$/$I_{D}$", 2]}) == {
        "a": ["$g_{m}/I_{D}$", 2],
    }


def test_every_block_and_device_has_its_drawing():
    """
    Under each form is a drawing, which the page names from the block,
    its input device and, for the common-source stage and the source
    follower, the load and the bulk, so every one of those has a file,
    drawn by tools/draw_schematics.py.
    """

    drawings = ui.STATIC / "schematics"

    for device in ("nfet", "pfet"):
        assert (drawings / f"device_{device}.svg").is_file()

        for block in ui.BLOCK_FORMS:
            if block == "common_source":
                names = [f"common_source_{load}" for load in ui.LOAD_LABELS]
            elif block == "source_follower":
                names = ["source_follower_rail", "source_follower_tied"]
            else:
                names = [block]

            for name in names:
                path = drawings / f"{name}_{device}.svg"
                assert path.is_file(), path.name
                # Without the time it was drawn, so a file only changes
                # when its drawing does.
                assert "<metadata>" not in path.read_text()

    assert ui._static_file("schematics/ota_5t_nfet.svg") is not None

    for function in ("showDevice", "showBlock", "blockSchematic", "enlargeSchematic"):
        assert f"function {function}(" in PAGE, function

    for tab in ("op", "block", "plot", "match", "corner"):
        assert f'<figure class="schematic" id="{tab}-schematic"' in PAGE, tab
