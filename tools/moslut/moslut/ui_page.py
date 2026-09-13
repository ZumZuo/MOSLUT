"""
The single-page front end for moslut.ui.

Kept as one string so the package ships without data files. The page
renders its own controls from the form descriptions the server sends,
so adding a block or a parameter needs no change here.
"""

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MOS LUT</title>
<style>
  :root {
    --mint-pale:  #f4fbf7;
    --mint-soft:  #e4f4ec;
    --mint-line:  #c7e3d6;
    --mint-mid:   #8fd3b6;
    --green:      #2f6b52;
    --green-deep: #1f4a38;
    --ink:        #1d332b;
    --muted:      #5f7d70;
    --warn:       #8a5a1f;
    --warn-bg:    #fdf4e6;
    --error:      #8c2f2f;
    --error-bg:   #fbeeee;
  }

  * { box-sizing: border-box; }

  body {
    margin: 0;
    background: var(--mint-pale);
    color: var(--ink);
    font-family: "Times New Roman", Times, Georgia, serif;
    font-size: 16px;
    line-height: 1.5;
  }

  header {
    background: linear-gradient(180deg, #ffffff 0%, var(--mint-soft) 100%);
    border-bottom: 1px solid var(--mint-line);
    padding: 22px 32px 16px;
  }

  header h1 {
    margin: 0;
    font-size: 30px;
    font-weight: normal;
    letter-spacing: 0.02em;
    color: var(--green-deep);
  }

  header p {
    margin: 4px 0 0;
    color: var(--muted);
    font-size: 15px;
    font-style: italic;
  }

  .status {
    margin-top: 10px;
    font-size: 14px;
    color: var(--muted);
  }

  .status b { color: var(--green); font-weight: normal; }

  nav {
    display: flex;
    gap: 2px;
    padding: 0 32px;
    background: var(--mint-soft);
    border-bottom: 1px solid var(--mint-line);
    flex-wrap: wrap;
  }

  nav button {
    font-family: inherit;
    font-size: 16px;
    background: transparent;
    border: none;
    border-bottom: 3px solid transparent;
    padding: 11px 18px;
    cursor: pointer;
    color: var(--muted);
  }

  nav button:hover { color: var(--green-deep); }

  nav button.active {
    color: var(--green-deep);
    border-bottom-color: var(--mint-mid);
    background: var(--mint-pale);
  }

  main { padding: 26px 32px 60px; max-width: 1240px; }

  section { display: none; }
  section.active { display: block; }

  .layout {
    display: grid;
    grid-template-columns: 320px 1fr;
    gap: 26px;
    align-items: start;
  }

  @media (max-width: 900px) {
    .layout { grid-template-columns: 1fr; }
  }

  .panel {
    background: #ffffff;
    border: 1px solid var(--mint-line);
    border-radius: 3px;
    padding: 18px 20px;
  }

  .panel h2 {
    margin: 0 0 14px;
    font-size: 19px;
    font-weight: normal;
    color: var(--green-deep);
    border-bottom: 1px solid var(--mint-line);
    padding-bottom: 7px;
  }

  .panel h4 {
    margin: 14px 0 6px;
    font-size: 15px;
    font-weight: normal;
    color: var(--green);
  }

  .panel h4 .role {
    color: var(--muted);
    font-style: italic;
    font-size: 13.5px;
    margin-left: 8px;
  }

  .panel h4 .role::before { content: "\2014  "; }

  /* Assumptions and warnings carry equations; give them room to
     breathe and keep the symbols from crowding. */
  .note ul li, .warn ul li { margin-bottom: 4px; line-height: 1.55; }
  .note sub, .warn sub { font-size: 0.72em; }

  .panel h3 {
    margin: 20px 0 8px;
    font-size: 16px;
    font-weight: normal;
    font-style: italic;
    color: var(--green);
  }

  label {
    display: block;
    margin-bottom: 11px;
    font-size: 15px;
  }

  label span.name { display: block; color: var(--muted); margin-bottom: 3px; }
  label span.unit { color: var(--mint-mid); font-style: italic; }
  label span.hint {
    display: block;
    font-size: 13px;
    font-style: italic;
    color: var(--muted);
    margin-top: 2px;
  }

  input, select {
    font-family: inherit;
    font-size: 15px;
    width: 100%;
    padding: 6px 8px;
    border: 1px solid var(--mint-line);
    border-radius: 2px;
    background: var(--mint-pale);
    color: var(--ink);
  }

  input:focus, select:focus {
    outline: none;
    border-color: var(--mint-mid);
    background: #ffffff;
  }

  button.run {
    font-family: inherit;
    font-size: 16px;
    width: 100%;
    margin-top: 10px;
    padding: 9px 14px;
    background: var(--green);
    color: #ffffff;
    border: none;
    border-radius: 2px;
    cursor: pointer;
    letter-spacing: 0.03em;
  }

  button.run:hover { background: var(--green-deep); }
  button.run:disabled { background: var(--mint-line); cursor: default; }

  table {
    border-collapse: collapse;
    width: 100%;
    font-size: 15px;
  }

  th, td {
    text-align: left;
    padding: 5px 12px 5px 0;
    border-bottom: 1px solid var(--mint-soft);
  }

  th {
    color: var(--muted);
    font-weight: normal;
    font-style: italic;
    border-bottom: 1px solid var(--mint-line);
  }

  th .unit { color: var(--mint-mid); font-style: italic; }
  th .at   { color: var(--muted); font-size: 12.5px; opacity: 0.8; }
  th .at::before { content: "("; }
  th .at::after  { content: ")"; }

  td.key { color: var(--muted); width: 40%; }
  td.key .at { color: var(--muted); font-style: italic; font-size: 13px; opacity: 0.85; }
  td.key .at::before { content: "("; }
  td.key .at::after  { content: ")"; }
  td.key sub { font-size: 0.72em; }
  td.val { color: var(--ink); }
  td.num { text-align: right; }

  .grid2 {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 26px;
  }

  @media (max-width: 780px) { .grid2 { grid-template-columns: 1fr; } }

  .note, .warn, .error {
    border-radius: 2px;
    padding: 10px 13px;
    margin: 12px 0 0;
    font-size: 14.5px;
  }

  .note  { background: var(--mint-soft); color: var(--green-deep); }
  .warn  { background: var(--warn-bg);  color: var(--warn); }
  .error { background: var(--error-bg); color: var(--error); }

  .note ul, .warn ul { margin: 6px 0 0; padding-left: 20px; }

  .figbar { display: flex; align-items: center; gap: 6px; margin-bottom: 10px; }

  .figbar .dl {
    margin-left: auto;
    font-size: 13.5px;
    color: var(--green);
  }

  .chart {
    border: 1px solid var(--mint-line);
    border-radius: 2px;
    background: #ffffff;
    padding: 10px 12px 8px;
  }

  .chart + .chart { margin-top: 14px; }

  .chart .ct { text-align: center; font-size: 14.5px; margin-bottom: 4px; }

  .chart .cbody { display: flex; align-items: stretch; gap: 3px; }

  .chart .yl {
    writing-mode: vertical-rl;
    transform: rotate(180deg);
    text-align: center;
    font-size: 14px;
    padding: 0 2px;
  }

  .chart .cplot { position: relative; flex: 1 1 auto; min-width: 0; }

  .chart svg {
    display: block;
    width: 100%;
    height: auto;
    touch-action: none;
    cursor: crosshair;
  }

  .chart .xl { text-align: center; font-size: 14px; margin-top: 2px; }

  .chart .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 2px 16px;
    justify-content: center;
    margin-top: 6px;
    font-size: 13.5px;
  }

  .chart .legend span { display: inline-flex; align-items: center; gap: 6px; }

  .chart .legend i {
    width: 20px;
    height: 0;
    border-top-width: 2px;
    display: inline-block;
  }

  .chart .chint {
    text-align: center;
    font-size: 12.5px;
    font-style: italic;
    color: var(--muted);
    margin-top: 4px;
  }

  .chart .tip {
    position: absolute;
    pointer-events: none;
    z-index: 3;
    background: rgba(255, 255, 255, 0.97);
    border: 1px solid var(--mint-line);
    border-radius: 3px;
    padding: 5px 8px;
    font-size: 13px;
    line-height: 1.4;
    white-space: nowrap;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.09);
  }

  .chart .tip b { font-weight: normal; color: var(--muted); }

  /* Quantity symbols carry subscripts; the default leading pushes
     them far enough from the stem to read as a separate word. */
  .chart sub, .chart sup { font-size: 0.72em; line-height: 0; }

  .chart .readout {
    margin-top: 8px;
    border-top: 1px solid var(--mint-line);
    padding-top: 7px;
    font-size: 13.5px;
  }

  .chart .prow {
    display: flex;
    align-items: baseline;
    gap: 10px;
    padding: 2px 0;
  }

  .chart .prow label {
    display: flex;
    align-items: baseline;
    gap: 5px;
    margin: 0;
    white-space: nowrap;
    color: var(--muted);
  }

  .chart .prow b { font-weight: normal; color: var(--ink); }

  .chart .prow input {
    width: 92px;
    padding: 2px 5px;
    font-family: inherit;
    font-size: 13.5px;
    border: 1px solid var(--mint-line);
    border-radius: 2px;
    background: #ffffff;
    color: var(--ink);
  }

  .chart .pout { color: var(--ink); }

  .chart .pout u { text-decoration: none; }

  h3.charts {
    margin: 18px 0 2px;
    font-size: 16px;
    font-weight: normal;
    color: var(--green-deep);
    border-bottom: 1px solid var(--mint-line);
    padding-bottom: 5px;
  }

  .chart-spec {
    border: 1px solid var(--mint-line);
    border-radius: 2px;
    background: var(--mint-pale);
    padding: 8px 10px 2px;
    margin-bottom: 9px;
  }

  .spechead {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 13.5px;
    color: var(--green-deep);
    margin-bottom: 6px;
  }

  button.drop, button.add {
    font-family: inherit;
    cursor: pointer;
    border: 1px solid var(--mint-line);
    border-radius: 2px;
    background: #ffffff;
    color: var(--green);
  }

  button.drop { font-size: 12.5px; padding: 1px 7px; }

  button.drop[disabled] { color: var(--muted); cursor: default; }

  button.add {
    font-size: 14px;
    padding: 4px 12px;
    margin-bottom: 14px;
  }

  .range { display: flex; gap: 8px; }

  .range input { flex: 1 1 0; min-width: 0; }

  .chart .tip u { text-decoration: none; }

  img.plot {
    max-width: 100%;
    border: 1px solid var(--mint-line);
    border-radius: 2px;
    background: #ffffff;
  }

  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }

  .chip {
    font-size: 14px;
    padding: 3px 10px;
    border: 1px solid var(--mint-line);
    border-radius: 11px;
    background: var(--mint-pale);
    color: var(--muted);
    cursor: pointer;
  }

  .chip.on { background: var(--mint-mid); color: var(--green-deep); border-color: var(--mint-mid); }

  .muted { color: var(--muted); font-style: italic; }

  .secnote {
    margin: -4px 0 7px;
    font-size: 13.5px;
    font-style: italic;
    color: var(--muted);
  }

  details.fold {
    margin-top: 16px;
    border-top: 1px solid var(--mint-line);
    padding-top: 9px;
  }

  details.fold summary {
    cursor: pointer;
    font-size: 16px;
    font-style: italic;
    color: var(--green);
    list-style: none;
    display: flex;
    align-items: baseline;
    gap: 7px;
  }

  details.fold summary::-webkit-details-marker { display: none; }

  details.fold summary::before {
    content: "▸";
    color: var(--mint-mid);
    font-style: normal;
    flex: none;
  }

  details.fold[open] summary::before { content: "▾"; }

  details.fold summary .count {
    color: var(--mint-mid);
    font-size: 13px;
    font-style: normal;
  }

  details.fold summary .count::before { content: "("; }
  details.fold summary .count::after  { content: ")"; }
  .spinner { color: var(--muted); font-style: italic; }

  footer {
    padding: 18px 32px 40px;
    color: var(--muted);
    font-size: 13.5px;
    font-style: italic;
  }
