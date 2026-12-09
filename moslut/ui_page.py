"""
The single-page front end for moslut.ui.

It is kept as one string, apart from what it loads from moslut/static
(KaTeX, which sets its equations, and the drawings of the devices and
the blocks). The page renders its own controls from the form
descriptions the server sends, so adding a block or a parameter needs no
change here.
"""

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MOSLUT</title>
<link rel="stylesheet" href="static/katex/katex.min.css">
<script src="static/katex/katex.min.js"></script>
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

  /* The tables set aside for newer ones, one line until it is opened. */
  .status details.aside summary {
    cursor: pointer;
    list-style: none;
    font-style: italic;
  }

  .status details.aside summary::-webkit-details-marker { display: none; }
  .status details.aside summary::before { content: "\25B8  "; color: var(--mint-mid); }
  .status details.aside[open] summary::before { content: "\25BE  "; }
  .status details.aside div { margin-left: 14px; font-size: 13px; }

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

  .panel h4 .role, .fold summary .role {
    color: var(--muted);
    font-style: italic;
    font-size: 13.5px;
    margin-left: 8px;
  }

  .panel h4 .role::before, .fold summary .role::before { content: "\00b7  "; }

  /* Assumptions and warnings carry equations, so we give them more
     room and keep the symbols from crowding. */
  .note ul li, .warn ul li { margin-bottom: 4px; line-height: 1.55; }
  .note sub, .warn sub { font-size: 0.72em; }

  .panel h3 {
    margin: 20px 0 8px;
    font-size: 16px;
    font-weight: normal;
    font-style: italic;
    color: var(--green);
  }

  /* A field is its name, with its unit and its help, over its control. */
  .field {
    display: block;
    margin-bottom: 11px;
    font-size: 15px;
  }

  .field[hidden] { display: none; }

  .field .name { display: block; color: var(--muted); margin-bottom: 3px; }
  .field .name label { cursor: pointer; }
  .field .unit { color: var(--mint-mid); font-style: italic; }
  .field .hint {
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
  td.num, th.num { text-align: right; }
  th.num { padding-left: 12px; }

  /* The length Matching chose, in the table of every length. */
  tr.chosen td { background: var(--mint-soft); color: var(--green-deep); }

  /* The tables of the sections of one result share their columns, so a
     column lines up from one section to the next whatever it holds. */
  table.calc, table.env { table-layout: fixed; }
  table.calc tr:first-child > :first-child { width: 40%; }
  table.env td, table.env th { overflow-wrap: anywhere; }
  table.env col.key { width: 30%; }
  table.env col.at { width: 9%; }
  table.env col.spread { width: 10%; }

  table.calc th {
    text-align: left;
    font-weight: normal;
    font-size: 13px;
    color: var(--muted);
    padding-bottom: 4px;
  }

  table.calc th.num { text-align: right; }

  td.key .at.given  { color: var(--green); opacity: 1; }
  td.key .at.solved { color: var(--green-deep); font-style: normal; opacity: 1; }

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

  /* Only the entry is a flex box, so that a label with subscripts stays
     one piece of text rather than a flex item per text node. */
  .chart .legend > span { display: inline-flex; align-items: center; gap: 6px; }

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

  /* Which traces are at the characterised width, and how they scale. */
  .chart .cnote {
    text-align: center;
    font-size: 13px;
    color: var(--green-deep);
    margin-top: 6px;
    line-height: 1.45;
  }

  .chart .cnote sub, .chart .cnote sup { font-size: 0.75em; }

  .plotnote {
    font-size: 13px;
    color: var(--green-deep);
    margin: 6px 0;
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

  /* Quantity symbols carry subscripts, and the default leading pushes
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

  /* A slot is a chooser beside a value: "gm/ID | 5:25". */
  .slot { display: flex; gap: 8px; }

  .slot select { flex: 0 0 42%; min-width: 0; }

  .slot input { flex: 1 1 0; min-width: 0; }

  .live { display: grid; grid-template-columns: 1fr; gap: 14px; }

  .live.cols2 { grid-template-columns: 1fr 1fr; }

  @media (max-width: 1100px) { .live.cols2 { grid-template-columns: 1fr; } }

  .chart-tabs { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-bottom: 12px; }

  /* Every button of the row is the same height, whatever it holds. */
  .ctab {
    font-family: inherit;
    font-size: 14px;
    min-width: 34px;
    height: 30px;
    box-sizing: border-box;
    line-height: 20px;
    margin: 0;
    padding: 4px 10px;
    border: 1px solid var(--mint-line);
    border-radius: 2px;
    background: var(--mint-pale);
    color: var(--muted);
    cursor: pointer;
  }

  .ctab.on { background: var(--mint-mid); color: var(--green-deep); border-color: var(--mint-mid); }

  .ctab.add { color: var(--green); }

  .ctab.drop { margin-left: auto; font-size: 12.5px; }

  .oprow { display: flex; gap: 8px; margin-bottom: 7px; }

  .oprow select { flex: 0 0 40%; min-width: 0; }

  .oprow input { flex: 1 1 0; min-width: 0; }

  /* A row's quantity, which opens the table of quantities. */
  .qbutton {
    flex: 0 0 40%;
    min-width: 0;
    font-family: inherit;
    font-size: 15px;
    text-align: left;
    padding: 6px 22px 6px 8px;
    border: 1px solid var(--mint-line);
    border-radius: 2px;
    background: var(--mint-pale);
    color: var(--ink);
    cursor: pointer;
    position: relative;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .qbutton::after {
    content: "\25BE";
    position: absolute;
    right: 8px;
    color: var(--muted);
  }
  .qbutton:focus, .qbutton[aria-expanded="true"] {
    outline: none;
    border-color: var(--mint-mid);
    background: #ffffff;
  }
  .qbutton sup, .qchip sup, .formulas sup { font-size: 0.7em; }

  .rowdrop {
    flex: 0 0 auto;
    font-family: inherit;
    font-size: 18px;
    line-height: 1;
    padding: 0 4px;
    border: none;
    background: none;
    color: var(--muted);
    cursor: pointer;
  }
  .rowdrop:hover, .rowdrop:focus { color: var(--error); outline: none; }

  .addrow {
    font-family: inherit;
    font-size: 14px;
    margin: 0 0 6px;
    padding: 2px 0;
    border: none;
    background: none;
    color: var(--green);
    cursor: pointer;
  }
  .addrow:hover, .addrow:focus { text-decoration: underline; outline: none; }

  /* The formulas of the starred quantities that the rows name. */
  .formulas { margin: 10px 0 0; font-size: 13px; color: var(--muted); }
  /* The drawing of the device or the block under each form. */
  .schematic { margin: 18px 0 0; text-align: center; }
  .schematic:empty { display: none; }
  .schematic img { width: 100%; height: auto; max-height: 560px; object-fit: contain; }
  .schematic .device img { width: 60%; }
  .schematic .pair { display: flex; gap: 8px; justify-content: center; }
  .schematic .pair img { max-width: 48%; }
  .schematic img { cursor: zoom-in; }
  #schematic-big {
    position: fixed; inset: 0; z-index: 40; display: flex;
    align-items: center; justify-content: center;
    background: rgba(31, 74, 56, 0.35); cursor: zoom-out;
  }
  #schematic-big img {
    max-width: 92vw; max-height: 90vh; background: #ffffff;
    border: 1px solid var(--mint-mid); border-radius: 3px; padding: 18px;
  }
  .schematic figcaption { font-size: 13px; font-style: italic; color: var(--muted); margin-top: 4px; }
  .gloss .written { display: block; font-size: 12.5px; color: var(--muted); }
  .katex { font-size: 1.08em; }
  .formulas span { display: block; }
  .formulas:empty { display: none; }

  /* The table of quantities that a row's button opens, with a faint
     colour for each of what a quantity sets, and both colours where it
     sets the gate or the length. */
  .qpick {
    position: absolute;
    z-index: 25;
    width: max-content;
    background: #ffffff;
    border: 1px solid var(--mint-mid);
    border-radius: 3px;
    box-shadow: 0 3px 14px rgba(31, 74, 56, 0.18);
    padding: 8px 10px 6px;
    font-size: 14px;
  }
  .qtable { border-collapse: separate; border-spacing: 4px; }
  .qtable th {
    font-weight: normal;
    font-style: italic;
    text-align: left;
    color: var(--green-deep);
    padding: 3px 8px;
    border-radius: 3px;
  }
  .qtable td { vertical-align: top; padding: 5px 6px; border-radius: 3px; max-width: 330px; }
  .t-gate { background: rgba(84, 132, 196, 0.13); }
  .t-length { background: rgba(196, 150, 72, 0.15); }
  .t-width { background: rgba(110, 176, 132, 0.15); }
  .t-both { background: linear-gradient(90deg, rgba(84, 132, 196, 0.13), rgba(196, 150, 72, 0.15)); }
  .t-bias, .t-x { background: rgba(95, 125, 112, 0.08); }
  .qsub { display: block; font-size: 12px; font-style: italic; color: var(--muted); margin: 3px 2px 1px; }
  .qchip {
    font-family: inherit;
    font-size: 14px;
    margin: 2px;
    padding: 1px 7px;
    border: 1px solid transparent;
    border-radius: 3px;
    background: rgba(255, 255, 255, 0.75);
    color: var(--ink);
    cursor: pointer;
  }
  .qchip:hover, .qchip:focus { border-color: var(--green); outline: none; }
  .qchip.on { background: var(--green); color: #ffffff; }
  .qnote { margin: 2px 4px; font-size: 12.5px; font-style: italic; color: var(--muted); max-width: 640px; }
  .qabout { margin: 4px 4px 2px; min-height: 2.9em; font-size: 13px; max-width: 640px; }
  .qabout b { font-weight: normal; color: var(--green-deep); }

  /* VDS and VSB, side by side above the facts. */
  .bias { display: flex; gap: 8px; }
  .bias .field { flex: 1 1 0; min-width: 0; margin-bottom: 4px; }

  /* What each fact sets, under the rows, as the rows change. */
  .plan {
    margin: 2px 0 12px;
    font-size: 13.5px;
    font-style: italic;
    line-height: 1.45;
    color: var(--green-deep);
  }

  .plan.wrong { color: var(--warn); }
  .field .hint.wrong { color: var(--warn); }

  /* What is wrong with one row or field, under it, apart from the line
     under the rows, which is about the facts as a whole. */
  .rowmsg {
    display: block;
    margin: -3px 0 8px;
    font-size: 13.5px;
    line-height: 1.4;
    color: var(--error);
  }

  .field .rowmsg { margin: 3px 0 0; }

  /* How a value field's number was read, in SI form with its unit. */
  .readas {
    display: block;
    margin: -3px 0 6px;
    font-size: 12.5px;
    line-height: 1.35;
    color: var(--green);
  }

  .field .readas { margin: 3px 0 0; }
  .readas.wrong { color: var(--error); }

  input.wrong { border-color: var(--error); }

  /* A result whose inputs have changed since, which is dimmed under one
     line that says so, until the next one comes. */
  .stale > :not(.staleline) { opacity: 0.55; }

  .staleline { margin: 0 0 10px; }

  .qfilter { margin-bottom: 6px; }

  .qlist {
    max-height: 250px;
    overflow-y: auto;
    border: 1px solid var(--mint-line);
    border-radius: 2px;
    background: #ffffff;
    margin-bottom: 12px;
  }

  .qrow {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 3px 8px 3px 10px;
    border-bottom: 1px solid var(--mint-soft);
    font-size: 14.5px;
  }

  .qrow:last-child { border-bottom: none; }

  .qrow.on { background: var(--mint-soft); }

  .qrow.on .drop { color: var(--green-deep); border-color: var(--mint-mid); }

  .qrow .qshort { color: var(--muted); font-size: 13.5px; }

  .yexpr .slot input { flex: 1 1 0; }

  .yexpr .slot .drop { font-size: 14px; padding: 4px 12px; }

  #chart-traces { min-height: 26px; }

  #chart-traces .chip { cursor: pointer; font-family: inherit; line-height: inherit; }

  /* The chooser of an inversion field, which a narrow form cuts short. */
  .slot select { text-overflow: ellipsis; }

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

  /* One line at the top of each tab, with its section of the Guide. */
  p.lead {
    margin: -6px 0 14px;
    font-size: 13.5px;
    font-style: italic;
    line-height: 1.45;
    color: var(--muted);
  }

  p.lead a, .pop a, .guide a { color: var(--green); }

  /* The help of a field opens from the small i beside its name. */
  button.info {
    font-family: Georgia, "Times New Roman", serif;
    font-size: 11px;
    font-style: italic;
    font-weight: bold;
    width: 16px;
    height: 16px;
    line-height: 14px;
    padding: 0;
    margin-left: 6px;
    vertical-align: 1px;
    border: 1px solid var(--mint-mid);
    border-radius: 50%;
    background: #ffffff;
    color: var(--green);
    cursor: pointer;
  }

  span.info {
    display: inline-block;
    width: 16px;
    height: 16px;
    line-height: 14px;
    text-align: center;
    font-size: 11px;
    font-weight: bold;
    border: 1px solid var(--mint-mid);
    border-radius: 50%;
    color: var(--green);
  }

  button.info:hover, button.info[aria-expanded="true"] {
    background: var(--mint-mid);
    color: var(--green-deep);
  }

  button.info:focus-visible, button.term:focus-visible {
    outline: 2px solid var(--green);
    outline-offset: 1px;
  }

  h3.charts button.info { font-size: 11px; }

  /* The name of a row of a result, which says what it is and how its
     value was found when it is pointed at, focused or clicked. */
  button.term {
    font: inherit;
    color: inherit;
    text-align: left;
    background: none;
    border: none;
    border-bottom: 1px dotted transparent;
    padding: 0;
    margin: 0;
    cursor: help;
  }

  button.term:hover, button.term[aria-expanded="true"] {
    color: var(--green-deep);
    border-bottom-color: var(--mint-mid);
  }

  /* The one note the help of a field or a row opens in. */
  .pop {
    position: absolute;
    z-index: 20;
    width: max-content;
    max-width: 360px;
    background: #ffffff;
    border: 1px solid var(--mint-mid);
    border-radius: 3px;
    box-shadow: 0 3px 12px rgba(31, 74, 56, 0.16);
    padding: 9px 13px 8px;
    font-size: 13.5px;
    font-style: normal;
    font-weight: normal;
    line-height: 1.45;
    color: var(--ink);
    text-align: left;
    white-space: normal;
    letter-spacing: normal;
  }

  .pop .pt { color: var(--green-deep); font-size: 14.5px; margin-bottom: 3px; }
  .pop .pt code { color: var(--muted); font-size: 12.5px; margin-left: 6px; }
  .pop p { margin: 4px 0; }
  .pop .lbl { color: var(--muted); font-style: italic; margin-right: 3px; }
  .pop sub, .qdesc sub, .guide sub { font-size: 0.75em; }
  .pop code, .guide code { font-size: 0.88em; }

  /* What the quantity chosen in a row is, and what it sets. */
  .qdesc {
    margin: -4px 0 8px;
    font-size: 12.5px;
    font-style: italic;
    line-height: 1.35;
    color: var(--muted);
  }

  .qdesc:empty { display: none; }
  .qdesc .role { color: var(--green); }

  /* The Guide. */
  .guide-toc { margin: 0; padding-left: 18px; line-height: 1.75; }
  .guide-toc a { color: var(--green); text-decoration: none; }
  .guide-toc a:hover { text-decoration: underline; }
  /* The contents stay in view beside the text, but only in two columns,
     as across the full width they would cover the section being read. */
  @media (min-width: 901px) {
    #tab-guide .layout > .panel:first-child {
      position: sticky;
      top: 12px;
      max-height: calc(100vh - 24px);
      overflow-y: auto;
    }
  }
  .guide-toc ul { padding-left: 16px; margin: 0; font-size: 14px; }
  .gsec { margin-bottom: 26px; }
  .gsec:focus, .gsec h3:focus { outline: none; }
  .guide { font-size: 15px; line-height: 1.55; }
  .guide p { margin: 8px 0; }
  .guide ul { margin: 6px 0; padding-left: 22px; }
  .guide li { margin-bottom: 4px; }
  .guide code { color: var(--green-deep); }
  .guide p.eq { text-align: center; margin: 10px 0; }
  .guide table.eqs { width: auto; margin: 8px 0 8px 12px; }
  .guide table.eqs td { padding: 3px 18px 3px 0; }
  .guide .example { margin: 6px 0 10px; }
  .guide .example button.add { margin: 0 8px 2px 0; }
  .guide .example .muted { font-size: 14px; }
  .guide .msg { border-top: 1px solid var(--mint-soft); padding-top: 6px; }
  .guide .msg h4 { margin: 8px 0 2px; font-size: 15px; font-weight: normal; color: var(--green); }
  .guide .msg .said {
    background: var(--mint-soft);
    color: var(--green-deep);
    font-style: italic;
    padding: 5px 10px;
    border-radius: 2px;
  }
  table.gloss { font-size: 14px; }
  table.gloss td { vertical-align: top; padding-right: 10px; }
  table.gloss td.y { color: var(--green); }
  table.gloss td.n { color: var(--muted); }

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
  <h1>MOSLUT</h1>
  <p id="subtitle">CMOS Sizing Assistant (beta)</p>
  <div class="status" id="status">loading the tables&hellip;</div>
</header>

<nav id="nav"></nav>

<main>
  <section id="tab-op" class="active">
    <div class="layout">
      <div class="panel">
        <h2>Operating point</h2>
        <p class="lead">Give what is known about one device, three facts for its gate, length and width, and the rest is worked out. <a href="#guide-op">More in the Guide</a></p>
        <div id="op-form"></div>
        <button class="run" onclick="runOp()">Calculate</button>
        <figure class="schematic" id="op-schematic" aria-live="polite"></figure>
      </div>
      <div class="panel">
        <h2>Result</h2>
        <div id="op-out"><p class="muted">Fill in what is known, then Calculate.</p></div>
      </div>
    </div>
  </section>

  <section id="tab-block">
    <div class="layout">
      <div class="panel">
        <h2>Circuit block</h2>
        <p class="lead">Pick a block and fill in its numbers, and each device is sized from its gm/ID, current and length. <a href="#guide-block">More in the Guide</a></p>
        <div class="field"><span class="name"><label for="block-pick">Topology</label><button type="button" class="info" data-help="block.topology" aria-label="About Topology" aria-expanded="false">i</button></span>
          <select id="block-pick" onchange="renderBlockForm()"></select>
        </div>
        <div id="block-form"></div>
        <button class="run" onclick="runBlock()">Analyse</button>
        <figure class="schematic" id="block-schematic" aria-live="polite"></figure>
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
        <p class="lead">Each row holds a number or sweeps low:high, and Plot beside a quantity puts it on the chart. <a href="#guide-plot">More in the Guide</a></p>
        <div class="chart-tabs" id="chart-tabs"></div>
        <div id="chart-form"></div>
        <h3 class="charts">Traces on this chart<button type="button" class="info" data-help="plot.traces" aria-label="About Traces on this chart" aria-expanded="false">i</button></h3>
        <div class="chips" id="chart-traces"></div>
        <h3 class="charts">Quantities<button type="button" class="info" data-help="plot.quantities" aria-label="About Quantities" aria-expanded="false">i</button></h3>
        <input type="text" id="qfilter" placeholder="filter" class="qfilter" aria-label="Filter the quantities">
        <div class="qlist" id="quantity-table"></div>
        <div class="field yexpr"><span class="name"><label for="yexpr">Y-Expr</label><button type="button" class="info" data-help="plot.yexpr" aria-label="About Y-Expr" aria-expanded="false">i</button></span>
          <div class="slot"><input type="text" id="yexpr" placeholder="gm/cgd_tot">
            <button class="drop" onclick="addExpression()">Plot</button></div></div>
        <div id="figure-form"></div>
        <button class="run" onclick="runPlot()">Draw</button>
        <figure class="schematic" id="plot-schematic" aria-live="polite"></figure>
      </div>
      <div class="panel">
        <h2>Figure</h2>
        <div id="plot-out"><p class="muted">Press Plot beside a quantity, then Draw.</p></div>
      </div>
    </div>
  </section>

  <section id="tab-match">
    <div class="layout">
      <div class="panel">
        <h2>Matching</h2>
        <p class="lead">The shortest length whose current mismatch meets the budget, with the gate and the width solved at each length. <a href="#guide-match">More in the Guide</a></p>
        <div id="match-form"></div>
        <button class="run" onclick="runMatch()">Choose a length</button>
        <figure class="schematic" id="match-schematic" aria-live="polite"></figure>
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
        <p class="lead">A circuit block run at every corner loaded, with the spread of each result. <a href="#guide-corner">More in the Guide</a></p>
        <div class="field"><span class="name"><label for="corner-pick">Topology</label><button type="button" class="info" data-help="corner.topology" aria-label="About Topology" aria-expanded="false">i</button></span>
          <select id="corner-pick" onchange="renderCornerForm()"></select>
        </div>
        <div id="corner-form"></div>
        <button class="run" onclick="runCorners()">Sweep corners</button>
        <figure class="schematic" id="corner-schematic" aria-live="polite"></figure>
      </div>
      <div class="panel">
        <h2>Envelope</h2>
        <div id="corner-out"><p class="muted">Pick a topology and sweep the corners.</p></div>
      </div>
    </div>
  </section>
  <section id="tab-guide">
    <div class="layout">
      <div class="panel">
        <h2>Contents</h2>
        <ul class="guide-toc" id="guide-toc"></ul>
      </div>
      <div class="panel guide" id="guide-body">
        <p class="muted">loading the Guide&hellip;</p>
      </div>
    </div>
  </section>
</main>

<footer id="footer"></footer>

<div class="pop" id="help-pop" hidden></div>

<script>
let STATE = null;

let HELP = null;

// ----------------------------------------------------------------------
// Equations
//
// Symbols and equations are written in LaTeX between dollar signs, as
// $g_{m}/I_{D}$, wherever they come from (the server's labels, help and
// messages, and the page's own text), and KaTeX, which the package
// carries, sets them. A subscript is a label rather than a variable, and
// so is a name of several letters (ICMR, GBW), so both are set upright
// here, which keeps the LaTeX of the sources short.
// ----------------------------------------------------------------------

function texOf(source) {
  return source
    .replace(/_\{([^{}\\]+)\}/g, "_{\\mathrm{$1}}")
    .replace(/_([A-Za-z0-9])/g, "_{\\mathrm{$1}}")
    .replace(/(^|[^\\A-Za-z{,])([A-Za-z]{2,})/g, "$1\\mathrm{$2}");
}

// Text where an equation can't be set (a field, a list's option, code,
// a chart's own drawing) is left as it is.
const MATH_SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "OPTION", "SELECT",
  "INPUT", "CODE", "PRE", "TITLE"]);

