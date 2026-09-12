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

  if (f.type === "choice") {
    const opts = f.options.map(o =>
      `<option value="${o}"${o === f.default ? " selected" : ""}>${o}</option>`).join("");
    return `<label><span class="name">${f.label}${unit}</span>
      <select data-name="${f.name}">${opts}</select>${hint}</label>`;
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
    values[node.dataset.name] = node.value;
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
    field({name: "kind", label: "Plot", type: "choice",
           options: Object.keys(STATE.plot_kinds), default: "vs_gmid"}) +
    field({name: "device", label: "Device", type: "choice", options: ["nfet", "pfet"]}) +
    field({name: "quantity", label: "Quantity", type: "choice",
           options: quantities, default: "gm_gds"}) +
    field({name: "VDS", label: "Drain voltage", type: "number", unit: "V", default: d.VDS}) +
    field({name: "VSB", label: "Body bias", type: "number", unit: "V", default: 0}) +
    field({name: "gm_id", label: "gm/ID", type: "number", unit: "1/V", default: 10,
           hint: "for length and body-bias plots"}) +
    field({name: "L_values", label: "Lengths", type: "number", unit: "um", default: 0,
           hint: "ignored; lengths are chosen below"}) + cornerField();

  // Replace the placeholder length input with real chips.
  const lengthLabel = el("plot-form").querySelector('[data-name="L_values"]').closest("label");
  const picks = [0.28, 0.4, 0.6, 1.0, 1.5, 2.0];
  lengthLabel.outerHTML =
    `<label><span class="name">Lengths <span class="unit">[um]</span></span>
      <div class="chips" id="plot-lengths">` +
      picks.map((p, i) =>
        `<span class="chip${i % 2 === 0 ? " on" : ""}" onclick="this.classList.toggle('on')">${p}</span>`
      ).join("") + `</div></label>`;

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

async function runPlot() {
  busy("plot-out");
  try {
    const v = readForm("plot-form");
    v.L_values = Array.from(
      el("plot-lengths").querySelectorAll(".chip.on")
    ).map(c => parseFloat(c.textContent));

    if (!v.L_values.length) v.L_values = [1.0];

    const r = await api("plot", v);
    el("plot-out").innerHTML = `<img class="plot" src="data:image/png;base64,${r.png}">`;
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