</style>
</head>
<body>

<header>
  <h1>MOS LUT</h1>
  <p>gm/ID design for GF180MCU, without writing any code</p>
  <div class="status" id="status">loading databases&hellip;</div>
</header>

<nav id="nav"></nav>

<main>
  <section id="tab-op" class="active">
    <div class="layout">
      <div class="panel">
        <h2>Operating point</h2>
        <div id="op-form"></div>
        <button class="run" onclick="runOp()">Look up</button>
      </div>
      <div class="panel">
        <h2>Result</h2>
        <div id="op-out"><p class="muted">Choose a bias and look it up.</p></div>
      </div>
    </div>
  </section>

  <section id="tab-size">
    <div class="layout">
      <div class="panel">
        <h2>Size a device</h2>
        <div id="size-form"></div>
        <button class="run" onclick="runSize()">Size it</button>
      </div>
      <div class="panel">
        <h2>Device</h2>
        <div id="size-out"><p class="muted">Give a current and an inversion level.</p></div>
      </div>
    </div>
  </section>

  <section id="tab-block">
    <div class="layout">
      <div class="panel">
        <h2>Circuit block</h2>
        <label><span class="name">Topology</span>
          <select id="block-pick" onchange="renderBlockForm()"></select>
        </label>
        <div id="block-form"></div>
        <button class="run" onclick="runBlock()">Analyse</button>
      </div>
      <div class="panel">
        <h2>Analysis</h2>
        <div id="block-out"><p class="muted">Pick a topology and analyse it.</p></div>
      </div>
    </div>
  </section>

  <section id="tab-plot">
    <div class="layout">
      <div class="panel">
        <h2>Plot</h2>
        <div id="plot-form"></div>
        <h3 class="charts">Charts</h3>
        <p class="secnote">One entry per chart, stacked top to bottom.
          Quantities in the same entry are overlaid.</p>
        <div id="plot-panels"></div>
        <button class="add" onclick="addPlotPanel()">add a chart</button>
        <button class="run" onclick="runPlot()">Draw</button>
      </div>
      <div class="panel">
        <h2>Figure</h2>
        <div id="plot-out"><p class="muted">Choose a plot and draw it.</p></div>
      </div>
    </div>
  </section>

  <section id="tab-compare">
    <div class="layout">
      <div class="panel">
        <h2>NFET against PFET</h2>
        <div id="cmp-form"></div>
        <button class="run" onclick="runCompare()">Compare</button>
      </div>
      <div class="panel">
        <h2>Comparison</h2>
        <div id="cmp-out"><p class="muted">Pick a bias point.</p></div>
      </div>
    </div>
  </section>

  <section id="tab-match">
    <div class="layout">
      <div class="panel">
        <h2>Matching</h2>
        <div id="match-form"></div>
        <button class="run" onclick="runMatch()">Choose a length</button>
      </div>
      <div class="panel">
        <h2>Length trade</h2>
        <div id="match-out"><p class="muted">Set a mismatch budget.</p></div>
      </div>
    </div>
  </section>

  <section id="tab-corner">
    <div class="layout">
      <div class="panel">
        <h2>Corners</h2>
        <label><span class="name">Topology</span>
          <select id="corner-pick" onchange="renderCornerForm()"></select>
        </label>
        <div id="corner-form"></div>
        <button class="run" onclick="runCorners()">Sweep corners</button>
      </div>
      <div class="panel">
        <h2>Envelope</h2>
        <div id="corner-out"><p class="muted">Needs more than one corner database to be interesting.</p></div>
      </div>
    </div>
  </section>