function setMath(root) {
  if (!window.katex || !root) return;
  if (root.nodeType === Node.TEXT_NODE) root = root.parentNode;
  if (!root || root.nodeType !== Node.ELEMENT_NODE) return;

  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      if (!/\$[^$]+\$/.test(node.nodeValue)) return NodeFilter.FILTER_REJECT;
      for (let up = node.parentNode; up && up !== document; up = up.parentNode) {
        if (MATH_SKIP.has(up.nodeName) || up instanceof SVGElement ||
            (up.classList && up.classList.contains("katex"))) {
          return NodeFilter.FILTER_REJECT;
        }
      }
      return NodeFilter.FILTER_ACCEPT;
    },
  });

  const found = [];
  while (walker.nextNode()) found.push(walker.currentNode);

  found.forEach(node => {
    const parts = node.nodeValue.split(/\$([^$]+)\$/);
    const made = document.createDocumentFragment();
    parts.forEach((part, i) => {
      if (i % 2 === 0) {
        if (part) made.appendChild(document.createTextNode(part));
        return;
      }
      const math = document.createElement("span");
      math.className = "math";
      try {
        katex.render(texOf(part), math, {throwOnError: false, strict: "ignore"});
      } catch (e) {
        math.textContent = part;
      }
      made.appendChild(math);
    });
    node.parentNode.replaceChild(made, node);
  });
}

// Whatever the page draws later (a result, a note, the Guide) is set as
// it arrives.
const MATH_WATCH = new MutationObserver(records => {
  records.forEach(record => record.addedNodes.forEach(node => setMath(node)));
});

// An equation as plain text, for an aria-label or a title, which can't
// hold markup, as $g_{m}/I_{D}$ is gm/ID.
function plainMath(text) {
  return String(text).replace(/\$([^$]+)\$/g, (_, tex) => tex
    .replace(/\\(?:mathrm|text)\{([^{}]*)\}/g, "$1")
    .replace(/\\sqrt/g, "\u221a")
    .replace(/[_^]\{([^{}]*)\}/g, "$1")
    .replace(/[_^](.)/g, "$1")
    .replace(/\\,/g, " ")
    .replace(/[{}\\]/g, ""));
}

const TABS = [
  ["op", "Operating point"],
  ["block", "Circuit blocks"],
  ["plot", "Plots"],
  ["match", "Matching"],
  ["corner", "Corners"],
  ["guide", "Guide"],
];

function el(id) { return document.getElementById(id); }

// The tab in view, which each step in the browser's history records, so
// that Back returns to the tab (and the field) a link was followed from
// rather than leaving the page.
let CURRENT_TAB = "op";

// A new step in the history, where the step being left keeps how far
// it was scrolled and, given `from`, what had the focus.
function remember(state, from) {
  const here = {...(history.state || {tab: CURRENT_TAB}), scroll: window.scrollY};

  if (from) {
    if (!from.id) from.id = "back-to-" + (++FIELD_SEQ);
    here.focus = from.id;
  }

  history.replaceState(here, "");
  history.pushState(state, "",
    "#" + (state.anchor ? "guide-" + state.anchor : "tab-" + state.tab));
}

// `remembered` false shows the tab without a step of its own, as when
// the history itself is being walked.
function showTab(name, remembered = true) {
  if (remembered && name !== CURRENT_TAB) remember({tab: name});
  CURRENT_TAB = name;
  closeHelp(false);
  document.querySelectorAll("section").forEach(s => s.classList.remove("active"));
  el("tab-" + name).classList.add("active");
  document.querySelectorAll("nav button").forEach(b => {
    b.classList.remove("active");
    b.removeAttribute("aria-current");
  });
  el("nav-" + name).classList.add("active");
  el("nav-" + name).setAttribute("aria-current", "page");
}

async function api(action, payload) {
  const response = await fetch("/api/" + action, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload || {}),
  });

  const body = await response.json();

  if (!response.ok) {
    // A refusal that belongs to one field of a form names it.
    const error = new Error(body.error || "request failed");
    if (body.field) error.field = body.field;
    throw error;
  }

  return body;
}

// Each control gets an id of its own, so its name can be a label for
// it while the help beside the name stays a button of its own.
let FIELD_SEQ = 0;

// The small i beside a name, which opens the help that the server keeps
// for `key` (see moslut/ui_help.py).
function helpButton(key, label) {
  if (!key) return "";
  return `<button type="button" class="info" data-help="${escapeHtml(key)}"` +
    ` aria-label="About ${escapeHtml(label)}" aria-expanded="false">i</button>`;
}

// A field that only some choices of another use (the load's own fields
// of the common-source stage) says which, and showWhen() hides it for
// the rest.
function field(f) {
  const html = fieldMarkup(f);
  if (!f.when) return html;
  const [[choice, chosen]] = Object.entries(f.when);
  return html.replace('<div class="field">',
    `<div class="field" data-when="${escapeHtml(choice)}" data-when-in="${escapeHtml(chosen.join(" "))}">`);
}

// A hidden field is neither shown, checked nor sent.
function showWhen(container) {
  const scope = el(container);
  scope.querySelectorAll("[data-when]").forEach(node => {
    const choice = scope.querySelector(`select[data-name="${node.dataset.when}"]`);
    node.hidden = Boolean(choice) && !node.dataset.whenIn.split(" ").includes(choice.value);
  });
  // A heading whose fields are all hidden (the load of a resistor-loaded
  // common source) is hidden with them.
  scope.querySelectorAll(".fgroup").forEach(group => {
    const fields = Array.from(group.querySelectorAll(":scope > .field, :scope > [data-when]"));
    group.hidden = fields.length > 0 && fields.every(node => node.hidden);
  });
}

function fieldMarkup(f) {
  const id = "field-" + (++FIELD_SEQ);
  // A block form gives its unit as the page writes it (µA for uA).
  const unitText = f.unit_label || f.unit;
  const unit = unitText ? ` <span class="unit">[${unitText}]</span>` : "";
  const hint = f.hint
    ? `<span class="hint"${f.hintId ? ` id="${f.hintId}"` : ""}>${f.hint}</span>` : "";
  const name = `<span class="name"><label for="${id}">${f.label}</label>${unit}` +
    `${helpButton(f.help, f.label)}</span>`;

  if (f.type === "choice" || f.type === "choices") {
    const chosen = f.type === "choices"
      ? (f.default || []) : [f.default];

    // An option may be shown in words of its own (current source for
    // current_source), and is sent as its value.
    const words = o => (f.labels && f.labels[o]) || o;
    const opts = f.options.map(o =>
      `<option value="${escapeHtml(o)}"${chosen.includes(o) ? " selected" : ""}>${escapeHtml(words(o))}</option>`).join("");

    const many = f.type === "choices"
      ? ` multiple size="${Math.min(9, Math.max(4, f.options.length))}"` : "";

    return `<div class="field">${name}
      <select id="${id}" data-name="${f.name}"${many}>${opts}</select>${hint}</div>`;
  }

  if (f.type === "text") {
    const hold = f.placeholder ? ` placeholder="${f.placeholder}"` : "";
    // A text field of a number (VDS, VSB) says its unit, and its value
    // is read as it is typed.
    const reads = f.reads !== undefined
      ? ` data-reads="${escapeHtml(f.reads)}" data-label="${escapeHtml(f.label)}"` : "";
    return `<div class="field">${name}
      <input type="text" id="${id}" data-name="${f.name}" value="${f.default || ""}"${hold}${reads}>${hint}</div>`;
  }

  if (f.type === "slot") {
    const chooser = f.choices
      ? `<select data-name="${f.chooser}" aria-label="${escapeHtml(f.label)} given as">` +
        f.choices.map(c =>
          `<option value="${c}"${c === f.chosen ? " selected" : ""}>${c}</option>`
        ).join("") + `</select>`
      : "";
    const hold = f.placeholder ? ` placeholder="${f.placeholder}"` : "";
    return `<div class="field">${name}
      <div class="slot">${chooser}<input type="text" id="${id}" data-name="${f.name}"
        value="${f.default === undefined || f.default === null ? "" : f.default}"${hold}></div>${hint}</div>`;
  }

  if (f.type === "range") {
    return `<div class="field">${name}
      <div class="range">
        <input type="text" id="${id}" data-name="${f.names[0]}" placeholder="min">
        <input type="text" data-name="${f.names[1]}" placeholder="max"
          aria-label="${escapeHtml(f.label)}, max">
      </div>${hint}</div>`;
  }

  // What a number field needs is kept on it, so that what can't be read
  // as a number, or a blank the block can't do without, is refused under
  // the field before anything is asked (see numberProblems). A plain
  // number is in the field's own unit (40 in µA), and one with a prefix
  // or a unit is in SI units (40u, 40uA), which si_unit and si_scale say.
  const example = f.default === undefined || f.default === null ? "" : f.default;
  const siUnit = f.si_unit === undefined ? (f.unit || "") : f.si_unit;
  const scale = f.si_scale === undefined ? 1 : f.si_scale;
  return `<div class="field">${name}
    <input type="text" inputmode="decimal" id="${id}" data-name="${f.name}" value="${example}"
      class="numfield" data-reads="${escapeHtml(siUnit)}" data-scale="${scale}"
      data-label="${escapeHtml(f.label)}" data-unit="${escapeHtml(unitText || "")}"
      data-example="${escapeHtml(String(example))}"${f.required ? " data-required" : ""}>${hint}</div>`;
}

