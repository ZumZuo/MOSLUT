# Changelog

## 0.2.0

In this release moslut stops being tied to GF180MCU and ngspice, so a
table can now come from any Process Design Kit (PDK), with ngspice, with
Spectre or from another tool's export, and the browser interface, which
now calls the tool MOSLUT, has a guide of its own.
We describe below what changed since 0.1.0 in the order a user would
meet it. The changes that can move a number or stop a script of 0.1.0
from running are the options that `--from-raw` now needs, the Pelgrom
coefficients and mismatch offsets that `DesignKit` no longer assumes,
the corrected circuit blocks and the -ise spelling of the identifiers.

moslut now runs on Python 3.9 and 3.10 as well as on 3.11 and later,
since an older Cadence server may have no newer Python.

### The moslut command

A single `moslut` command now covers everything, with `moslut info`
and `moslut check` to describe a table and say what looks wrong with
it (a damaged or unreadable table is named), `moslut characterise`,
`moslut pdk`, `moslut spectre`, `moslut import csv` and `moslut ui`.
The commands `moslut-characterise` and `moslut-ui` are still there and
take the same options as `moslut characterise` and `moslut ui`.
`moslut characterise` now takes a profile, and a RAW file that has
already been simulated is still built into a table with `--from-raw`
(or `--raw`), although with other options than in 0.1.0, which the
section on ngspice below describes.

### The table format and tables with fewer arrays

The table format is now set down in moslut/database.py and described in
docs/table-format.md, so that a table from any simulator can be read.
A table needs only ID, gm and gds, and everything else is optional,
which means the lookups, the calculator, the comparison, the search,
the plots, the blocks and the interface all work on a reduced table,
and anything that needs an array the table lacks is refused with the
array and the table named (as `MissingQuantity` in Python). In
addition, a table now says itself how it gives each terminal
capacitance and what its saturation boundary is, and it records the
date and the time of day it was written (`created`), so that of two
copies of one table the newer can be told apart. The tables of 0.1.0
are read as they are, as first-generation tables, so nothing has to be
rebuilt.

### PDK profiles and characterising with ngspice

A PDK is now described by a profile, a TOML file that holds the facts
of its devices apart from how each simulator is set up for them, and
profiles for GF180MCU (gf180mcuD, 3.3 V devices) and SKY130 (sky130A,
1.8 V core devices) ship with moslut. `moslut characterise gf180mcu`
writes the ngspice deck itself and builds the tables in one command,
with a record in each table of the profile it came from, whose hash is
taken with the lines of the profile ended in `\n`, so that a copy with
the line endings of Windows gives the same one. The decks in
decks/ and the scripts in scripts/ that this replaces are gone.
`moslut pdk` lists and shows the profiles, checks a profile against its
PDK with a short ngspice run (`moslut pdk probe`) and prints a starter
profile for another PDK (`moslut pdk template`), and docs/ngspice.md
describes all of it.

`moslut characterise` and `moslut pdk probe` find ngspice in the same
way, from `--ngspice`, else `MOSLUT_NGSPICE`, else the PATH, and a
relative PDK folder works, as `--pdk-root` and PDK_ROOT are taken from
the current folder and a profile's `pdk_root` from the profile's
folder. A profile with an unknown key, a model for a device it doesn't
have or a device with nf above 1 whose instance line has no `{nf}` is
refused before ngspice runs, and so is a PDK folder with a space in its
path, which ngspice can't read a library line from. A device that
reports ID, gm and gds is enough for a table, where whatever else it
lacks is listed as not recorded, and an optional array that is 0 at
every point, such as QINV on SKY130, is left out rather than stored.
A table is built in a work folder and moved to its name only once it
passes its checks, so a refused table no longer replaces a good one,
and a run stopped by Ctrl-C, SIGTERM or SIGHUP stops its ngspice
processes and removes its work folder, while a folder without the
space for the run is warned of before it starts. The VGS and VDS axes
of a table built from a profile are the profile's own grid, without the
rounding noise of the sweep.