</main>

<footer id="footer"></footer>

<script>
let STATE = null;

const TABS = [
  ["op", "Operating point"],
  ["size", "Size a device"],
  ["block", "Circuit blocks"],
  ["plot", "Plots"],
  ["compare", "NFET / PFET"],
  ["match", "Matching"],
  ["corner", "Corners"],
];

function el(id) { return document.getElementById(id); }

function showTab(name) {
  document.querySelectorAll("section").forEach(s => s.classList.remove("active"));
  el("tab-" + name).classList.add("active");
  document.querySelectorAll("nav button").forEach(b => b.classList.remove("active"));
  el("nav-" + name).classList.add("active");
}

async function api(action, payload) {
  const response = await fetch("/api/" + action, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload || {}),
  });

  const body = await response.json();

  if (!response.ok) throw new Error(body.error || "request failed");

  return body;
}

function field(f) {
  const unit = f.unit ? ` <span class="unit">[${f.unit}]</span>` : "";
  const hint = f.hint ? `<span class="hint">${f.hint}</span>` : "";

  if (f.type === "choice" || f.type === "choices") {
    const chosen = f.type === "choices"
      ? (f.default || []) : [f.default];

    const opts = f.options.map(o =>
      `<option value="${o}"${chosen.includes(o) ? " selected" : ""}>${o}</option>`).join("");

    const many = f.type === "choices"
      ? ` multiple size="${Math.min(9, Math.max(4, f.options.length))}"` : "";

    return `<label><span class="name">${f.label}${unit}</span>
      <select data-name="${f.name}"${many}>${opts}</select>${hint}</label>`;
  }

  if (f.type === "text") {
    const hold = f.placeholder ? ` placeholder="${f.placeholder}"` : "";
    return `<label><span class="name">${f.label}${unit}</span>
      <input type="text" data-name="${f.name}" value="${f.default || ""}"${hold}>${hint}</label>`;
  }

  if (f.type === "range") {
    return `<label><span class="name">${f.label}${unit}</span>
      <div class="range">
        <input type="text" data-name="${f.names[0]}" placeholder="min">
        <input type="text" data-name="${f.names[1]}" placeholder="max">
      </div>${hint}</label>`;
  }

  const step = f.step || "any";
  return `<label><span class="name">${f.label}${unit}</span>
    <input type="number" step="${step}" data-name="${f.name}" value="${f.default}">${hint}</label>`;
}

function form(container, fields) {
  el(container).innerHTML = fields.map(field).join("");
}

function readForm(container) {
  const values = {};
  el(container).querySelectorAll("[data-name]").forEach(node => {
    // A multiple select answers with every option picked, not one.
    values[node.dataset.name] = node.multiple
      ? Array.from(node.selectedOptions).map(o => o.value)
      : node.value;
  });
  return values;
}

function rows(list) {
  if (!list || !list.length) return '<p class="muted">nothing to show</p>';
  return `<table>${list.map(r => {
    const at = r.at ? `<span class="at"> ${r.at}</span>` : "";
    return `<tr><td class="key">${r.label || r.key}${at}</td>
            <td class="val">${r.value}</td></tr>`;
  }).join("")}</table>`;
}

function sections(list) {
  if (!list || !list.length) return '<p class="muted">nothing to show</p>';

  return list.map(sec => {
    const note = sec.note ? `<p class="secnote">${sec.note}</p>` : "";
    const body = note + rows(sec.rows);

    if (sec.collapsed) {
      return `<details class="fold"><summary>${sec.title}
        <span class="count">${sec.rows.length}</span></summary>${body}</details>`;
    }

    return `<h3>${sec.title}</h3>${body}`;
  }).join("");
}

function messages(result) {
  let html = "";

  if (result.warnings && result.warnings.length) {
    html += `<div class="warn"><b>Warnings</b><ul>` +
      result.warnings.map(w => `<li>${w}</li>`).join("") + `</ul></div>`;
  }

  if (result.assumptions && result.assumptions.length) {
    html += `<div class="note"><b>Assumptions</b><ul>` +
      result.assumptions.map(a => `<li>${a}</li>`).join("") + `</ul></div>`;
  }

  return html;
}

function fail(container, error) {
  el(container).innerHTML = `<div class="error">${error.message}</div>`;
}

function busy(container) {
  el(container).innerHTML = '<p class="spinner">working&hellip;</p>';
}

function cornerField() {
  if (!STATE || STATE.corners.length < 2) return "";
  return field({
    name: "corner", label: "Corner", type: "choice",
    options: STATE.corners, default: STATE.nominal,
  });
}

/* ---------------------------------------------------------------- */

function deviceDefaults() {
  const n = STATE.devices.nfet.axes;
  return {
    L: Math.min(1.0, n.L.max * 1e6).toFixed(3),
    VDS: (n.VDS.min + (n.VDS.max - n.VDS.min) * 0.35).toFixed(2),
  };
}