// The prefix a field's own unit carries (u for µA), for its example.
function scalePrefix(scale) {
  const found = numberTable().prefixes.find(([, factor]) => Math.abs(factor / scale - 1) < 1e-9);
  return found ? found[0] : "";
}

// How a number field of a form is typed, which its refusal says.
function numberHow(input) {
  const unit = input.dataset.unit;
  const si = input.dataset.reads;
  const example = input.dataset.example || "1";
  if (!si) return `a number, such as ${example}`;
  const scale = Number(input.dataset.scale || 1);
  const own = unit ? ` in ${unit}` : "";
  return `a number${own}, such as ${example}, or one with a prefix or the unit ${si}, ` +
    `such as ${example}${scalePrefix(scale)}${si}`;
}

// What is wrong with each number field of a form, said under it: a
// value that can't be read, or of the wrong unit, and a blank the block
// can't do without. It gives the messages, none when there is nothing
// to say, and a hidden field (a load's own) is not checked.
function numberProblems(container) {
  const scope = el(container);
  // A note the server put under an inversion field goes as well, as the
  // form is asked again.
  scope.querySelectorAll("input.numfield, .slot input").forEach(clearNumberProblem);
  const fields = Array.from(scope.querySelectorAll("input.numfield"))
    .filter(input => !input.closest(".field[hidden]"));

  const said = [];

  fields.forEach(input => {
    const text = input.value.trim();
    let message = null;

    if (!text) {
      if (input.hasAttribute("data-required")) {
        message = `${input.dataset.label} needs a value, ${numberHow(input)}.`;
      }
    } else {
      try {
        readField(input, readingOf(input));
      } catch (e) {
        message = e.message.startsWith(input.dataset.label) ? e.message
          : `'${text}' is not a number. ${input.dataset.label} is ${numberHow(input)}.`;
      }
    }

    if (message) said.push(fieldProblem(input, message));
  });

  return said;
}

// A message under a field, which marks it until it is typed into again.
function fieldProblem(input, message) {
  const anchor = input.closest(".slot") || input;
  input.classList.add("wrong");
  input.setAttribute("aria-invalid", "true");
  const note = document.createElement("span");
  note.className = "rowmsg numbermsg";
  note.id = input.id + "-problem";
  note.textContent = message;
  input.setAttribute("aria-describedby", note.id);
  anchor.insertAdjacentElement("afterend", note);
  return message;
}

// A field's note goes as soon as it is typed into again.
function clearNumberProblem(input) {
  const anchor = input.closest(".slot") || input;
  const note = anchor.nextElementSibling;
  if (note && note.classList.contains("numbermsg")) note.remove();
  input.classList.remove("wrong");
  input.removeAttribute("aria-invalid");
  input.removeAttribute("aria-describedby");
}

// A refusal of the server that names a field of the form (a V* the
// tables don't reach, or a blank inversion) goes under that field too.
function serverProblem(form, error) {
  if (!error.field) return;
  const input = el(form).querySelector(`input[data-name="${error.field}"]`);
  if (!input) return;
  clearNumberProblem(input);
  fieldProblem(input, error.message);
}

function form(container, fields) {
  el(container).innerHTML = fields.map(field).join("");
}

function readForm(container) {
  const values = {};
  el(container).querySelectorAll("[data-name]").forEach(node => {
    if (node.closest(".field[hidden]")) return;
    // A multiple select answers with every option picked, not one.
    values[node.dataset.name] = node.multiple
      ? Array.from(node.selectedOptions).map(o => o.value)
      : node.value;
  });
  return values;
}

// The name of a row of a result, which says what the quantity is and
// how its value was found when it is pointed at, focused or clicked.
// The help is the server's own markup, kept on the button until it is
// shown.
function term(label, key, help) {
  if (!help || (!help.what && !help.how)) return label;
  return `<button type="button" class="term" data-key="${escapeHtml(key || "")}"` +
    ` data-what="${escapeHtml(help.what || "")}" data-how="${escapeHtml(help.how || "")}"` +
    ` aria-expanded="false">${label}</button>`;
}

function rows(list) {
  if (!list || !list.length) return '<p class="muted">nothing to show</p>';
  return `<table>${list.map(r => {
    const at = r.at ? ` <span class="at">${r.at}</span>` : "";
    return `<tr><td class="key">${term(r.label || r.key, r.key, r.help)}${at}</td>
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

// An error message is plain text, and it quotes what was typed, so it
// is escaped rather than trusted as markup.
function fail(container, error) {
  el(container).innerHTML =
    `<div class="error">${escapeHtml(error.message)}</div>`;
  settled(container, false);
}

// The fields of a form that can't be sent as they are, which are said
// under each field and again in place of the result. True when there
// are some, and then nothing is asked.
function refused(form, container) {
  const said = numberProblems(form);
  if (!said.length) return false;
  parkHelp();
  el(container).innerHTML =
    `<div class="error">${said.map(escapeHtml).join("<br>")}</div>`;
  settled(container, false);
  return true;
}

// A note open over a result or a form that is drawn again goes, and
// waits on the page itself for the next one.
function parkHelp() {
  closeHelp(false);
  document.body.appendChild(helpPop());
}

function busy(container) {
  parkHelp();
  el(container).innerHTML = '<p class="spinner">working&hellip;</p>';
  settled(container, false);
}

// The result panel of each tab and the button that fills it, which the
// line over a result whose inputs have changed names.
const RESULTS = {
  op: ["op-out", "Calculate"],
  block: ["block-out", "Analyse"],
  plot: ["plot-out", "Draw"],
  match: ["match-out", "Choose a length"],
  corner: ["corner-out", "Sweep corners"],
};

// A panel holds a result for the inputs as they are (true), or anything
// else, such as a message or the spinner, which nothing can make stale.
function settled(container, result) {
  const out = el(container);
  out.classList.remove("stale");
  if (result) out.dataset.result = "yes"; else delete out.dataset.result;
}

// Once the inputs of a tab change, its result is dimmed and says that it
// belongs to the inputs before, so it is not read beside the new ones.
function markStale(tab) {
  const [container, button] = RESULTS[tab];
  const out = el(container);
  if (!out.dataset.result || out.classList.contains("stale")) return;
  out.classList.add("stale");
  out.insertAdjacentHTML("afterbegin",
    `<div class="note staleline" role="status">The inputs have changed since this
     result, so press ${button} again.</div>`);
}

function initStale() {
  Object.entries(RESULTS).forEach(([tab, [container]]) => {
    const mark = event => {
      // The readout under a chart, the filter of the quantities and an
      // expression not yet plotted are not inputs of the result.
      if (event.target.closest(`#${container}, #qfilter, #yexpr`)) return;
      markStale(tab);
    };
    el("tab-" + tab).addEventListener("input", mark);
    el("tab-" + tab).addEventListener("change", mark);
  });
}

function cornerField() {
  if (!STATE || STATE.corners.length < 2) return "";
  return field({
    name: "corner", label: "Corner", type: "choice",
    options: STATE.corners, default: STATE.nominal, help: "corner",
  });
}

/* ---------------------------------------------------------------- */

function deviceDefaults() {
  const n = STATE.devices.nfet.axes;
  const p = STATE.devices.pfet.axes;

  // The length is 1 um where both devices' tables hold it, and the
  // nearer end of the lengths they share where they don't, written
  // with as few figures as still read back inside them, as the server
  // checks it in metres.
  let low = Math.max(n.L.min, p.L.min);
  let high = Math.min(n.L.max, p.L.max);
  if (low > high) [low, high] = [n.L.min, n.L.max];

  const L = Math.min(Math.max(1e-6, low), high);
  let length = "1u";

  for (let digits = 3; digits <= 17; digits++) {
    length = String(Number((L * 1e6).toPrecision(digits))) + "u";
    const back = parseEng(length);
    if (back >= low && back <= high) break;
  }

  return {
    L: length,
    VDS: (n.VDS.min + (n.VDS.max - n.VDS.min) * 0.35).toFixed(2),
  };
}

// What the hint under Also report says until there is something wrong
// with what it holds.
const EXPRESSIONS_HINT = "Only reported at the result, not set.";

// VDS and VSB have fields of their own, apart from the facts, as every
// operating point needs both of them and neither is a fact to choose.
function biasLine(VDS, tab) {
  return `<h3 class="charts">Bias</h3><div class="bias">` +
    field({name: "VDS", label: "VDS", unit: "V", type: "text", reads: "V",
           default: String(VDS), placeholder: "value", help: tab + ".VDS"}) +
    field({name: "VSB", label: "VSB", unit: "V", type: "text", reads: "V",
           default: "0", placeholder: "value", help: tab + ".VSB"}) + `</div>`;
}

function buildForms() {
  const d = deviceDefaults();

  el("op-form").innerHTML =
    field({name: "device", label: "Device", type: "choice",
           options: ["nfet", "pfet", "both"], help: "op.device"}) +
    biasLine(d.VDS, "op") +
    `<h3 class="charts">What is known${helpButton("op.rows", "What is known")}</h3>
     <div id="op-rows">` + factRows([
      {var: "gm/ID", value: "15"},
      {var: "L", value: d.L},
      {var: "ID", value: "100u"},
    ]) + `</div><p class="plan" id="op-plan"></p>` +
    field({name: "expressions", label: "Also report", type: "text",
           placeholder: "gm/cgd_tot, cgd_tot/cgg_tot", hint: EXPRESSIONS_HINT,
           hintId: "op-expressions-hint", help: "op.expressions"}) +
    field({name: "use_valid", label: "Restrict to valid region", type: "choice",
           options: ["no", "yes"], help: "op.use_valid"}) + cornerField() +
    `<p class="formulas"></p>`;

  el("match-form").innerHTML =
    field({name: "device", label: "Device", type: "choice", options: ["nfet", "pfet"],
           help: "match.device"}) +
    biasLine(d.VDS, "match") +
    `<h3 class="charts">The device, less its length${helpButton("match.rows", "The device, less its length")}</h3>
     <div id="match-rows">` + factRows([
      {var: "gm/ID", value: "10"},
      {var: "ID", value: "20u"},
    ], "nfet", true) + `</div><p class="plan" id="match-plan"></p>` +
    field({name: "target", label: "Mismatch budget", type: "number", unit: "%", default: 2,
           required: true, help: "match.target"}) +
    cornerField() + `<p class="formulas"></p>`;

  // A form offers what its own device's tables carry, so choosing the
  // other device builds its rows again with that device's list. Any
  // change asks for the line under the rows again.
  [["op-form", "op-rows", "op"], ["match-form", "match-rows", "match"]].forEach(
    ([f, box, tab]) => {
      el(f).addEventListener("change", event => {
        if (event.target.closest('[data-name="device"]')) {
          el(box).innerHTML =
            factRows(readRows(box), event.target.value, tab === "match");
          readAll(box);
          showFormulas(f);
        } else if (event.target.matches("[data-var]")) {
          quantityChanged(event.target);
        }
        askPlan(tab);
      });
      el(f).addEventListener("input", () => askPlan(tab));
      askPlan(tab);
      readAll(f);
      showFormulas(f);
    });

  initPlotTab(STATE.slot_variables || [], d, {
    nfet: STATE.devices.nfet.ranges, pfet: STATE.devices.pfet.ranges,
  });

  const blockPick = el("block-pick");
  const blockName = b => escapeHtml((STATE.block_names || {})[b] || b);
  blockPick.innerHTML = STATE.blocks.map(b =>
    `<option value="${b}"${b === "ota_5t" ? " selected" : ""}>${blockName(b)}</option>`).join("");

  const cornerPick = el("corner-pick");
  cornerPick.innerHTML = blockPick.innerHTML;

  renderBlockForm();
  renderCornerForm();

  // An inversion field whose chooser is changed starts empty, as the
  // value it held was for the other (gm/ID = 15 is not a V* of 15 V), as
  // a row does when its quantity is changed.
  ["block-form", "corner-form"].forEach(id => {
    el(id).addEventListener("change", event => {
      if (event.target.matches("select[data-name]")) showWhen(id);
      const chooser = event.target.closest(".slot > select");
      if (!chooser) return;
      const input = chooser.parentElement.querySelector("input");
      input.value = "";
      input.dispatchEvent(new Event("input", {bubbles: true}));
      input.focus();
    });
  });
}

// A block's fields take their help from the server by the block's name
// and their own, and the Corners tab uses the same form.
// The fields are set out under the headings the server gives, what the
// block takes and then each device with its own fields, and a field no
// heading names goes under the last.
function blockFields(name) {
  const fields = STATE.block_forms[name];
  const one = f => field({...f, help: `block.${name}.${f.name}`});
  const groups = (STATE.block_groups || {})[name];
  if (!groups) return fields.map(one).join("");

  const named = groups.flatMap(([, names]) => names);
  const left = fields.filter(f => !named.includes(f.name));

  return groups.map(([title, names], i) => {
    const inside = fields.filter(f => names.includes(f.name))
      .concat(i === groups.length - 1 ? left : []);
    const heading = title ? `<h3 class="charts">${escapeHtml(title)}</h3>` : "";
    return `<div class="fgroup">${heading}${inside.map(one).join("")}</div>`;
  }).join("");
}

function renderBlockForm() {
  parkHelp();
  const name = el("block-pick").value;
  el("block-form").innerHTML = blockFields(name) + cornerField();
  showWhen("block-form");
  readAll("block-form");
  showBlock("block");
}

function renderCornerForm() {
  parkHelp();
  const name = el("corner-pick").value;
  el("corner-form").innerHTML = blockFields(name);
  showWhen("corner-form");
  readAll("corner-form");
  showBlock("corner");
}

/* ---------------------------------------------------------------- */

// ----------------------------------------------------------------------
// Rows of facts
//
// The calculator and the matching tab take the same rows as a chart:
// each names something known and holds its value.
// ----------------------------------------------------------------------

// What a device's tables carry at any corner, and for both devices
// what either carries, as the server names the table that lacks one.
function quantitiesFor(device) {
  if (device === "nfet" || device === "pfet") {
    return STATE.devices[device].quantities;
  }

  const either = STATE.devices.nfet.quantities.slice();
  STATE.devices.pfet.quantities.forEach(q => {
    if (!either.includes(q)) either.push(q);
  });
  return either;
}

// The bias has fields of its own on these tabs, so a row offers
// everything else. Matching chooses the length itself, so its rows
// don't offer L either.
const BIAS_FIELDS = ["VDS", "VSB"];

function notOffered(matching) {
  return matching ? BIAS_FIELDS.concat(["L"]) : BIAS_FIELDS;
}

// What a quantity sets among the facts, as calculator.role() says, which
// the server sends with the help. Without it, the names the rows take
// for the gate, the length and the width are still known.
function roleOf(quantity) {
  const found = HELP && HELP.quantities[quantity];
  if (found && found.role) return found.role;
  if (["gm/ID", "V*", "VGS"].includes(quantity)) return "gate";
  if (quantity === "L") return "length";
  if (["ID", "W", "W_eff"].includes(quantity)) return "width";
  if (["VDS", "VSB"].includes(quantity)) return "bias";
  return "gate or length";
}

// The quantities in the order the help gives, the ones a designer
// reaches for first, and the rest in the table's own order.
function ordered(list) {
  const order = HELP ? HELP.order : [];
  const rank = q => order.includes(q) ? order.indexOf(q) : order.length + list.indexOf(q);
  return list.slice().sort((a, b) => rank(a) - rank(b));
}

// The groups of the quantities, by what each sets. On Matching the
// length is swept, so anything that doesn't depend on the width sets
// the gate there.
const ROLE_GROUPS = ["gate", "length", "width", "gate or length"];

function roleLabel(role) {
  const found = HELP && HELP.roles[role];
  return found ? found.label : role;
}

// A quantity worked out from others (ft_est is gm/(2π cgg)) is marked
// with an asterisk wherever it is chosen, and its formula is given at
// the foot of the form, so that its name alone is enough in a row.
function formulaOf(quantity) {
  const found = HELP && HELP.quantities[quantity];
  // gm/ID is its own formula, which says nothing.
  return found && found.formula && found.formula !== found.symbol ? found.formula : null;
}

// The symbol a quantity is set with, as $f_{T,est}$ for ft_est.
function symbolOf(quantity) {
  const found = HELP && HELP.quantities[quantity];
  return found && found.symbol ? found.symbol : escapeHtml(quantity);
}

function quantityName(quantity) {
  return escapeHtml(quantity) + (formulaOf(quantity) ? "<sup>*</sup>" : "");
}

// The formulas of the starred quantities that a form's rows name, at the
// foot of the form.
function showFormulas(form) {
  const scope = el(form);
  const foot = scope && scope.querySelector(".formulas");
  if (!foot) return;
  const named = [];
  scope.querySelectorAll("[data-var]").forEach(button => {
    if (formulaOf(button.value) && !named.includes(button.value)) named.push(button.value);
  });
  foot.innerHTML = named.map(q =>
    `<span><sup>*</sup>${escapeHtml(q)}: ${symbolOf(q)} = ${formulaOf(q)}</span>`).join("")
    .replace(/\$ = \$/g, " = ");
}

// What a row of What is known (or of Matching) may name: the quantities
// the rows have always taken, then everything else the device's tables
// carry, less the bias, and gm_id and vstar, which are the tables' names
// for gm/ID and V*, and W_eff, which follows from W.
function factQuantities(device, matching) {
  const left = notOffered(matching);
  const slots = (STATE.slot_variables && STATE.slot_variables.length
    ? STATE.slot_variables
    : ["gm/ID", "V*", "VGS", "ID", "W", "L", "VDS", "VSB"]
  ).filter(v => !left.includes(v));
  const notInARow = (HELP && HELP.not_in_a_row) || ["W_eff", "gm_id", "vstar"];
  return slots.concat(quantitiesFor(device || "nfet").filter(
    q => !slots.includes(q) && !left.includes(q) && !notInARow.includes(q)));
}

// ----------------------------------------------------------------------
// The quantity picker
//
// A row's quantity is chosen from a table rather than a long dropdown,
// with a column for each of what a quantity can set, the gate, the
// length and the width, in faint colours of their own. A quantity that
// doesn't depend on the width sets the gate, or the length when another
// row sets the gate, so it sits across both columns, in both colours.
// The line at the foot of the table says what the quantity under the
// pointer (or the focus) is.
// ----------------------------------------------------------------------

const PICK = {anchor: null, choose: null};

function chip(q, current) {
  return `<button type="button" class="qchip${q === current ? " on" : ""}"` +
    ` data-pick="${escapeHtml(q)}"${q === current ? ' aria-current="true"' : ""}>` +
    `${quantityName(q)}</button>`;
}

// The quantities that scale with the width are many, so they are split
// by their unit into a few kinds.
const WIDTH_KINDS = [
  ["size, current and conductance", u => ["m", "A", "S", "Ω"].includes(u)],
  ["capacitance", u => u === "F"],
  ["charge", u => u === "C"],
  ["noise and the rest", () => true],
];

function widthCell(list, current) {
  const kinds = WIDTH_KINDS.map(() => []);
  list.forEach(q => {
    const found = HELP && HELP.quantities[q];
    const unit = found ? found.unit : (ROW_UNITS[q] || "");
    kinds[WIDTH_KINDS.findIndex(([, test]) => test(unit))].push(q);
  });
  return kinds.map((names, i) => names.length
    ? `<span class="qsub">${WIDTH_KINDS[i][0]}</span>` +
      names.map(q => chip(q, current)).join("") : "").join("");
}

const WIDTH_PAIRS = "A second quantity that sets the width counts as its " +
  "ratio to the first, which sets the gate or the length (ID with W is a " +
  "current density).";

// The table of a row of What is known (tab "op") or of Matching.
function factTable(current, device, matching) {
  const groups = {gate: [], length: [], width: [], "gate or length": []};
  const offered = factQuantities(device, matching);
  if (current && !offered.includes(current)) offered.push(current);
  ordered(offered).forEach(q => {
    const role = roleOf(q);
    (groups[role] || groups["gate or length"]).push(q);
  });
  const chips = list => list.map(q => chip(q, current)).join("");
  const either = groups["gate or length"];

  if (matching) {
    return `<table class="qtable"><tr><th class="t-gate">Sets the gate</th>` +
      `<th class="t-width">Sets the width</th></tr>` +
      `<tr><td class="t-gate">${chips(groups.gate)}` +
      (either.length ? `<span class="qsub">as the length is swept, these set the gate too</span>` +
        chips(either) : "") +
      `</td><td class="t-width">${widthCell(groups.width, current)}</td></tr></table>` +
      `<p class="qnote">${WIDTH_PAIRS.replace("the gate or the length", "the gate")}</p>`;
  }

  return `<table class="qtable"><tr><th class="t-gate">Sets the gate</th>` +
    `<th class="t-length">Sets the length</th><th class="t-width">Sets the width</th></tr>` +
    `<tr><td class="t-gate">${chips(groups.gate)}</td>` +
    `<td class="t-length">${chips(groups.length)}</td>` +
    `<td class="t-width" rowspan="2">${widthCell(groups.width, current)}</td></tr>` +
    `<tr><td class="t-both" colspan="2"><span class="qsub">sets the gate, or the ` +
    `length when another row sets the gate</span>${chips(either)}</td></tr></table>` +
    `<p class="qnote">${WIDTH_PAIRS}</p>`;
}

function pickerPop() {
  let pop = el("qpick");
  if (!pop) {
    pop = document.createElement("div");
    pop.id = "qpick";
    pop.className = "qpick";
    pop.hidden = true;
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "Choose a quantity");
    document.body.appendChild(pop);
  }
  return pop;
}

