"""
The help of the browser interface against the code it describes.

Every field of every form has its note, every quantity the dropdowns
offer says what it is and what it sets, the glossary is the table
format's own, every example of the Guide calculates, every link of the
Guide reaches its section, every row of a result says how its value was
found, and the messages the Guide quotes are the ones the code gives.
These run on the synthetic tables, and as the page's script can't run
here, its keyboard handling and its aria attributes are checked by their
text.
"""

import html
import re
from pathlib import Path

import pytest

from conftest import MINIMAL_ARRAYS, PELGROM, write_lut, write_reduced_lut

from moslut import calculator, database, scales, synthetic, ui_help
from moslut.design import DesignKit, check_saturation
from moslut.lut import MOSLUT
from moslut.ui import (
    BLOCK_FORMS,
    BLOCK_ORDER,
    SLOT_VARIABLES,
    Api,
    Session,
    _PAGE_PELGROM_HINT,
    _set_aside_summary,
)
from moslut.ui_page import PAGE
from test_reduced_blocks import _cs


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def api(tmp_path):
    for device, model in (("nfet", "synthetic_nfet"), ("pfet", "synthetic_pfet")):
        write_lut(
            tmp_path / f"gf180_{device}_3v3_typical.npz",
            device_type=device, model=model, extended=True,
            constants=PELGROM[device],
        )

    return Api(Session(tmp_path, VDD=3.3))


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    """The pair that `moslut ui --demo` serves, which the examples suit."""

    folder = tmp_path_factory.mktemp("demo")
    synthetic.write_demo(folder)

    return Api(Session(folder, demo=True))


def _script():
    # The page's own script, after the one that loads KaTeX.
    start = PAGE.index("<script>")
    return PAGE[start:PAGE.index("</script>", start)]


def _calls(text, name):
    """The text of every call of `name` in the page's script."""

    found = []
    start = text.find(name + "(")

    while start >= 0:
        depth, end = 0, start + len(name)

        for end in range(start + len(name), len(text)):
            depth += {"(": 1, ")": -1}.get(text[end], 0)

            if depth == 0:
                break

        found.append(text[start:end + 1])
        start = text.find(name + "(", end)

    return found


# ----------------------------------------------------------------------
# The fields
# ----------------------------------------------------------------------

def test_every_field_of_every_block_form_has_help(api):
    fields = api.help({})["fields"]

    for block, form in BLOCK_FORMS.items():
        for field in form:
            found = fields[f"block.{block}.{field['name']}"]

            assert found["label"] == field["label"]
            assert found["what"], (block, field["name"])
            assert found["typing"] and found["example"], (block, field["name"])
            assert found["guide"] == "block-fill"


def test_every_field_of_the_page_has_help(api):
    fields = api.help({})["fields"]
    script = _script()

    # Every field the page draws is given a help key, and every key it
    # names is one the server has.
    calls = [call for call in _calls(script, "field") if "({" in call]

    assert calls
    assert all("help:" in call for call in calls), [
        call for call in calls if "help:" not in call
    ]

    named = set(re.findall(r'help: "([^"]+)"', script))
    named |= set(re.findall(r'helpButton\("([^"]+)"', script))
    named |= set(re.findall(r'data-help="([^"$]+)"', PAGE))

    for tab in ("op", "match"):
        assert f'biasLine(d.VDS, "{tab}")' in script
        named |= {f"{tab}.VDS", f"{tab}.VSB"}

    assert named <= set(fields), named - set(fields)
    assert set(ui_help.PAGE_FIELDS) <= named | {"corner.topology", "block.topology"}

    for key in ui_help.PAGE_FIELDS:
        assert fields[key]["what"] and fields[key]["typing"], key


def test_a_block_field_takes_its_unit_and_example_from_its_form(api):
    fields = api.help({})["fields"]
    forms = api.state({})["block_forms"]

    tail = next(f for f in forms["ota_5t"] if f["name"] == "ID_tail")

    assert fields["block.ota_5t.ID_tail"]["unit"] == "µA"
    assert f"{tail['default']:g}" in fields["block.ota_5t.ID_tail"]["example"]
    assert "A number in the unit beside the name" in (
        fields["block.ota_5t.ID_tail"]["typing"]
    )
    assert "$V^{*}$" in fields["block.ota_5t.gm_id_in"]["typing"]


# ----------------------------------------------------------------------
# The quantities
# ----------------------------------------------------------------------