The `--from-raw` form needs other options than in 0.1.0, so a script of
0.1.0 that relied on its GF180MCU defaults breaks. With `--profile` it
needs `--device` and `--corner`, as the RAW file doesn't record its
corner, and it reads the device at the profile's device path, so a
SKY130 RAW file can be rebuilt as well as a GF180MCU one. Without
`--profile` it needs `--model`, `--technology` and `--width`, which it
used to take from GF180MCU, and `--device-path` names a device that
isn't at `m.xm1.m0`. Therefore, a RAW file of the decks of 0.1.0 is now
built into a table with

```bash
moslut characterise --from-raw raw/nfet_all.raw nfet \
    --model nfet_03v3 --technology gf180mcu --width 2.8e-6 \
    --corner typical --float32 --out data/gf180_nfet_3v3_typical.npz
```

or with `--profile gf180mcu --device nfet_03v3` in place of the device
type and those three options, and
`moslut characterise --from-raw --help` lists the options. An error in
this form is reported in one line with exit status 1, as it is for a
profile, rather than as a Python traceback.

### The Spectre path

With Spectre, `moslut spectre deck` writes a deck and a run script that
need only Spectre and a POSIX shell on the server, and
`moslut spectre read` reads the nutbin files it leaves into a table, so
Spectre and moslut can be on different machines. When both are on the
same machine, `moslut characterise --simulator spectre` does all three
steps and runs the Spectre that `SPECTRE` names. This path has not been
tested against a live Spectre yet, as we don't have one, and it was
written from the manuals and tested on files in the same format that we
make ourselves. Therefore, the first table built this way is worth a
careful look, which docs/spectre.md says how to do.

The deck, its manifest and its results are checked against each other at
each step, so results run from other netlists are not taken for a new
deck's. The deck and the manifest carry a hash of the netlists, which
`moslut spectre deck`, `run.sh` and the reader all check, the reader
also checks the manifest's corner and the title of each file, and a kept
deck that has changed is run again. `run.sh` counts a length whose
compression fails as failed, stops after the first length when the
results lack the device's name and says how many of the lengths are
done. The reader refuses a length that `run.sh` says has failed and a
result cut short by a copy that didn't finish, and it names every saved
quantity that a result lacks, with a warning when the gate totals may
lack the overlap (as with PSP). A NaN in the results is reported as
such, with the quantity and the bias of the first point, and
`moslut spectre deck` writes the PDK folder into the deck as it is
given, so `~` is left for Spectre to expand on the server, while
`moslut characterise --simulator spectre`, which runs on the machine
that has the PDK, takes a relative `--pdk-root` or `PDK_ROOT` from the
current folder and a profile's `pdk_root` from the profile's folder, as
the ngspice path does. The deck's lines end in `\n` when it is written
on Windows as well, `run.sh` no longer asks for the results to be
copied back when moslut runs it itself, and the Spectre template of a
profile names `moslut pdk show` as its check, as `moslut pdk probe`
runs ngspice. On Windows the read command in the deck's README.txt
puts the profile's path in double quotes, which cmd and PowerShell
take. A table from this path stores the six
terminal totals, and `CGB_TOT` is the magnitude of cgb.

### The CSV importer

`moslut import csv` builds a table from a CSV file with one row per bias
point (such as an export from ADE, an `ocnPrint` from OCEAN or a
`wrdata` from ngspice), where it matches the columns, reads their units
and signs and then checks the table it wrote. A map file can give the
columns, scales and signs that it can't work out itself. A large file is
held as numbers, so a million rows take about 380 MB, and
docs/importing.md has a worked example.

### Finding tables, the Pelgrom constants and the supply

The interface and the corners module now find the tables in a folder by
what they record (the technology, the device and the corner) rather
than by their file names, so a table keeps the name that
`moslut characterise` gives it, and a table that records no corner
takes one from its file name only when the name ends in a corner we
know. Only another table of the same device at the same corner is set
aside, the older of the two, with a note, while tables of two devices of
one kind, such as the 3.3 V and the 6 V NFET, are both kept, where
`devices=` of `CornerSet.load` chooses between them (without it,
`corners.TablesToChooseFrom`, a `ValueError`, names `technology=` and
`devices=`) and the interface, which takes one device of each kind,
says that the tables of each device need a folder of their own. `CornerSet.load` finds its tables in
this way when no `pattern=` is given, takes its corners from the tables
it finds rather than from GF180MCU's names (so a SKY130 `tt` corner is
no longer dropped), says which corners it left out and finds the
nominal corner under any case and under typical's aliases (`TT`,
`nom`, `typ`). The supply is taken from the tables unless it is given,
by both constructors of `CornerSet`, by `DesignKit` and by the
interface, and `DesignKit` now also takes the paths of its tables in
place of `MOSLUT` objects.

