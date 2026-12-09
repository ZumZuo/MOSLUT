# MOSLUT

Disclaimer: The lookup table generation was mostly done by Ziad Elgendy, the rest of this utility has been made by ChatGPT+Claude, with Ziad directing how it should behave and look. Its validity on Spectre hasn't been tested yet.

MOSLUT is short for MOSFET lookup table. It is a CMOS sizing assistant,
a toolkit for sizing analogue CMOS
circuits by g<sub>m</sub>/I<sub>D</sub> from lookup tables, where its
Python package and its command are both called moslut, in lower case, as
in the rest of this page and in the code.

We characterise a transistor once, with ngspice or with Spectre, and
store the result as a dense multidimensional table, so that the design
can then be done in the g<sub>m</sub>/I<sub>D</sub> coordinate system,
by inversion level and channel length rather than by gate voltage, with
the table supplying every small-signal quantity the compact model gives.
The Python library
gives us device queries, an operating-point calculator, circuit-block
analysis, design-space search and process-corner envelopes, and a
browser interface gives the same functionality without code.

The method follows Silveira, Flandre and Jespers [1] and the systematic
treatment in Jespers and Murmann [2]. A Process Design Kit (PDK) is
described to moslut by a small profile, where the profiles for GF180MCU
and SKY130 ship with it, and a table can also be written from any other
simulator's output.

```python
from moslut import MOSLUT, DesignKit
from moslut.blocks import ota_5t

kit = DesignKit(
    nmos=MOSLUT.load("data/gf180mcu_nfet_03v3_typical.npz"),
    pmos=MOSLUT.load("data/gf180mcu_pfet_03v3_typical.npz"),
    VDD=3.3,
)

ota = ota_5t(
    kit,
    ID_tail=20e-6, CL=2e-12,
    gm_id_in=15.0,   L_in=1.0e-6,
    gm_id_load=10.0, L_load=1.0e-6,
    gm_id_tail=10.0, L_tail=2.0e-6,
    V_tail=0.30,
)

ota["Av"], ota["GBW"], ota["PM_est"]
# (248.0, 11.77e6, 84.1)
```

---

## Contents