def test_every_quantity_the_dropdowns_offer_says_what_it_is_and_sets(api):
    found = api.help({})
    state = api.state({})

    for device in ("nfet", "pfet"):
        for name in state["devices"][device]["quantities"] + list(SLOT_VARIABLES):
            described = found["quantities"][name]

            assert described["meaning"], name
            assert isinstance(described["unit"], str), name
            assert described["role"] in calculator.ROLES, name
            assert described["role"] == calculator.role(name), name
            assert described["symbol"], name

    assert set(found["roles"]) == set(calculator.ROLES)


def test_the_glossary_is_the_table_format_s_own(api):
    glossary = {entry["key"]: entry for entry in api.help({})["glossary"]}

    for quantity in database.QUANTITIES:
        entry = glossary[quantity.key]

        # With its maths in LaTeX (dQ_gate/dV_gate is ∂Q_G/∂V_G).
        assert entry["meaning"] == ui_help._meaning_tex(quantity.meaning)
        assert entry["unit"] == quantity.unit.replace("^2", "²")
        assert entry["source"] == "stored"

    for name, (unit, meaning, formula) in MOSLUT.DERIVED_MEANINGS.items():
        assert glossary[name]["meaning"] == ui_help._meaning_tex(meaning)
        assert glossary[name]["unit"] == unit
        # In LaTeX for the page, where the library writes it plainly.
        assert glossary[name]["formula"] == ui_help._FORMULA_TEX[name]
        assert formula

    for axis in database.AXES:
        assert glossary[axis]["meaning"] == database.AXIS_MEANINGS[axis]
        assert glossary[axis]["unit"] == database.AXIS_UNITS[axis]


def test_the_glossary_lists_each_quantity_once_with_what_a_row_offers(api):
    """
    gm/ID and V* are one entry each with the name an expression gives
    them, and a name no row offers says so rather than what it sets.
    """

    glossary = api.help({})["glossary"]
    keys = [entry["key"] for entry in glossary]
    named = {entry["name"]: entry for entry in glossary}

    assert len(keys) == len(set(keys))
    assert "gm_id" not in named and "vstar" not in named
    assert named["gm/ID"]["written"] == "gm_id"
    assert named["V*"]["written"] == "vstar"
    assert named["W_eff"]["in_row"] is False
    assert named["W"]["in_row"] is True

    # The page's rows leave out the same names, which it reads from the
    # help, with the same list to fall back on.
    assert api.help({})["not_in_a_row"] == list(ui_help.NOT_IN_A_ROW)
    assert '["W_eff", "gm_id", "vstar"]' in PAGE
    assert list(ui_help.NOT_IN_A_ROW) == ["W_eff", "gm_id", "vstar"]


def test_the_glossary_says_which_quantities_the_tables_carry(tmp_path):
    # A table of ID, gm and gds only carries none of the capacitances.
    for device in ("nfet", "pfet"):
        write_reduced_lut(
            tmp_path / f"min_{device}_typical.npz", keep=MINIMAL_ARRAYS,
            device_type=device,
        )

    glossary = {
        entry["name"]: entry["carried"]
        for entry in Api(Session(tmp_path, VDD=3.3)).help({})["glossary"]
    }

    assert glossary["gm/ID"] == {"nfet": True, "pfet": True}
    assert glossary["gm_gds"] == {"nfet": True, "pfet": True}
    assert glossary["cgg_tot"] == {"nfet": False, "pfet": False}
    assert glossary["cgg"] == {"nfet": False, "pfet": False}


# ----------------------------------------------------------------------
# The examples of the Guide
# ----------------------------------------------------------------------

def _eng(value):
    """eng() of the page, for a length."""

    for scale, suffix in ((1e-3, "m"), (1e-6, "u"), (1e-9, "n")):
        if value >= scale:
            return f"{float(f'{value / scale:.3g}'):g}{suffix}"

    return f"{value:.2e}"


def _defaults(state):
    """What deviceDefaults() and threeLengths() of the page give."""

    n, p = state["devices"]["nfet"]["axes"], state["devices"]["pfet"]["axes"]
    low = max(n["L"]["min"], p["L"]["min"])
    high = min(n["L"]["max"], p["L"]["max"])
    L = min(max(1e-6, low), high)

    assert L == 1e-6, "the examples are written for tables that hold 1 um"

    three = [v for v in (L / 2, L, 2 * L) if low <= v <= high]

    return {
        "{VDS}": f"{n['VDS']['min'] + (n['VDS']['max'] - n['VDS']['min']) * 0.35:.2f}",
        "{L3}": ", ".join("1u" if v == L else _eng(v) for v in three),
        "{L}": "1u",
    }