`DesignKit` takes each device's Pelgrom coefficients and the offsets of
its mismatch area from its tables, where `moslut characterise` records
them from the profile, and a value given to `DesignKit` still wins over
the table's. In 0.1.0 all of these defaulted to the GF180MCU values,
while a kit whose tables record no coefficients and which is given none
now has no mismatch data, so every `sigma_*` raises `MissingQuantity`
and the blocks leave their offset and mismatch metrics out with a
warning, and with no offsets the mismatch area is the drawn one. The
tables of 0.1.0 record none of them, so a script that used them with
the old defaults should either pass the values of
moslut/pdks/gf180mcu.toml itself (as `avt_n`, `avt_p`, `abeta_n`,
`abeta_p`, `mismatch_dl` and `mismatch_dw`) or read tables built again
with `moslut characterise gf180mcu`, which record them, as the examples
now do. Passing the four coefficients alone takes the area as L·W
rather than (L − 150 nm)(W + 100 nm), which puts the offset of the 5T
OTA of the README at 2.102 mV rather than the 2.272 mV of 0.1.0. The
coefficients are in SI units, so `DesignKit` warns when one is
so far outside the range of a real process that it was most likely
given in mV·µm or %·µm, a block that reports mismatch repeats the
warning, and a negative coefficient is refused, while zero is still the
way to leave a term out.

### The browser interface

The page now calls the tool MOSLUT, as the repository is named, while
the package and the command are moslut in lower case, and docs/user-guide.md goes through it one
tab at a time with a worked example for each. `moslut ui --demo` opens
it on a synthetic pair of devices (the law is in `moslut.synthetic`,
with a triode region and a PFET that carries 0.4 times the NFET's
current), so it can be tried without building a table, and it removes
its temporary folder however it is stopped, by Ctrl-C, by kill or by a
closed terminal. On Windows `moslut ui` used to start on a port that
was in use, beside the server already there, and it now refuses it as
it does on Linux and macOS. The page takes
the supply and its header from the tables, and the defaults of its
forms follow them, as each voltage is a fraction of the supply and each
length a multiple of the shortest one, where the tail node of the OTA
forms is kept at no less than the tail's V* plus 50 mV, so that at a
1.8 V supply the tail still starts in saturation. The header and the
footer give the length and drain ranges, the temperature, the width and
the number format of each device when the two tables differ, the
operating point and the first chart start at a length that both tables
hold, and a chart held at a bias outside its tables is refused with the
calculator's message. The Matching panel, which needs the Pelgrom
constants, says that they have to be in the tables when they are
missing, as the page has no other way to take them.

On the Operating point and Matching tabs, VDS and VSB now have fields
of their own under Bias, apart from the rows of What is known, which no
longer offer them, and the rows open with gm/ID, L and ID and a spare
row. A row whose quantity is changed, or which is made spare, starts
empty, and the rows of Matching don't offer L, as it chooses the length
itself. A line under the rows says, as they are typed, what each fact
sets (the gate, the length or the width), which facts compete when
there are too many (such as gm/ID and VGS, which both set the gate) and
how many of them should be left empty, what is missing when there is
one too few, when the width is the characterised one and when the table
can't give a quantity, and Calculate refuses a fact too many or too few
in the same words. The line comes from the calculator itself, through
`calculator.plan()`, which reads the facts as `calculate()` does without
solving anything. In addition, the calculator now refuses two facts
that each fix g<sub>m</sub>/I<sub>D</sub> (gm/ID with V*, for example,
or either with a gm and an ID) as one too many, where it used to return
the shortest of the many lengths that seemed to meet both, which was
arbitrary, as the two say the same thing twice and so can't fix the
length between them. Also report only reports at the result, so an
entry that sets a value, such as `2*ID/gm = 5`, is refused with the row
that would set it (V* for 2*ID/gm). The tables set aside for newer ones
fold into one line of the header, which opens to a note for each that
names the table used in its place.