// What the quantity under the pointer or the focus is, at the foot of
// the table.
function aboutQuantity(q) {
  const found = HELP && HELP.quantities[q];
  if (!found) return escapeHtml(q);
  const unit = found.unit ? `, in ${escapeHtml(found.unit)}` : ", without a unit";
  const formula = formulaOf(q)
    ? ` &middot; ${(symbolOf(q) + " = " + formulaOf(q)).replace(/\$ = \$/, " = ")}` : "";
  return `<b>${escapeHtml(q)}</b> ${found.meaning}${unit}${formula}`;
}

function openPicker(anchor, table, choose) {
  closeHelp(false);
  const pop = pickerPop();
  pop.innerHTML = table + `<p class="qabout" aria-live="polite"></p>`;
  pop.hidden = false;
  PICK.anchor = anchor;
  PICK.choose = choose;
  anchor.setAttribute("aria-expanded", "true");

  const width = document.documentElement.clientWidth;
  pop.style.maxWidth = Math.min(720, width - 24) + "px";
  const at = anchor.getBoundingClientRect();
  const left = Math.max(8, Math.min(at.left, width - pop.offsetWidth - 8));
  pop.style.left = (left + window.scrollX) + "px";
  pop.style.top = (at.bottom + 4 + window.scrollY) + "px";

  const first = pop.querySelector(".qchip.on") || pop.querySelector(".qchip");
  if (first) { first.focus(); showAbout(first); }
}

function showAbout(button) {
  const about = el("qpick").querySelector(".qabout");
  if (about) about.innerHTML = aboutQuantity(button.dataset.pick);
}

function closePicker(focusBack) {
  const pop = el("qpick");
  if (!pop || pop.hidden) return;
  pop.hidden = true;
  const anchor = PICK.anchor;
  PICK.anchor = null;
  PICK.choose = null;
  if (anchor && anchor.isConnected) {
    anchor.setAttribute("aria-expanded", "false");
    if (focusBack) anchor.focus();
  }
}

function initPicker() {
  document.addEventListener("click", event => {
    const pop = el("qpick");
    const picked = event.target.closest("#qpick [data-pick]");
    if (picked) {
      const choose = PICK.choose;
      closePicker(false);
      if (choose) choose(picked.dataset.pick);
      return;
    }
    if (pop && !pop.hidden && !event.target.closest("#qpick") &&
        event.target.closest("[data-opens]") !== PICK.anchor) {
      closePicker(false);
    }
  });

  ["mouseover", "focusin"].forEach(kind =>
    document.addEventListener(kind, event => {
      const over = event.target.closest && event.target.closest("#qpick [data-pick]");
      if (over) showAbout(over);
    }));

  // Escape closes the table, and the arrow keys walk its quantities in
  // order, as Tab does.
  document.addEventListener("keydown", event => {
    const pop = el("qpick");
    if (!pop || pop.hidden || !event.target.closest("#qpick")) return;
    if (event.key === "Escape") { event.preventDefault(); closePicker(true); return; }
    const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key];
    if (!step) return;
    const chips = Array.from(pop.querySelectorAll("[data-pick]"));
    const at = chips.indexOf(document.activeElement);
    const next = chips[Math.max(0, Math.min(chips.length - 1, at + step))];
    if (next) { event.preventDefault(); next.focus(); }
  });
}

// A row's button, which shows its quantity and opens the table.
function quantityButton(i, current, described, label) {
  return `<button type="button" class="qbutton" data-var="${i}" data-opens="picker"` +
    ` value="${escapeHtml(current)}" aria-haspopup="dialog" aria-expanded="false"` +
    ` aria-label="${escapeHtml(label)}: ${escapeHtml(current)}"` +
    ` aria-describedby="${described}">${quantityName(current)}</button>`;
}

// A quantity chosen in a row's table: the row takes it, and tells the
// form, as a select would.
function setQuantity(button, q) {
  const changed = button.value !== q;
  button.value = q;
  button.innerHTML = quantityName(q);
  button.setAttribute("aria-label",
    button.getAttribute("aria-label").replace(/: .*$/, ": " + q));
  button.focus();
  if (changed) button.dispatchEvent(new Event("change", {bubbles: true}));
}

// One line under a row, on what its quantity is and what it sets, where
// a chart's row says instead how it holds or sweeps it.
function describeRow(quantity, tab, paired) {
  const found = quantity && HELP && HELP.quantities[quantity];
  if (!found) return "";

  const unit = found.unit ? `, in ${found.unit}` : ", without a unit";
  let role = paired || roleLabel(found.role);

  if (tab === "match" && found.role === "gate or length" && !paired) {
    role = "sets the gate, as the length is swept";
  }

  // A chart's row holds what it names with a number and sweeps it with
  // low:high, which the help of the rows says once for all of them.
  if (tab === "plot") {
    const group = CHART_GROUPS.find(([one]) => one === found.role);
    role = group && SLOT_VARIABLES.includes(quantity)
      ? group[1] : "only swept, on the x axis";
  }

  return `${found.meaning}${unit} &middot; <span class="role">${role}</span>`;
}

// The most rows a tab takes, one each for the gate, the length and the
// width, as any more is one too many (on Matching the length is swept).
function rowLimit(matching) { return matching ? 2 : 3; }

// Matching takes one value per row, as it sweeps the length.
function valuePlaceholder(matching) {
  return matching ? "value" : "value, or a comma list";
}

// The rows of What is known, each a quantity and its value, with a
// button that takes the row away, and one under them that adds a row
// while the rows are fewer than a tab takes. A row that names something
// its tab doesn't offer (VDS or VSB, which have fields of their own, or
// L on Matching) is left out.
function factRows(list, device, matching) {
  const tab = matching ? "match" : "op";
  const kept = list.filter(row => row.var && !notOffered(matching).includes(row.var));
  const rows = kept.map((row, i) => {
    const described = `${tab}-row-${i}-what`;
    return `<div class="oprow">
      ${quantityButton(i, row.var, described, `Quantity of row ${i + 1}`)}
      <input type="text" data-val="${i}" value="${escapeHtml(row.value)}"
        aria-label="Value of row ${i + 1}" aria-describedby="${described}"
        placeholder="${valuePlaceholder(matching)}">
      <button type="button" class="rowdrop" data-drop="${i}"
        aria-label="Remove row ${i + 1}" title="Remove this row">&times;</button>
    </div><p class="qdesc" id="${described}">${describeRow(row.var, tab)}</p>`;
  }).join("");
  const add = kept.length < rowLimit(matching)
    ? `<button type="button" class="addrow" data-opens="picker" data-add="${tab}"
        aria-haspopup="dialog" aria-expanded="false">+ Add a quantity</button>` : "";
  return rows + add;
}

// A row whose quantity is changed starts empty, as the value it held
// was for the quantity before (gm/ID 15 is not a VGS of 15 V).
function quantityChanged(button) {
  const row = button.closest(".oprow");
  const input = row.querySelector("input");
  const matching = Boolean(button.closest("#match-rows"));
  input.value = "";
  el(button.getAttribute("aria-describedby")).innerHTML =
    describeRow(button.value, matching ? "match" : "op");
  showFormulas(matching ? "match-form" : "op-form");
}

// The rows of a box drawn again, as after a row is added or taken away,
// which numbers them afresh, and the form told that they changed.
function redrawRows(box, list, focus) {
  const matching = box === "match-rows";
  const form = matching ? "match-form" : "op-form";
  el(box).innerHTML = factRows(list, readForm(form).device, matching);
  readAll(box);
  showFormulas(form);
  askPlan(matching ? "match" : "op");
  if (focus) focus();
}

function initRows() {
  document.addEventListener("click", event => {
    const opener = event.target.closest("#op-rows [data-opens], #match-rows [data-opens], #chart-form [data-opens]");
    if (opener) {
      if (PICK.anchor === opener) { closePicker(false); return; }
      openRowPicker(opener);
      return;
    }
    const drop = event.target.closest("[data-drop]");
    if (!drop) return;
    const box = drop.closest("#op-rows, #match-rows").id;
    const at = Number(drop.dataset.drop);
    const list = readRows(box).filter((_, i) => i !== at);
    redrawRows(box, list, () => {
      const next = el(box).querySelector(`[data-drop="${Math.min(at, list.length - 1)}"]`) ||
        el(box).querySelector("[data-add]");
      if (next) next.focus();
    });
  });
}

function openRowPicker(opener) {
  if (opener.closest("#chart-form")) {
    openPicker(opener, chartTable(opener.value),
      q => setQuantity(opener, q));
    return;
  }
  const box = opener.closest("#op-rows, #match-rows").id;
  const matching = box === "match-rows";
  const device = readForm(matching ? "match-form" : "op-form").device;

  if (opener.dataset.add) {
    openPicker(opener, factTable("", device, matching), q => {
      const list = readRows(box).concat([{var: q, value: ""}]);
      redrawRows(box, list, () =>
        el(box).querySelector(`[data-val="${list.length - 1}"]`).focus());
    });
    return;
  }

  openPicker(opener, factTable(opener.value, device, matching),
    q => setQuantity(opener, q));
}

// What a request carries: the bias fields as two rows ahead of the
// facts, which is how the server and Python callers take them.
function knownRows(form, box) {
  const v = readForm(form);
  return [{var: "VDS", value: v.VDS}, {var: "VSB", value: v.VSB}, ...readRows(box)];
}

// The line under the rows says what each fact sets, as the server's
// calculator reads them, and is asked for again a moment after the
// form stops changing. A slow answer to an earlier request is not shown
// over a newer one.
const PLAN = {op: {timer: null, asked: 0}, match: {timer: null, asked: 0}};