def _fill(text, defaults):
    for placeholder, value in defaults.items():
        text = str(text).replace(placeholder, value)

    return text


def _form(state, block, values):
    form = {
        field["name"]: "" if field.get("default") is None else field["default"]
        for field in state["block_forms"][block]
    }

    for field in state["block_forms"][block]:
        if field["type"] == "slot":
            form[field["chooser"]] = field["chosen"]

    return {**form, **values}


@pytest.mark.parametrize(
    "tab, example",
    [
        (tab, example["id"])
        for tab, examples in ui_help.EXAMPLES.items()
        for example in examples
    ],
)
def test_every_example_of_the_guide_calculates(demo, tab, example):
    x = next(one for one in ui_help.EXAMPLES[tab] if one["id"] == example)
    state = demo.state({})
    defaults = _defaults(state)

    if tab in ("op", "match"):
        form = {key: _fill(value, defaults) for key, value in x["form"].items()}
        rows = [
            {"var": "VDS", "value": form["VDS"]},
            {"var": "VSB", "value": form["VSB"]},
        ] + [{"var": name, "value": _fill(value, defaults)} for name, value in x["rows"]]
        planned = demo.plan({
            "tab": "op" if tab == "op" else "matching",
            "device": form["device"], "rows": rows,
            "expressions": form.get("expressions", ""),
        })

        assert planned["ok"], planned["text"]

        if tab == "op":
            result = demo.calculate({
                "device": form["device"], "rows": rows,
                "expressions": form["expressions"],
                "use_valid": form["use_valid"] == "yes",
            })
            assert result["sections"]
        else:
            result = demo.matching({
                "device": form["device"], "rows": rows,
                "target": form["target"],
            })
            assert result["headline"]

    elif tab in ("block", "corner"):
        assert x["block"] in BLOCK_ORDER
        values = _form(state, x["block"], x["values"])
        result = (demo.block if tab == "block" else demo.corners)(
            {"block": x["block"], "values": values}
        )
        assert result["sections"]

    else:
        chart = x["chart"]
        result = demo.plot({
            "columns": "1",
            "charts": [{
                "device": chart["device"],
                "rows": [
                    {"var": name, "value": _fill(value, defaults)}
                    for name, value in chart["rows"]
                ],
                "quantities": chart["quantities"],
            }],
        })
        assert result["chart"]["panels"]


def test_every_tab_has_examples_and_a_place_for_them():
    sections = {section["id"]: section["html"] for section in ui_help.guide()}

    for tab in ("op", "block", "plot", "match", "corner"):
        assert ui_help.EXAMPLES[tab]
        assert f'<div data-examples="{tab}"></div>' in sections[tab]

    assert "<div data-glossary></div>" in sections["glossary"]


# ----------------------------------------------------------------------
# The links of the Guide
# ----------------------------------------------------------------------

def _slug(heading):
    """The anchor GitHub gives a Markdown heading."""

    text = re.sub(r"<[^>]+>", "", heading).strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)

    return text.replace(" ", "-")


def test_every_link_of_the_guide_reaches_its_section(api):
    found = api.help({})
    guide = found["guide"]
    text = "".join(section["html"] for section in guide)

    targets = {f"guide-{section['id']}" for section in guide}
    targets |= set(re.findall(r'id="(guide-[^"]+)"', text))

    links = set(re.findall(r'href="#(guide-[^"]+)"', text))
    links |= set(re.findall(r'href="#(guide-[^"$]+)"', PAGE))
    links |= {f"guide-{field['guide']}" for field in found["fields"].values()}

    assert links
    assert links <= targets, links - targets

    # The page's own tabs each open with a line that links to its section.
    for tab in ("op", "block", "plot", "match", "corner"):
        section = PAGE[PAGE.index(f'<section id="tab-{tab}"'):]
        section = section[:section.index("</section>")]

        assert '<p class="lead">' in section
        assert f'href="#guide-{tab}"' in section