A value that can't be what was meant is now refused under its own row
or field, apart from the line under the rows, with the same digits at
the scale that would make sense, so W = 2 (which is 2 m, as values are
in SI units) gives "Did you mean 2u (2 µm)?", L = 500 gives 500n and
ID = 100 gives 100u, where before a fixed example was given whatever was
typed (10u for any width or current, and 2u for any length). The scale
offered is the one that puts the value inside the lengths of the table,
a width from half its shortest length up to 1 mm, or the currents that
its current density gives at such a width (at the gate and the length
that the other rows pin, when they pin them), and both are offered when
two scales make sense, while a value just past an end (a VSB of 1.5 V
on a table that stops at 1.2 V) is given the range instead, written in
the scale that was typed (0.28u to 9.86u for L = 20u). The same holds
for V*, for a size quantity such as cgg_tot, for the ranges of the
Plots tab and for a value that the calculator doesn't reach (ft = 1
gives 1G), and the V*, the lengths and the biases of the block forms are
held to the tables in the unit of their field. A range written wrongly
is shown with its own numbers rather than an example of another
quantity, a width that the Plots tab fills in for a sweep stays inside
the widths a row takes, and the examples of an expression read the
physical cgd_tot, as the intrinsic cgd is about zero in saturation. In
the library, the table format, the CSV importer and the profiles give
the example of a unit from the value itself (a width of 2 is 2 um, so
2e-6), and `calculator.Unreached` carries the fact and the span of a
value that isn't reached.

The page now carries its own help, so that it can be used without the
repository or the code at hand, and the lists under "How to use this
tab" are gone. Each tab opens with one line and a link to its section of
a Guide, which is a tab of its own, and every field of every form has a
small i beside its name that opens a note on what the field is, its
unit, how to type it and an example, with a link to the Guide. The i is
a real button, so Tab reaches it, Enter or Space opens its note and
Escape closes the note again. A row of What is known, and of the Plots
and Matching tabs, says under it what its quantity is and what it sets
(the gate, the length or the width, or a bias, and for a second row
that scales with the width, what it sets with the first), and its
dropdown groups the quantities by what they set and gives a few words on
each beside its name, such as gm_gds (intrinsic gain), so that it can be
seen which quantity can take the place of another, and the name of each
row of a result says
what it is and how its value was found (given, solved for, read from the
table, worked out from others, scaled with the width, or a block metric
with its formula) when it is pointed at, focused or clicked. The Guide
has a section on getting started, one for each tab with how to fill it
in, worked examples with a button that fills in the tab and runs it, and
how its numbers are calculated, one on how the capacitances are used, a
glossary of every quantity with whether the tables in use carry it, and
the messages a user is likely to meet with what to do about each. The
help takes the meanings and units of the quantities from the table
format and from `MOSLUT.DERIVED_MEANINGS`, which is new, and what each
quantity sets from `calculator.role()`, which is new as well, so it
can't drift from the code, and the tests hold every field, quantity,
example, link and row of a result to it. In addition, the note of a
result that no row sizes, and the calculator's refusal of a missing
length, now name cgg_tot rather than Cgg among the quantities that size
a device, as cgg is the intrinsic term and sizing by it gives a device
whose gate capacitance is larger than asked for.

Along with the help, the page names each block (Five-transistor OTA
rather than `ota_5t`), labels the traces of a chart with their symbols
on buttons that take them off, marks the length Matching chose in its
table, writes "all" in place of a corner on Corners when every corner
gives the row and gives it the same value, writes lengths and widths in
µm in its header, its footer, the legends of a chart and the labels of
the block forms (and currents in µA there), gives PM<sub>est</sub> in °,
gives VSB,cas of the cascode stage and the load cascodes of the
telescopic OTA their units, and says the tables where it said LUT or
database. `calculator.plan()` gives in
"by_gm_id" the facts that the table's own g<sub>m</sub>/I<sub>D</sub>
solve takes, which are gm/ID, V* and gm with ID.