function askPlan(tab) {
  clearTimeout(PLAN[tab].timer);
  PLAN[tab].timer = setTimeout(() => showPlan(tab), 250);
}

async function showPlan(tab) {
  const [form, box] = tab === "op" ? ["op-form", "op-rows"] : ["match-form", "match-rows"];
  const asked = ++PLAN[tab].asked;
  const v = readForm(form);
  let r;

  try {
    r = await api("plan", {
      tab: tab === "op" ? "op" : "matching",
      device: v.device, corner: v.corner,
      rows: knownRows(form, box), expressions: v.expressions || "",
    });
  } catch (e) {
    r = {ok: false, text: e.message, expressions: null};
  }

  if (asked !== PLAN[tab].asked) return;

  showPairedRoles(tab, box, (r.devices || [])[0]);
  showRowProblems(form, box, r.problems || []);

  const line = el(tab + "-plan");
  line.textContent = r.text;
  line.className = "plan" +
    ((r.facts_ok === undefined ? r.ok : r.facts_ok) ? "" : " wrong");

  if (tab === "op") {
    const hint = el("op-expressions-hint");
    hint.textContent = r.expressions || EXPRESSIONS_HINT;
    hint.className = "hint" + (r.expressions ? " wrong" : "");
  }
}

// A second row that scales with the width counts as its ratio to the
// first (ID with W is a current density), so it sets the gate or the
// length rather than the width, and its line says so as the plan reads
// it, where every other row says what its quantity sets alone.
function showPairedRoles(tab, box, planned) {
  const paired = {};

  Object.entries((planned && planned.pairs) || {}).forEach(([label, pair]) => {
    const [first, second] = pair;
    const together = planned.together || [];
    const sets = (planned.gate || []).includes(label) ? "the gate"
      : (planned.length || []).includes(label) ? "the length"
      : together.includes(label)
        ? `the gate and the length with ${escapeHtml(together.find(other => other !== label))}`
      : tab === "match" ? "the gate" : "the gate or the length";
    paired[second] = {first, text: `with ${escapeHtml(first)}, sets ${sets}`};
  });

  // Two rows of the same quantity pair the second with the first.
  const anchored = new Set();

  el(box).querySelectorAll("[data-var]").forEach(select => {
    if (!select.value) return;
    let pair = paired[select.value];
    if (pair && pair.first === select.value && !anchored.has(select.value)) {
      anchored.add(select.value);
      pair = null;
    }
    el(select.getAttribute("aria-describedby")).innerHTML =
      describeRow(select.value, tab, pair ? pair.text : undefined);
  });
}

// What is wrong with a row or a bias field is shown under it, apart
// from the line under the rows, as it belongs to that one value. The
// server numbers the rows as they are sent, which is VDS and VSB first
// and then the facts, and a problem it can't place goes above the line.
function showRowProblems(form, box, problems) {
  // A number field's own note (see numberProblems) is not the plan's.
  const scope = el(form);
  scope.querySelectorAll(".rowmsg:not(.numbermsg)").forEach(node => node.remove());
  scope.querySelectorAll('input.wrong:not(.numfield)').forEach(
    node => node.classList.remove("wrong"));

  problems.forEach(problem => {
    let input = null;
    let anchor = null;

    if (problem.row === 0 || problem.row === 1) {
      input = scope.querySelector(
        `[data-name="${problem.row === 0 ? "VDS" : "VSB"}"]`);
      anchor = input;
    } else if (problem.row !== null && problem.row !== undefined) {
      input = el(box).querySelector(`[data-val="${problem.row - 2}"]`);
      // Under the line that says what the row's quantity is.
      anchor = input && input.closest(".oprow");
      if (anchor && anchor.nextElementSibling &&
          anchor.nextElementSibling.classList.contains("qdesc")) {
        anchor = anchor.nextElementSibling;
      }
    }

    if (input) input.classList.add("wrong");
    if (!anchor) anchor = el(box);

    // A second message for the same row (one for each device) goes
    // under the first.
    while (anchor.nextElementSibling &&
           anchor.nextElementSibling.classList.contains("rowmsg")) {
      anchor = anchor.nextElementSibling;
    }

    const note = document.createElement("span");
    note.className = "rowmsg";
    note.textContent = problem.message;
    anchor.insertAdjacentElement("afterend", note);
  });
}

function readRows(container) {
  const box = el(container);

  return Array.from(box.querySelectorAll("[data-var]")).map(select => ({
    var: select.value,
    value: box.querySelector(`[data-val="${select.dataset.var}"]`).value,
  }));
}

// A calculator result, with one column per case, the rows tagged with
// whether they were given or solved, and N/P for the two devices.
function report(r) {
  const multi = r.columns.length > 1 || r.columns[0];

  const head = multi
    ? `<tr><th></th>` + r.columns.map(c => `<th>${c}</th>`).join("") +
      (r.ratio ? `<th class="num">${r.ratio}</th>` : "") + `</tr>`
    : "";

  const table = list => `<table class="calc">${head}` + list.map(x => {
    const at = x.at ? ` <span class="at ${x.at}">${x.at}</span>` : "";
    return `<tr><td class="key">${term(x.label, x.key, x.help)}${at}</td>` +
      x.values.map(v => `<td class="val">${v}</td>`).join("") +
      (r.ratio ? `<td class="num">${x.ratio}</td>` : "") + `</tr>`;
  }).join("") + `</table>`;

  const notes = (r.notes || []).map(n => `<div class="note">${n}</div>`).join("");

  return notes + r.sections.map(sec => {
    const note = sec.note ? `<p class="secnote">${sec.note}</p>` : "";

    if (sec.collapsed) {
      return `<details class="fold"><summary>${sec.title}
        <span class="count">${sec.rows.length}</span></summary>` +
        note + table(sec.rows) + `</details>`;
    }

    return `<h3>${sec.title}</h3>` + note + table(sec.rows);
  }).join("");
}

async function runOp() {
  busy("op-out");
  try {
    const v = readForm("op-form");
    const r = await api("calculate", {
      device: v.device,
      corner: v.corner,
      use_valid: v.use_valid === "yes",
      expressions: v.expressions,
      rows: knownRows("op-form", "op-rows"),
    });
    el("op-out").innerHTML = report(r);
    settled("op-out", true);
  } catch (e) { fail("op-out", e); }
}

// Without tables there are no blocks to pick, which the header already
// says, so a block tab says so too rather than naming an empty block.
function noBlock(pick, out) {
  if (el(pick).value) return false;
  fail(out, new Error("There is no block to analyse, as no tables are " +
    "loaded (the line under the title says why)."));
  return true;
}

async function runBlock() {
  if (noBlock("block-pick", "block-out")) return;
  if (refused("block-form", "block-out")) return;
  busy("block-out");
  try {
    const name = el("block-pick").value;
    const values = readForm("block-form");
    const corner = values.corner;
    delete values.corner;

    const r = await api("block", {block: name, values, corner});

    let html = `<p class="muted">${escapeHtml(r.title || r.topology)}</p>` + sections(r.sections);

    const devices = Object.entries(r.devices);

    // Each device (or matched pair) folds away on its own, as the
    // charge matrix and the like do on the Operating point tab, as the
    // block's own numbers above are what is read first.
    if (devices.length) {
      html += `<h3>Devices</h3>` +
        devices.map(([instance, table]) => {
          const meta = (r.device_labels || {})[instance] || {};
          const role = meta.role
            ? `<span class="role">${meta.role}</span>` : "";
          return `<details class="fold"><summary>${meta.instances || instance}${role}
            <span class="count">${table.length}</span></summary>${rows(table)}</details>`;
        }).join("");
    }

    el("block-out").innerHTML = html + messages(r);
    settled("block-out", true);
  } catch (e) { serverProblem("block-form", e); fail("block-out", e); }
}

// ----------------------------------------------------------------------
// The chart list
//
// A figure is a stack of charts, and each chart names the quantities it
// carries (several in one chart are overlaid) and optionally its own
// lengths. A chart that names no lengths uses the default on the left,
// so one entry drives the whole figure until a chart needs to differ.
// ----------------------------------------------------------------------

// Must match SWEEP_ON_X in ui.py, which reads it back as "no quantity".
const SWEEP_ON_X = "the swept variable";

// ----------------------------------------------------------------------
// The plot tab
//
// One chart at a time is being edited, with its device, its
// operating point (five rows, each pinning a variable to a value or
// sweeping it with a range) and its traces. Pressing Plot beside a
// quantity puts it on the current chart, so a second press on another
// quantity overlays it, while a new chart stacks beneath. An expression
// typed into Y-Expr is a trace too.
// ----------------------------------------------------------------------

let SLOT_VARIABLES = [];
let RANGES = {};            // device -> quantity -> [min, max], in SI
let CHARTS = [];
let CURRENT = 0;
let DEFAULT_VDS = "1.5";
let DEFAULT_L = "1u";

// A number the way a SPICE deck writes it: 3.43u, 817m, 1.5Meg.
function eng(value) {
  if (!isFinite(value) || value === 0) return "0";

  const scale = [
    [1e12, "T"], [1e9, "G"], [1e6, "Meg"], [1e3, "k"], [1, ""],
    [1e-3, "m"], [1e-6, "u"], [1e-9, "n"], [1e-12, "p"], [1e-15, "f"],
    [1e-18, "a"],
  ];

  const size = Math.abs(value);

  for (const [unit, suffix] of scale) {
    if (size >= unit) {
      return String(Number((value / unit).toPrecision(3))) + suffix;
    }
  }

  return value.toExponential(2);
}

// ----------------------------------------------------------------------
// Numbers, units and prefixes
//
// A value is a number with an optional SPICE prefix and an optional
// unit, which has to be its quantity's own (100u, 100uA, 2mm). The
// prefixes and the units come from the server (moslut.scales), which
// reads every number with the same table, so the page takes what the
// server takes, and readNumber() follows scales.read() step for step.
// ----------------------------------------------------------------------

function numberTable() {
  return (STATE && STATE.numbers) || {prefixes: [], units: {}};
}

// The suffix a prefix is typed as, by its letter in lower case.
function prefixLetters() {
  const letters = {"µ": "u", "μ": "u"};
  numberTable().prefixes.forEach(([suffix]) => {
    if (suffix.length === 1) letters[suffix.toLowerCase()] = suffix;
  });
  return letters;
}

function prefixFactor(suffix) {
  const found = numberTable().prefixes.find(([one]) => one === suffix);
  return found ? found[1] : 1;
}

function unitSpellings() {
  const spellings = {};
  Object.entries(numberTable().units).forEach(([unit, [, names]]) =>
    names.forEach(name => { spellings[name.toLowerCase()] = unit; }));
  return spellings;
}

// What follows a number, as [suffix, unit], or null when it is neither,
// in the same order of rules as scales._tail().
function numberTail(tail) {
  if (tail === "") return ["", null];
  if (tail === "A" || tail === "F") return ["", tail];
  const low = tail.toLowerCase();
  const letters = prefixLetters();
  const spellings = unitSpellings();
  if (low === "meg") return ["Meg", null];
  if (tail.length === 1 && letters[low]) return [letters[low], null];
  if (spellings[low] !== undefined) return ["", spellings[low]];
  if (low.startsWith("meg") && spellings[low.slice(3)] !== undefined) {
    return ["Meg", spellings[low.slice(3)]];
  }
  if (letters[low[0]] && spellings[low.slice(1)] !== undefined) {
    return [letters[low[0]], spellings[low.slice(1)]];
  }
  return null;
}

// One typed number in its parts, {digits, exponent, suffix, unit}, or
// null, as scales.split() gives them.
function splitNumber(text) {
  const m = String(text).match(/^\s*\+?(-?(?:\d+\.?\d*|\.\d+))(?:[eE]([-+]?\d+))?\s*(.*?)\s*$/);
  if (!m) return null;
  const tail = numberTail(m[3]);
  if (!tail) return null;
  return {digits: m[1].replace(/\.$/, ""), exponent: m[2] ? Number(m[2]) : 0,
          suffix: tail[0], unit: tail[1]};
}

function unitExample(unit) {
  const found = numberTable().units[unit] || numberTable().units[""] || ["", [], "50"];
  const [, spellings, example] = found;
  if (!spellings.length || unit === "1/V") return example;
  return `${example} or ${example}${spellings[0]}`;
}

// The SI value of one typed number, where a unit, when one is typed, has
// to be `unit` (null takes any). It throws with the server's words.
function readNumber(text, unit, name) {
  const parts = splitNumber(text);
  const what = name || "This value";

  if (!parts) {
    throw new Error(`'${String(text).trim()}' is not a number. A value is digits with ` +
      `an optional prefix and unit, such as ${unit === null || unit === undefined
        ? "100u or 100uA" : unitExample(unit)}.`);
  }

  if (unit !== null && unit !== undefined && parts.unit !== null && parts.unit !== unit) {
    if (unit === "") throw new Error(`${what} is a ratio, so it takes no unit, not ${parts.unit}.`);
    if (unit === "1/V") throw new Error(`${what} is in 1/V, not ${parts.unit}.`);
    const kind = (numberTable().units[unit] || ["of its own kind"])[0];
    throw new Error(`${what} is ${kind}, so its unit is ${unit}, not ${parts.unit}.`);
  }

  return Number(`${parts.digits}e${parts.exponent}`) * prefixFactor(parts.suffix);
}

// The inverse of eng(): "3.5u" -> 3.5e-6, "817m" -> 0.817, and NaN for
// what isn't a number.
function parseEng(text) {
  try { return readNumber(text, null); } catch (e) { return NaN; }
}

// A value in SI form with the prefix that suits it and its unit, as
// scales.read_as() writes it: 100 µA, 2 mm, 15 V⁻¹.
function readOne(value, unit) {
  const figures = v => String(Number((v + 0).toPrecision(4)));
  if (unit === "1/V") return `${figures(value)} V⁻¹`;
  if (unit === "") return figures(value);
  if (unit === "%") return `${figures(value)} %`;
  if (value === 0 || !isFinite(value)) return `${figures(value)} ${unit}`;
  const scale = [["", 1, ""]].concat(numberTable().prefixes.map(([s, f, si]) => [s, f, si]))
    .sort((a, b) => b[1] - a[1]);
  for (const [, factor, si] of scale) {
    if (Math.abs(value) >= factor * (1 - 1e-9)) {
      return `${figures(value / factor)} ${si}${unit}`;
    }
  }
  return `${figures(value)} ${unit}`;
}

// The unit a value field takes: its own, given with the field, the
// unit of the quantity its row names, or V or 1/V for an inversion
// field as its chooser says. Null for a field that is no number.
const ROW_UNITS = {"gm/ID": "1/V", "V*": "V", VGS: "V", VDS: "V", VSB: "V",
                   L: "m", W: "m", ID: "A"};

function unitOfQuantity(quantity) {
  if (!quantity) return null;
  const found = HELP && HELP.quantities[quantity];
  if (found) return found.unit;
  return ROW_UNITS[quantity] !== undefined ? ROW_UNITS[quantity] : null;
}

function readingOf(input) {
  if (input.dataset.reads !== undefined) {
    return {unit: input.dataset.reads, name: input.dataset.label,
            scale: Number(input.dataset.scale || 1)};
  }
  const slot = input.closest(".slot");
  if (slot) {
    const vstar = slot.querySelector("select").value === "V*";
    return {unit: vstar ? "V" : "1/V", name: vstar ? "V*" : "gm/ID", scale: 1};
  }
  if (input.dataset.val !== undefined) {
    const box = input.closest(".oprow").parentElement;
    const select = box.querySelector(`[data-var="${input.dataset.val}"]`);
    const unit = unitOfQuantity(select && select.value);
    return unit === null ? null : {unit, name: select.value, scale: 1, row: true};
  }
  return null;
}