def test_every_link_to_design_md_reaches_a_heading():
    headings = {
        _slug(line.lstrip("#"))
        for line in (ROOT / "DESIGN.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("#")
    }
    text = "".join(section["html"] for section in ui_help.guide())
    anchors = re.findall(re.escape(ui_help.DESIGN) + r"#([\w-]+)", text)

    assert len(anchors) >= 10
    assert set(anchors) <= headings, set(anchors) - headings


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
    # The gate came from gm/ID, so every quantity is the average of the
    # grid corners, each read at the gate it solves for.
    assert "averaged over the corners" in rows["gm"]
    assert "averaged over the corners" in rows["cgg_tot"]
    assert "scaled to this width by r" in rows["gm"]
    assert "1/r" in rows["ro"]
    assert rows["gm_id"].startswith("Given")
    assert rows["gds_id"].startswith("Worked out as $g_{ds}/I_{D}$")
    assert "doesn't depend on the width" in rows["gds_id"]
    assert "|cgg| + cgso + cgdo" in rows["cgg_tot"]


def _how(api, *facts):
    result = api.calculate({
        "device": "nfet",
        "rows": [{"var": "VDS", "value": "1.2"}, {"var": "VSB", "value": "0"}]
        + [{"var": name, "value": value} for name, value in facts],
    })

    return {
        row["key"]: row["help"]["how"]
        for section in result["sections"] for row in section["rows"]
    }


def test_the_gate_says_which_fact_set_it_and_the_width_its_ratio(api):
    # gm with ID is gm/ID, which the table's own solve takes.
    gate = _how(api, ("gm", "1m"), ("ID", "100u"), ("L", "1u"))["VGS"]
    assert "which together are gm/ID, by the table's own solve" in gate

    gate = _how(api, ("V*", "133m"), ("L", "1u"), ("ID", "100u"))["VGS"]
    assert gate.startswith("Solved from $V^{*}$ (as $g_{m}/I_{D} = 2/V^{*}$)")

    # A gate given as VGS is read where it is, between the grid points.
    read = _how(api, ("VGS", "1"), ("L", "1u"), ("ID", "100u"))["gm"]
    assert "by linear interpolation between its grid points" in read
    assert "averaged" not in read

    # ro falls as the width grows, so r is the other way up.
    width = _how(api, ("gm/ID", "15"), ("L", "1u"), ("ro", "100k"))["W"]
    assert "r = its value at the characterised width over <code>ro</code>" in width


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

    # The table marks the length chosen, which is one device's.
    assert sum(row["chosen"] for row in result["table"]) == 1
    assert ui_help.matching_row("area")["what"].startswith(
        "Gate area of one device"
    )


def test_a_block_is_named_and_its_rows_carry_their_units(api):
    forms = api.state({})
    assert set(forms["block_names"]) == set(BLOCK_ORDER)

    for name in ("cascode_stage", "telescopic_ota"):
        result = api.block({"block": name, "values": _form(forms, name, {})})
        assert result["title"] == forms["block_names"][name]

        values = {
            row["key"]: row["value"]
            for section in result["sections"] for row in section["rows"]
        }

        for key in ("VSB_cas", "W_load_cas", "L_load_cas"):
            if key in values:
                assert values[key].endswith(("V", "m")), (key, values[key])

        # The page's sentences name the rows, not the keys.
        assert not any(
            re.search(r"Av_ideal_load|vn_in|VSB_in=0", text)
            for text in result["assumptions"] + result["warnings"]
        )


def test_corners_writes_all_where_every_corner_agrees(api):
    forms = api.state({})
    result = api.corners({"block": "ota_5t", "values": _form(forms, "ota_5t", {})})

    # One corner is loaded, so every row is the same at every corner.
    for section in result["sections"]:
        for row in section["rows"]:
            assert row["min_corner"] == row["max_corner"] == "all"


# ----------------------------------------------------------------------
# The messages the Guide quotes
# ----------------------------------------------------------------------

def _message(key):
    return next(m for m in ui_help.MESSAGES if m["id"] == key)["said"]


def _rows(*facts, VDS="1.22", VSB="0"):
    return [{"var": "VDS", "value": VDS}, {"var": "VSB", "value": VSB}] + [
        {"var": name, "value": value} for name, value in facts
    ]


def test_the_guide_quotes_the_messages_of_the_rows_as_they_read(demo):
    def plan(*facts, **bias):
        found = demo.plan({"device": "nfet", "rows": _rows(*facts, **bias)})
        return [found["text"]] + [p["message"] for p in found["problems"]]

    def refused(call, payload):
        with pytest.raises(ValueError) as error:
            call(payload)
        return str(error.value)

    assert _message("bias") in plan(("gm/ID", "15"), ("L", "1u"), VSB="")
    assert _message("too-many") in plan(
        ("gm/ID", "15"), ("L", "1u"), ("VGS", "0.7"), ("ID", "100u"),
    )
    assert _message("too-few") in plan(("gm/ID", "15"), ("ID", "100u"))
    assert _message("outside") in plan(("gm/ID", "15"), ("L", "20u"), ("ID", "1u"))
    assert _message("scale") in plan(("gm/ID", "15"), ("L", "1u"), ("W", "2"))
    assert _message("unit") in plan(("gm/ID", "15"), ("L", "1uA"), ("ID", "1u"))

    assert _message("unreached") in refused(demo.calculate, {
        "device": "nfet",
        "rows": _rows(("gm/ID", "15"), ("gm_gds", "5000"), ("ID", "10u")),
    })
    assert _message("report") in refused(demo.calculate, {
        "device": "nfet", "expressions": "2*ID/gm = 5",
        "rows": _rows(("gm/ID", "15"), ("L", "1u"), ("ID", "100u")),
    })
    assert _message("budget") in refused(demo.matching, {
        "device": "nfet", "target": "0.01",
        "rows": _rows(("gm/ID", "10"), ("ID", "20u")),
    })

    notes = demo.calculate({
        "device": "nfet", "rows": _rows(("gm/ID", "15"), ("L", "1u")),
    })["notes"]

    assert any(_message("unsized") in html.unescape(note) for note in notes)


def test_the_guide_quotes_the_other_messages_as_they_read(
    tmp_path, totals_kit, extended_nfet_path, synthetic_pfet_path,
):
    warnings = _cs("current_source")(totals_kit, "n")["warnings"]
    assert any(_message("upper") in warning for warning in warnings)

    kit = DesignKit(
        nmos=MOSLUT.load(extended_nfet_path),
        pmos=MOSLUT.load(synthetic_pfet_path),
        VDD=3.3,
    )
    warnings = _cs("current_source")(kit, "n")["warnings"]
    assert any(_message("optimistic") in warning for warning in warnings)

    result = {"warnings": []}
    check_saturation(result, {"vstar": 0.2}, 0.1, "M1")
    assert _message("saturation") in result["warnings"][0]

    assert _PAGE_PELGROM_HINT.startswith(_message("pelgrom"))

    # The page refuses a field it can't read before it asks, in the
    # words of numberProblems().
    assert _message("plain").startswith(
        "'40x' is not a number. Tail current is a number in µA, such as 20, "
        "or one with a prefix or the unit A, such as 20uA."
    )
    assert (
        "`'${text}' is not a number. ${input.dataset.label} is "
        "${numberHow(input)}.`"
    ) in PAGE
    assert (
        "`a number${own}, such as ${example}, or one with a prefix or the "
        "unit ${si}, ` +\n    `such as ${example}${scalePrefix(scale)}${si}`"
    ) in PAGE
    assert _set_aside_summary(2, "data", older=True) == _message("set-aside")

    with pytest.raises(ValueError, match=re.escape(_message("no-tables"))):
        Session(tmp_path).tables()


# ----------------------------------------------------------------------
# The page's help component
# ----------------------------------------------------------------------

def test_the_help_is_reached_by_keyboard_and_says_what_it_is_to_a_reader():
    script = _script()

    # Real buttons, which Enter and Space press, that say what they open
    # and whether it is open.
    start = script.index("function helpButton(")
    button = script[start:script.index("\n}\n", start)]
    assert '<button type="button" class="info"' in script
    assert "aria-expanded" in button and "aria-label" in button
    assert 'type="button" class="term"' in script

    # Escape closes the note and gives the focus back, and the note is
    # put after what opened it, so Tab goes into it next.
    assert 'event.key !== "Escape"' in script
    assert "closeHelp(inside)" in script
    assert 'anchor.insertAdjacentElement("afterend", pop)' in script
    assert 'pop.setAttribute("role", "dialog")' in script
    assert 'pop.setAttribute("role", "tooltip")' in script
    assert 'document.addEventListener("focusin"' in script

    # The help needs no request but the page's own.
    assert "http" not in script.replace("https://github.com", "")


def test_the_help_lists_are_gone_and_each_tab_opens_with_one_line():
    assert 'class="help"' not in PAGE
    assert "How to use this tab" not in PAGE
    assert PAGE.count('<p class="lead">') == 5


# ----------------------------------------------------------------------
# Numbers, units and prefixes
# ----------------------------------------------------------------------

def test_the_guide_gives_the_parser_s_own_prefixes_and_units():
    section = dict((key, text) for key, _, text in ui_help.GUIDE)["units"]

    # Every prefix and every unit of the parser's table is in it, with
    # M as milli and Meg as mega.
    for suffix, prefix, name, _ in scales.prefix_table():
        assert f"<td><code>{suffix}</code></td><td>{prefix}</td><td>{name}</td>" in section
    for kind, spellings, _ in scales.UNITS.values():
        assert kind[0].upper() + kind[1:] in section
        for spelling in spellings:
            assert f"<code>{html.escape(spelling)}</code>" in section
    assert "M is\nmilli as m is" in section
    assert "<code>Meg</code>" in section
    assert "<code>2e-6</code>" in section

    # Its examples are read by the parser as the section is made.
    for typed, name, unit in ui_help._NUMBER_EXAMPLES:
        said = scales.read_as([scales.read(typed, unit, name)], unit)
        assert f"<td><code>{html.escape(typed)}</code></td><td>{html.escape(name)}</td>" \
            f"<td>{html.escape(said)}</td>" in section
    assert "ID is a current, so its unit is A, not V." in section


def test_every_number_field_s_note_says_its_unit_and_that_a_prefix_scales_it(api):
    fields = api.help({})["fields"]

    for key, found in fields.items():
        typing = found["typing"]

        if key.startswith("block.") and "inversion" not in typing and (
            found["unit"]
        ):
            assert "prefix" in typing, key

    for key in ("op.VDS", "op.VSB", "match.VDS", "match.VSB", "op.rows",
                "match.rows", "plot.rows"):
        assert "prefix scales it" in fields[key]["typing"], key
        assert 'href="#guide-units"' in fields[key]["typing"], key


def test_the_page_reads_numbers_with_the_server_s_table_and_rules():
    # The page has no table of its own, and follows scales._tail().
    assert "STATE.numbers" in PAGE
    assert 'if (tail === "A" || tail === "F") return ["", tail];' in PAGE
    assert 'if (low === "meg") return ["Meg", null];' in PAGE
    assert "throw new Error(`${what} is ${kind}, so its unit is ${unit}, not ${parts.unit}.`);" in PAGE
    assert "is a ratio, so it takes no unit, not ${parts.unit}." in PAGE

    # A number keeps its old arithmetic, digits and exponent read as one.
    assert "Number(`${parts.digits}e${parts.exponent}`) * prefixFactor(parts.suffix)" in PAGE


def test_every_value_field_says_how_it_was_read_as_it_is_typed():
    # The line is drawn on input and after every form is drawn.
    assert 'said = "read as " + values.map(v => readOne(v, how.unit)).join(joined);' in PAGE
    assert "showReading(target);" in PAGE
    for form in ("block-form", "corner-form", "chart-form"):
        assert f'readAll("{form}");' in PAGE
    assert "readAll(f);" in PAGE and 'readAll(tab + "-form");' in PAGE

    # Every kind of value field has a unit to read in.
    assert 'reads: "V"' in PAGE
    assert 'data-reads="${escapeHtml(siUnit)}"' in PAGE
    assert 'return {unit: vstar ? "V" : "1/V"' in PAGE


def test_the_page_is_sent_the_table_and_each_block_field_its_si_unit(api):
    state = api.state({})

    assert state["numbers"] == scales.table()

    tail = next(f for f in state["block_forms"]["ota_5t"] if f["name"] == "ID_tail")
    assert (tail["si_unit"], tail["si_scale"]) == ("A", 1e-6)
    ratio = next(f for f in state["block_forms"]["current_mirror"] if f["name"] == "ratio")
    assert (ratio["si_unit"], ratio["si_scale"]) == ("", 1.0)


def test_the_guide_says_where_width_scaling_stops_holding():
    """
    The Guide has a section on what the width scaling takes for granted,
    and where it stops holding: narrow planar devices, layout, and the
    FinFET and nanosheet devices of the newest nodes, which it says
    MOSLUT hasn't been tested on.
    """

    sections = {key: (title, body) for key, title, body in ui_help.GUIDE}
    title, body = sections["width"]

    assert title == "Width scaling and its limits"

    for anchor in ("guide-width-how", "guide-width-planar",
                   "guide-width-finfet"):
        assert f'id="{anchor}"' in body, anchor

    for words in ("narrow-width", "hasn't been tested on a FinFET",
                  "BSIM-CMG", "extraction", "self-heating"):
        assert words in body, words

    # The advice on what to do about it was taken out (the user,
    # 2026-12-09), and the FinFET part is one paragraph.
    assert "What to do about it" not in body
    assert body.count("<p>", body.index("guide-width-finfet")) == 1
