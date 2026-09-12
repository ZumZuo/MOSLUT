# MOS LUT

**Lookup-table-based g<sub>m</sub>/I<sub>D</sub> design for the GF180MCU 3.3 V CMOS devices.**

Disclaimer: Although the lookup table generation was mostly done by Ziad Elgendy, the rest of this utility has been made by ChatGPT+Claude and it's validity on actual designs hasn't been tested yet.

MOS LUT characterizes a transistor once with ngspice and stores the
result as a dense multidimensional table. Design then proceeds in the
g<sub>m</sub>/I<sub>D</sub> coordinate system — by inversion level and
channel length rather than by gate voltage — with the table supplying
every small-signal quantity the compact model knows. A Python library
exposes device queries, circuit-block analysis, design-space search and
process-corner envelopes; a browser interface exposes the same
functionality without code.

The method follows Silveira, Flandre and Jespers [1] and the systematic
treatment in Jespers and Murmann [2]. The implementation is specific to
GF180MCU in its characterization deck and its process constants, and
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
# (247.5, 11.69e6, 85.9)
```

---

## Contents

- [Overview](#overview)
- [Installation](#installation)
- [The browser interface](#the-browser-interface)
- [Characterization](#characterization)
- [Library](#library)
- [Accuracy and scope](#accuracy-and-scope)
- [Documentation](#documentation)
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
drain voltage and gate voltage — 34 quantities on a (30, 7, 33, 331)
grid — including the intrinsic charge-based capacitance matrix, the
overlap and junction capacitances, the model's own saturation voltage,
and the effective device geometry. Circuit blocks built on the tables
report their assumptions alongside their results.

---

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The package depends on NumPy, SciPy and Matplotlib only. The test
suite constructs an analytic device model of its own and therefore
passes without any simulation data present.

Regenerating the databases requires ngspice and the GF180MCU PDK.

---

## The browser interface

```bash
moslut-ui
```

serves a local page at `http://127.0.0.1:8765/` with seven panels:

| panel | function |
|---|---|
| Operating point | every quantity at a bias, specified by g<sub>m</sub>/I<sub>D</sub> or by V<sub>GS</sub> |
| Size a device | current and inversion level → width, transconductance, output resistance, capacitances |
| Circuit blocks | mirrors, common-source stages, followers, cascodes, two OTA topologies |
| Plots | the standard g<sub>m</sub>/I<sub>D</sub> plot set and design-space maps |
| NFET / PFET | comparison at matched bias |
| Matching | shortest channel length meeting a mismatch budget |
| Corners | worst-case envelope across process corners |

The server is built on the Python standard library, binds to the
loopback interface only, and reads the local databases. Results are
typeset as symbols with subscripts, and every quantity is labelled with
the width it refers to.

---

## Characterization

The device is swept in ngspice under Xschem control: a two-dimensional
DC sweep in V<sub>GS</sub> and V<sub>DS</sub>, nested inside loops over
body bias and a geometric ladder of channel lengths, with one binary
RAW plot appended per combination. The deck and the reasoning behind
each saved quantity are given in [DESIGN.md §1](DESIGN.md#1-characterization).

The RAW output is converted with

```bash
python scripts/characterize_nfet.py --float32
python scripts/characterize_pfet.py --float32
```

A binary sweep of roughly 800 MB becomes a 220 MB database in about fifteen
seconds. All five process corners of a device are simulated and
converted with a single command:

```bash
scripts/run_corners.sh nfet path/to/nfet_template.spice
```

---

## Library

| module | role |
|---|---|
| `moslut.lut` | `MOSLUT`: the characterized device, queried by bias or by g<sub>m</sub>/I<sub>D</sub> |
| `moslut.design` | `DesignKit`; width scaling; diode-connected bias; mismatch and noise |
| `moslut.blocks` | closed-form analysis of eight circuit topologies |
| `moslut.search` | constrained sweeps, optimization and Pareto fronts |
| `moslut.compare` | NFET against PFET at matched bias |
| `moslut.corners` | process-corner envelopes |
| `moslut.plotting` | the standard plot set |
| `moslut.characterize` | RAW sweep to database |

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
examples/ota_5t.py            sizing, constrained search, Pareto front
examples/current_mirror.py    systematic error and matching
examples/compare_devices.py   NFET against PFET
examples/standard_plots.py    the canonical g_m/I_D plot set
examples/basic.py             lookup and sizing
```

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
normalized by the effective width, which the PDK offsets from the drawn
width by +20 nm for the NFET and −20 nm for the PFET. Sizing returns
both widths.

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

## Documentation

[**DESIGN.md**](DESIGN.md) is the technical reference: the
characterization procedure, the numerical methods, the conventions the
data obeys, the equations of every circuit block, the rationale for the
search and corner strategies, the testing approach, and every assumption
in one place.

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
