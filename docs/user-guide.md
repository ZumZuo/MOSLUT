# Using the browser interface

This page goes through the browser interface of the CMOS sizing
assistant one tab at a time, with a short worked example for each that
can be followed on the GF180MCU tables that
`moslut characterise gf180mcu` builds. The page carries the same help
itself, in its Guide tab and beside every field
([Section 1.1](#11-help-in-the-page)), so it can be used without this
page, and we link to [DESIGN.md](../DESIGN.md) for the methods behind
the numbers rather than repeat them here.

## Contents

1. [Starting the interface](#1-starting-the-interface)
   1. [Help in the page](#11-help-in-the-page)
2. [Operating point](#2-operating-point)
3. [Circuit blocks](#3-circuit-blocks)
4. [Plots](#4-plots)
5. [Matching](#5-matching)
6. [Corners](#6-corners)

---

## 1. Starting the interface

The interface reads the tables of a PDK, which for GF180MCU we first
build with ngspice, as [ngspice.md](ngspice.md) describes (this needs
ngspice 42 or later and the gf180mcuD PDK),

```bash
export PDK_ROOT=/path/to/PDKs      # the folder that holds gf180mcuD/
moslut characterise gf180mcu --corner typical --jobs 3 --out data
moslut ui --data data
```

where the second command builds the typical corner of the two 3.3 V
devices, `nfet_03v3` and `pfet_03v3`, as
`data/gf180mcu_nfet_03v3_typical.npz` and
`data/gf180mcu_pfet_03v3_typical.npz` (about 550 MB each, which took
1 min 37 s for both on a six-core machine), and the last one serves the
page at `http://127.0.0.1:8765/` and opens it in a browser. The first
request loads the tables, which takes about ten seconds and 1.5 GB of
memory, and the header then gives what the tables record, which for
these is

```
gf180mcu at 3.3 V · nfet_03v3 / pfet_03v3 · 27 °C · L 0.280–9.862 µm (74) · VDS 0.10–3.30 V · corners: typical · float32 · overlap and junction capacitance included
```

while the footer gives the drawn and effective width of each device and
its Pelgrom coefficient A<sub>VT</sub>. Without `--corner` the command
builds all five corners, which only the Corners tab needs
([Section 6](#6-corners)), so we start with one.

A folder may also hold an older table of the same device at the same
corner, such as one built by an earlier version of moslut under another
name, or one built again beside the table it replaces. Only the newer
of the two is used, and a line under the header then says how many were
set aside (for example "2 older tables in data were set aside"), which
opens to a note for each that names the table used in its place, so
moving the older ones out of the folder removes the line. A folder that
holds only the tables `moslut characterise` has just built gives no
such line.

Without a PDK, `moslut ui --demo` opens the same page on a synthetic
pair of devices, which is a quick way to try every tab before any table
is built. The numbers are then those of an analytic model rather than
of a process (its header says synthetic, and its 11 lengths run from
0.3 µm to about 6 µm), so they differ from the ones below.

Every number on the page is typed as digits with an optional prefix, as
in SPICE, and an optional unit after the prefix, which has to be the unit
of what the field holds, so a current of 100 µA is `100u` or `100uA`, a
length of 1 µm is `1u` or `1um` and a V* of 150 mV is `150m` or `150mV`.
The prefixes are T, G, Meg, k, m, u (or µ), n, p, f and a, read in any
case, so M is milli as m is and a million is Meg, which means that `1MHz`
is 1 mHz, while A and F alone after a number are the units ampere and
farad (`2A` is 2 A, `2a` is 2 aA) and m alone is always milli (`2m` is
a length of 2 mm). An exponent works too, as `2e-6` is 2 µ. As it is
typed, the line under each field says how the value was read ("read as
100 µA"), so a reading that wasn't meant is seen before anything is
worked out, and a comma list (`0.5u, 1u, 2u`) or a range
(`100mV:400mV`) is read number by number in the same way. A unit of the
wrong kind is refused under its field ("ID is a current, so its unit is
A, not V."), and the Guide's section Numbers, units and prefixes gives
the full table of prefixes and units, made from the parser's own.

A number with neither a prefix nor a unit is in SI units, so a width of
`2` is 2 m. A value that can't be what was meant is refused under its own
row or field, apart from the line under the rows, with the same digits at
the scale that would make sense, so a width of `2` gives "W = 2 is 2 m,
as a value without a prefix is in m, and a prefix such as u (micro)
scales it. Did you mean 2u (2 µm)?", a length of `500` gives 500n and a
current of `100` beside gm/ID and L gives 100u. A width is taken from
half the shortest length of the tables up to 1 mm, and a current or a
size quantity such as `cgg_tot` up to what such a width gives, while a
value just past the end of the tables (L = `20u`, say) is refused with
their range written in the scale it was typed in, which is 0.28u to
9.86u on these tables. The one exception to SI units is a number field of
a block form, which gives its unit in brackets (µA, µm, pF or V), where
a plain number is in that unit, so `40` in Tail current is 40 µA, while
`40u`, `40uA` and `0.04mA` are read in SI units and are 40 µA as well
([Section 3](#3-circuit-blocks)). The block forms hold a length or a
bias to the tables in the unit of the field, so an input length of `20`
is refused as outside 0.28 µm to 9.86 µm, and a field that is left blank
where the block needs it, or holds what can't be read as a number, is
refused under the field by its name before anything is worked out.

### 1.1 Help in the page

The help is in the page itself, so that nothing has to be looked up
here or in the code while it is used. Each tab opens with one line that
says what it is for, with a link to its section of the Guide, which is
the last tab, and every field has a small i beside its name, which opens
a note on what the field is, its unit, how to type it (its unit, and
that a prefix scales it) and an example, with a link to the
part of the Guide it belongs to. The i is a real button, so Tab reaches
it, Enter or Space opens its note, Tab goes on into the note's link, and
Escape closes the note and gives the focus back. When a link takes the
page to the Guide, Back in the browser returns to the tab and the field
the link was followed from, and when the inputs of a tab change after
a result, the result is dimmed under a line that says to press its
button again, so it is not read as the result of the new inputs.

A row of What is known, and of the Plots and Matching tabs, says under
it what its quantity is, in which unit, and what it sets (the gate, the
length or the width, or a bias), and the button that shows its quantity
opens a table of the quantities, with a column for each of what a
quantity sets, the gate, the length and the width, each in a faint
colour of its own. The quantities that don't depend on the width set the
gate, or the length when another row sets the gate, so they sit across
the columns of the gate and the length, in both colours, and the line at
the foot of the table says what the quantity under the pointer is, so it
can be seen which quantity can take the place of another. A quantity
worked out from others, such as ft_est, has an asterisk after its name,
and its formula is given at the foot of the form when a row names it. A
row is taken away with the × beside it and added with + Add a quantity
under the rows, up to one row each for the gate, the length and the
width. A second row that
scales with the width counts as its ratio to the first, so under ID
beside a W row the line says "with W, sets the gate", as the line under
the rows does. The meanings and units come from the table format in
`moslut.database` and the derived quantities of `moslut.lut`, and what
each quantity sets from `calculator.role()`, which agrees with the line
under the rows. On a result, the name of each row explains itself when
it is pointed at, reached with Tab or clicked, with what the quantity is
and how its value was found, which is given, solved for, read from the
table at the operating point, worked out from other quantities (gm/gds,
say), scaled with the width, or for a block a metric with its own
formula.

Every symbol and equation of the page is typeset in LaTeX, with KaTeX,
which moslut carries so that the page works without the internet, and a
result takes the larger of two SI prefixes from 0.3 of it upwards, so
300 fF is shown as 0.3 pF and 948.2 nm as 0.9482 µm, while lengths and
widths are never in mm. Under the button of
each tab is a drawing of what the tab sizes, which is the NFET or the
PFET with its gate, drain, source and bulk named on Operating point,
Plots and Matching, and the circuit block of the form, of the type of
its input device and with its devices and nodes named as the result
names them, on Circuit blocks and Corners, and a click on the drawing
shows it larger.

The Guide has a section on getting started, which says what the page
does, where the tables come from and what the header and the footer say
(the line for tables set aside included), then one section for each tab
with how to fill it in, worked examples with a button that fills in the
tab and runs it, and how its numbers are calculated, a section on how
the capacitances are used, a section on what scaling with the width
takes for granted and where it stops holding (for narrow devices, and
for the FinFET and nanosheet devices of 7 nm, 5 nm and newer nodes), a
glossary of every quantity with whether the
tables in use carry it, and the messages a user is most likely to meet
with what to do about each.

---

## 2. Operating point

The Operating point tab is a calculator, which takes whatever we know
about one device and works out the rest. VDS and VSB are given under
Bias, and each row of What is known holds one fact about the device,
where its button chooses the quantity and the field beside it holds
the value. Three facts then fix the gate, the length and the width, and
a line under the rows says what each one sets as they are typed, or
which facts compete when there is one too many, or what is missing when
there is one too few, so it can be seen before Calculate is pressed.
[DESIGN.md §8.4](../DESIGN.md#84-the-operating-point-calculator)
describes how they are solved.

### 2.1 Sizing for a current

The tab opens as in Figure 1, with Device nfet, VDS 1.22 and VSB 0
under Bias, where VDS starts about a third of the way up the drain range
of the tables, and gm/ID 15, L 1u and ID 100u under What is known,
where the line under the rows says that
"gm/ID sets the gate, L the length and ID the width". Pressing Calculate
gives an NFET 148.9 µm wide at V<sub>GS</sub> = 0.7376 V, with
g<sub>m</sub> = 1.5 mS, an intrinsic gain g<sub>m</sub>/g<sub>ds</sub>
of 355.82, f<sub>T</sub> = 626.9 MHz and C<sub>gg,total</sub> =
380.8 fF, and each row that was typed is tagged given, while the gate
and the width are tagged solved. With `gm/cgd_tot, 2*ID/gm` in Also
report, the result starts with these two expressions at the solved
point, 65.84 G (g<sub>m</sub>/C<sub>gd</sub>, which is in s⁻¹, an
angular frequency, so it is shown without a unit) and 0.1333 V, as
2*ID/gm is V* written another way, so its row takes the unit and the help
of V*. An expression that is no quantity of the table takes the unit
that its quantities give it, so `cgg/W` is in fF/µm, and its help says
that it is close to `cgg_w`, which divides by W<sub>eff</sub> rather
than the drawn W. Also report only reports at the result, so an entry
that sets a value, such as `2*ID/gm = 5`, is refused with the row that
would set it, which for 2*ID/gm is V*, as the hint under the field says
as soon as it is typed.

![The Operating point tab sizing an NFET for 100 µA at gm/ID = 15 and L = 1 µm](images/operating-point.png)

Figure 1: The Operating point tab on the GF180MCU tables, with the bias
and the rows it opens with and two expressions in Also report.

Further down, the result gives the per-width densities, the headroom
(V<sub>TH</sub>, V<sub>ov</sub> and V<sub>dsat</sub>), the physical
capacitances and f<sub>T</sub>, while the intrinsic charge matrix, the
overlap and junction parts, the terminal charges and the leakage are
folded away under their titles and open with a click. The intrinsic
cgd is about zero in saturation, as the Capacitance section of the
Guide says, which is why the
expression above divides by `cgd_tot`
([DESIGN.md §6](../DESIGN.md#6-capacitance)).

### 2.2 Solving for the length

Changing the quantity of the L row to `gm_gds` (from the band across
the gate and the length in its table, which is where every quantity that
doesn't depend on the width is) with the value 200
asks for the length at which g<sub>m</sub>/g<sub>ds</sub> = 200 at this
g<sub>m</sub>/I<sub>D</sub>, and the line under the rows then says that
"gm/ID sets the gate, gm_gds the length and ID the width". Calculate
gives L = 0.5504 µm, tagged solved, with a width of 80.68 µm and
V<sub>GS</sub> = 0.7472 V. This is the Guide's case of gm/ID with gm_gds
finding the length for an intrinsic gain, and any other quantity that
does not depend on the width, such as `ft`, can set the length in the
same way.

### 2.3 Several lengths, or both devices

A comma list in one row, or in VDS or VSB, gives one column per value,
so with L back in its row and `0.5u, 1u, 2u` in it there are three
columns, where the width
goes from 73.28 µm to 148.9 µm and 335.5 µm, the intrinsic gain from
165.1 to 355.82 and 539.48, and f<sub>T</sub> from 2.287 GHz to
626.9 MHz and 142.2 MHz, which is the trade between gain and speed that
the length sets. With L at `1u` and Device set to both, the NFET and
the PFET are side by side with an N/P column, and at the same
g<sub>m</sub>/I<sub>D</sub> and I<sub>D</sub> both have g<sub>m</sub> =
1.5 mS, while the PFET is 669.2 µm wide (N/P of 0.2225) and its
f<sub>T</sub> is 107.3 MHz (N/P of 5.843).

### 2.4 Sizing by capacitance

Changing the ID row to `cgg_tot` with the value `100f` sizes the NFET
by its gate capacitance instead, which gives a width of 39.12 µm and
I<sub>D</sub> = 26.26 µA at the same V<sub>GS</sub>. We use `cgg_tot`
here rather than `cgg`, as `cgg` is the intrinsic charge-model term,
while the quantities that end in `_tot` include the overlap or junction
part and are the physical capacitances.

### 2.5 Notes and refusals

A fact too many is refused, as the gate, the length and the width take
three facts, so adding a VGS row to the rows the tab opens with (after
taking one away, as the tab takes three rows at most, or by changing the
quantity of one) gives "gm/ID and VGS both set the gate, so one of them should be
left empty", under the rows as soon as it is typed and again on
Calculate. To set the gate by VGS (or by V*) instead, the gm/ID row is
taken away or its quantity changed to VGS (or V*), and in the same way a
second quantity that sets the length, such as `gm_gds` beside L, gives
"L and gm_gds both set the length". A row whose quantity is changed
starts empty, so the value it held for the quantity before
is not carried over to the new one. A fact too few is refused as well,
so with the L row taken away the line says that "the length needs L or a
second quantity that doesn't depend on the width", and VSB left empty
is refused with "VSB needs a value", where 0 is a source tied to the
body.

When no row sets the width (no ID, W, gm, cgg_tot and so on), the
device is the characterised one, 2.8 µm wide on these tables, which
the line under the rows says before Calculate, and a note in the result
says that the currents, conductances, capacitances and charges are for
that width. A target that is met at more than one gate voltage is
solved at the lowest, with a note that lists every one found, so that VGS
can be pinned to choose another one. For example, `gm_gds` = 300 in
place of gm/ID, with L = 1 µm and ID = 100 µA, is met at 0.524 V,
0.579 V and 0.925 V, and the lowest of these is a device 12850 µm wide
at a g<sub>m</sub>/I<sub>D</sub> of 25.1, which is rarely the one we
want. A value the table can't reach is refused with the range it
does reach, so gm/ID = 40 at L = 1 µm is refused as the table reaches
0.3329 to 27.9 1/V there, and a VDS of 5 V is refused as outside the
0.1 V to 3.3 V of the tables. With Restrict to valid region set to yes,
the solve for gm/ID only uses the points that the table marks as valid,
which are those in saturation and above a current floor
([DESIGN.md §9](../DESIGN.md#9-validity-masks)), so at VDS = 0.1 V a
gm/ID of 15 is refused, as only about 15.6 to 26.5 1/V are valid there,
where with no it gives a device in triode with g<sub>ds</sub> =
211.5 µS.

---

## 3. Circuit blocks

The Circuit blocks tab analyses one of eight topologies, which are the
current mirror, the diode load, the common-source stage, the source
follower, the differential pair, the cascode stage, the five-transistor
OTA and the telescopic OTA (`current_mirror` to `telescopic_ota` in
Python), where each device is sized from the g<sub>m</sub>/I<sub>D</sub> and the
current it is given. The analysis lists the gain, bandwidth, noise and
headroom, then each device's operating point under Devices, with the
warnings and the assumptions at the end. Each field gives its unit in
brackets (µA, µm and V, and pF for a load capacitance), and each
inversion field takes gm/ID in 1/V or, with its chooser set to V*,
V* = 2/(gm/ID) as a voltage.
[DESIGN.md §12](../DESIGN.md#12-circuit-blocks) gives the equations of
each block, and
[§12.6](../DESIGN.md#126-node-capacitance) the capacitance of each node.

### 3.1 The five-transistor OTA

The tab opens on the Five-transistor OTA (`ota_5t`) with the form of Figure 2, which is an NFET
input pair with a 20 µA tail and a 2 pF load, with the pair at
g<sub>m</sub>/I<sub>D</sub> = 15 and L = 1 µm, the mirror load at 10
and 1 µm, the tail at 10 and 2 µm and the tail node at 0.3 V. Pressing
Analyse gives a gain of 248.02 (47.89 dB), GBW = 11.77 MHz, the mirror
pole at 113.3 MHz with an estimated phase margin of 84.1°, a slew
rate of 9.86 V/µs and an input common-mode range from 1.0416 V to
3.1519 V, with widths of 14.89 µm, 20.01 µm and 20.2 µm for the
pair, the load and the tail, an offset of σ<sub>OS</sub> = 2.272 mV and
an input-referred noise of 15.67 nV/√Hz. These are the numbers of the
Python example in the [README](../README.md), and
[validation.md](validation.md) compares this OTA with the same circuit
in ngspice.

![The Circuit blocks tab analysing the five-transistor OTA](images/circuit-blocks.png)

Figure 2: The Circuit blocks tab with the Five-transistor OTA form as it
opens.

The assumptions under the result say what the analysis leaves out, for
example that PM<sub>est</sub> includes the mirror pole only, with no
right-half-plane zero and no pole at the tail node, and the last one
gives the Pelgrom constants that σ<sub>OS</sub> uses, which are
A<sub>VT</sub> = 5.05 mV·µm for the NFET and 4.71 mV·µm for the PFET,
as the tables recorded them from the profile. On tables that record no
Pelgrom constants, such as those of the `sky130` profile, the mismatch
figures are left out with a warning that says so.

### 3.2 Changing the design

Making the load 2 µm long shows the trade between gain and phase margin
that the length of the load sets, as the gain goes up to 307.96, since
the g<sub>ds</sub> of the load halves (from 237.6 nS to 120 nS), but
the mirror devices are then 43.86 µm wide and the mirror node is
0.5132 pF, so the mirror pole falls from 113.3 MHz to 31.01 MHz and the
phase margin from 84.1° to 69.4°. Back at the form as it opens,
setting the chooser of the input inversion to V* and typing `150m`
biases the pair at g<sub>m</sub>/I<sub>D</sub> = 13.33 instead, which
gives G<sub>m</sub> = 133.3 µS and GBW = 10.48 MHz, with a narrower
pair (10.08 µm) and a larger offset (2.714 mV).

The other topologies work in the same way. For example, `common_source`
as it opens, which is an NFET at 50 µA with a current-source load and a
1 pF load capacitance, gives a gain of -300.79, GBW = 79.55 MHz and
C<sub>out</sub> = 1.2 pF, and with its load set to diode it gives a
gain of -1.195 with C<sub>out</sub> = 2.125 pF, as the diode's own gate
is then on the output.

---

## 4. Plots

The Plots tab draws any quantity against any other. Each row of the
operating point names one thing and holds a number or a range
`low:high`, and the swept row is the x axis, so the chart that the tab
opens with (Device nfet, gm/ID `5:25`, L `1u`, VDS `1.22`, VSB `0` and
an empty ID row, with `gm_gds` as its trace, which its button above the
chart names g<sub>m</sub>/g<sub>ds</sub> and takes off when pressed) draws the intrinsic gain
against g<sub>m</sub>/I<sub>D</sub> at 1 µm. Pressing Draw gives one
curve, which is about 356 at g<sub>m</sub>/I<sub>D</sub> = 15, as in
[Section 2.1](#21-sizing-for-a-current).

### 4.1 Several lengths and a second chart

Typing `0.5u, 1u, 2u` in the L row draws one curve per length, and `+`
adds a second chart beneath, as a copy of this one's rows without its
traces (a chart left without a trace is left out of Draw, which says so),
where pressing Plot beside `ft` in the list of quantities puts
f<sub>T</sub> on it. Draw then gives Figure 3, where the gain rises with
the length while f<sub>T</sub> falls, so at g<sub>m</sub>/I<sub>D</sub> =
15 the 0.5 µm device has a gain of about 165 and an f<sub>T</sub> of
about 2.3 GHz, and the 2 µm device a gain of about 540 and an
f<sub>T</sub> of about 140 MHz, as the columns of
[Section 2.3](#23-several-lengths-or-both-devices) give.

![The Plots tab with the intrinsic gain and fT against gm/ID for three lengths](images/plots.png)

Figure 3: The Plots tab with two charts, g<sub>m</sub>/g<sub>ds</sub>
and f<sub>T</sub> against g<sub>m</sub>/I<sub>D</sub> at L = 0.5 µm,
1 µm and 2 µm.

On a chart, hovering reads off values, dragging zooms in and a
double-click resets the view, and typing an x or y value in the readout
under the chart reads the curves there. The list of quantities beside
the chart gives a few words on each, grouped by what each sets as in
the rows' tables, and its filter searches those words, so `gain` finds
gm_gds. The image chip shows the same
figure as an image, and download PNG saves it. Several quantities on
one chart are overlaid, sharing an axis when they share a unit and
taking the right-hand axis otherwise, and Columns set to 2 lays the
charts out side by side.

### 4.2 Expressions, widths and maps

Y-Expr plots an expression in the quantities, such as `gm/cgd_tot` or
`VGS - vth`. When no ID or W row sets the width, a current, a
conductance, a capacitance or a charge is drawn for the characterised
width, 2.8 µm here, and a line under the chart names those traces and
how each scales with W, while ratios such as `gm_gds` and `ft` need no
such line. With ranges on both gm/ID and L, such as L `0.28u:5u`, the
tab draws a map of the first trace over the g<sub>m</sub>/I<sub>D</sub>
and length plane at the VDS and VSB of their rows, which is shown as an
image. A held bias has to lie inside the tables, so VDS `9` is refused
with the calculator's message, while a swept one draws the part of its
range that does, and if no row holds a range, Draw gives the values at
that point instead, as Operating point does.

---

## 5. Matching

The Matching tab chooses the shortest length at which one device meets a
mismatch budget. Its Bias line and its rows describe the device as on
Operating point but without L, every characterised length is tried with
the gate and the width solved at each as the rows say, and the shortest
one whose σ(I<sub>D</sub>)/I<sub>D</sub> meets the budget is chosen,
with the whole trade tabulated beneath. With the device held at a
current and a g<sub>m</sub>/I<sub>D</sub>, the width follows the length,
so the gate area, and with it the mismatch, depends on L alone. The tab
needs the Pelgrom constants that the tables record, which the `gf180mcu`
profile gives ([DESIGN.md §10](../DESIGN.md#10-mismatch)).

The tab opens as in Figure 4, with an NFET at VDS 1.22 and VSB 0 under
Bias, gm/ID 10 and ID 20u in its rows, and
a budget of 2 %, where the line under the rows says that "gm/ID sets
the gate and ID the width at each length". Pressing Choose a length
gives L = 0.9482 µm and a drawn width of 8.803 µm, for
σ(I<sub>D</sub>)/I<sub>D</sub> = 1.905 % and a gate area of 8.347 µm²,
and the table beneath has one row per length, where the shortest
length, 0.28 µm, gives 8.067 % with an intrinsic gain of 29, and the
chosen one, which is marked, 1.905 % with a gain of 328.

![The Matching tab choosing the shortest length for a 2 % mismatch budget](images/matching.png)

Figure 4: The Matching tab with the bias and the rows it opens with and
a budget of 2 %.

As the length is swept, the rows need only set the gate and the width,
so a quantity such as `gm_gds` given in place of ID is refused, with
"gm/ID and gm_gds both set the gate, as the length is swept, so one of
them should be left empty", and the rows don't offer L at all, as the
length is what the tab chooses.

With a budget of 1 %, the length is 1.703 µm and the width 16.65 µm,
for σ(I<sub>D</sub>)/I<sub>D</sub> = 0.996 % and 28.35 µm² of gate, as
halving the spread takes about (1.905/0.996)² ≈ 3.7 times the mismatch
area, which on GF180MCU is (L − 150 nm)(W + 100 nm)
([DESIGN.md §10.2](../DESIGN.md#102-effective-area)). The figure is for
a single device, and a matched pair is √2 worse, so to keep the
difference of a pair within 2 % we give a budget of 2/√2 ≈ 1.41 %.

---

## 6. Corners

The Corners tab runs a circuit block once per loaded corner database
and reports the envelope of every result across them, so it needs more
than one corner in the folder, as with one the sweep is a single point.
We add the fast and the slow corners to the same folder and start the
interface again,

```bash
moslut characterise gf180mcu --corner ff --corner ss --jobs 3 --out data
moslut ui --data data
```

where the first command took 3 min 19 s for the four tables on the same
machine. The header then lists the corners as ff, ss, typical, and the
Operating point, Circuit blocks, Plots and Matching tabs gain a Corner
field, which is set to the nominal corner, typical. The page loads every
corner in the folder, so the first request takes longer (about 18 s
here) and each corner of both devices takes about 1.5 GB of memory,
which is 7.6 GB for all five
([DESIGN.md §3.4](../DESIGN.md#34-precision)), so it is best to build
only the corners we will use.

With the Five-transistor OTA chosen and its form as it opens, Sweep
corners gives Figure 5, which starts with "Five-transistor OTA across
ff, ss, typical (nominal typical)", and each metric has its minimum and
its maximum with the corner that gives each (or "all" when every corner
gives the row, and gives it the same value, as for G<sub>m</sub>), its
nominal value and its
spread, which is (max
− min) as a fraction of the nominal corner. As each corner sizes the
devices again from the same g<sub>m</sub>/I<sub>D</sub>, currents and
lengths, the widths are the ones that each corner needs (W<sub>in</sub>
goes from about 13.5 µm at ff to about 16.4 µm at ss), so GBW, which follows from
G<sub>m</sub> and the load, moves by 0.4 % only (11.75 MHz to 11.79
MHz). The gain goes from 239.56 at ff to 252.46 at ss (5.2 %), the
mirror pole from 104.2 MHz at ss to 123.2 MHz at ff, the phase margin
from 83.6° to 84.5° and σ<sub>OS</sub> from 2.163 mV to 2.389 mV,
while what the thresholds set spreads the most, as the drop of the
diode-connected load goes from 0.8211 V at ff to 1.0593 V at ss (25.3 %)
and the lowest input common-mode level from 0.9305 V to 1.1528 V (21.3
%). Therefore, the envelope is that of the same
g<sub>m</sub>/I<sub>D</sub> design taken to each corner, rather than of
one set of widths, and [DESIGN.md §14](../DESIGN.md#14-process-corners)
describes how the corners are found and compared. A corner at which the
block can't be biased is listed under "Corners that could not be biased"
rather than stopping the sweep.

![The Corners tab sweeping the five-transistor OTA across typical, ff and ss](images/corners.png)

Figure 5: The Corners tab with the Five-transistor OTA form as it opens,
across the typical, ff and ss corners.