function buildForms() {
  const d = deviceDefaults();

  el("op-form").innerHTML =
    field({name: "device", label: "Device", type: "choice", options: ["nfet", "pfet"]}) +
    field({name: "mode", label: "Specify by", type: "choice",
           options: ["gm_id", "vgs"], default: "gm_id"}) +
    field({name: "gm_id", label: "gm/ID", type: "number", unit: "1/V", default: 15}) +
    field({name: "VGS", label: "Gate voltage", type: "number", unit: "V", default: 0.9,
           hint: "used when specifying by vgs"}) +
    field({name: "L", label: "Length", type: "number", unit: "um", default: d.L}) +
    field({name: "VDS", label: "Drain voltage", type: "number", unit: "V", default: d.VDS}) +
    field({name: "VSB", label: "Body bias", type: "number", unit: "V", default: 0}) +
    field({name: "use_valid", label: "Restrict to valid region", type: "choice",
           options: ["no", "yes"]}) + cornerField();

  el("size-form").innerHTML =
    field({name: "device", label: "Device", type: "choice", options: ["nfet", "pfet"]}) +
    field({name: "ID", label: "Drain current", type: "number", unit: "uA", default: 100}) +
    field({name: "gm_id", label: "gm/ID", type: "number", unit: "1/V", default: 15}) +
    field({name: "L", label: "Length", type: "number", unit: "um", default: d.L}) +
    field({name: "VDS", label: "Drain voltage", type: "number", unit: "V", default: d.VDS}) +
    field({name: "VSB", label: "Body bias", type: "number", unit: "V", default: 0}) +
    cornerField();

  el("cmp-form").innerHTML =
    field({name: "gm_id", label: "gm/ID", type: "number", unit: "1/V", default: 10}) +
    field({name: "L", label: "Length", type: "number", unit: "um", default: d.L}) +
    field({name: "VDS", label: "Drain voltage", type: "number", unit: "V", default: d.VDS}) +
    field({name: "ID", label: "Matched current", type: "number", unit: "uA", default: 50}) +
    cornerField();

  el("match-form").innerHTML =
    field({name: "device", label: "Device", type: "choice", options: ["nfet", "pfet"]}) +
    field({name: "ID", label: "Drain current", type: "number", unit: "uA", default: 20}) +
    field({name: "gm_id", label: "gm/ID", type: "number", unit: "1/V", default: 10}) +
    field({name: "VDS", label: "Drain voltage", type: "number", unit: "V", default: d.VDS}) +
    field({name: "target", label: "Mismatch budget", type: "number", unit: "%", default: 2}) +
    cornerField();

  const quantities = STATE.devices.nfet.quantities;

  el("plot-form").innerHTML =
    field({name: "kind", label: "Sweep", type: "choice",
           options: Object.keys(STATE.plot_kinds), default: "vs_gmid"}) +
    field({name: "device", label: "Device", type: "choice",
           options: ["nfet", "pfet", "both"],
           hint: "both lays the NFET over the PFET on every sweep"}) +
    field({name: "x_quantity", label: "X axis", type: "choice",
           options: [SWEEP_ON_X].concat(quantities), default: SWEEP_ON_X,
           hint: "a quantity here plots one against another; each " +
                 "chart may override it"}) +
    field({name: "x_range", label: "X range", type: "range",
           names: ["x_min", "x_max"],
           hint: "blank reaches as far as the data does"}) +
    field({name: "VDS", label: "Drain voltage", type: "number", unit: "V", default: d.VDS,
           hint: "swept, not held, by the drain-voltage plot"}) +
    field({name: "VSB", label: "Body bias", type: "number", unit: "V", default: 0}) +
    field({name: "gm_id", label: "gm/ID", type: "number", unit: "1/V", default: 10,
           hint: "held by the length, drain and body-bias plots"}) +
    field({name: "size_by", label: "Report for", type: "choice",
           options: ["as characterised", "current", "width"],
           default: "as characterised"}) +
    field({name: "ID_at", label: "At current", type: "number", unit: "uA", default: 10,
           hint: "used when reporting for a current"}) +
    field({name: "W_at", label: "At width", type: "number", unit: "um", default: 10,
           hint: "used when reporting for a width"}) +
    field({name: "L_values", label: "Lengths", type: "text", unit: "um",
           default: "0.28, 1, 2",
           hint: "default for every chart; the length plot sweeps them all"})
    + cornerField();

  QUANTITY_OPTIONS = quantities;
  renderPlotPanels();

  const blockPick = el("block-pick");
  blockPick.innerHTML = STATE.blocks.map(b =>
    `<option value="${b}"${b === "ota_5t" ? " selected" : ""}>${b}</option>`).join("");

  const cornerPick = el("corner-pick");
  cornerPick.innerHTML = blockPick.innerHTML;

  renderBlockForm();
  renderCornerForm();
}

function renderBlockForm() {
  const name = el("block-pick").value;
  el("block-form").innerHTML =
    STATE.block_forms[name].map(field).join("") + cornerField();
}

function renderCornerForm() {
  const name = el("corner-pick").value;
  el("corner-form").innerHTML = STATE.block_forms[name].map(field).join("");
}

/* ---------------------------------------------------------------- */

async function runOp() {
  busy("op-out");
  try {
    const v = readForm("op-form");
    v.use_valid = v.use_valid === "yes";
    const r = await api("operating_point", v);
    el("op-out").innerHTML =
      `<p class="muted">${r.device}: gm/ID reachable here is
       ${r.gmid_range[0].toFixed(3)} to ${r.gmid_range[1].toFixed(3)} 1/V</p>` +
      (r.note ? `<div class="note">${r.note}</div>` : "") +
      sections(r.sections);
  } catch (e) { fail("op-out", e); }
}

async function runSize() {
  busy("size-out");
  try {
    const r = await api("size", readForm("size-form"));
    el("size-out").innerHTML =
      (r.note ? `<div class="note">${r.note}</div>` : "") +
      sections(r.sections);
  } catch (e) { fail("size-out", e); }
}

async function runBlock() {
  busy("block-out");
  try {
    const name = el("block-pick").value;
    const values = readForm("block-form");
    const corner = values.corner;
    delete values.corner;

    const r = await api("block", {block: name, values, corner});

    let html = `<p class="muted">${r.topology}</p>` + sections(r.sections);

    const devices = Object.entries(r.devices);

    if (devices.length) {
      html += `<details class="fold" open><summary>Devices
        <span class="count">${devices.length}</span></summary>` +
        devices.map(([instance, table]) => {
          const meta = (r.device_labels || {})[instance] || {};
          const role = meta.role
            ? `<span class="role">${meta.role}</span>` : "";
          return `<h4>${meta.instances || instance}${role}</h4>` +
                 rows(table);
        }).join("") + `</details>`;
    }

    el("block-out").innerHTML = html + messages(r);
  } catch (e) { fail("block-out", e); }
}

// ----------------------------------------------------------------------
// The chart list
//
// A figure is a stack of charts, and each chart names the quantities it
// carries -- several in one chart are overlaid -- and optionally its own
// lengths. A chart that names no lengths uses the default on the left,
// so one entry drives the whole figure until a chart needs to differ.
// ----------------------------------------------------------------------

// Must match SWEEP_ON_X in ui.py, which reads it back as "no quantity".
const SWEEP_ON_X = "the swept variable";

let QUANTITY_OPTIONS = [];
let PLOT_PANELS = [blankPlotPanel()];

function blankPlotPanel() {
  return {
    quantities: [QUANTITY_OPTIONS[0] || "gm_gds"],
    lengths: "",
    device: "",
    x: "",
    xmin: "",
    xmax: "",
  };
}

function plotPanelMarkup(panel, index) {
  const options = QUANTITY_OPTIONS.map(name =>
    `<option value="${name}"${panel.quantities.includes(name) ? " selected" : ""}>` +
    `${name}</option>`).join("");

  const deviceOptions = ["", "nfet", "pfet", "both"].map(name =>
    `<option value="${name}"${name === panel.device ? " selected" : ""}>` +
    `${name === "" ? "as the figure" : name}</option>`).join("");

  const axisOptions = [""].concat([SWEEP_ON_X], QUANTITY_OPTIONS).map(name =>
    `<option value="${name}"${name === panel.x ? " selected" : ""}>` +
    `${name === "" ? "as the figure" : name}</option>`).join("");

  const size = Math.min(7, Math.max(4, QUANTITY_OPTIONS.length));

  return `<div class="chart-spec">
    <div class="spechead">
      <span>Chart ${index + 1}</span>
      <button class="drop" onclick="dropPlotPanel(${index})"
        ${PLOT_PANELS.length > 1 ? "" : "disabled"}>remove</button>
    </div>
    <label><span class="name">Quantities</span>
      <select multiple size="${size}" data-role="quantities">${options}</select>
      <span class="hint">ctrl-click for more than one; they are overlaid</span>
    </label>
    <label><span class="name">Lengths <span class="unit">[um]</span></span>
      <input type="text" data-role="lengths" value="${panel.lengths}"
        placeholder="the default above">
    </label>
    <label><span class="name">Device</span>
      <select data-role="device">${deviceOptions}</select>
    </label>
    <label><span class="name">X axis</span>
      <select data-role="x">${axisOptions}</select>
      <span class="hint">a chart with its own x axis takes its own
        range, since the one above is in another unit</span>
    </label>
    <label><span class="name">X range</span>
      <div class="range">
        <input type="text" data-role="xmin" value="${panel.xmin}" placeholder="min">
        <input type="text" data-role="xmax" value="${panel.xmax}" placeholder="max">
      </div>
    </label>
  </div>`;
}

