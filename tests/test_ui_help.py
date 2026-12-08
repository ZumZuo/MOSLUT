"""
What each row of a result of the browser interface is and how its value
was found, against the code that finds it.

These run on the synthetic tables.
"""

import pytest

from conftest import PELGROM, write_lut

from moslut.ui import BLOCK_ORDER, Api, Session


@pytest.fixture
def api(tmp_path):
    for device, model in (("nfet", "synthetic_nfet"), ("pfet", "synthetic_pfet")):
        write_lut(
            tmp_path / f"gf180_{device}_3v3_typical.npz",
            device_type=device, model=model, extended=True,
            constants=PELGROM[device],
        )

    return Api(Session(tmp_path, VDD=3.3))


def _form(state, block, values):
    form = {
        field["name"]: "" if field.get("default") is None else field["default"]
        for field in state["block_forms"][block]
    }

    for field in state["block_forms"][block]:
        if field["type"] == "slot":
            form[field["chooser"]] = field["chosen"]

    return {**form, **values}



# ----------------------------------------------------------------------
# The rows of a result
# ----------------------------------------------------------------------

def _explained(rows):
    return [
        row["key"] for row in rows
        if not (row.get("help") and row["help"]["what"] and row["help"]["how"])
    ]


@pytest.mark.parametrize(
    "facts",
    [
        [("gm/ID", "15"), ("L", "1u"), ("ID", "100u")],
        [("gm/ID", "15"), ("gm_gds", "100"), ("ID", "10u")],
        [("VGS", "0.8"), ("ID", "10u"), ("W", "5u")],
        [("gm/ID", "15"), ("L", "1u")],
        [("gm/ID", "15"), ("L", "1u"), ("cgg_tot", "100f")],
    ],
)
def test_every_row_of_a_calculation_says_how_it_was_found(api, facts):
    result = api.calculate({
        "device": "both", "expressions": "gm/cgd_tot",
        "rows": [{"var": "VDS", "value": "1.2"}, {"var": "VSB", "value": "0"}]
        + [{"var": name, "value": value} for name, value in facts],
    })

    for section in result["sections"]:
        assert _explained(section["rows"]) == [], section["title"]


def test_a_row_says_whether_it_was_given_solved_read_or_scaled(api):
    result = api.calculate({
        "device": "nfet",
        "rows": [
            {"var": "VDS", "value": "1.2"}, {"var": "VSB", "value": "0"},
            {"var": "gm/ID", "value": "15"}, {"var": "gm_gds", "value": "100"},
            {"var": "ID", "value": "10u"},
        ],
    })
    rows = {
        row["key"]: row["help"]["how"]
        for section in result["sections"] for row in section["rows"]
    }

    assert rows["ID"].startswith("Given")
    assert rows["VDS"] == "Given under Bias."
    assert "gm/ID by the table's own solve" in rows["VGS"]
    assert "<code>gm_gds</code> holds" in rows["L"]
    assert "Solved for from <code>ID</code>" in rows["W"]
    assert rows["gm"].startswith("Read from the table")
    assert "scaled to this width by r" in rows["gm"]
    assert "1/r" in rows["ro"]
    assert rows["gm_id"].startswith("Given")
    assert rows["gds_id"].startswith("Worked out as gds/ID")
    assert "doesn't depend on the width" in rows["gds_id"]
    assert "|cgg| + cgso + cgdo" in rows["cgg_tot"]


def test_every_row_of_a_block_says_how_it_was_found(api):
    forms = api.state({})["block_forms"]

    for name in BLOCK_ORDER:
        variants = [{}]

        if name == "common_source":
            variants += [{"load": "diode"}, {"load": "resistive"}]

        if name == "source_follower":
            variants += [{"bulk_to_source": "yes"}]

        for values in variants:
            result = api.block({"block": name, "values": _form(
                {"block_forms": forms}, name, values,
            )})

            for section in result["sections"]:
                assert _explained(section["rows"]) == [], (name, values)

            for instance, rows in result["devices"].items():
                assert _explained(rows) == [], (name, instance)

        corners = api.corners({"block": name, "values": _form(
            {"block_forms": forms}, name, {},
        )})

        for section in corners["sections"]:
            assert _explained(section["rows"]) == [], name


def test_every_row_and_column_of_matching_says_how_it_was_found(api):
    result = api.matching({
        "device": "nfet", "target": "2",
        "rows": [
            {"var": "VDS", "value": "1.2"}, {"var": "VSB", "value": "0"},
            {"var": "gm/ID", "value": "10"}, {"var": "ID", "value": "20u"},
        ],
    })

    assert _explained(result["headline"]) == []
    assert all(
        column["help"]["what"] and column["help"]["how"]
        for column in result["columns"]
    )
