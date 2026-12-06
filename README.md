# MOS LUT

**Lookup-table-based g<sub>m</sub>/I<sub>D</sub> design for the GF180MCU 3.3 V CMOS devices.**

Disclaimer: Although the lookup table generation was mostly done by Ziad Elgendy, the rest of this utility has been made by ChatGPT+Claude and it's validity on actual designs hasn't been tested yet.

MOS LUT characterizes a transistor once with ngspice and stores the
result as a dense multidimensional table. Design then proceeds in the
g<sub>m</sub>/I<sub>D</sub> coordinate system — by inversion level and
channel length rather than by gate voltage — with the table supplying
every small-signal quantity the compact model knows. A Python library
(`moslut`) exposes device queries, an operating-point calculator,
circuit-block analysis, design-space search and process-corner
envelopes; a browser interface exposes the same functionality without
code.

The method follows Silveira, Flandre and Jespers [1] and the systematic
treatment in Jespers and Murmann [2]. The implementation is specific to
GF180MCU in its characterization decks and its process constants, and
general in everything else.

```python
from moslut import MOSLUT, DesignKit
from moslut.blocks import ota_5t

kit = DesignKit(
    nmos=MOSLUT.load("data/gf180_nfet_3v3_typical.npz"),
    pmos=MOSLUT.load("data/gf180_pfet_3v3_typical.npz"),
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
# (248.0, 11.69e6, 85.9)
```

---

## Contents