function syncPlotPanels() {
  const rows = el("plot-panels").querySelectorAll(".chart-spec");

  if (!rows.length) return;

  const read = (row, role) => row.querySelector(`[data-role="${role}"]`).value;

  PLOT_PANELS = Array.from(rows).map(row => ({
    quantities: Array.from(
      row.querySelector('[data-role="quantities"]').selectedOptions
    ).map(option => option.value),
    lengths: read(row, "lengths"),
    device: read(row, "device"),
    x: read(row, "x"),
    xmin: read(row, "xmin"),
    xmax: read(row, "xmax"),
  }));
}

function renderPlotPanels() {
  el("plot-panels").innerHTML = PLOT_PANELS.map(plotPanelMarkup).join("");
}

function addPlotPanel() {
  // Read the form back first, or rebuilding it would discard whatever
  // the user has already picked.
  syncPlotPanels();

  PLOT_PANELS.push(blankPlotPanel());

  renderPlotPanels();
}

function dropPlotPanel(index) {
  syncPlotPanels();

  if (PLOT_PANELS.length <= 1) return;

  PLOT_PANELS.splice(index, 1);

  renderPlotPanels();
}


// ----------------------------------------------------------------------
// Charts
//
// The server sends the series behind a figure, not just its raster, so
// the plot can be hovered and zoomed. The matplotlib PNG comes along
// as well: it is the fallback for the contour maps, which do not
// survive the trip, and the thing to save when a figure is finished.
// ----------------------------------------------------------------------

let chartSeq = 0;

function niceStep(raw) {
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const n = raw / mag;

  if (n <= 1)   return 1 * mag;
  if (n <= 2)   return 2 * mag;
  if (n <= 2.5) return 2.5 * mag;
  if (n <= 5)   return 5 * mag;

  return 10 * mag;
}

function axisTicks(lo, hi, count) {
  if (!(hi > lo) || !isFinite(lo) || !isFinite(hi)) {
    return {step: 1, values: []};
  }

  const step = niceStep((hi - lo) / count);
  const values = [];

  for (let t = Math.ceil(lo / step - 1e-9) * step;
       t <= hi + step * 1e-9;
       t += step) {
    values.push(Math.abs(t) < step * 1e-9 ? 0 : t);
  }

  return {step, values};
}

function tickDecimals(step) {
  const exponent = Math.floor(Math.log10(step));
  const mantissa = step / Math.pow(10, exponent);

  // niceStep yields a 1, 2, 2.5 or 5 mantissa; only 2.5 needs a digit
  // the exponent does not already imply.
  const half = Math.abs(mantissa - 2.5) < 1e-9 ? 1 : 0;

  return Math.min(6, Math.max(0, -exponent + half));
}

function tickLabel(v, step) {
  if (v === 0) return "0";

  const size = Math.abs(v);

  if (size >= 1e6 || size < 1e-4) return v.toExponential(1);

  return v.toFixed(tickDecimals(step));
}

function readout(v) {
  if (v === null || v === undefined || !isFinite(v)) return "-";
  if (v === 0) return "0";

  const size = Math.abs(v);

  if (size >= 1e6 || size < 1e-4) return v.toExponential(4);

  return String(Number(v.toPrecision(6)));
}

function interpAt(series, x) {
  const xs = series.x;
  const ys = series.y;

  for (let i = 1; i < xs.length; i++) {
    const a = xs[i - 1];
    const b = xs[i];

    if (a === null || b === null) continue;

    if (x < Math.min(a, b) || x > Math.max(a, b)) continue;

    const ya = ys[i - 1];
    const yb = ys[i];

    if (ya === null || yb === null) continue;

    return b === a ? ya : ya + (yb - ya) * (x - a) / (b - a);
  }

  return null;
}

function crossingsAt(series, y) {
  const xs = series.x;
  const ys = series.y;
  const found = [];

  for (let i = 1; i < xs.length; i++) {
    const ya = ys[i - 1];
    const yb = ys[i];

    if (ya === null || yb === null) continue;

    // Same side of the level on both ends: no crossing in between.
    if ((ya - y) * (yb - y) > 0) continue;

    const xa = xs[i - 1];
    const xb = xs[i];

    if (xa === null || xb === null) continue;

    const at = yb === ya ? xa : xa + (xb - xa) * (y - ya) / (yb - ya);

    // A sample sitting exactly on the level belongs to both of the
    // segments that meet there, and is only one crossing.
    const seen = found.some(
      other => Math.abs(other - at) <= 1e-9 * (Math.abs(at) || 1)
    );

    if (!seen) found.push(at);
  }

  return found;
}

function unitOf(label) {
  // Axis labels are built as "symbol [unit]", so the unit a readout
  // should carry is the last bracketed run.
  const open = (label || "").lastIndexOf("[");
  const close = (label || "").lastIndexOf("]");

  return open >= 0 && close > open ? label.slice(open + 1, close) : "";
}