Every number of the page (the rows, the Bias fields, the block forms,
the rows of Plots and Matching, lists such as `1u, 2u` and ranges such
as `100mV:400mV`) now takes digits with an optional SPICE prefix and an
optional unit, which has to be the unit of what the field holds (A for a
current, V for a voltage, m for a length or a width, F for a
capacitance, S for a conductance, Hz for a frequency, ohm or Ω for a
resistance and none for a ratio), so 100 µA is `100u` or `100uA`. The
prefixes are read in any case, so M is milli and Meg is mega as in
SPICE, while A and F alone are the units ampere and farad and a, f and
m alone are atto, femto and milli. A unit of the wrong kind is refused
plainly ("ID is a current, so its unit is A, not V."), the line under
every number field says how its value was read as it is typed ("read as
100 µA"), and the scale messages name the unit and the prefixes ("W = 2
is 2 m, as a value without a prefix is in m, and a prefix such as u
(micro) scales it. Did you mean 2u (2 µm)?"), which keep a unit typed
with the number. The Guide has a section, Numbers, units and prefixes,
whose tables and examples are made from the parser's own table in
`moslut.scales`, which the server reads every number with and sends to
the page, so the page reads numbers as the server does, and the note of
each number field gives its unit and says that a prefix scales it. A
number field of a block form still takes a plain number in the unit
beside its name (`40` in a field in µA), and takes a number with a
prefix or the SI unit as well, which is read in SI units, so `40u`,
`40uA` and `0.04mA` are all 40 µA. A field of a block form, or the
mismatch budget of Matching (which takes `2` or `2%`), that is blank
where it is needed or can't be read is refused under the field by its
name, where a blank field of a block form gave an internal error before,
and a refusal of the server that belongs to one field, such as a V* the
tables don't reach in an inversion field, is shown under that field as
well. An inversion field starts empty when its chooser is changed, the
common-source stage names its loads in words (current source, resistor,
diode), hides the fields the chosen load doesn't use and refuses a
blank one that it needs by its name, and its Geometry names the input
device's width and length W<sub>in</sub> and L<sub>in</sub>. A result whose inputs have changed since is dimmed under a line
that says to press its button again, and each tab and each place in the
Guide that a link opens is a step in the browser's history, so Back
returns from the Guide to the field whose note held the link rather
than leaving the page. The Quantities list of Plots gives a few words
on each quantity, grouped by what each sets, and its filter searches
them, and the glossary lists gm/ID and V* once, with
the names gm_id and vstar that an expression gives them. In addition, a
chart that sweeps W with ID held now draws the device of that current
at each width, where it drew the characterised device, whose current
fell as W grew. The + of Plots says that a new chart takes this one's
rows without its traces, and Draw leaves a chart without a trace out
with a note rather than drawing none, the rows of a chart no longer
offer gm_id and vstar for the x axis beside gm/ID and V*, and the chart
buttons are named for a screen reader and are of one height. The footer
names the corner its widths are at when there are several, a size fact
of zero is no longer said to be a slip of the scale, the headings of the
devices of a block use a middle dot, the sections of a result share
their columns, the message for a folder without tables says "No pair of
tables found in", and the help of M2 of the current mirror says that
its W<sub>eff</sub> is the ratio times that of M1 and its VGS that of
M1.

The caption under the name now reads CMOS Sizing Assistant (beta). A
row's quantity is now chosen from a table that its button opens, rather
than from a dropdown, with a column for each of what a quantity sets
(the gate, the length and the width), each in a faint colour of its
own, where the quantities that don't depend on the width sit across the
columns of the gate and the length, in both colours, and a line at the
foot of the table says what the quantity under the pointer is. The
names stand alone, without a few words in brackets after each, and a
quantity worked out from others, such as ft_est, has an asterisk, with
its formula at the foot of the form when a row names it. The spare row
is gone, as a row is taken away with the × beside it and added with
+ Add a quantity, up to one row each for the gate, the length and the
width. An expression of Also report that is a quantity written another
way (gm/iD is gm/ID) is shown as that quantity, with its unit, its help
and its tag (given or solved), and any other expression takes the unit
that its quantities give it, so cgg/W is in fF/µm, with a note that it
is close to cgg_w, which divides by W<sub>eff</sub> rather than the
drawn W. A value takes the larger of two SI prefixes from 0.3 of it
upwards, so 300 fF is 0.3 pF and 948.2 nm is 0.9482 µm, rather than
from 1, which put 948.2 nm beside widths in µm, the widths take four
significant figures as everything else does, and lengths and widths are
never in mm, on a result or on a chart's axis. Every symbol and equation
of the page is typeset in LaTeX with KaTeX, which moslut now carries in
moslut/static, so that the page still works without the internet, and
under each form is a drawing of what it sizes (the NFET or the PFET
with its four terminals named, or the circuit block with its devices
and nodes named), drawn by tools/draw_schematics.py, which a click shows
larger. The Circuit blocks and
Corners forms are set out under a heading for the block and one for
each device, named as the result names it, as the Operating point tab
sets out its fields under Bias and What is known, and each device of a
block's result folds away on its own. The Guide has a section, Width
scaling and its limits, on what the scaling with the width takes for
granted and where it stops holding, for narrow planar devices and, with
a note that MOSLUT hasn't been tested on them, for FinFET and nanosheet
nodes. Circuit blocks and
Corners now say that no tables are loaded rather than that a block named
nothing is unknown.

### The corrected circuit blocks

We corrected several things in the blocks, so a number they gave in
0.1.0 can be different now. The numbers below are for the GF180MCU
tables at the defaults of the interface's forms, which are 50 µA for
the common-source stage (at g<sub>m</sub>/I<sub>D</sub> of 12 and L of
1 µm, with its load at g<sub>m</sub>/I<sub>D</sub> of 10 and L of 2 µm
and a load capacitance of 1 pF), the diode load and the source
follower, 20 µA for the mirror and the cascode, and a 20 µA tail with a
2 pF load for the two OTAs, whose pair is at
g<sub>m</sub>/I<sub>D</sub> of 15 and L of 1 µm. docs/validation.md
compares them with ngspice.

First, a diode-connected device with its source on a rail no longer
counts gmb in its conductance, as its source and bulk are both at AC
ground. The conductance of an NFET diode load (at 50 µA,
g<sub>m</sub>/I<sub>D</sub> of 10 and L of 1 µm) goes from 692.5 µS to
501.7 µS, and the gain of the common-source stage with a diode load
from -0.806 to -1.195.

Then the blocks take the capacitance of each node from the entries of
the charge matrix that belong to it, with the overlap and junction
capacitances between a terminal on the node and one off it, as the
capacitance of a node is the derivative of the charge on the terminals
tied to it with respect to its own voltage, with every other node held.
In 0.1.0 a node added up the terminal totals of the devices on it,
which counted a drain's transcapacitance to the bulk and left out a
diode's negative C<sub>dg</sub>, and the common-source stage left the
capacitance of its load off its output altogether. DESIGN.md §12.6
gives the rule for each node, and every node of the blocks is now
within 2 % of the same node in ngspice. For the NFET common-source
stage with a current-source load, C_out goes from 1396 fF to 1200 fF
(ngspice gives 1197 fF) and GBW from 68.41 MHz to 79.55 MHz, and with a
diode load C_out goes from 1406 fF to 2125 fF (ngspice gives 2126 fF)
and GBW from 67.90 MHz to 44.95 MHz. In the five-transistor OTA with an
NFET pair, the mirror node goes from 144.9 fF to 140.4 fF, which with
the gmb correction above moves the mirror pole from 161.9 MHz to
113.3 MHz and the phase margin from 85.9° to 84.1°, while GBW goes from
11.69 MHz to 11.77 MHz. The middle node of the NFET cascode stage goes
from 66.64 fF to 54.15 fF (53.19 fF in ngspice) and its second pole
from 756.1 MHz to 930.3 MHz, and given a load capacitance, the cascode
now reports its output node as the load and its own drain (213.2 fF
with a 0.2 pF load, where ngspice gives 212.9 fF) and takes its f_3db
from it. A table that holds only the totals, as a Spectre table or an
imported one may, adds up the terminal totals at each node, which
overstates a drain in saturation, with one warning per block that they
are an upper estimate, and a table with only the intrinsic matrix gives
bandwidths that the blocks call optimistic, even with the kit's
`cgdo_n` or `cgdo_p` set, as that stands in for the gate-drain overlap
alone and not for the junctions. A table from plain BSIM3 cards has no
cdb or csb either, so the blocks leave out the bandwidths that need
them, which `moslut check` now says as well. The warnings of the
nodes are typeset on the page as the result rows are.

The source follower takes its f_3db from the pole and the zero that its
gate's coupling to the output gives, as the gate carries the input,
rather than from the pole of C_out alone, which moves the NFET follower
from 120.8 MHz to 115.6 MHz (ngspice gives 119.2 MHz), and an f_3db
that would lie above the device's f<sub>T</sub> is left out with a
warning. A follower with its bulk tied to its source leaves csb out of
C_out and puts its drain junction there instead (1053 fF to 1026 fF for
the NFET, against 1025 fF in ngspice), and its output now stays at the
level that VSB gave above its rail, where it was reported on the rail
itself. The drain of a MOS tail on the follower's output now counts
its gate-drain overlap as well.

The input-referred noise of the telescopic OTA now counts the channel
noise of its load pair, as the 5T OTA counts its mirror's, which takes
it from 12.14 nV/√Hz to 15.67 nV/√Hz. The current mirror's
`sigma_id_rel` adds the relative current spreads of its input and its
output device in power, where the output is ratio times wider, rather
than taking √2 times the input's at any ratio, so at a ratio of 2 the
NFET's figure goes from 2.537 % to 2.200 % and at a ratio of 0.5 from
2.537 % to 3.094 %.

Last, the f<sub>T</sub> that a block reports as `ft_in` now divides gm
by the total gate capacitance, overlaps included, on every table that
can give it, rather than by the intrinsic cgg, which lowers it by about
9 % to 16 %. For the common-source NFET it goes from 1.042 GHz to
0.915 GHz, and for the NFET pair of the five-transistor OTA from
757.3 MHz to 653.6 MHz. A table with only the intrinsic cgg gives
`ft_est` with a warning that it is optimistic, and the device
comparison takes the total gate capacitance in the same way. In
addition, each capacitance metric in the blocks needs only the
capacitances it reads, so a table without some of them still gives the
rest.

### The -ise spelling

The identifiers now use the British -ise spelling, as the text does.
The module `moslut.characterize` is now `moslut.characterise`, the
command `moslut-characterize` is now `moslut-characterise` and
`moslut.search.optimize()` is now `moslut.search.optimise()`, and the
old names are not kept, so a script that uses them has to be changed.
Names that belong to other projects, such as `scipy.optimize`, keep
their own spelling.

### Documentation and testing

docs/validation.md compares the tables with ngspice, for single devices,
for the 5T OTA of the README and for every node and bandwidth of the
blocks, and `examples/validate_against_spice.py` repeats it, while
docs/user-guide.md is the guide to the interface. The examples read the
tables that `moslut characterise gf180mcu --out data` writes and take
the Pelgrom constants from them. The continuous integration runs the
tests on Python 3.9 to 3.14 on Linux, with the oldest supported NumPy,
SciPy and Matplotlib as well, and on macOS and Windows, where on
Windows the tests that run the Spectre run script are skipped, as it
needs a POSIX system, and it runs ruff on the package, the tests and the
examples with a configuration that looks for errors rather than style.
The text files that moslut reads and writes, such as the logs, the
manifests and the decks, are UTF-8 on every system, where on Windows
they used to be in the encoding of the locale, and a test keeps it so.

## 0.1.0

The first version, with the GF180MCU tables built from ngspice decks,
device queries by bias or by gm/ID, the circuit blocks, the search,
the corners and the browser interface.