- [Getting started](#getting-started)
  - [Installation](#installation)
  - [Three ways to a table](#three-ways-to-a-table)
  - [Using a table](#using-a-table)
- [Overview](#overview)
- [Characterisation](#characterisation)
- [Writing a table](#writing-a-table)
- [The browser interface](#the-browser-interface)
- [Library](#library)
- [Accuracy and scope](#accuracy-and-scope)
- [Repository layout](#repository-layout)
- [Documentation](#documentation)
- [Licence](#licence)
- [References](#references)

---

## Getting started

### Installation

moslut needs Python 3.9 or later, and it depends only on NumPy (1.24
or later), SciPy (1.10 or later), Matplotlib (3.7 or later) and, before
Python 3.11, tomli. We install it from a clone of the repository,

```bash
git clone https://github.com/ZumZuo/MOSLUT.git
cd MOSLUT

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

where `[dev]` adds pytest for the test suite. The test suite constructs
an analytic device model of its own and therefore passes without any
simulation data present, and the tests that need the real tables,
ngspice or a PDK are skipped until those exist.

The install is editable (`-e`) so that the interface finds the tables
in the repository's `data/` directory. With a regular install, we tell
it where they are with `moslut ui --data path/to/data`.

The install also gives us the `moslut` command, which gathers the
command-line tools under one name (and `python -m moslut` runs the same
command):

```
moslut info FILE...             describe a table without loading its data
moslut check FILE...            say what a table offers and what looks wrong with it
moslut pdk list|show|probe|template
                                look at the PDK profiles, check one against its PDK or start a new one
moslut characterise PROFILE     build the tables of a profile with ngspice, or with Spectre
moslut spectre deck|read        write a Spectre deck, or read its results into a table
moslut import csv FILE...       make a table from CSV files (docs/importing.md)
moslut ui                       open the browser interface
```

`moslut ui` and `moslut characterise` take the same options as
`moslut-ui` and `moslut-characterise`, which can still be run on their
own, and `--help` after any of them lists its options.

### Three ways to a table

Each of these ends in the same kind of file, one table for each device
and corner, which everything else in moslut reads in the same way.

1. An open PDK with ngspice. We need ngspice 42 or later and the PDK
   installed as ciel or Open_PDKs install it (which
   [environment/](environment/README.md) describes), and then for
   GF180MCU

   ```bash
   export PDK_ROOT=/path/to/PDKs     # the folder that holds gf180mcuD/
   moslut pdk probe gf180mcu         # a short ngspice run that checks the profile against the PDK
   moslut characterise gf180mcu --jobs 3
   ```

   The last command builds a table for each device of the profile at
   each of its corners, which for `gf180mcu` is ten tables
   (`nfet_03v3` and `pfet_03v3` at typical, ff, ss, fs and sf), and
   writes them into the current folder, or the one given with `--out`,
   as `gf180mcu_nfet_03v3_typical.npz` and so on. Each table is about
   550 MB, so the ten tables need about 5.5 GB of disk. With
   `--jobs 3`, which shares each sweep between three ngspice processes,
   one table took about 50 s on a six-core machine, and
   `moslut characterise gf180mcu --corner typical --jobs 3`, which
   builds the typical corner only, took 1 min 37 s for both devices.
   The `sky130` profile ships as well, and `moslut pdk list` gives the
   profiles. [docs/ngspice.md](docs/ngspice.md) has the details,
   including how to write a profile for another open PDK.

2. A PDK we can only simulate with Spectre, with Cadence on a server.
   This path has not been run against a live Spectre yet, as we don't
   have one, so it was written from the Spectre manuals and tested on
   files that we make ourselves in Spectre's format, and the first
   table built this way is worth a careful look. moslut writes a deck
   that needs nothing on the server but Spectre and the PDK, we run it
   there and copy the results back, and moslut reads them into a table:

   ```bash
   moslut pdk template --simulator spectre > mypdk.toml    # then fill in the parts in <angle brackets>
   moslut spectre deck mypdk.toml --device nch --corner typical \
       --pdk-root /path/to/the/pdk/on/the/server -o deck/
   scp -r deck server:work/

   # on the server, with Cadence set up as usual
   cd work/deck
   sh run.sh

   # back on our own machine
   scp -r server:work/deck/results server:work/deck/manifest.txt deck/
   moslut spectre read deck --profile mypdk.toml --device nch --corner typical
   ```

   where `nch` stands for the name we gave the NFET in `mypdk.toml`.
   `run.sh` runs Spectre once per length, and running it again finishes
   a run that stopped, while `moslut spectre read` writes the table into
   the deck's folder as `mypdk_nch_typical.npz` (or to the file given
   with `-o`) and prints the report of `moslut check` on it. When moslut
   is installed on the Cadence machine itself (which needs Python 3.9
   or later there as well), one command does all of this:

   ```bash
   moslut characterise mypdk.toml --simulator spectre --device nch --corner typical \
       --pdk-root /path/to/the/pdk
   ```

   [docs/spectre.md](docs/spectre.md) describes the profile, the deck,
   the run on the server, the size of the results and the conventions
   that the reader checks.

3. A table made another way. A table from any other flow can be brought
   in with the CSV importer, `moslut import csv`, which
   [docs/importing.md](docs/importing.md) describes, or written from
   NumPy arrays with `moslut.database.write()`, which
   [docs/table-format.md](docs/table-format.md) describes along with
   the format itself ([Writing a table](#writing-a-table) below has a
   short example).

### Using a table

`moslut info` describes a table from its headers, which is quick even
for a 550 MB table, and `moslut check` loads it and says what it offers
and what looks wrong with its numbers:

```bash
moslut info gf180mcu_nfet_03v3_typical.npz
moslut check gf180mcu_nfet_03v3_typical.npz
```

`moslut ui` opens the browser interface on the tables in the folder
given with `--data` ([The browser interface](#the-browser-interface)),
which it finds by what they record rather than by their names, and
`moslut ui --demo` opens it on a synthetic pair of devices, which is a
way to try the interface before any table has been built. From Python, a
table loads with `MOSLUT.load()` and is queried by
g<sub>m</sub>/I<sub>D</sub>, so the width of an NFET that carries
100 µA at g<sub>m</sub>/I<sub>D</sub> = 15 V⁻¹, L = 1 µm and
V<sub>DS</sub> = 1.2 V is

```python
from moslut import MOSLUT

nmos = MOSLUT.load("gf180mcu_nfet_03v3_typical.npz")
nmos.size(ID=100e-6, gm_id=15, L=1e-6, VDS=1.2)["W"]     # 148.9e-6, in metres
```

and [Library](#library) goes through the rest.

---

## Overview

When a transistor is chosen by V<sub>GS</sub>, it is chosen before its
trade-offs are visible, whereas choosing it by
g<sub>m</sub>/I<sub>D</sub> makes the trade-offs the input, which are
transconductance efficiency against bandwidth, intrinsic gain against
headroom, and area against matching. The sizing procedure then becomes

> select g<sub>m</sub>/I<sub>D</sub> → select L → read I<sub>D</sub>/W from the table → compute W

and we can ask a design question in the way it is naturally posed, for
example

> Which operating point gives g<sub>m</sub>/I<sub>D</sub> = 15 V⁻¹ at
> L = 0.7 µm and V<sub>DS</sub> = 1.2 V, and how wide must the device
> be to carry 100 µA?

The tables that the `gf180mcu` profile builds cover both 3.3 V devices
over channel length, body bias, drain voltage and gate voltage, with 34
quantities on a (74, 7, 33, 331) grid, which is 74 lengths from 0.28 µm
to 9.86 µm, seven body biases up to 1.2 V, and V<sub>DS</sub> and
V<sub>GS</sub> up to 3.3 V in steps of 0.1 V and 10 mV. They include
the intrinsic charge-based capacitance matrix, the overlap and junction
capacitances, the model's own saturation voltage and the effective
device geometry, and the circuit blocks built on the tables report
their assumptions alongside their results.

---

## Characterisation

The databases are not in the repository, as one is about 550 MB, and
we build them on our own machine from the PDK. That needs ngspice 42 or
later and an installed GF180MCU, which is the `gf180mcuD` tree that
Open_PDKs or ciel installs, and [environment/](environment/README.md)
describes both installations. Then one command builds the tables:

```bash
export PDK_ROOT=/path/to/PDKs      # the folder that holds gf180mcuD/

moslut characterise gf180mcu --corner typical --out data
```

Here `gf180mcu` is the PDK profile that ships with moslut
([moslut/pdks/gf180mcu.toml](moslut/pdks/gf180mcu.toml)), which says
where the model files are, how the device is instantiated and which
grid to sweep. moslut writes an ngspice deck from it for each device,
runs ngspice, and builds and checks the table, which goes to
`data/gf180mcu_<device>_typical.npz` (the profile, the device and the
corner). `--device nfet_03v3` builds one device only, and `--pdk-root`
can be given instead of setting PDK_ROOT. Without `--corner` the
command builds all five corners (`typical`, `ff`, `ss`, `fs` and `sf`),
and `--corner` can be given more than once.

One corner of one device takes about two and a half minutes, of which
ngspice takes all but about twenty seconds, and building the table
needs about 2 GB of memory. With `--jobs N` the lengths are shared
between N ngspice processes that run at the same time, so with
`--jobs 3` the same table took 53 s on a six-core machine (and came
out the same to the last bit), and both typical tables took 1 min 37 s
together. The RAW file ngspice writes is about 2 GB and is put in a
temporary folder next to the table, which is deleted once the table is
built, or kept and named in the error when something goes wrong.
`--keep-raw` keeps the RAW file next to the table instead (with
`--jobs N` there are N of them, ending in `_1.raw`, `_2.raw` and so on,
which are all given to `--from-raw`, and the RAW files of an earlier
run of the same table are removed), and a table can then be built from
it again without running ngspice:

```bash
moslut characterise --from-raw data/gf180mcu_nfet_03v3_typical.raw \
    --profile gf180mcu --device nfet_03v3 --corner typical \
    --float32 --out data/gf180mcu_nfet_03v3_typical.npz
```

Here `--corner` is needed, as the RAW file doesn't record the corner it
was simulated at. Each corner of both devices occupies about 1.5 GB of
memory once loaded, so it is best to build only the ones we will use. The
interface and `moslut.corners` find the tables in a folder by the
technology, device and corner each one records, so a table keeps the
name the command gives it, and the tables built before the profiles,
named `gf180_<nfet|pfet>_3v3_<corner>.npz`, are still found. Each
table also records the Pelgrom constants of the profile, which the
mismatch figures then use.

The deck sweeps a single 2.8 µm device, with a two-dimensional DC
sweep in V<sub>GS</sub> and V<sub>DS</sub> nested inside loops over
the body bias and a geometric ladder of 74 channel lengths, and one
binary RAW plot is appended for each body bias and length, with both
written in its title. ngspice carries on without an error when a step
of such a loop fails, so the deck checks after each step that the
device was simulated at the length it asked for, and moslut stops with
an error naming the problem when this or anything else went wrong. The
reasoning behind each saved quantity is in
[DESIGN.md §1](DESIGN.md#1-characterisation).

A profile can also be any TOML file we write for another PDK, which is
passed by its path in place of `gf180mcu`, and the profiles that ship
are examples of one. `moslut pdk template` prints a profile to start
from, `moslut pdk probe` checks a profile against its PDK with a short
ngspice run, and [docs/ngspice.md](docs/ngspice.md) describes the
profiles, the probe and the options of `moslut characterise` in full.
With `--simulator spectre` the same command builds the tables with
Spectre, and [docs/spectre.md](docs/spectre.md) describes that path,
including the case where Spectre runs on a server and the deck is
written and read on another machine.

---

## Writing a table

A table does not have to come from `moslut characterise`, as
everything in moslut reads it through one file format, which needs only
the device type, the four axes, the width the device was simulated at
and the drain current, the transconductance and the output conductance
on the grid. The capacitances, the body effect, the threshold, the
saturation voltage and the rest are optional, and a feature that needs
an array the table does not carry either works without it or says which
array and which table it lacks. Therefore, a table can come from any
simulator, and [docs/table-format.md](docs/table-format.md) describes
the format, its conventions (SI units, positive magnitudes for both
polarities and whole-device values) and what each feature needs.

We write such a table from NumPy arrays with `moslut.database.write()`,
which refuses a table whose structure is wrong (an array of the wrong
shape, say, or lengths given in micrometres), and Section 7 of the
format page has a complete example:

```python
from moslut import database

database.write(
    "my_nfet.npz",
    axes={"L": L, "VSB": VSB, "VDS": VDS, "VGS": VGS},
    arrays={"ID": ID, "GM": GM, "GDS": GDS, "VTH": vth},
    meta={"device_type": "nfet", "W": 10e-6, "device": "my_nfet",
          "corner": "typical", "vdd": 1.8},
)
```

`moslut info` then describes the table from its headers, which is quick
even on a 550 MB table, and `moslut check` loads it and reports what it
offers and what looks wrong with its numbers:

```
$ moslut check my_nfet.npz
...
What it offers
  yes  sizing by gm/ID, gain, output resistance, current density
  no   body effect (gmb), for the source follower, the cascode and the telescopic OTA: no gmb
  yes  threshold voltage, for common-mode range limits
  yes  saturation mask (use_valid): from V* = 2 ID/gm, as there is neither vdsat nor vov
  no   terminal capacitances, for Miller effect, poles and bandwidth: no cgs_tot, cgd_tot, cdb_tot or csb_tot
  no   transit frequency fT: no gate capacitance
  no   mismatch (Pelgrom coefficients): none recorded, but they can be given to DesignKit
  yes  supply voltage: 1.8 V

Nothing looks wrong.
```

A table written this way loads with `MOSLUT.load()` like any other,
and `moslut ui --data <folder>` finds an NFET and a PFET table in that
folder by the technology and corner they record, taking the supply
from their `vdd` unless `--vdd` is given. The mismatch figures, such as
those of the Matching panel, use the Pelgrom constants the tables
record (`avt`, `abeta`, `mismatch_dl` and `mismatch_dw`), and when a
table has none the blocks leave them out with a warning saying so, while
the Matching panel, which needs them, says that they are missing.

---

## The browser interface

```bash
moslut ui
```

(or `moslut-ui`) serves a local page at `http://127.0.0.1:8765/` with five panels and a Guide:

| panel | function |
|---|---|
| Operating point | a calculator: give the bias (V<sub>DS</sub> and V<sub>SB</sub>) and three facts that are known (g<sub>m</sub>/I<sub>D</sub>, V*, V<sub>GS</sub>, L, I<sub>D</sub>, W, C<sub>gg,total</sub>, g<sub>m</sub>/g<sub>ds</sub>, ...) and the gate, length and width are solved, for the NFET and the PFET side by side |
| Circuit blocks | mirrors, common-source stages, followers, cascodes, two OTA topologies |
| Plots | any quantity against any other, overlaid or stacked charts |
| Matching | shortest channel length meeting a mismatch budget |
| Corners | worst-case envelope across process corners |
| Guide | how to use each panel, worked examples that fill a panel in, how each number is calculated, the glossary and the messages |

The help is in the page, so it can be used without the repository at
hand. Each panel opens with a line that links to its section of the
Guide, every field has an i beside its name that says what it is, its
unit, how to type it and an example, a row of the Operating point,
Plots and Matching panels says under it what its quantity is and what
it sets (the gate, the length or the width), with a button that opens
a table of the quantities under what each sets, in faint colours, and
the name of each row of a result says what it is and how its value was
found when it is pointed at or clicked. A number is typed with an
optional SPICE prefix and its unit (`100u` or `100uA`, where M is milli
and Meg is mega), the line under each field says how it was read ("read
as 100 µA") as it is typed, a field that can't be read or holds a unit of
the wrong kind is refused under the field,
a result whose inputs have changed since is dimmed until it is worked
out again, and Back returns from the Guide to the field a link was
followed from. The Guide adds,
for each panel, worked examples that fill the panel in and run it and
how its numbers are calculated, with a section on how the capacitances
are used, a section on where scaling with the width stops holding (for
narrow devices and for FinFET nodes), a glossary of every quantity and
the messages a user is likely to meet. Every symbol and equation is
typeset in LaTeX (with KaTeX, which moslut carries, so the page works
offline), every quantity is labelled with the width it refers to, and a
value takes the larger of two SI prefixes from 0.3 of it upwards, so
300 fF is 0.3 pF and 948.2 nm is 0.9482 µm, while lengths and widths
are never in mm (669.2 µm stays in µm). Under each form is a
drawing of what it sizes, the NFET or the PFET with its terminals named
or the circuit block with its devices and nodes named, which a click
shows larger. On the
Operating point and Matching panels, a line under the rows says what
each fact sets, or which facts compete when there is one too many and
what is missing when there is one too few, as they are typed. In
addition, [docs/user-guide.md](docs/user-guide.md) goes through the
panels one at a time, with a worked example for each on the GF180MCU
tables and a screenshot of each panel. The Matching panel and the mismatch figures of
the blocks need the Pelgrom constants that the tables record, which the
interface takes from nowhere else, so on tables that record none (such
as those the `sky130` profile builds) Matching says that they are
missing, and they have to be added to the devices of the profile and the
tables built again.

`--data` names the directory holding the tables, which are found by
the technology, device and corner they record (`--technology` picks one
when the folder holds tables of several, and tables of more than one
NFET or PFET device of a technology need a folder each, as the interface
can't tell which goes with which), `--vdd` overrides the supply
the tables record, `--demo` serves a synthetic pair of devices instead,
from a temporary folder that is removed when the server stops, whether
by Ctrl+C, `kill` or a terminal that was closed, `--port` sets the port and `--no-browser` keeps it from opening a
window. The first request loads the databases, which takes about ten
seconds and 1.5 GB of memory for one corner. Of two tables of the same
device at the same corner only the newer is used, such as a table built
again beside the one it replaces, and the header then says in one line
how many were set aside, with a note for each a click away.

The server is built on the Python standard library, and it binds to the
loopback interface only and answers only requests addressed to
`127.0.0.1` or `localhost`, so neither another machine nor a page on
another site can use it.

---

## Library

| module | role |
|---|---|
| `moslut.database` | the table format: `write()`, `describe()` and `check()` |
| `moslut.lut` | `MOSLUT`: the characterised device, queried by bias or by g<sub>m</sub>/I<sub>D</sub> |
| `moslut.design` | `DesignKit`, width scaling, diode-connected bias, mismatch and noise |
| `moslut.calculator` | the operating point from whatever facts are known |
| `moslut.blocks` | closed-form analysis of eight circuit topologies |
| `moslut.search` | constrained sweeps, optimisation and Pareto fronts |
| `moslut.compare` | NFET against PFET at matched bias |
| `moslut.corners` | process-corner envelopes |
| `moslut.plotting` | the standard plot set |
| `moslut.pdk` | the PDK profiles, which describe the devices, their grids and how each simulator runs them |
| `moslut.pdk_tools` | `moslut pdk`: listing and showing the profiles, the probe and the template |
| `moslut.ngspice_deck` | the ngspice deck written from a profile |
| `moslut.characterise` | runs ngspice from a profile and builds the table, or builds it from a RAW file |
| `moslut.ngspice_raw` | reader for ngspice RAW files, binary or ASCII |
| `moslut.spectre` | the Spectre deck, its run script and the reader of its results |
| `moslut.nutbin` | reader for the nutbin files that Spectre writes |
| `moslut.ui` | the browser interface |

### Device queries

```python
nmos.lookup("gm", L=0.7e-6, VDS=1.2, VGS=0.85, VSB=0.2)

op = nmos.lookup_by_gmid(15, L=0.7e-6, VDS=1.2)
op["id_w"], op["gm_gds"], op["VGS"], op["ft"]

dev = nmos.size(ID=100e-6, gm_id=15, L=1e-6, VDS=1.2)
dev["W"], dev["W_eff"], dev["gm"], dev["ro"]
```

`lookup_by_gmid` solves for the gate voltage at each grid corner
surrounding the request and interpolates the resulting operating points,
and it never interpolates the g<sub>m</sub>/I<sub>D</sub> ratio
directly. In addition, the derived quantities are formed from the
interpolated primitives, so the returned operating point satisfies its
own algebra.

### Operating point from what is known

```python
from moslut.calculator import calculate

point = calculate(
    nmos,
    [("gm/ID", 15), ("L", 1e-6), ("VDS", 1.2), ("VSB", 0.0), ("cgg", 50e-15)],
)

point["solved"]                       # ['VGS', 'W']
point["op"]["W"], point["op"]["ID"]   # 22.7e-6, 15.2e-6
```

A device at a fixed drain and body bias has three unknowns (the gate,
the length and the width), and `calculate` takes any facts that pin
them, where in this example an inversion level and a length fix the
gate and a gate capacitance of 50 fF fixes the width. If we give a
current and a width instead of a length, the length is solved instead.

### Design-space search

```python
from moslut.search import optimise

study = optimise(
    evaluate,
    variables={"gm_id_in": np.linspace(5, 25, 21), "L_in": kit.nmos.L},
    constraints={"GBW": (10e6, None), "Av": (200.0, None)},
    objective="W_in", sense="min",
)
```

The search is exhaustive over the grid, and when no design is feasible
the error reports the pass count of each constraint individually.

### Corners

```python
from moslut.corners import CornerSet, worst_case, print_worst_case

corners = CornerSet.load("data")
print_worst_case(worst_case(lambda kit: ota_5t(kit, ...), corners))
```

`CornerSet.load` finds the tables in the folder by the technology,
device and corner each one records, in the same way as the interface,
so they keep the names that `moslut characterise` gives them. When the
folder holds tables of several technologies, or of several NFET or
PFET devices, we choose with `technology=` and `devices=` (for example
`devices=["nfet_03v3", "pfet_03v3"]`), and `corners=` loads only the
corners it names, where a corner that has no pair of tables is left
out with a warning. The supply is the one the tables record, which has
to be the same at every corner, unless it is given with `VDD=`. The
tables can also be found by their file names with `pattern=`, which is
formatted with `{device}` and `{corner}`, and without `corners=` it
loads every corner that the names of the files give.

### Examples

```
examples/basic.py             lookup and sizing
examples/ota_5t.py            sizing, constrained search, Pareto front
examples/current_mirror.py    systematic error and matching
examples/compare_devices.py   NFET against PFET
examples/standard_plots.py    the canonical g_m/I_D plot set
examples/plots.py             the plotting helpers one by one
```

The examples read the typical-corner GF180MCU tables from `data/`,
under the names `moslut characterise gf180mcu --out data` gives them,
`gf180mcu_nfet_03v3_typical.npz` and `gf180mcu_pfet_03v3_typical.npz`
([Characterisation](#characterisation)).

---

## Accuracy and scope

Every block result carries a list of the approximations that applied to
it, and the main ones are described below. We have also compared the
GF180MCU tables with ngspice itself ([docs/validation.md](docs/validation.md)),
where a device at the width it was characterised at agrees to within
1.2 %, a device sized to another width has a median error of about 2 %
with a few points reaching 15 to 17 %, which comes from scaling the
characterised device by its width, the 5T OTA of the example above
is within 4 % of its simulation, and every node capacitance of the
blocks is within 2 % of the same node in ngspice.

### Capacitance

BSIM separates each terminal capacitance into an intrinsic charge-model
part and an overlap or junction part, where the intrinsic gate–drain
term falls to about 10⁻¹⁹ F in saturation, so a table holding only the
intrinsic matrix cannot represent Miller multiplication at all. Both
parts are stored and combined, and an older database without the overlap
terms still loads, with the blocks built on it reporting their bandwidth
figures as optimistic, even with the kit's `cgdo_n` or `cgdo_p` set, as
that stands in for the gate-drain overlap only and not for the
junctions, which are most of a drain in saturation. Each node of a block
takes its capacitance from its own entries of the matrix, with the
overlap and junction terms to the other nodes, which agrees with ngspice
to within 2 % at every node of the blocks. A table may instead hold the
total capacitances, which is how the Spectre path stores them, and there
the blocks add up the terminal totals at each node, which overstates a
drain in saturation, and say so, while on a table with no capacitance at
all the blocks leave their bandwidth figures out and say so. A table
from plain BSIM3 cards lies in between, as ngspice gives only part of
the matrix for them, with no cdb or csb, so the blocks leave out the
bandwidths that need those, which `moslut check` names. The transit
frequency of the blocks, `ft_in`, and the gate capacitance of
`design.cap()` are taken from the total gate capacitance on every table
that can give it.

### Effective width

The current density and every per-width quantity are normalised by the
effective width, which in GF180MCU is 20 nm narrower than the drawn
width for the NFET and 20 nm wider for the PFET, and sizing returns
both widths.

### Mismatch

For GF180MCU, the threshold and current-factor coefficients are read
from the PDK's statistical model rather than estimated, together with
its effective mismatch area (L − 150 nm)(W + 100 nm), and they are
given in the `gf180mcu` profile, so `moslut characterise` records them
in each table and `DesignKit` takes them from there. The SKY130
profile gives none, and neither do the tables built before the
profiles, so for those the constants have to be given to `DesignKit`
(as `avt_n`, `avt_p`, `abeta_n` and `abeta_p`, and for GF180MCU
`mismatch_dl` and `mismatch_dw` as well, as the area is otherwise the
drawn one, and these also win over what a table records), and without
them the mismatch figures are left out with a warning. The constants
are in SI units, A<sub>VT</sub> in V·m and A<sub>β</sub> in m (so a
manual's 5 mV·µm is 5 × 10⁻⁹ V·m), and `DesignKit` and the blocks warn
when one is so far outside the range of a real process that it was
most likely given in mV·µm or %·µm, while `DesignKit` refuses a
negative one. The mismatch describes random device-to-device variation
only, while systematic process variation is handled by the corners.

### Body effect

A differential pair's source sits at the tail voltage
above a grounded bulk, and the blocks apply that body bias by default.
On a table without g<sub>mb</sub> the pair still has its body bias,
which comes from the V<sub>SB</sub> axis, while the source follower,
the cascode and the telescopic OTA leave the body effect out and say
which results it moves, and in which direction. A diode-connected
device whose source is on a rail, such as a diode load or the mirror
device of the 5T OTA, has its source and bulk at the same AC ground,
so g<sub>mb</sub> plays no part in it.

### Not modelled

We do not model flicker noise, gate resistance, a bias-dependent noise
factor, temperature or an AC-derived f<sub>T</sub>, and the
interpolation error is not bounded. The junction capacitance follows
the diffusion areas of the profile's instance line, which for
`gf180mcu` describe a single finger with unshared diffusions.

The complete list is in [DESIGN.md §16](DESIGN.md#16-assumptions-collected).

---

## Repository layout

```
moslut/         the package
moslut/pdks/    the PDK profiles that ship, gf180mcu.toml and sky130.toml
examples/       runnable design examples
tests/          the test suite
docs/           characterising with ngspice and with Spectre, importing, the table format,
                the validation and the guide to the interface
DESIGN.md       the technical reference
environment/    optional: installing the open-source tools and PDKs
data/           tables, built locally and not tracked
```

---

## Documentation

[DESIGN.md](DESIGN.md) is the technical reference, which covers the
characterisation procedure, the numerical methods, the conventions the
data obeys, the equations of every circuit block, the rationale for the
search and corner strategies, the testing approach, and every assumption
in one place.

[docs/user-guide.md](docs/user-guide.md) is a guide to the browser
interface, which goes through its five tabs with a worked example for
each on the GF180MCU tables, and says what `moslut ui --demo` gives
when there is no PDK.

[docs/ngspice.md](docs/ngspice.md) describes how we build tables with
ngspice from an open PDK, which covers the profiles that ship, the
options of `moslut characterise`, checking a profile with
`moslut pdk probe` and writing a profile for another open PDK.

[docs/spectre.md](docs/spectre.md) describes how we build tables with
Spectre, for a PDK that has Spectre models, which covers the profile,
writing the deck, running it on a server, reading the results into a
table, the one-command path and the conventions the reader checks.

[docs/importing.md](docs/importing.md) describes the CSV importer,
`moslut import csv`.

[docs/validation.md](docs/validation.md) compares the tables with
ngspice, for single devices sized from the GF180MCU tables and for the
5T OTA of the example above, with the method, the errors we found and
where they come from, and `examples/validate_against_spice.py`
repeats it.

[docs/table-format.md](docs/table-format.md) describes the table
format for anyone who brings their own data, which covers the members a
table must have, its conventions, every quantity it can carry, the two
forms of capacitance, how to write a table with
`moslut.database.write()`, how to check it with `moslut info` and
`moslut check`, and what each feature needs.

[environment/](environment/README.md) is a separate, optional guide to
how the surrounding open-source flow (ngspice, Xschem, Magic, KLayout,
Netgen, and the GF180MCU and SKY130 PDKs) was built and configured on
the machine moslut was developed on, with the scripts that switch
between PDKs.

---

## Licence

moslut is licensed under Apache-2.0, as given in [LICENSE](LICENSE) and
[NOTICE](NOTICE).

moslut carries KaTeX in moslut/static/katex, which is under the MIT
licence given beside it, to typeset the equations of the browser
interface. The drawings in moslut/static/schematics are drawn by
tools/draw_schematics.py with schemdraw, which only that script needs.

moslut contains no PDK, and the tables we build with it are derived
from the PDK's device models, so they remain subject to the PDK's own
licence, which is Apache-2.0 for GF180MCU.

---

## References

1. F. Silveira, D. Flandre and P. G. A. Jespers, "A g<sub>m</sub>/I<sub>D</sub>
   based methodology for the design of CMOS analog circuits and its
   application to the synthesis of a silicon-on-insulator micropower
   OTA," *IEEE J. Solid-State Circuits*, vol. 31, no. 9, pp. 1314–1319,
   1996.
2. P. G. A. Jespers and B. Murmann, *Systematic Design of Analog CMOS
   Circuits Using Pre-Computed Lookup Tables*. Cambridge University
   Press, 2017.
3. M. J. M. Pelgrom, A. C. J. Duinmaijer and A. P. G. Welbers, "Matching
   properties of MOS transistors," *IEEE J. Solid-State Circuits*,
   vol. 24, no. 5, pp. 1433–1440, 1989.
4. GlobalFoundries, *GF180MCU Open PDK*, model file `sm141064.spice`.