function makeChart(host, panel) {
  const id = ++chartSeq;
  const hasY2 = panel.series.some(s => s.axis === "y2");

  // Marker sets sample a line that is already there, so a readout over
  // them would report the same curve twice.
  const lineSeries = panel.series.filter(s => s.kind !== "points");

  const wrap = document.createElement("div");
  wrap.className = "chart";

  wrap.innerHTML =
    (panel.title ? `<div class="ct">${panel.title}</div>` : "") +
    `<div class="cbody">
       <div class="yl">${panel.ylabel || ""}</div>
       <div class="cplot"><svg></svg><div class="tip" hidden></div></div>` +
    (hasY2 ? `<div class="yl">${panel.y2label || ""}</div>` : "") +
    `</div>
     <div class="xl">${panel.xlabel || ""}</div>
     <div class="legend"></div>
     <div class="readout"></div>
     <div class="chint">drag to zoom &middot; double-click to reset</div>`;

  host.appendChild(wrap);

  const svg = wrap.querySelector("svg");
  const tip = wrap.querySelector(".tip");
  const plotBox = wrap.querySelector(".cplot");

  wrap.querySelector(".legend").innerHTML = panel.series
    .filter(s => s.label)
    .map(s => `<span><i style="border-top-color:${s.color};border-top-style:` +
              `${s.dash ? "dashed" : "solid"}"></i>${s.label}</span>`)
    .join("");

  // -- extents ---------------------------------------------------------

  function baseRange(axis) {
    let lo = Infinity;
    let hi = -Infinity;

    for (const s of panel.series) {
      if (axis !== "x" && s.axis !== axis) continue;

      const values = axis === "x" ? s.x : s.y;
      const partner = axis === "x" ? s.y : s.x;

      for (let i = 0; i < values.length; i++) {
        const v = values[i];

        // A point is only on the plot if both of its coordinates are.
        if (v === null || partner[i] === null || !isFinite(v)) continue;

        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
    }

    if (!isFinite(lo) || !isFinite(hi)) return [0, 1];

    // A flat series spans only floating-point noise, which would put
    // every tick on the same number to six decimals.
    if (hi - lo <= 1e-9 * Math.max(Math.abs(lo), Math.abs(hi))) {
      const pad = (Math.abs(lo) || 1) * 0.05;
      return [lo - pad, hi + pad];
    }

    const pad = (hi - lo) * 0.04;

    return [lo - pad, hi + pad];
  }

  const base = {
    x: baseRange("x"),
    y: baseRange("y"),
    y2: hasY2 ? baseRange("y2") : [0, 1],
  };

  let view = {x: base.x.slice(), y: base.y.slice(), y2: base.y2.slice()};
  let geom = null;
  let drag = null;

  // A typed x or y value, kept until it is cleared.
  const probe = {x: null, y: null, y2: null};

  // -- drawing ---------------------------------------------------------

  function draw() {
    const width = plotBox.clientWidth;

    if (!width) return;

    const height = Math.max(250, Math.min(430, Math.round(width * 0.62)));

    // Ticks depend only on the value range, so they can be laid out
    // before the pixel frame -- which lets the gutters be sized to the
    // labels that actually have to fit in them.
    const xt = axisTicks(view.x[0], view.x[1], 7);
    const yt = axisTicks(view.y[0], view.y[1], 6);
    const y2t = hasY2 ? axisTicks(view.y2[0], view.y2[1], 6) : null;

    const gutter = ticks =>
      Math.max(
        18,
        Math.min(96, 12 + 6.6 * Math.max(
          0, ...ticks.values.map(t => tickLabel(t, ticks.step).length)
        ))
      );

    const x0 = gutter(yt);
    const x1 = width - (y2t ? gutter(y2t) : 12);
    const y0 = 10;
    const y1 = height - 26;

    if (x1 <= x0 || y1 <= y0) return;

    const sx = v => x0 + (v - view.x[0]) / (view.x[1] - view.x[0]) * (x1 - x0);

    const sy = (v, axis) => {
      const r = axis === "y2" ? view.y2 : view.y;
      return y1 - (v - r[0]) / (r[1] - r[0]) * (y1 - y0);
    };

    geom = {x0, x1, y0, y1, sx, sy, width, height};

    let out = `<defs><clipPath id="cc${id}">` +
      `<rect x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}"/>` +
      `</clipPath></defs>`;

    out += `<g stroke="#c7e3d6" stroke-width="1">`;

    for (const t of xt.values) {
      out += `<line x1="${sx(t)}" y1="${y0}" x2="${sx(t)}" y2="${y1}"/>`;
    }

    for (const t of yt.values) {
      out += `<line x1="${x0}" y1="${sy(t, "y")}" x2="${x1}" y2="${sy(t, "y")}"/>`;
    }

    out += `</g>`;

    out += `<rect x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}"` +
           ` fill="none" stroke="#1d332b" stroke-width="1"/>`;

    out += `<g font-size="12" fill="#1d332b">`;

    for (const t of xt.values) {
      out += `<text x="${sx(t)}" y="${y1 + 17}" text-anchor="middle">` +
             `${tickLabel(t, xt.step)}</text>`;
    }

    for (const t of yt.values) {
      out += `<text x="${x0 - 6}" y="${sy(t, "y") + 4}" text-anchor="end">` +
             `${tickLabel(t, yt.step)}</text>`;
    }

    if (y2t) {
      for (const t of y2t.values) {
        out += `<text x="${x1 + 6}" y="${sy(t, "y2") + 4}" text-anchor="start">` +
               `${tickLabel(t, y2t.step)}</text>`;
      }
    }

    out += `</g><g clip-path="url(#cc${id})">`;

    for (const s of panel.series) {
      if (s.kind === "points") {
        for (let i = 0; i < s.x.length; i++) {
          if (s.x[i] === null || s.y[i] === null) continue;

          out += `<circle cx="${sx(s.x[i]).toFixed(1)}"` +
                 ` cy="${sy(s.y[i], s.axis).toFixed(1)}" r="3" fill="${s.color}"/>`;
        }

        continue;
      }

      let d = "";
      let pen = false;

      for (let i = 0; i < s.x.length; i++) {
        if (s.x[i] === null || s.y[i] === null) {
          // A gap in the sweep lifts the pen instead of drawing across it.
          pen = false;
          continue;
        }

        d += (pen ? "L" : "M") + sx(s.x[i]).toFixed(1) + " " +
             sy(s.y[i], s.axis).toFixed(1) + " ";
        pen = true;
      }

      out += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="1.6"` +
             (s.dash ? ` stroke-dasharray="${s.dash}"` : "") + `/>`;
    }

    let probes = "";

    if (probe.x !== null) {
      const px = sx(probe.x);

      probes += `<line x1="${px}" y1="${y0}" x2="${px}" y2="${y1}"` +
                ` stroke="#8a5a1f" stroke-width="1.2" stroke-dasharray="5 3"/>`;

      for (const s of lineSeries) {
        const value = interpAt(s, probe.x);

        if (value === null) continue;

        probes += `<circle cx="${px}" cy="${sy(value, s.axis)}" r="4.5"` +
                  ` fill="#ffffff" stroke="${s.color}" stroke-width="2.2"/>`;
      }
    }

    for (const axis of ["y", "y2"]) {
      if (probe[axis] === null) continue;

      const py = sy(probe[axis], axis);

      probes += `<line x1="${x0}" y1="${py}" x2="${x1}" y2="${py}"` +
                ` stroke="#8a5a1f" stroke-width="1.2" stroke-dasharray="5 3"/>`;

      for (const s of lineSeries) {
        if ((s.axis || "y") !== axis) continue;

        for (const at of crossingsAt(s, probe[axis])) {
          probes += `<circle cx="${sx(at)}" cy="${py}" r="4.5"` +
                    ` fill="#ffffff" stroke="${s.color}" stroke-width="2.2"/>`;
        }
      }
    }

    out += `${probes}</g><g class="hover"></g>` +
           `<rect class="zoom" fill="rgba(47,107,82,0.13)" stroke="#2f6b52"` +
           ` stroke-dasharray="3 3" visibility="hidden"/>`;

    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("width", width);
    svg.setAttribute("height", height);
    svg.innerHTML = out;
  }

  // -- pointer ---------------------------------------------------------

  function at(evt) {
    const r = svg.getBoundingClientRect();

    return {
      px: (evt.clientX - r.left) * (geom.width / r.width),
      py: (evt.clientY - r.top) * (geom.height / r.height),
    };
  }

  function inside(px, py) {
    return px >= geom.x0 && px <= geom.x1 && py >= geom.y0 && py <= geom.y1;
  }

  function clearHover() {
    const layer = svg.querySelector(".hover");

    if (layer) layer.innerHTML = "";

    tip.hidden = true;
  }

  function hover(px, py) {
    const xv = view.x[0] +
      (px - geom.x0) / (geom.x1 - geom.x0) * (view.x[1] - view.x[0]);

    const hits = [];

    for (const s of panel.series) {
      let best = -1;
      let bestGap = Infinity;

      for (let i = 0; i < s.x.length; i++) {
        if (s.x[i] === null || s.y[i] === null) continue;

        const gap = Math.abs(s.x[i] - xv);

        if (gap < bestGap) { bestGap = gap; best = i; }
      }

      if (best >= 0) hits.push({s, i: best});
    }

    if (!hits.length) { clearHover(); return; }

    // The readout snaps to a sample, so every number shown is one the
    // sweep actually produced rather than an interpolation.
    let lead = hits[0];

    for (const h of hits) {
      if (Math.abs(h.s.x[h.i] - xv) < Math.abs(lead.s.x[lead.i] - xv)) lead = h;
    }

    const xShown = lead.s.x[lead.i];
    const cx = geom.sx(xShown);

    // Series sampled on a coarser grid -- the characterised lengths
    // under a continuous sweep -- only report where they have a point,
    // so one x heading never stands over values taken at another x.
    const near = hits.filter(h => Math.abs(geom.sx(h.s.x[h.i]) - cx) <= 3.5);

    let marks = `<line x1="${cx}" y1="${geom.y0}" x2="${cx}" y2="${geom.y1}"` +
                ` stroke="#5f7d70" stroke-width="1" stroke-dasharray="3 3"/>`;

    for (const h of near) {
      const cy = geom.sy(h.s.y[h.i], h.s.axis);

      if (cy < geom.y0 || cy > geom.y1) continue;

      marks += `<circle cx="${geom.sx(h.s.x[h.i])}" cy="${cy}" r="4.5"` +
               ` fill="#ffffff" stroke="${h.s.color}" stroke-width="2"/>`;
    }

    svg.querySelector(".hover").innerHTML = marks;

    const rows = near.map(h => {
      const name = h.s.label ||
        (h.s.kind === "points" ? "characterised" : (panel.ylabel || "value"));

      return `<u style="color:${h.s.color}">&#9632;</u> ${name}: ` +
             `${readout(h.s.y[h.i])}`;
    });

    tip.innerHTML = `<b>${panel.xlabel || "x"}</b> ${readout(xShown)}<br>` +
                    rows.join("<br>");
    tip.hidden = false;

    let lx = px + 16;
    let ly = py - 12;

    if (lx + tip.offsetWidth > geom.width) lx = px - tip.offsetWidth - 16;
    if (ly + tip.offsetHeight > geom.height) ly = geom.height - tip.offsetHeight;

    tip.style.left = Math.max(0, lx) + "px";
    tip.style.top = Math.max(0, ly) + "px";
  }

  svg.addEventListener("pointerdown", evt => {
    if (!geom) return;

    const {px, py} = at(evt);

    if (!inside(px, py)) return;

    drag = {px, py};
    clearHover();

    // Capture keeps the drag alive past the edge of the plot; a pointer
    // that cannot be captured is not a reason to refuse the zoom.
    try { svg.setPointerCapture(evt.pointerId); } catch (e) {}
  });

  svg.addEventListener("pointermove", evt => {
    if (!geom) return;

    const {px, py} = at(evt);

    if (drag) {
      const box = svg.querySelector(".zoom");

      if (box) {
        box.setAttribute("x", Math.min(drag.px, px));
        box.setAttribute("y", Math.min(drag.py, py));
        box.setAttribute("width", Math.abs(px - drag.px));
        box.setAttribute("height", Math.abs(py - drag.py));
        box.setAttribute("visibility", "visible");
      }

      return;
    }

    if (inside(px, py)) hover(px, py); else clearHover();
  });

  svg.addEventListener("pointerup", evt => {
    if (!drag || !geom) return;

    const {px, py} = at(evt);
    const from = drag;

    drag = null;

    const box = svg.querySelector(".zoom");

    if (box) box.setAttribute("visibility", "hidden");

    // A stray click is not a zoom.
    if (Math.abs(px - from.px) < 6 || Math.abs(py - from.py) < 6) return;

    const spanX = r => [
      r[0] + (Math.min(from.px, px) - geom.x0) / (geom.x1 - geom.x0) * (r[1] - r[0]),
      r[0] + (Math.max(from.px, px) - geom.x0) / (geom.x1 - geom.x0) * (r[1] - r[0]),
    ];

    const spanY = r => [
      r[0] + (geom.y1 - Math.max(from.py, py)) / (geom.y1 - geom.y0) * (r[1] - r[0]),
      r[0] + (geom.y1 - Math.min(from.py, py)) / (geom.y1 - geom.y0) * (r[1] - r[0]),
    ];

    view = {x: spanX(view.x), y: spanY(view.y), y2: hasY2 ? spanY(view.y2) : view.y2};

    draw();
  });

  svg.addEventListener("pointerleave", clearHover);

  svg.addEventListener("dblclick", () => {
    view = {x: base.x.slice(), y: base.y.slice(), y2: base.y2.slice()};
    draw();
  });

  // -- readout ---------------------------------------------------------
  //
  // Type an x and read every curve's y off it; type a y and read back
  // the x where each curve crosses it, which a curve may do more than
  // once. Both answers come from the samples already on the page, so
  // they need no round trip.

  function seriesName(s) {
    if (s.label) return s.label;

    return ((s.axis || "y") === "y2" ? panel.y2label : panel.ylabel)
      || "value";
  }

  const sides = ["y", "y2"].filter(
    axis => lineSeries.some(s => (s.axis || "y") === axis)
  );

  wrap.querySelector(".readout").innerHTML = [
    `<div class="prow"><label>at <b>${panel.xlabel || "x"}</b>` +
    ` <input type="text" data-probe="x" placeholder="value"></label>` +
    `<span class="pout" data-out="x"></span></div>`,
  ].concat(sides.map(axis => {
    const name = (axis === "y2" ? panel.y2label : panel.ylabel) || axis;

    return `<div class="prow"><label>at <b>${name}</b>` +
      ` <input type="text" data-probe="${axis}" placeholder="value"></label>` +
      `<span class="pout" data-out="${axis}"></span></div>`;
  })).join("");

  function report(which) {
    const out = wrap.querySelector(`[data-out="${which}"]`);

    if (probe[which] === null) { out.innerHTML = ""; return; }

    const shown = (value, unit) =>
      readout(value) + (unit ? ` ${unit}` : "");

    if (which === "x") {
      out.innerHTML = lineSeries.map(s => {
        const value = interpAt(s, probe.x);
        const axis = (s.axis || "y") === "y2" ? panel.y2label : panel.ylabel;

        return `<u style="color:${s.color}">&#9632;</u> ${seriesName(s)}: ` +
               (value === null
                 ? "past the end of the curve"
                 : shown(value, unitOf(axis)));
      }).join("<br>");

      return;
    }

    // Answering with an x means the number carries the x axis unit.
    const unit = unitOf(panel.xlabel);

    out.innerHTML = lineSeries
      .filter(s => (s.axis || "y") === which)
      .map(s => {
        const at = crossingsAt(s, probe[which]);

        return `<u style="color:${s.color}">&#9632;</u> ${seriesName(s)}: ` +
               (at.length
                 ? at.map(value => shown(value, unit)).join(", ")
                 : "no crossing");
      }).join("<br>");
  }

  wrap.querySelectorAll("[data-probe]").forEach(input => {
    input.addEventListener("input", () => {
      const text = input.value.trim();
      const value = text === "" ? NaN : Number(text);

      probe[input.dataset.probe] = isFinite(value) ? value : null;

      report(input.dataset.probe);
      draw();
    });
  });

  if (window.ResizeObserver) {
    new ResizeObserver(() => draw()).observe(plotBox);
  }

  draw();

  return {draw};
}