// What a field holds, read: [values, joined by] or a thrown message.
// A number with neither a prefix nor a unit in a field with a unit of
// its own (40 in a field in µA) is in that unit.
function readField(input, how) {
  const text = input.value.trim();
  const one = part => {
    const value = readNumber(part, how.unit, how.name);
    const parts = splitNumber(part);
    return parts.suffix === "" && parts.unit === null ? value * how.scale : value;
  };
  if (text.includes(":")) return [text.split(":").map(p => p.trim()).filter(Boolean).map(one), " to "];
  if (/[,;]/.test(text)) return [text.split(/[,;]+/).map(p => p.trim()).filter(Boolean).map(one), ", "];
  return [[one(text)], ""];
}

// The line under a value field that says how what is typed was read,
// such as "read as 100 µA", so that a reading nobody meant (2 m for a
// width of 2) is seen before anything is asked. On a row of Operating
// point or Matching, a value that can't be read is said by the line
// under the rows' own message, so this line then says nothing.
function showReading(input) {
  const how = readingOf(input);
  const anchor = input.closest(".slot") || (input.dataset.val !== undefined
    ? input.closest(".oprow") : input);
  let line = anchor.parentElement.querySelector(`:scope > .readas[data-for="${readasKey(input)}"]`);

  const text = input.value.trim();
  let said = "";
  let wrong = false;

  if (how && text && !input.disabled) {
    try {
      const [values, joined] = readField(input, how);
      said = "read as " + values.map(v => readOne(v, how.unit)).join(joined);
    } catch (e) {
      const planned = how.row && input.closest("#op-rows, #match-rows");
      said = planned ? "" : e.message;
      wrong = true;
    }
  }

  if (!said) { if (line) line.remove(); return; }

  if (!line) {
    line = document.createElement("span");
    line.dataset.for = readasKey(input);
    line.setAttribute("aria-live", "polite");
    // After the field and any note under it.
    let after = anchor;
    while (after.nextElementSibling && after.nextElementSibling.classList.contains("numbermsg")) {
      after = after.nextElementSibling;
    }
    after.insertAdjacentElement("afterend", line);
  }
  line.className = "readas" + (wrong ? " wrong" : "");
  line.textContent = said;
}

function readasKey(input) {
  return input.id || ("row-" + input.dataset.val);
}

// Every value field of a container, read again, as after it is drawn.
function readAll(container) {
  const scope = el(container);
  if (!scope) return;
  scope.querySelectorAll("input[data-reads], .slot input, input[data-val]").forEach(showReading);
}

// A number a row currently holds for a variable, or null.
function pinned(variable) {
  const form = el("chart-form");
  for (const select of form.querySelectorAll("[data-var]")) {
    if (select.value !== variable) continue;
    const text = form.querySelector(`[data-val="${select.dataset.var}"]`).value;
    if (text.includes(":") || text.includes(",")) return null;
    const value = parseEng(text);
    return isFinite(value) ? value : null;
  }
  return null;
}

function fullRange(variable) {
  const device = chart().device === "pfet" ? "pfet" : "nfet";
  const ranges = RANGES[device] || {};
  const info = (STATE.devices || {})[device] || {};
  const offset = (info.W || 0) - (info.W_eff || 0);

  // A current or a width has no range of its own in the table, as it
  // is the current density that does. Held together with the other
  // one, the density's span says what this one can reach, and a width
  // is kept inside the widths the server takes.
  if (variable === "ID" || variable === "W") {
    const density = ranges.id_w;
    const width = pinned("W");
    const current = pinned("ID");
    const widths = ranges.W || [0, Infinity];
    const within = w => Math.min(Math.max(w, widths[0]), widths[1]);

    if (variable === "ID" && density) {
      // With no width held, it is the characterised device's own.
      const effective = (width !== null ? width : (info.W || 0)) - offset;
      return eng(density[0] * effective) + ":" + eng(density[1] * effective);
    }

    if (variable === "W" && density && current !== null) {
      return eng(within(current / density[1] + offset)) + ":" +
        eng(within(current / density[0] + offset));
    }

    return "1u:100u";
  }

  const span = ranges[variable];

  return span ? eng(span[0]) + ":" + eng(span[1]) : "";
}

function defaultChart() {
  return {
    device: "nfet",
    rows: [
      {var: "gm/ID", value: "5:25"},
      {var: "L", value: DEFAULT_L},
      {var: "VDS", value: DEFAULT_VDS},
      {var: "VSB", value: "0"},
      {var: "ID", value: ""},
    ],
    quantities: ["gm_gds"],
  };
}

function initPlotTab(slotVariables, d, ranges) {
  SLOT_VARIABLES = slotVariables.length ? slotVariables
    : ["gm/ID", "V*", "VGS", "ID", "W", "L", "VDS", "VSB"];
  RANGES = ranges || {};
  DEFAULT_VDS = String(d.VDS);
  DEFAULT_L = d.L;
  CHARTS = [defaultChart()];
  CURRENT = 0;

  el("figure-form").innerHTML =
    field({name: "columns", label: "Columns", type: "choice",
           options: ["1", "2"], default: "1", help: "plot.columns"}) +
    cornerField();

  el("chart-tabs").addEventListener("click", event => {
    const tab = event.target.closest("[data-tab]");
    if (!tab) return;
    if (tab.dataset.tab === "add") addChart();
    else if (tab.dataset.tab === "drop") dropChart();
    else selectChart(Number(tab.dataset.tab));
  });

  el("quantity-table").addEventListener("click", event => {
    const button = event.target.closest("[data-plot]");
    if (button) toggleTrace(button.dataset.plot);
  });

  // A trace taken off with its button hands the focus to the next one,
  // or the one before, or the filter of the quantities when it was the
  // last, so the keyboard stays where it was rather than at the top.
  el("chart-traces").addEventListener("click", event => {
    const chip = event.target.closest("[data-trace]");
    if (!chip) return;
    const chips = Array.from(el("chart-traces").querySelectorAll("[data-trace]"));
    const at = chips.indexOf(chip);
    toggleTrace(chip.dataset.trace);
    const left = el("chart-traces").querySelectorAll("[data-trace]");
    (left[Math.min(at, left.length - 1)] || el("qfilter")).focus();
  });

  el("qfilter").addEventListener("input", renderQuantityTable);

  // Choosing what a row names fills in that thing's whole range, so a
  // quantity is on the x axis end to end with one click and a bias
  // sweep starts from its characterised span.
  el("chart-form").addEventListener("change", event => {
    // The quantities on offer are the chart's device's.
    if (event.target.closest('[data-name="device"]')) {
      syncChart();
      renderChartForm();
      renderQuantityTable();
      return;
    }

    const select = event.target.closest("[data-var]");
    if (!select) return;
    const value = el("chart-form").querySelector(
      `[data-val="${select.dataset.var}"]`);
    value.value = fullRange(select.value);
    el(select.getAttribute("aria-describedby")).innerHTML =
      describeRow(select.value, "plot");
  });

  el("yexpr").addEventListener("keydown", event => {
    if (event.key === "Enter") { event.preventDefault(); addExpression(); }
  });

  renderPlotTab();
}

function chart() { return CHARTS[CURRENT]; }

function escapeHtml(text) {
  return String(text).split("&").join("&amp;").split("<").join("&lt;")
    .split(">").join("&gt;").split('"').join("&quot;");
}

// The text of a piece of markup, such as a symbol with its subscripts,
// for an aria-label, which can't hold markup.
function plainText(markup) {
  const holder = document.createElement("div");
  holder.innerHTML = markup;
  return plainMath(holder.textContent);
}

function traceName(quantity) {
  return quantity.startsWith("=") ? quantity.slice(1).trim() : quantity;
}

function renderPlotTab() {
  renderChartTabs();
  renderChartForm();
  showDevice("plot", chart().device);
  renderTraces();
  renderQuantityTable();
}

function renderChartTabs() {
  el("chart-tabs").innerHTML =
    CHARTS.map((c, i) =>
      `<button type="button" class="ctab${i === CURRENT ? " on" : ""}" data-tab="${i}"` +
      ` aria-label="Chart ${i + 1}" aria-pressed="${i === CURRENT}">${i + 1}</button>`
    ).join("") +
    `<button type="button" class="ctab add" data-tab="add" aria-label="Add a chart"` +
    ` title="a new chart, with this one's rows and without its traces">+</button>` +
    (CHARTS.length > 1
      ? `<button type="button" class="ctab drop" data-tab="drop"` +
        ` aria-label="Remove chart ${CURRENT + 1}">remove ${CURRENT + 1}</button>` : "");
}

// The groups of a chart row's table: what sets the gate, the length,
// the size and the bias, which a number holds and low:high sweeps, and
// every other quantity, which only low:high puts on the x axis.
const CHART_GROUPS = [
  ["gate", "sets the gate"], ["length", "sets the length"],
  ["width", "sets the width"], ["bias", "a bias"],
];

// The table of a chart's row, where a row holds its quantity at a
// number or sweeps it, so it offers the quantities the rows take by
// what each sets, the bias with them, and below them those that can
// only be swept, on the x axis. gm_id and vstar are the tables' names
// for gm/ID and V*, which the rows already offer, so they are not
// offered again.
function chartTable(current) {
  const c = chart();
  const twins = ["gm_id", "vstar"];
  const others = ordered(quantitiesFor(c.device).filter(
    q => !SLOT_VARIABLES.includes(q) && !twins.includes(q)));
  if (current && !SLOT_VARIABLES.includes(current) && !others.includes(current)) {
    others.push(current);
  }
  const chips = list => list.map(q => chip(q, current)).join("");
  const cell = role => SLOT_VARIABLES.filter(v => roleOf(v) === role);
  return `<table class="qtable"><tr><th class="t-gate">Sets the gate</th>` +
    `<th class="t-length">Sets the length</th><th class="t-width">Sets the width</th>` +
    `<th class="t-bias">Bias</th></tr>` +
    `<tr><td class="t-gate">${chips(cell("gate"))}</td>` +
    `<td class="t-length">${chips(cell("length"))}</td>` +
    `<td class="t-width">${chips(cell("width"))}</td>` +
    `<td class="t-bias">${chips(cell("bias"))}</td></tr>` +
    `<tr><td class="t-x" colspan="4"><span class="qsub">only swept, on the x axis</span>` +
    `${chips(others)}</td></tr></table>`;
}

function renderChartForm() {
  parkHelp();
  const c = chart();

  const rows = c.rows.map((row, i) =>
    `<div class="oprow">
      ${quantityButton(i, row.var, `plot-row-${i}-what`, `Quantity of row ${i + 1}`)}
      <input type="text" data-val="${i}" value="${escapeHtml(row.value)}"
        aria-label="Value of row ${i + 1}" aria-describedby="plot-row-${i}-what"
        placeholder="value or low:high">
    </div><p class="qdesc" id="plot-row-${i}-what">${describeRow(row.var, "plot")}</p>`).join("");

  el("chart-form").innerHTML =
    field({name: "device", label: "Device", type: "choice",
           options: ["nfet", "pfet", "both"], default: c.device, help: "plot.device"}) +
    `<h3 class="charts">Operating point${helpButton("plot.rows", "Operating point")}</h3>
     <div id="oprows">${rows}</div><p class="formulas"></p>`;
  readAll("chart-form");
  showFormulas("chart-form");
}

function renderTraces() {
  const c = chart();

  // A trace is labelled as its axis is, with its symbol, and an
  // expression as it was typed.
  const shown = q => {
    const found = !q.startsWith("=") && HELP && HELP.quantities[q];
    return found && found.symbol ? found.symbol : escapeHtml(traceName(q));
  };

  el("chart-traces").innerHTML = c.quantities.length
    ? c.quantities.map(q =>
        `<button type="button" class="chip on" data-trace="${escapeHtml(q)}"
          title="remove" aria-label="Take ${escapeHtml(plainText(shown(q)))} off the chart">${shown(q)} &times;</button>`).join("")
    : `<span class="muted">nothing yet</span>`;
}

// The quantities in the groups of the rows' tables, by what each
// sets, and in the help's order within a group.
function byRole(list) {
  const groups = ROLE_GROUPS.concat(["bias"]);
  const rank = q => {
    const at = groups.indexOf(roleOf(q));
    return at < 0 ? groups.length : at;
  };
  const order = ordered(list);
  return order.slice().sort((a, b) =>
    rank(a) - rank(b) || order.indexOf(a) - order.indexOf(b));
}

// Each quantity with a few words on what it is, which the
// filter searches as well, so "gain" finds gm_gds.
function renderQuantityTable() {
  const c = chart();
  const filter = el("qfilter").value.trim().toLowerCase();

  el("quantity-table").innerHTML = byRole(quantitiesFor(c.device))
    .filter(q => {
      const found = HELP && HELP.quantities[q];
      const words = found ? `${found.short || ""} ${found.meaning || ""}` : "";
      return !filter || `${q} ${words}`.toLowerCase().includes(filter);
    })
    .map(q => {
      const on = c.quantities.includes(q);
      const found = HELP && HELP.quantities[q];
      const what = found ? ` title="${escapeHtml(found.meaning)}${found.unit ? ", in " + escapeHtml(found.unit) : ""}"` : "";
      const short = found && found.short
        ? ` <span class="qshort">${escapeHtml(found.short)}</span>` : "";
      return `<div class="qrow${on ? " on" : ""}">
        <span class="qname"${what}>${escapeHtml(q)}${short}</span>
        <button class="drop" data-plot="${escapeHtml(q)}" aria-label="${on ? "Take " + escapeHtml(q) + " off the chart" : "Plot " + escapeHtml(q)}">${on ? "on chart" : "Plot"}</button>
      </div>`;
    }).join("");
}

function syncChart() {
  const form = el("chart-form");
  if (!form.querySelector("[data-name]")) return;

  const c = chart();
  const v = readForm("chart-form");

  c.device = v.device;

  c.rows = Array.from(form.querySelectorAll("[data-var]")).map(select => ({
    var: select.value,
    value: form.querySelector(`[data-val="${select.dataset.var}"]`).value,
  }));
}

function selectChart(index) {
  syncChart();
  CURRENT = index;
  renderPlotTab();
}

function addChart() {
  // A new chart starts as a copy of this one with no traces, so the
  // operating point carries over and only the quantities need
  // choosing.
  syncChart();

  const twin = JSON.parse(JSON.stringify(chart()));
  twin.quantities = [];

  CHARTS.push(twin);
  CURRENT = CHARTS.length - 1;

  renderPlotTab();
  markStale("plot");
}

function dropChart() {
  syncChart();

  if (CHARTS.length <= 1) return;

  CHARTS.splice(CURRENT, 1);
  CURRENT = Math.min(CURRENT, CHARTS.length - 1);

  renderPlotTab();
  markStale("plot");
}

function toggleTrace(quantity) {
  syncChart();

  const list = chart().quantities;
  const at = list.indexOf(quantity);

  if (at >= 0) list.splice(at, 1); else list.push(quantity);

  renderTraces();
  renderQuantityTable();
  markStale("plot");
}

function addExpression() {
  const text = el("yexpr").value.trim();

  if (!text) return;

  const key = "=" + text;

  if (!chart().quantities.includes(key)) chart().quantities.push(key);

  el("yexpr").value = "";

  renderTraces();
  markStale("plot");
}