- [Overview](#overview)
- [Installation](#installation)
- [Characterization](#characterization)
- [The browser interface](#the-browser-interface)
- [Library](#library)
- [Accuracy and scope](#accuracy-and-scope)
- [Repository layout](#repository-layout)
- [Documentation](#documentation)
- [Licence](#licence)
- [References](#references)

---

## Overview

A transistor chosen by V<sub>GS</sub> is chosen before its trade-offs
are visible. Choosing by g<sub>m</sub>/I<sub>D</sub> makes the
trade-offs the input: transconductance efficiency against bandwidth,
intrinsic gain against headroom, area against matching. The sizing
procedure becomes

> select g<sub>m</sub>/I<sub>D</sub> → select L → read I<sub>D</sub>/W from the table → compute W

and a design question can be asked as it is naturally posed:

> Which operating point gives g<sub>m</sub>/I<sub>D</sub> = 15 V⁻¹ at
> L = 0.7 µm and V<sub>DS</sub> = 1.2 V, and how wide must the device
> be to carry 100 µA?

The databases cover both 3.3 V devices over channel length, body bias,
drain voltage and gate voltage: 34 quantities on a (74, 7, 33, 331)
grid — 74 lengths from 0.28 µm to 9.86 µm, seven body biases up to
1.2 V, and V<sub>DS</sub> and V<sub>GS</sub> up to 3.3 V in steps of
0.1 V and 10 mV. They include the intrinsic charge-based capacitance
matrix, the overlap and junction capacitances, the model's own
saturation voltage, and the effective device geometry. Circuit blocks
built on the tables report their assumptions alongside their results.

---

## Installation

Python 3.11 or later.

```bash
git clone https://github.com/ZumZuo/moslut.git
cd moslut

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The package depends on NumPy, SciPy and Matplotlib only. The test
suite constructs an analytic device model of its own and therefore
passes without any simulation data present; the tests that need the
real databases are skipped until those exist.

The install is editable (`-e`) so that the interface finds the
databases in the repository's `data/` directory. With a regular
install, tell it where they are: `moslut-ui --data path/to/data`.

---

## Characterization

The databases are not in the repository — one is about 550 MB — and
are built on your own machine from the PDK. That needs ngspice 42 or
later and an installed GF180MCU: the `gf180mcuD` tree that Open_PDKs or
ciel installs. [environment/](environment/README.md) describes both
installations.

```bash
export PDK_ROOT=/path/to/PDKs      # the directory that holds gf180mcuD/

scripts/run_corners.sh nfet typical
scripts/run_corners.sh pfet typical
```

Each command fills in a deck template from [decks/](decks/), runs it in
ngspice, and converts the result to
`data/gf180_<device>_3v3_typical.npz`. One corner of one device takes
about fifteen minutes to simulate and needs 2 GB for its RAW file,
which is deleted once it has been converted.

Without a corner name the script builds all five — `typical`, `ff`,
`ss`, `fs`, `sf` — which the Corners panel and `moslut.corners` then
use. Each corner of both devices occupies about 1.5 GB of memory once
loaded, so build the ones you will use.

The deck sweeps a single 2.8 µm device: a two-dimensional DC sweep in
V<sub>GS</sub> and V<sub>DS</sub>, nested inside loops over body bias
and a geometric ladder of channel lengths, with one binary RAW plot
appended per combination. The reasoning behind each saved quantity is
in [DESIGN.md §1](DESIGN.md#1-characterization).

A RAW file from the same test bench netlisted elsewhere — from an
Xschem schematic, say — is converted on its own:

```bash
python scripts/characterize_nfet.py --float32 --raw path/to/nfet.raw
python scripts/characterize_pfet.py --float32 --raw path/to/pfet.raw
```

A 2 GB binary sweep becomes a 550 MB database in about thirty seconds.
The converter cannot read the length ladder out of a RAW file, so a
sweep on a different grid needs the matching `--l-min`, `--l-max`,
`--l-multiplier`, `--vsb` and `--width`; it refuses a file whose plot
count or body biases disagree with them.

---

## The browser interface

```bash
moslut-ui
```

serves a local page at `http://127.0.0.1:8765/` with five panels:

| panel | function |
|---|---|
| Operating point | a calculator: give whatever is known (bias, g<sub>m</sub>/I<sub>D</sub>, V*, I<sub>D</sub>, W, C<sub>gg</sub>, g<sub>m</sub>/g<sub>ds</sub>, ...) and the gate, length and width are solved; NFET and PFET side by side |
| Circuit blocks | mirrors, common-source stages, followers, cascodes, two OTA topologies |
| Plots | any quantity against any other, overlaid or stacked charts |
| Matching | shortest channel length meeting a mismatch budget |
| Corners | worst-case envelope across process corners |

Each panel has its own instructions under "How to use this tab".
Results are typeset as symbols with subscripts, and every quantity is
labelled with the width it refers to.

`--data` names the directory holding the databases, `--port` the port,
`--vdd` the supply, and `--no-browser` keeps it from opening a window.
The first request loads the databases, which takes about ten seconds
and 1.5 GB of memory for one corner.

The server is built on the Python standard library. It binds to the
loopback interface only and answers only requests addressed to
`127.0.0.1` or `localhost`, so neither another machine nor a page on
another site can use it.

---

## Library

| module | role |
|---|---|
| `moslut.lut` | `MOSLUT`: the characterized device, queried by bias or by g<sub>m</sub>/I<sub>D</sub> |
| `moslut.design` | `DesignKit`; width scaling; diode-connected bias; mismatch and noise |
| `moslut.calculator` | the operating point from whatever facts are known |
| `moslut.blocks` | closed-form analysis of eight circuit topologies |
| `moslut.search` | constrained sweeps, optimization and Pareto fronts |
| `moslut.compare` | NFET against PFET at matched bias |
| `moslut.corners` | process-corner envelopes |
| `moslut.plotting` | the standard plot set |
| `moslut.characterize` | RAW sweep to database |
| `moslut.ngspice_raw` | reader for ngspice RAW files, binary or ASCII |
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
surrounding the request and interpolates the resulting operating points;
it never interpolates the g<sub>m</sub>/I<sub>D</sub> ratio directly.
Derived quantities are formed from interpolated primitives, so the
returned operating point satisfies its own algebra.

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

A device at a fixed drain and body bias has three unknowns — the gate,
the length and the width — and `calculate` takes any facts that pin
them: here an inversion level and a length fix the gate, and a gate
capacitance of 50 fF fixes the width. Give a current and a width
instead of a length and the length is solved.

### Design-space search

```python
from moslut.search import optimize

study = optimize(
    evaluate,
    variables={"gm_id_in": np.linspace(5, 25, 21), "L_in": kit.nmos.L},
    constraints={"GBW": (10e6, None), "Av": (200.0, None)},
    objective="W_in", sense="min",
)
```

The search is exhaustive over the grid. When no design is feasible the
error reports the pass count of each constraint individually.

### Corners

```python
from moslut.corners import CornerSet, worst_case, print_worst_case

corners = CornerSet.load("data", VDD=3.3)
print_worst_case(worst_case(lambda kit: ota_5t(kit, ...), corners))
```

### Examples

```
examples/basic.py             lookup and sizing
examples/ota_5t.py            sizing, constrained search, Pareto front
examples/current_mirror.py    systematic error and matching
examples/compare_devices.py   NFET against PFET
examples/standard_plots.py    the canonical g_m/I_D plot set
examples/plots.py             the plotting helpers one by one
```

The examples read the typical-corner databases from `data/`, so they
run once those are built ([Characterization](#characterization)).

---

## Accuracy and scope

Every block result carries a list of the approximations that applied to
it. The principal ones:

**Capacitance.** BSIM separates each terminal capacitance into an
intrinsic charge-model part and an overlap or junction part. The
intrinsic gate–drain term falls to ~10⁻¹⁹ F in saturation, so a table
holding only the intrinsic matrix cannot represent Miller
multiplication at all. Both parts are stored and combined; a
first-generation database without the overlap terms still loads, and
blocks built on it report their bandwidth figures as optimistic.

**Effective width.** Current density and every per-width quantity are
normalized by the effective width, which in this PDK is 20 nm narrower
than the drawn width for the NFET and 20 nm wider for the PFET. Sizing
returns both widths.

**Mismatch.** Threshold and current-factor coefficients are read from
the PDK's statistical model rather than estimated, together with its
effective mismatch area (L − 150 nm)(W + 100 nm). Mismatch describes
random device-to-device variation only; systematic process variation is
handled by corners.

**Body effect.** A differential pair's source sits at the tail voltage
above a grounded bulk, and the blocks apply that body bias by default.

**Not modelled.** Flicker noise, gate resistance, a bias-dependent noise
factor, temperature, and an AC-derived f<sub>T</sub>. Interpolation
error is not bounded. Junction capacitance follows the deck's
single-finger, unshared-diffusion layout.

The complete list is in [DESIGN.md §16](DESIGN.md#16-assumptions-collected).

---

## Repository layout

```
moslut/         the package
decks/          ngspice characterization decks, as templates
scripts/        simulate and convert; convert only
examples/       runnable design examples
tests/          the test suite
DESIGN.md       the technical reference
environment/    optional: installing the open-source tools and PDKs
data/, raw/     databases and RAW sweeps, built locally and not tracked
```

---

## Documentation

[**DESIGN.md**](DESIGN.md) is the technical reference: the
characterization procedure, the numerical methods, the conventions the
data obeys, the equations of every circuit block, the rationale for the
search and corner strategies, the testing approach, and every assumption
in one place.

[**environment/**](environment/README.md) is a separate, optional
guide: how the surrounding open-source flow — ngspice, Xschem, Magic,
KLayout, Netgen, and the GF180MCU and SKY130 PDKs — was built and
configured on the machine MOS LUT was developed on, with the scripts
that switch between PDKs.

---

## Licence

Apache-2.0; see [LICENSE](LICENSE) and [NOTICE](NOTICE).

MOS LUT contains no PDK. The databases you build with it are derived
from the PDK's device models and remain subject to the PDK's own
licence — Apache-2.0 for GF180MCU.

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