function renderFigure(id, r) {
  const host = el(id);

  host.innerHTML = "";

  if (!r.chart || !r.chart.panels || !r.chart.panels.length) {
    host.innerHTML = `<img class="plot" src="data:image/png;base64,${r.png}">`;
    return;
  }

  const bar = document.createElement("div");

  bar.className = "figbar";
  bar.innerHTML =
    `<span class="chip on" data-view="live">interactive</span>` +
    `<span class="chip" data-view="png">image</span>` +
    `<a class="dl" download="moslut-plot.png"` +
    ` href="data:image/png;base64,${r.png}">download PNG</a>`;

  const live = document.createElement("div");

  const img = document.createElement("img");

  img.className = "plot";
  img.src = "data:image/png;base64," + r.png;
  img.hidden = true;

  host.appendChild(bar);
  host.appendChild(live);
  host.appendChild(img);

  const charts = r.chart.panels.map(panel => makeChart(live, panel));

  bar.querySelectorAll(".chip").forEach(chip => {
    chip.onclick = () => {
      bar.querySelectorAll(".chip").forEach(c => c.classList.remove("on"));
      chip.classList.add("on");

      const raster = chip.dataset.view === "png";

      live.hidden = raster;
      img.hidden = !raster;

      // The charts measure themselves, so they redraw once visible.
      if (!raster) charts.forEach(c => c.draw());
    };
  });
}