// ----------------------------------------------------------------------
// Charts
//
// The server sends the series behind a figure, not just its raster, so
// the plot can be hovered over and zoomed. The matplotlib PNG comes
// along as well, as it is the fallback for the contour maps, which do
// not survive the trip, and the thing to save when a figure is
// finished.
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

  // niceStep yields a 1, 2, 2.5 or 5 mantissa, and only 2.5 needs a
  // digit the exponent does not already imply.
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

    // With both ends on the same side of the level, there is no
    // crossing in between.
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
     <div class="legend"></div>` +
    (panel.note ? `<div class="cnote">${panel.note}</div>` : "") +
    `<div class="readout"></div>
     <div class="chint">drag to zoom &middot; double-click to reset &middot;
       type a value after at to read the curves there</div>`;

  host.appendChild(wrap);

  const svg = wrap.querySelector("svg");
  const tip = wrap.querySelector(".tip");
  const plotBox = wrap.querySelector(".cplot");

  wrap.querySelector(".legend").innerHTML = panel.series
    .filter(s => s.label)
    .map(s => `<span><i style="border-top-color:${s.color};border-top-style:` +
              `${s.dash ? "dashed" : "solid"}"></i><span>${s.label}</span></span>`)
    .join("");

  // Extents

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

  // Drawing

  function draw() {
    const width = plotBox.clientWidth;

    if (!width) return;

    const height = Math.max(250, Math.min(430, Math.round(width * 0.62)));

    // Ticks depend only on the value range, so they can be laid out
    // before the pixel frame, which lets the gutters be sized to the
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

  // Pointer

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

    // Series sampled on a coarser grid (the characterised lengths
    // under a continuous sweep) only report where they have a point,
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

    // Capture keeps the drag alive past the edge of the plot, however
    // a pointer that cannot be captured is not a reason to refuse the
    // zoom.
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

    // A stray click is not taken as a zoom.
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

  // Readout
  //
  // We can type an x and read every curve's y off it, or type a y and
  // read back the x where each curve crosses it, which a curve may do
  // more than once. Both answers come from the samples already on the
  // page, so they need no round trip.

  function seriesName(s) {
    if (s.label) return s.label;

    return ((s.axis || "y") === "y2" ? panel.y2label : panel.ylabel)
      || "value";
  }

  const sides = ["y", "y2"].filter(
    axis => lineSeries.some(s => (s.axis || "y") === axis)
  );

  // Each field says what it reads, as "at gm/ID" alone doesn't, without
  // the unit the axis gives in brackets.
  const axisName = label => plainText(label).replace(/\s*\[[^\]]*\]\s*$/, "");

  wrap.querySelector(".readout").innerHTML = [
    `<div class="prow"><label>at <b>${panel.xlabel || "x"}</b>` +
    ` <input type="text" data-probe="x" placeholder="value"` +
    ` aria-label="Read the curves at this ${escapeHtml(axisName(panel.xlabel || "x"))}"></label>` +
    `<span class="pout" data-out="x"></span></div>`,
  ].concat(sides.map(axis => {
    const name = (axis === "y2" ? panel.y2label : panel.ylabel) || axis;

    return `<div class="prow"><label>at <b>${name}</b>` +
      ` <input type="text" data-probe="${axis}" placeholder="value"` +
      ` aria-label="Read where the curves reach this ${escapeHtml(axisName(name))}"></label>` +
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

function renderFigure(id, r, columns) {
  const host = el(id);

  // A chart with no trace is left out, and says so above the rest.
  const leftOut = (r.left_out || []).map(n => `<p class="plotnote">${escapeHtml(n)}</p>`).join("");

  host.innerHTML = "";

  if (!r.chart || !r.chart.panels || !r.chart.panels.length) {
    host.innerHTML = leftOut + `<img class="plot" src="data:image/png;base64,${r.png}">` +
      (r.notes || []).map(n => `<p class="plotnote">${n}</p>`).join("");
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

  live.className = "live" + (String(columns) === "2" ? " cols2" : "");

  const img = document.createElement("img");

  img.className = "plot";
  img.src = "data:image/png;base64," + r.png;
  img.hidden = true;

  host.insertAdjacentHTML("beforeend", leftOut);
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
    syncChart();

    const figure = readForm("figure-form");

    const payload = {
      ...figure,
      charts: CHARTS.map(c => ({
        device: c.device,
        rows: c.rows,
        quantities: c.quantities,
      })),
    };

    const r = await api("plot", payload);

    // When no row holds a range, the answer is a set of values rather
    // than a chart.
    if (r.values) {
      el("plot-out").innerHTML =
        `<p class="muted">No row holds a range, so these are the values
         at that point.</p>` +
        r.values.map((one, i) =>
          (r.values.length > 1 ? `<h3>Chart ${i + 1}</h3>` : "") +
          report(one)).join("");
      settled("plot-out", true);
      return;
    }

    renderFigure("plot-out", r, figure.columns);
    settled("plot-out", true);
  } catch (e) { fail("plot-out", e); }
}

async function runMatch() {
  if (refused("match-form", "match-out")) return;
  busy("match-out");
  try {
    const v = readForm("match-form");
    const r = await api("matching", {
      device: v.device, corner: v.corner, target: v.target,
      rows: knownRows("match-form", "match-rows"),
    });
    // Every column is a number, so its heading sits over its digits.
    const head = r.columns.map(c =>
      `<th class="num">${term(c.label, c.key, c.help)}${c.unit ? ` <span class="unit">[${c.unit}]</span>` : ""}` +
      `${c.note ? ` <span class="at">${c.note}</span>` : ""}</th>`).join("");

    el("match-out").innerHTML =
      "<h3>Shortest length that meets the budget</h3>" + rows(r.headline) +
      "<h3>The whole trade</h3>" +
      (r.note ? `<div class="note">${r.note}</div>` : "") +
      `<table><tr>${head}</tr>` +
      r.table.map(x =>
        `<tr${x.chosen ? ` class="chosen"` : ""}>` + r.columns.map(c =>
          `<td class="num">${x[c.key]}</td>`).join("") + `</tr>`).join("") +
      `</table>`;
    settled("match-out", true);
  } catch (e) { fail("match-out", e); }
}

async function runCorners() {
  if (noBlock("corner-pick", "corner-out")) return;
  if (refused("corner-form", "corner-out")) return;
  busy("corner-out");
  try {
    const name = el("corner-pick").value;
    const r = await api("corners", {block: name, values: readForm("corner-form")});

    let html = `<p class="muted">${escapeHtml(r.title || r.topology)} across
      ${r.corners.map(escapeHtml).join(", ")} (nominal ${escapeHtml(r.nominal)})</p>`;

    if (r.corners.length < 2) {
      html += `<div class="note">Only the tables of one corner are loaded, so
        every spread below is zero. <a href="#guide-corner-fill">Corners, in
        the Guide</a>, says how to build the others.</div>`;
    }

    html += `<div class="note">Spread is
      (max &minus; min) as a fraction of the nominal corner.</div>`;

    html += r.sections.map(sec => {
      const body =
        `<table class="env"><colgroup><col class="key"><col><col class="at"><col>
         <col><col class="at"><col class="spread"></colgroup>
         <tr><th>metric</th><th>min</th><th>at</th><th>nominal</th>
         <th>max</th><th>at</th><th class="num">spread</th></tr>` +
        sec.rows.map(x => {
          // A row that some corners could not give is taken over the
          // others only.
          const partial = x.missing && x.missing.length
            ? ` <span class="at">not at ${x.missing.map(escapeHtml).join(", ")}</span>`
            : "";
          return `<tr><td class="key">${term(x.label || x.key, x.key, x.help)}${partial}</td><td>${x.min}</td>
           <td class="muted">${escapeHtml(x.min_corner)}</td><td>${x.nominal}</td>
           <td>${x.max}</td><td class="muted">${escapeHtml(x.max_corner)}</td>
           <td class="num">${x.spread}</td></tr>`;
        }).join("") + `</table>`;

      if (sec.collapsed) {
        return `<details class="fold"><summary>${sec.title}
          <span class="count">${sec.rows.length}</span></summary>${body}</details>`;
      }

      return `<h3>${sec.title}</h3>${body}`;
    }).join("");

    const failed = Object.entries(r.failures);

    if (failed.length) {
      html += `<div class="warn"><b>Corners that could not be biased</b><ul>` +
        failed.map(([c, m]) =>
          `<li><b>${escapeHtml(c)}</b>: ${escapeHtml(m)}</li>`).join("") + `</ul></div>`;
    }

    el("corner-out").innerHTML = html + messages(r);
    settled("corner-out", true);
  } catch (e) { serverProblem("corner-form", e); fail("corner-out", e); }
}

/* ---------------------------------------------------------------- */

// ----------------------------------------------------------------------
// Help
//
// One note serves every field and every row of a result. A field's i
// opens it on a click (or Enter or Space), and the name of a row of a
// result opens it when it is pointed at or focused, and keeps it open
// when it is clicked. Escape closes it and gives the focus back. The
// note is put just after what opened it, so that Tab goes from the
// button into it and on to the next field.
// ----------------------------------------------------------------------

const POP = {anchor: null, pinned: false, timer: null};

// The note, which a result drawn again over it would take away with it,
// so it is made again whenever it is missing.
function helpPop() {
  let pop = el("help-pop");

  if (!pop) {
    pop = document.createElement("div");
    pop.className = "pop";
    pop.id = "help-pop";
    pop.hidden = true;
    document.body.appendChild(pop);
  }

  return pop;
}

function helpOfField(key) {
  const found = HELP && HELP.fields[key];
  if (!found) return null;

  const unit = found.unit
    ? `<p><span class="lbl">Unit</span>${found.unit}</p>` : "";

  return {
    title: found.label,
    body: `<p>${found.what}</p>` + unit +
      `<p><span class="lbl">How to type it</span>${found.typing}</p>` +
      `<p><span class="lbl">Example</span>${found.example}</p>` +
      `<p><a href="#guide-${found.guide}">More in the Guide</a></p>`,
  };
}

function helpOfTerm(button) {
  const key = button.dataset.key;
  const named = key && !button.textContent.includes(key)
    ? ` <code>${escapeHtml(key)}</code>` : "";

  return {
    title: button.innerHTML + named,
    body: (button.dataset.what ? `<p>${button.dataset.what}</p>` : "") +
      (button.dataset.how
        ? `<p><span class="lbl">How it is found</span>${button.dataset.how}</p>` : ""),
  };
}

function openHelp(anchor, pinned) {
  const content = anchor.classList.contains("info")
    ? helpOfField(anchor.dataset.help) : helpOfTerm(anchor);

  if (!content || !anchor.isConnected) return;

  if (POP.anchor && POP.anchor !== anchor) closeHelp(false);

  const pop = helpPop();

  pop.innerHTML = `<div class="pt" id="help-pop-title">${content.title}</div>` +
    content.body;

  // A note opened on purpose is a small dialog, which may hold a link,
  // while one that only follows the pointer or the focus describes what
  // it is beside.
  if (pinned) {
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-labelledby", "help-pop-title");
    anchor.removeAttribute("aria-describedby");
  } else {
    pop.setAttribute("role", "tooltip");
    pop.removeAttribute("aria-labelledby");
    anchor.setAttribute("aria-describedby", "help-pop");
  }

  anchor.insertAdjacentElement("afterend", pop);
  pop.hidden = false;
  anchor.setAttribute("aria-expanded", "true");
  anchor.setAttribute("aria-controls", "help-pop");

  POP.anchor = anchor;
  POP.pinned = pinned;

  placeHelp(anchor, pop);
}

function closeHelp(focusBack) {
  clearTimeout(POP.timer);

  const anchor = POP.anchor;

  helpPop().hidden = true;
  POP.anchor = null;
  POP.pinned = false;

  if (anchor) {
    anchor.setAttribute("aria-expanded", "false");
    anchor.removeAttribute("aria-describedby");
    if (focusBack && anchor.isConnected) anchor.focus();
  }
}

// Below what opened it, or above when there is no room below, and kept
// inside the window.
function placeHelp(anchor, pop) {
  const width = document.documentElement.clientWidth;

  pop.style.maxWidth = Math.min(360, width - 24) + "px";
  pop.style.left = "0px";
  pop.style.top = "0px";

  const at = anchor.getBoundingClientRect();
  const origin = pop.getBoundingClientRect();
  const left = Math.max(8, Math.min(at.left, width - pop.offsetWidth - 8));
  let top = at.bottom + 6;

  if (top + pop.offsetHeight > window.innerHeight - 8 &&
      at.top - pop.offsetHeight - 6 > 8) {
    top = at.top - pop.offsetHeight - 6;
  }

  pop.style.left = (left - origin.left) + "px";
  pop.style.top = (top - origin.top) + "px";
}

function initHelp() {
  document.addEventListener("click", event => {
    const link = event.target.closest('a[href^="#guide-"]');

    if (link) {
      event.preventDefault();
      // Back returns to the button whose note held the link, or to the
      // link itself.
      const from = link.closest("#help-pop") && POP.anchor ? POP.anchor : link;
      closeHelp(false);
      openGuide(link.getAttribute("href").slice("#guide-".length), from);
      return;
    }

    const example = event.target.closest("[data-example]");

    if (example) {
      const [tab, id] = example.dataset.example.split(":");
      runExample(tab, id);
      return;
    }

    const anchor = event.target.closest("button.info, button.term");

    if (anchor) {
      if (POP.anchor === anchor && POP.pinned) closeHelp(false);
      else openHelp(anchor, true);
      return;
    }

    if (!event.target.closest("#help-pop")) closeHelp(false);
  });

  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || helpPop().hidden) return;

    const inside = POP.anchor === document.activeElement ||
      helpPop().contains(document.activeElement);

    event.preventDefault();
    closeHelp(inside);
  });

  // The name of a row explains itself when it is pointed at.
  document.addEventListener("mouseover", event => {
    const anchor = event.target.closest("button.term");

    if (!anchor || POP.pinned || POP.anchor === anchor) return;

    clearTimeout(POP.timer);
    POP.timer = setTimeout(() => openHelp(anchor, false), 250);
  });

  document.addEventListener("mouseout", event => {
    const anchor = event.target.closest("button.term, #help-pop");
    const going = event.relatedTarget;

    if (!anchor) return;

    clearTimeout(POP.timer);

    if (POP.pinned || !POP.anchor) return;
    if (going && (going === POP.anchor || helpPop().contains(going))) return;

    closeHelp(false);
  });

  // And when it is reached with Tab, while anything else that takes the
  // focus closes the note.
  document.addEventListener("focusin", event => {
    const target = event.target;

    if (POP.anchor && target !== POP.anchor && !helpPop().contains(target)) {
      closeHelp(false);
    }

    if (target.matches && target.matches("button.term") && !POP.anchor) {
      openHelp(target, false);
    }
  });

  window.addEventListener("resize", () => {
    if (POP.anchor) placeHelp(POP.anchor, helpPop());
  });
}

// ----------------------------------------------------------------------
// The Guide
// ----------------------------------------------------------------------

function buildGuide() {
  const sections = HELP.guide;

  el("guide-toc").innerHTML = sections.map(sec => {
    const parts = [];
    const holder = document.createElement("div");

    holder.innerHTML = sec.html;
    holder.querySelectorAll("h3[id]").forEach(h =>
      parts.push(`<li><a href="#${h.id}">${h.innerHTML}</a></li>`));

    return `<li><a href="#guide-${sec.id}">${sec.title}</a>` +
      (parts.length ? `<ul>${parts.join("")}</ul>` : "") + `</li>`;
  }).join("");

  el("guide-body").innerHTML = sections.map(sec =>
    `<div class="gsec" id="guide-${sec.id}" tabindex="-1">` +
    `<h2>${sec.title}</h2>${sec.html}</div>`).join("");

  el("guide-body").querySelectorAll("[data-examples]").forEach(box => {
    const tab = box.dataset.examples;

    box.innerHTML = (HELP.examples[tab] || []).map(x =>
      `<div class="example"><button type="button" class="add"` +
      ` data-example="${tab}:${x.id}">${x.label}</button>` +
      `<span class="muted">${x.note}</span></div>`).join("");
  });

  el("guide-body").querySelectorAll("[data-glossary]").forEach(box => {
    box.innerHTML = glossaryTable();
  });
}

function glossaryTable() {
  const carried = yes => yes ? `<td class="y">yes</td>` : `<td class="n">no</td>`;

  return `<table class="gloss"><tr><th>name</th><th>symbol</th><th>what it is</th>` +
    `<th>unit</th><th>in a row</th><th>NFET</th><th>PFET</th></tr>` +
    HELP.glossary.map(q =>
      `<tr><td><code>${q.name}</code>` +
      (q.written ? `<span class="written"><code>${q.written}</code> in an expression</span>` : "") +
      `</td><td>${q.symbol || ""}</td>` +
      `<td>${q.meaning}${q.formula ? `, ${q.formula}` : ""}</td>` +
      `<td>${q.unit || "-"}</td>` +
      `<td>${q.role && q.in_row !== false ? roleLabel(q.role) : "-"}</td>` +
      carried(q.carried.nfet) + carried(q.carried.pfet) + `</tr>`).join("") +
    `</table>`;
}

function openGuide(anchor, from) {
  remember({tab: "guide", anchor}, from);
  showTab("guide", false);
  scrollToGuide(anchor);
}

function scrollToGuide(anchor) {
  const target = el("guide-" + anchor) || el("guide-start");

  if (!target) return;

  target.setAttribute("tabindex", "-1");
  target.scrollIntoView({block: "start"});
  target.focus({preventScroll: true});
}

// Back and Forward show the tab of the step, at the place in the Guide
// it opened or as far down as it was scrolled, with the focus back on
// what had it. A step the page didn't make (the address typed with a
// #guide- or #tab- of its own) is read from the address.
function walkHistory(state) {
  const hash = location.hash.slice(1);
  state = state || (hash.startsWith("guide-")
    ? {tab: "guide", anchor: hash.slice("guide-".length)}
    : {tab: TABS.some(([id]) => "tab-" + id === hash) ? hash.slice(4) : "op"});

  showTab(state.tab, false);

  if (state.anchor && state.scroll === undefined) {
    scrollToGuide(state.anchor);
    return;
  }

  window.scrollTo(0, state.scroll || 0);
  const focus = state.focus && el(state.focus);
  if (focus) focus.focus({preventScroll: true});
}

// ----------------------------------------------------------------------
// The worked examples of the Guide, each of which fills in its tab and
// runs it.
// ----------------------------------------------------------------------

// Up to three lengths about the default one, half and twice it, that
// both devices' tables hold.
function threeLengths(d) {
  const n = STATE.devices.nfet.axes;
  const p = STATE.devices.pfet.axes;
  const low = Math.max(n.L.min, p.L.min);
  const high = Math.min(n.L.max, p.L.max);
  const L = parseEng(d.L);

  return [L / 2, L, L * 2].filter(v => v >= low && v <= high)
    .map(v => v === L ? d.L : eng(v)).join(", ");
}

function exampleValue(text, d) {
  return String(text).split("{VDS}").join(d.VDS)
    .split("{L3}").join(threeLengths(d)).split("{L}").join(d.L);
}

function runExample(tab, id) {
  const x = ((HELP && HELP.examples[tab]) || []).find(one => one.id === id);

  if (!x || !STATE) return;

  const d = deviceDefaults();
  const fill = text => exampleValue(text, d);

  if (tab === "op" || tab === "match") {
    const form = el(tab + "-form");
    const matching = tab === "match";

    Object.entries(x.form).forEach(([name, value]) => {
      const node = form.querySelector(`[data-name="${name}"]`);
      if (node) node.value = fill(value);
    });

    el(tab + "-rows").innerHTML = factRows(
      x.rows.map(([name, value]) => ({var: name, value: fill(value)})),
      x.form.device, matching);
    readAll(tab + "-form");
    showFormulas(tab + "-form");
    showDevice(tab, readForm(tab + "-form").device);

    showTab(tab);
    window.scrollTo(0, 0);
    askPlan(tab);

    if (matching) runMatch(); else runOp();
    return;
  }

  if (tab === "block" || tab === "corner") {
    el(tab + "-pick").value = x.block;

    if (tab === "block") renderBlockForm(); else renderCornerForm();

    Object.entries(x.values).forEach(([name, value]) => {
      const node = el(tab + "-form").querySelector(`[data-name="${name}"]`);
      if (node) node.value = fill(value);
    });
    showWhen(tab + "-form");
    readAll(tab + "-form");

    showTab(tab);
    window.scrollTo(0, 0);

    if (tab === "block") runBlock(); else runCorners();
    return;
  }

  if (tab === "plot") {
    CHARTS = [{
      device: x.chart.device,
      rows: x.chart.rows.map(([name, value]) => ({var: name, value: fill(value)})),
      quantities: x.chart.quantities.slice(),
    }];
    CURRENT = 0;
    renderPlotTab();
    showTab("plot");
    window.scrollTo(0, 0);
    runPlot();
  }
}

/* ---------------------------------------------------------------- */

function mismatchText(c) {
  // A table may not carry the Pelgrom constants, and then we say so
  // rather than print 0.00.
  const avt = v => (typeof v === "number" && isFinite(v))
    ? `${(v * 1e9).toFixed(2)}` : null;
  const nText = avt(c.avt_n);
  const pText = avt(c.avt_p);

  if (nText === null && pText === null) {
    return "Mismatch: no mismatch data in these tables. ";
  }

  return `Mismatch $A_{VT}$ ${nText === null ? "no mismatch data" : nText + " mV&middot;&micro;m"} (N) / ` +
    `${pText === null ? "no mismatch data" : pText + " mV&middot;&micro;m"} (P). `;
}

// One figure when both devices' tables share it, and one for each
// otherwise, as a profile may give each device its own grid and width.
function perDevice(nText, pText) {
  if (nText === pText) return nText;
  return `${nText || "not recorded"} (N), ${pText || "not recorded"} (P)`;
}

// ----------------------------------------------------------------------
// The drawings
//
// Under each form is a drawing of what it sizes: the device, with its
// terminals named, on Operating point, Plots and Matching, and the block
// with its devices and nodes named, as its result names them, on Circuit
// blocks and Corners. They are drawn by tools/draw_schematics.py and the
// package carries them in moslut/static/schematics.
// ----------------------------------------------------------------------

const DEVICE_NAMES = {nfet: "an NFET", pfet: "a PFET"};

function schematicFile(name) {
  return `static/schematics/${name}.svg`;
}

function showDevice(tab, device) {
  const box = el(tab + "-schematic");
  if (!box) return;
  const devices = device === "both" ? ["nfet", "pfet"] : [device || "nfet"];
  box.innerHTML = `<div class="device${devices.length > 1 ? " pair" : ""}">` +
    devices.map(d => `<img tabindex="0" src="${schematicFile("device_" + d)}" ` +
      `alt="The symbol of ${DEVICE_NAMES[d]}, with its gate G, drain D, source S and bulk B">`).join("") +
    `</div><figcaption>${devices.map(d => d.toUpperCase()).join(" and ")}, ` +
    `with its terminals</figcaption>`;
}

// The drawing of a block, of its input device's type, and for the
// common-source stage its load and for the source follower its bulk.
function blockSchematic(form, name) {
  const v = readForm(form);
  const device = (v.input_device || v.device || "nfet") === "pfet" ? "pfet" : "nfet";
  let file = name;
  if (name === "common_source") file += "_" + (v.load || "current_source");
  if (name === "source_follower") file += v.bulk_to_source === "yes" ? "_tied" : "_rail";
  return schematicFile(`${file}_${device}`);
}

function showBlock(tab) {
  const box = el(tab + "-schematic");
  const pick = el(tab === "block" ? "block-pick" : "corner-pick");
  if (!box || !pick || !pick.value) { if (box) box.innerHTML = ""; return; }
  const title = ((STATE && STATE.block_names) || {})[pick.value] || pick.value;
  box.innerHTML = `<img tabindex="0" src="${blockSchematic(tab + "-form", pick.value)}" ` +
    `alt="The schematic of the ${escapeHtml(title)}, with its devices and nodes named">` +
    `<figcaption>${escapeHtml(title)}, larger with a click</figcaption>`;
}

// A drawing is small in its card, so a click opens it over the page,
// and a click or Escape closes it again.
function enlargeSchematic(img) {
  const big = document.createElement("div");
  big.id = "schematic-big";
  big.setAttribute("role", "dialog");
  big.setAttribute("aria-label", img.alt);
  big.tabIndex = -1;
  big.innerHTML = `<img src="${img.getAttribute("src")}" alt="${escapeHtml(img.alt)}">`;
  const close = () => { big.remove(); img.focus(); };
  big.addEventListener("click", close);
  big.addEventListener("keydown", event => { if (event.key === "Escape") close(); });
  document.body.appendChild(big);
  big.focus();
}

function initSchematics() {
  document.addEventListener("click", event => {
    const img = event.target.closest(".schematic img");
    if (img) enlargeSchematic(img);
  });
  document.addEventListener("keydown", event => {
    const img = event.target.closest && event.target.closest(".schematic img");
    if (img && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      enlargeSchematic(img);
    }
  });
  const device = form => (readForm(form).device || "nfet");
  showDevice("op", device("op-form"));
  showDevice("match", device("match-form"));
  showDevice("plot", chart().device);
  showBlock("block");
  showBlock("corner");

  [["op-form", "op"], ["match-form", "match"], ["chart-form", "plot"]].forEach(([form, tab]) =>
    el(form).addEventListener("change", event => {
      if (event.target.closest('[data-name="device"]')) showDevice(tab, event.target.value);
    }));
  [["block-form", "block"], ["corner-form", "corner"]].forEach(([form, tab]) =>
    el(form).addEventListener("change", () => showBlock(tab)));
  el("block-pick").addEventListener("change", () => showBlock("block"));
  el("corner-pick").addEventListener("change", () => showBlock("corner"));
}

async function boot() {
  el("nav").innerHTML = TABS.map(([id, label]) =>
    `<button id="nav-${id}" class="${id === 'op' ? 'active' : ''}"
      onclick="showTab('${id}')"${id === "op" ? ' aria-current="page"' : ""}>${label}</button>`).join("");

  MATH_WATCH.observe(document.body, {childList: true, subtree: true});
  setMath(document.body);
  initHelp();
  initPicker();
  initRows();
  initStale();

  history.scrollRestoration = "manual";
  window.addEventListener("popstate", event => walkHistory(event.state));

  // A field typed into loses its note, and says again how it is read.
  document.addEventListener("input", event => {
    const target = event.target;
    if (!target.matches || !target.matches("input")) return;
    if (target.matches("input.wrong") && (target.matches(".numfield") || target.closest(".slot"))) {
      clearNumberProblem(target);
    }
    showReading(target);
  });

  // A row's quantity or an inversion field's chooser changes what its
  // value is read in, and the handlers of the forms, which fill or
  // empty the value, have run by the time this one does.
  document.addEventListener("change", event => {
    const select = event.target;
    if (!select.matches || !select.matches("select, .qbutton")) return;
    if (select.dataset.var !== undefined) {
      const box = select.closest(".oprow");
      const input = box && box.querySelector("[data-val]");
      if (input) showReading(input);
    } else if (select.closest(".slot")) {
      showReading(select.closest(".slot").querySelector("input"));
    }
  });

  try {
    STATE = await api("state");
  } catch (e) {
    el("status").innerHTML =
      `<span style="color:var(--error)">${escapeHtml(e.message)}</span>`;
    return;
  }

  // The help is the page's only other request, and the page still works
  // without it, only without its notes and its Guide.
  try {
    HELP = await api("help");
  } catch (e) {
    HELP = null;
    el("guide-body").innerHTML =
      `<div class="error">${escapeHtml(e.message)}</div>`;
  }

  const n = STATE.devices.nfet;
  const p = STATE.devices.pfet;

  // The header says what the tables say about themselves, and a field
  // a table doesn't give is left out, as is the "unspecified" that a
  // table recording no technology is read as.
  const technology = STATE.technology === "unspecified" ? "" : STATE.technology;
  const names = [n, p].map(d => d.device || d.model).filter(Boolean);
  const where = [technology, n.corner].filter(Boolean);

  document.title = ["MOSLUT", ...where].join(" \u00b7 ");

  el("subtitle").innerHTML = STATE.demo
    ? "Synthetic demonstration device, not a real process. " +
      "Build tables of your own with <b>moslut characterise</b>."
    : "CMOS Sizing Assistant (beta)";

  const vddFrom = {
    given: "", tables: "", VDS: " (the largest VDS, as the tables don't give it)",
  }[STATE.VDD_from] || "";

  const lengths = d => `${(d.axes.L.min * 1e6).toFixed(3)}&ndash;` +
    `${(d.axes.L.max * 1e6).toFixed(3)} &micro;m (${d.axes.L.count})`;
  const drains = d => `${d.axes.VDS.min.toFixed(2)}&ndash;${d.axes.VDS.max.toFixed(2)} V`;
  const celsius = d => d.temperature !== undefined ? `${d.temperature} &deg;C` : "";
  const temperature = perDevice(celsius(n), celsius(p));

  // The parts are only physical when both tables carry them.
  const overlaps = n.extended && p.extended ? ""
    : n.extended ? " (N)" : p.extended ? " (P)" : null;

  el("status").innerHTML =
    (technology ? `<b>${escapeHtml(technology)}</b> at ` : "VDD ") +
    `${STATE.VDD} V${vddFrom} &middot; ` +
    (names.length ? `${names.map(escapeHtml).join(" / ")} &middot; ` : "") +
    (temperature ? `${temperature} &middot; ` : "") +
    `L ${perDevice(lengths(n), lengths(p))} &middot; ` +
    `VDS ${perDevice(drains(n), drains(p))} &middot; ` +
    `corners: <b>${STATE.corners.map(escapeHtml).join(", ")}</b> &middot; ` +
    perDevice(n.dtype, p.dtype) +
    (overlaps !== null
      ? ` &middot; <b>overlap and junction capacitance included${overlaps}</b>` : "") +
    (STATE.notes.length
      ? `<br>${STATE.notes.map(escapeHtml).join("<br>")}` : "") +
    (STATE.set_aside
      ? `<details class="aside"><summary>${escapeHtml(STATE.set_aside.summary)}</summary>` +
        STATE.set_aside.notes.map(n => `<div>${escapeHtml(n)}</div>`).join("") +
        `<div>${escapeHtml(STATE.set_aside.advice)}</div></details>` : "");

  const um = value => `${(value * 1e6).toFixed(3)} &micro;m`;

  // The widths are those of the nominal corner, which the footer names
  // when there are others, as the effective width may differ between
  // corners while a result is always worked out at its own.
  const atCorner = STATE.corners.length > 1
    ? ` at the nominal corner, ${escapeHtml(STATE.nominal)}` : "";

  el("footer").innerHTML =
    (n.W === p.W
      ? `W drawn ${um(n.W)}, effective ${um(n.W_eff)} (NFET) and ` +
        `${um(p.W_eff)} (PFET)${atCorner}. `
      : `W drawn ${um(n.W)} (NFET) and ${um(p.W)} (PFET), effective ` +
        `${um(n.W_eff)} and ${um(p.W_eff)}${atCorner}. `) +
    mismatchText(STATE.constants) +
    `Tables in ${escapeHtml(STATE.data_dir)}.`;

  // What the Corners tab will do, from the corners that are loaded.
  el("corner-out").innerHTML = STATE.corners.length > 1
    ? `<p class="muted">Sweep corners runs the block at ` +
      `${STATE.corners.slice(0, -1).map(escapeHtml).join(", ")} and ` +
      `${escapeHtml(STATE.corners[STATE.corners.length - 1])}.</p>`
    : `<p class="muted">Only one corner is loaded, see ` +
      `<a href="#guide-corner-fill">Corners in the Guide</a>.</p>`;

  buildForms();
  initSchematics();
  if (HELP) buildGuide();

  // A page loaded again opens at the step it was at, and an address
  // with a tab or a place in the Guide opens there.
  if (history.state || location.hash) walkHistory(history.state);
  if (!history.state) history.replaceState({tab: CURRENT_TAB}, "");
}

boot();
</script>
</body>
</html>
"""