async function runPlot() {
  busy("plot-out");
  try {
    syncPlotPanels();

    const v = readForm("plot-form");

    v.panels = PLOT_PANELS.map(panel => ({
      quantities: panel.quantities,
      L_values: panel.lengths,
      device: panel.device,
      x_quantity: panel.x,
      x_min: panel.xmin,
      x_max: panel.xmax,
    }));

    const r = await api("plot", v);
    renderFigure("plot-out", r);
  } catch (e) { fail("plot-out", e); }
}

async function runCompare() {
  busy("cmp-out");
  try {
    const r = await api("compare", readForm("cmp-form"));
    const table = list =>
      `<table><tr><th>quantity</th><th>NFET</th><th>PFET</th><th>N/P</th></tr>` +
      list.map(x =>
        `<tr><td class="key">${x.label || x.key}</td><td>${x.nfet}</td>
         <td>${x.pfet}</td><td class="num">${x.ratio}</td></tr>`).join("") +
      `</table>`;

    el("cmp-out").innerHTML =
      "<h3>Matched sizing</h3>" + rows(r.summary) +
      r.groups.map(sec => {
        if (sec.collapsed) {
          return `<details class="fold"><summary>${sec.title}
            <span class="count">${sec.rows.length}</span></summary>` +
            table(sec.rows) + `</details>`;
        }
        return `<h3>${sec.title}</h3>` + table(sec.rows);
      }).join("");
  } catch (e) { fail("cmp-out", e); }
}

async function runMatch() {
  busy("match-out");
  try {
    const r = await api("matching", readForm("match-form"));
    const head = r.columns.map(c =>
      `<th>${c.label}${c.unit ? ` <span class="unit">[${c.unit}]</span>` : ""}` +
      `${c.note ? `<span class="at"> ${c.note}</span>` : ""}</th>`).join("");

    el("match-out").innerHTML =
      "<h3>Shortest length that meets the budget</h3>" + rows(r.headline) +
      "<h3>The whole trade</h3>" +
      (r.note ? `<div class="note">${r.note}</div>` : "") +
      `<table><tr>${head}</tr>` +
      r.table.map(x =>
        `<tr>` + r.columns.map(c =>
          `<td class="num">${x[c.key]}</td>`).join("") + `</tr>`).join("") +
      `</table>`;
  } catch (e) { fail("match-out", e); }
}

async function runCorners() {
  busy("corner-out");
  try {
    const name = el("corner-pick").value;
    const r = await api("corners", {block: name, values: readForm("corner-form")});

    let html = `<p class="muted">${r.topology} across
      ${r.corners.join(", ")} (nominal ${r.nominal})</p>`;

    if (r.corners.length < 2) {
      html += `<div class="note">Only one corner database is present, so
        every spread below is zero by construction. Build the others with
        <b>scripts/run_corners.sh</b> to get a real envelope.</div>`;
    }

    html += `<div class="note">Spread is
      (max &minus; min) as a fraction of the nominal corner.</div>`;

    html += r.sections.map(sec => {
      const body =
        `<table><tr><th>metric</th><th>min</th><th>at</th><th>nominal</th>
         <th>max</th><th>at</th><th>spread</th></tr>` +
        sec.rows.map(x =>
          `<tr><td class="key">${x.label || x.key}</td><td>${x.min}</td>
           <td class="muted">${x.min_corner}</td><td>${x.nominal}</td>
           <td>${x.max}</td><td class="muted">${x.max_corner}</td>
           <td class="num">${x.spread}</td></tr>`).join("") + `</table>`;

      if (sec.collapsed) {
        return `<details class="fold"><summary>${sec.title}
          <span class="count">${sec.rows.length}</span></summary>${body}</details>`;
      }

      return `<h3>${sec.title}</h3>${body}`;
    }).join("");

    const failed = Object.entries(r.failures);

    if (failed.length) {
      html += `<div class="warn"><b>Corners that could not be biased</b><ul>` +
        failed.map(([c, m]) => `<li><b>${c}</b>: ${m}</li>`).join("") + `</ul></div>`;
    }

    el("corner-out").innerHTML = html;
  } catch (e) { fail("corner-out", e); }
}

/* ---------------------------------------------------------------- */

async function boot() {
  el("nav").innerHTML = TABS.map(([id, label]) =>
    `<button id="nav-${id}" class="${id === 'op' ? 'active' : ''}"
      onclick="showTab('${id}')">${label}</button>`).join("");

  try {
    STATE = await api("state");
  } catch (e) {
    el("status").innerHTML = `<span style="color:var(--error)">${e.message}</span>`;
    return;
  }

  const n = STATE.devices.nfet;
  const p = STATE.devices.pfet;

  el("status").innerHTML =
    `<b>${n.technology}</b> at ${STATE.VDD} V &middot; ` +
    `${n.model} / ${p.model} &middot; ` +
    `L ${(n.axes.L.min * 1e6).toFixed(3)}&ndash;${(n.axes.L.max * 1e6).toFixed(3)} um ` +
    `(${n.axes.L.count}) &middot; VDS ${n.axes.VDS.min.toFixed(2)}&ndash;${n.axes.VDS.max.toFixed(2)} V &middot; ` +
    `corners: <b>${STATE.corners.join(", ")}</b> &middot; ${n.dtype}` +
    (n.extended ? " &middot; <b>overlap and junction capacitance included</b>" : "");

  el("footer").innerHTML =
    `W drawn ${(n.W * 1e6).toFixed(3)} um, effective ` +
    `${(n.W_eff * 1e6).toFixed(3)} um (NFET) and ` +
    `${(p.W_eff * 1e6).toFixed(3)} um (PFET). ` +
    `Mismatch A_VT ${(STATE.constants.avt_n * 1e9).toFixed(2)} mV&middot;um (N) / ` +
    `${(STATE.constants.avt_p * 1e9).toFixed(2)} (P), from the PDK. ` +
    `Databases in ${STATE.data_dir}.`;

  buildForms();
}

boot();
</script>
</body>
</html>
"""
