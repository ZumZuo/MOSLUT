# GF180 MOS LUT

A Python-based lookup-table (LUT) toolkit for transistor characterization and gm/ID-oriented analog IC design using the **GF180MCU 3.3 V MOS devices** and ngspice.

The project takes transistor data generated from Xschem/ngspice, converts the simulation results into multidimensional LUTs, and provides a small Python API for querying and sizing NMOS and PMOS devices.

The goal is not to replace SPICE. The goal is to make transistor-level design exploration fast, repeatable, and convenient once the device characteristics have already been characterized.

---

## What this project does

The current characterization is built around the four-dimensional device space

\[
(L, V_{SB}, V_{DS}, V_{GS})
\]

where the LUT stores the transistor's small-signal and DC behavior across channel length, body bias, drain-source voltage, and gate-source voltage.

For both NFETs and PFETs, the Python interface exposes quantities such as:

- drain current \(I_D\)
- transconductance \(g_m\)
- output conductance \(g_{ds}\)
- body transconductance \(g_{mb}\)
- the MOS capacitance matrix
- terminal charges
- derived gm/ID quantities
- current density \(I_D/W\)
- intrinsic gain \(g_m/g_{ds}\)
- output resistance \(r_o\)
- \(V^* = 2I_D/g_m\)
- an estimated \(f_T\) from \(g_m/(2\pi C_{gg})\)

The LUT can then be queried either by terminal voltages or by **gm/ID**, which is particularly useful for analog IC design.

---

## Why gm/ID?

The project is intended primarily as a design-oriented transistor characterization tool. Rather than choosing a transistor solely from \(V_{GS}\), the designer can work in terms of inversion level through

\[
\frac{g_m}{I_D}.
\]

For example, instead of asking:

> What is the transistor's behavior at \(V_{GS}=0.86\,V\)?

you can ask:

> What operating point gives me \(g_m/I_D=15\,V^{-1}\) at \(L=0.7\,\mu m\) and \(V_{DS}=1.2\,V\)?

The library can then determine the corresponding gate voltage, current density, intrinsic gain, and other device parameters.

For sizing, the workflow becomes

\[
\text{choose } g_m/I_D
\rightarrow
\text{choose } L
\rightarrow
\text{obtain } I_D/W
\rightarrow
\text{calculate } W.
\]

This makes the LUT useful as a design-space exploration tool for analog circuits rather than just a collection of SPICE plots.

---

## Current characterization

The present databases characterize the GF180MCU 3.3 V NFET and PFET devices over:

- 30 channel lengths on a geometric grid, 0.280 µm to 2.609 µm at 1.08× per step (the deck's `L <= 2.8u` bound stops the ladder at 2.609 µm);
- \(V_{SB}\) from 0 to 1.2 V in 7 steps;
- \(V_{DS}\) from 0.1 to 3.3 V in 33 steps;
- \(V_{GS}\) from 0 to 3.3 V in 331 steps, in the simulation coordinate system;
- a characterization width of 2.8 µm.

Each database therefore holds 34 quantities on a \((30, 7, 33, 331)\) grid: the 26 intrinsic ones plus overlap capacitance (`cgdo`, `cgso`), junction capacitance (`capbd`, `capbs`), inversion charge (`qinv`), substrate current (`isub`), and the model's own `vdsat` and `vdseff`.

The Python-facing PFET representation uses positive magnitude conventions so that the same API can be used for both device types. In practice, the PFET voltage coordinates correspond to the appropriate source-referenced magnitudes such as \(V_{SG}\), \(V_{SD}\), and \(V_{BS}\).

The current DC LUTs are stored as compressed NumPy `.npz` files.

---

## Repository structure

```text
.
├── data/                            (gitignored, ~340 MB per file)
│   ├── gf180_nfet_3v3_typical.npz
│   └── gf180_pfet_3v3_typical.npz
│
├── examples/
│   ├── basic.py                     device lookup and sizing
│   ├── plots.py                     the plotting API
│   ├── standard_plots.py            the canonical gm/ID plot set
│   ├── ota_5t.py                    size an OTA, then search
│   ├── compare_devices.py           NFET versus PFET
│   └── current_mirror.py            mirror accuracy and matching
│
├── moslut/
│   ├── __init__.py
│   ├── lut.py                       MOSLUT: the device layer
│   ├── design.py                    DesignKit and device primitives
│   ├── blocks.py                    circuit-block analysis
│   ├── search.py                    sweeps, optimization, Pareto
│   ├── compare.py                   NFET versus PFET
│   ├── corners.py                   process-corner envelopes
│   ├── plotting.py
│   ├── characterize.py              RAW sweep -> .npz
│   └── ngspice_raw.py
│
├── raw/                             (gitignored, ~750 MB per file)
│   ├── nfet_all.raw                 binary ngspice RAW
│   └── pfet_all.raw
│
├── scripts/
│   ├── characterize_nfet.py         thin CLI over moslut.characterize
│   ├── characterize_pfet.py
│   └── run_corners.sh               simulate + build every corner
│
└── tests/
    ├── conftest.py                  synthetic analytic LUT fixture
    ├── test_lut.py
    ├── test_design_layer.py
    ├── test_extended.py             overlap, binary RAW, float32, corners
    └── test_real_luts.py            marked slow, skipped without data/
```

### `data/` and `raw/`

The processed LUT databases and the ngspice output they were built from. Both directories are gitignored: a float64 `.npz` is about 500 MB and the binary RAW files about 750 MB each. Building with `--float32` halves both the file and the memory it occupies once loaded, at about seven significant digits — far more than the compact model itself is worth.

### `moslut/`

The reusable Python package, in layers.

- `lut.py` — the `MOSLUT` class: the characterized device, queried by bias or by gm/ID.
- `design.py` — `DesignKit`, polarity handling, width scaling, the diode-connected bias solver, mismatch and noise.
- `blocks.py` — closed-form analysis of circuit topologies.
- `search.py` — constrained sweeps, optimization and Pareto fronts. Deliberately topology-agnostic.
- `compare.py` — NFET versus PFET.
- `corners.py` — `CornerSet` and `worst_case()`, for evaluating a design across process corners.
- `plotting.py` — matplotlib helpers for every layer.
- `characterize.py` — builds a LUT from an ngspice RAW sweep.
- `ngspice_raw.py` — streams ngspice RAW files, ASCII or binary, including files containing multiple appended plots.

### `scripts/`

Thin `argparse` wrappers over `moslut.characterize`. A single parameterized builder serves both devices; the scripts only supply default paths.

### `examples/`

Small scripts demonstrating how the library is intended to be used.

### `tests/`

Run with `pytest`. The suite builds a small analytic LUT on the fly, so it needs no simulation data; the tests that do use the real databases are marked `slow` and skip themselves when `data/` is empty.

---

## Installation

The project currently assumes a Linux environment with Python 3 and a virtual environment.

Create and activate the environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the package and its dependencies:

```bash
pip install -e ".[dev]"
```

That pulls in numpy, scipy and matplotlib, plus pytest for the test suite, and puts `moslut` on the path so the scripts and examples import it directly.

Check the install with:

```bash
pytest
```

The suite synthesizes its own analytic LUT, so it passes without any simulation data present.

You also need **ngspice** and the appropriate GF180MCU PDK/model files if you want to regenerate the characterization data. The existing `.npz` files can be used for Python-side exploration without rerunning SPICE.

---

## Quick start

From the repository root, activate the virtual environment and run:

```bash
python examples/basic.py
```

A typical Python workflow is:

```python
from moslut import MOSLUT

nmos = MOSLUT.load(
    "data/gf180_nfet_3v3_typical.npz"
)

pmos = MOSLUT.load(
    "data/gf180_pfet_3v3_typical.npz"
)
```

Both devices use the same interface.

---

# Using `MOSLUT`

The main class provides four important operations:

```text
get()
lookup()
lookup_by_gmid()
size()
```

They answer different questions.

---

## `get()` — access the complete LUT

`get()` returns an entire quantity over the full characterization grid.

For example:

```python
gm = nmos.get("gm")
gm_id = nmos.get("gm_id")
cgg = nmos.get("cgg")
```

The returned arrays use the canonical axis ordering

```text
(L, VSB, VDS, VGS)
```

For the current NFET characterization, for example, an array has the form:

```text
(nL, nVSB, nVDS, nVGS)
```

`get()` is primarily useful for analysis, custom plots, and inspecting the complete dataset.

---

## `lookup()` — query a specific bias point

Use `lookup()` when you know the transistor's bias point and want a particular device quantity.

Example:

```python
gm = nmos.lookup(
    "gm",
    L=0.7e-6,
    VSB=0.2,
    VDS=1.2,
    VGS=0.85,
)
```

This asks:

> What is \(g_m\) at this \(L,V_{SB},V_{DS},V_{GS}\)?

The requested point does not need to lie exactly on a characterized grid point. The LUT interpolates between nearby characterized points.

Derived quantities such as `gm_id`, `gm_gds`, `gds_id`, `ro`, and `vstar` are calculated from the interpolated primitive quantities rather than independently interpolating their precomputed ratios. This preserves the algebraic consistency of the returned operating point.

Examples:

```python
gm_id = nmos.lookup(
    "gm_id",
    L=0.7e-6,
    VSB=0.2,
    VDS=1.2,
    VGS=0.85,
)

ro = nmos.lookup(
    "ro",
    L=0.7e-6,
    VSB=0.2,
    VDS=1.2,
    VGS=0.85,
)
```

---

## `lookup_by_gmid()` — query by inversion level

This is the main gm/ID design interface.

Instead of specifying `VGS`, specify a target gm/ID:

```python
op = nmos.lookup_by_gmid(
    gm_id=15,
    L=0.7e-6,
    VSB=0.2,
    VDS=1.2,
)
```

The result is a dictionary containing the corresponding operating point and device quantities. Typical fields include:

```python
op["VGS"]
op["id_w"]
op["gm_id"]
op["gm_gds"]
op["gds_id"]
op["vstar"]
op["gmb_gm"]
op["cgg"]
op["cgg_w"]
op["ft_est"]
```

The key idea is that `lookup_by_gmid()` does not simply interpolate the gm/ID ratio itself and then guess the rest of the operating point.

At each surrounding LUT corner in `(L, VSB, VDS)`, it first solves for the `VGS` giving the requested gm/ID. Those constant-gm/ID operating points are then interpolated across the surrounding corners.

Conceptually:

\[
(L,V_{SB},V_{DS},g_m/I_D)
\rightarrow
\text{operating point}
\]

This is what makes the method suitable for gm/ID-based design.

---

## `size()` — turn a desired current into a transistor width

`size()` builds on `lookup_by_gmid()`.

For example:

```python
device = nmos.size(
    ID=200e-6,
    gm_id=15,
    L=0.7e-6,
    VSB=0.2,
    VDS=1.2,
)
```

This asks:

> What transistor width gives me 200 µA at gm/ID = 15 V⁻¹ with this channel length and bias?

The LUT first finds the operating point at the requested gm/ID and obtains the current density:

\[
\frac{I_D}{W}.
\]

It then computes


\[
W = \frac{I_D}{I_D/W}.
\]

The returned dictionary also contains the resulting small-signal quantities, including `gm`, `gds`, and `ro`.

For example:

```python
print(device["W"])
print(device["VGS"])
print(device["gm"])
print(device["ro"])
print(device["gm_gds"])
```

---

# A typical analog design workflow

A common use case is starting with a circuit-level requirement and moving toward a transistor size.

Suppose a transistor must carry

\[
I_D = 100\,\mu A
\]

and you decide to operate around

\[
g_m/I_D = 15\,V^{-1}.
\]

You choose a channel length and bias point:

```python
device = nmos.size(
    ID=100e-6,
    gm_id=15,
    L=1.0e-6,
    VDS=1.2,
    VSB=0.0,
)
```

You can then inspect:

```python
device["W"]
device["VGS"]
device["gm"]
device["ro"]
device["gm_gds"]
```

This allows you to evaluate the tradeoffs between current efficiency, intrinsic gain, headroom, and device size before committing to a transistor-level implementation.

For example, increasing `L` generally improves intrinsic gain but reduces current density, so the required width increases. Changing gm/ID moves the device between stronger and weaker inversion and changes the associated current density and speed.

---

# Plotting

The reusable plotting functions live in `moslut/plotting.py`.

The example script `examples/plots.py` produces standard gm/ID plots for both NFET and PFET devices.

The current set includes plots such as:

- \(g_m/g_{ds}\) vs. \(g_m/I_D\)
- \(I_D/W\) vs. \(g_m/I_D\)
- \(V_{GS}\) / \(V_{SG}\) vs. \(g_m/I_D\)
- \(g_{mb}/g_m\) vs. \(g_m/I_D\)
- \(C_{gg}/W\) vs. \(g_m/I_D\)
- estimated \(f_T\) vs. \(g_m/I_D\)
- device quantities vs. channel length
- body-bias dependence

Run:

```bash
python examples/plots.py
```

The plotting layer also handles display-unit conversions such as Hz → GHz, Ω → kΩ, F → fF, and A/m → µA/µm where appropriate. Internal LUT data remains stored in SI units.

---

# Capacitance data

The GF180 model exposes the intrinsic MOS charge/capacitance matrix, rather than only simple two-terminal capacitor values.

The LUT therefore preserves the individual matrix terms, for example:

```text
cgg  cgd  cgs  cgb
cdg  cdd  cds  cdb
csg  csd  css  csb
cbg  cbd  cbs  cbb
```

along with terminal charges:

```text
qg  qd  qs  qb
```

The signs of the off-diagonal matrix terms are intentionally preserved. They should not be blindly converted into positive lumped capacitors.

As a basic integrity check, the capacitance matrix rows are checked for charge-conservation consistency. The current datasets show residuals at the numerical-noise level.

The deck also records the **overlap** capacitances (`cgdo`, `cgso`) and the **junction** capacitances (`capbd`, `capbs`), which BSIM keeps separate from the intrinsic matrix. The physical terminal capacitance is the sum, and the LUT exposes it directly:

```python
cgd_total = nmos.get("cgd_tot")     # |cgd| + cgdo
cdb_total = nmos.get("cdb_tot")     # |cdb| + capbd
```

This is not a small correction. In saturation the intrinsic \(C_{gd}\) is about \(10^{-19}\) F while the overlap term is around \(4\times10^{-16}\) F — a factor of several thousand — so any Miller estimate built on the intrinsic term alone is essentially zero.

An estimated transition frequency is currently available as

\[
f_{T,est}=\frac{g_m}{2\pi C_{gg}}.
\]

This is kept as an estimate rather than being treated as a full AC-simulated transistor \(f_T\), and it uses the intrinsic \(C_{gg}\) only.

---

# Characterization flow

The characterization process is currently:

```text
Xschem schematic
      │
      ▼
ngspice simulation
      │
      ▼
ASCII RAW file
      │
      ▼
characterize_nfet.py / characterize_pfet.py
      │
      ▼
compressed .npz LUT
      │
      ▼
MOSLUT
      │
      ├── get()
      ├── lookup()
      ├── lookup_by_gmid()
      └── size()
```

The raw ngspice reader handles files containing multiple appended simulation plots, which is useful because the characterization sweeps channel length and body bias across repeated DC analyses.

The processed LUT uses a fixed axis convention:

```text
(L, VSB, VDS, VGS)
```

Keeping that axis order consistent is important because all interpolation and downstream design queries depend on it.

---

# Design philosophy

There are a few principles behind the current implementation.

### SPICE is the source of truth

The LUT is a compact representation of the compact-model behavior. It does not try to replace the underlying device model.

### Preserve primitive quantities

The LUT stores quantities that come directly from ngspice, then derives ratios such as gm/ID and gm/gds afterward. This avoids inconsistencies caused by independently interpolating nonlinear derived quantities.

### Keep the Python API device-agnostic

NFET and PFET use the same `MOSLUT` interface. Device-specific sign conventions are normalized during characterization so design scripts do not need separate code paths.

### Prefer honest interpolation over cosmetic smoothing

The LUT uses interpolation between actual characterization points. It does not artificially smooth curves just to make plots look better.

### Validate the data before trusting it

The characterization scripts check dimensions, axis consistency, plot counts, and capacitance-matrix integrity. This is intended to catch silent data corruption or incorrect sweep interpretation early.

---

# Design helpers

`MOSLUT` answers questions about a device. The layer above answers questions about a circuit.

## `DesignKit`

Blocks need both devices and the supply rail, so they take a kit rather than a bare LUT:

```python
from moslut import MOSLUT, DesignKit

kit = DesignKit(
    nmos=MOSLUT.load("data/gf180_nfet_3v3_typical.npz"),
    pmos=MOSLUT.load("data/gf180_pfet_3v3_typical.npz"),
    VDD=3.3,
)
```

The kit also carries the constants the LUT does not: Pelgrom mismatch coefficients, the thermal-noise excess factor, and gate–drain overlap capacitance per unit width.

`kit.rail(device)` returns the reference rail and a polarity sign, and every node voltage in `blocks.py` is computed as `V_ref + sign * magnitude`. Because both databases store positive magnitudes, that one helper is the only place polarity appears — which is why every block accepts `device="p"` with no separate code path.

## Width scaling — read this before using a `size()` result

`size()` scales only `ID`, `gm`, `gds` and `ro` to the sized width. The capacitance matrix, the charges, `gmb` and the lower-case `id` are **still at the characterization width**, reported as `W_char`. Reading them directly understates them by `W/W_char`, routinely a factor of 50.

Always go through the helpers:

```python
from moslut.design import cap, scale_to_width

device = kit.nmos.size(ID=100e-6, gm_id=15, L=1e-6, VDS=1.2)

cgg = scale_to_width(device, "cgg")   # F, at the sized width
cgs = cap(device, "cgs")              # F, positive lumped value
```

`cap()` exists because the off-diagonal matrix entries keep their true negative sign, while every circuit formula wants the magnitude. `scale_to_width()` refuses to rescale an already-scaled key.

## `diode_bias()` — the missing primitive

A diode connection ties drain to gate, so `VDS` is not a free input: it must equal the `VGS` the LUT reports at that bias. Current mirrors, diode loads and the 5T OTA all need that fixed point solved first.

```python
from moslut import diode_bias

v = diode_bias(kit.pmos, gm_id=10, L=1e-6)   # 0.9402 V
```

## Blocks

Each returns a plain dict of SI-unit metrics, plus `devices` (the full `size()` result per instance), `warnings` and `assumptions`.

| function | answers |
|---|---|
| `current_mirror` | how far off is the copied current, and how well does it match? |
| `diode_load` | what drop and what conductance does this load present? |
| `common_source` | gain, bandwidth, swing and noise, for a resistive, current-source or diode load |
| `source_follower` | how much gain does the body effect cost? |
| `differential_pair` | Gm, linear range and offset |
| `cascode_stage` | how much output resistance, at what headroom? |
| `ota_5t` | a complete OTA: gain, GBW, slew, phase margin, ICMR, swing, offset |
| `telescopic_ota` | the same, cascoded: more gain, less swing |

Gain is computed in LUT-native ratio form — `gm_id / (gds_id_1 + gds_id_2)` rather than `gm * Rout` — because that is the gm/ID methodology itself and the current cancels analytically. Both forms agree to nine digits.

```python
from moslut import print_design
from moslut.blocks import ota_5t

ota = ota_5t(
    kit,
    ID_tail=20e-6,
    CL=2e-12,
    gm_id_in=15.0,  L_in=1.0e-6,
    gm_id_load=10.0, L_load=1.0e-6,
    gm_id_tail=10.0, L_tail=2.0e-6,
    V_tail=0.30,
)

print_design(ota)
```

Two details the block gets right that hand calculations routinely drop: `current_mirror` does not re-size its output device (it shares `VGS` by construction, so its current is read at the *actual* output bias, which is what exposes the systematic error), and `cascode_stage` defaults the cascode's body bias to the input device's `VDS`, because the cascode's source *is* that drain.

## Search

`moslut.search` knows nothing about transistors: it takes any callable mapping a point to a result dict.

```python
from moslut.search import optimize

study = optimize(
    evaluate,
    variables={
        "gm_id_in": np.linspace(5.0, 25.0, 21),
        "L_in": kit.nmos.L,
        "ID_tail": np.array([10e-6, 20e-6, 40e-6]),
    },
    constraints={"GBW": (10e6, None), "Av": (200.0, None)},
    objective="W_in",
    sense="min",
)
```

The search is an exhaustive grid rather than a gradient optimizer, deliberately. `lookup_by_gmid()` is a root-find on piecewise-linear interpolants blended across grid corners, so every grid plane is a gradient discontinuity; the feasible region has hard walls that raise rather than degrade smoothly; `L` is genuinely discrete; and the table — the Pareto front, the contour map — is the product a designer actually wants, not a single point. 1575 full OTA evaluations take about two seconds.

When nothing is feasible, the error names which constraint binds:

```text
No feasible design in 1575 points: GBW>=1e+07 passes 800/1575,
Av>=200 passes 780/1575, ID_tail<=4e-05 passes 1575/1575, all together 0
```

`solve_for()` is the one place a solver beats a grid: one monotone coordinate, one scalar target.

## Comparing the two devices

At the same current and the same gm/ID, both devices have the same `gm` — that is forced by `gm = (gm/ID) * ID`. Everything else differs. Measured at gm/ID = 10, L = 1 µm, VDS = 1.2 V, the PFET needs **4.24×** the width and delivers **1.49×** the intrinsic gain at **0.20×** the fT.

```python
from moslut.compare import compare_at, complementary_width_ratio, matched_current
```

## What these numbers assume

Every block records its approximations in `result["assumptions"]`, and `print_design()` prints them. The ones that matter most:

- **Overlap and junction capacitance are now characterized.** BSIM splits each terminal capacitance into an intrinsic charge-model part and an overlap or junction part, and the deck records both. This matters more than it sounds: the intrinsic \(C_{gd}\) correctly collapses to about \(10^{-19}\) F in saturation, so using it alone makes Miller multiplication vanish. On a gain-300 common-source stage that understated the input capacitance by **more than twenty times**. `cap()` adds the partner term automatically. A first-generation database without these terms still loads, and any block built on it now says so in its warnings.
- **Mismatch uses the PDK's own coefficients** (see below), so `sigma_*` is a real number. It still covers random device-to-device spread only — global process variation is a corner sweep, not a mismatch calculation.
- **Single dominant pole**, and `PM_est` includes only the mirror pole — no RHP zero, no tail-node pole.
- \(V^\* = 2/(g_m/I_D)\) is the headroom metric, not the BSIM `vdsat`. It stays meaningful into weak inversion, where `vgsteff` collapses: measured at gm/ID = 20, \(V^\*\) is 0.100 V while `vov` is 0.027 V. Both are reported.
- **Thermal noise only**, with a constant \(\gamma\). Flicker noise needs `KF`/`AF`, which the LUT does not store.
- **Junction capacitance depends on the layout.** `capbd`/`capbs` follow from the deck's `ad`/`as`/`pd`/`ps`, which assume `nf=1` with unshared diffusions. A folded device roughly halves them, so `capbd/W` is not as layout-independent as `cgg/W` is.

---

# Mismatch

The GF180MCU PDK models mismatch in its `fets_mm` section by perturbing
each device's threshold and current factor:

```spice
.param var_vth='0.7071 * par_vth * 1e-6 / sqrt(par_leff * par_weff)'
.param mis_vth='agauss(0, var_vth, 1)'
m0 ... delvto='mis_vth*sw_stat_mismatch' mulu0='1-mis_k*sw_stat_mismatch'
```

That is Pelgrom's law with the coefficients written down, so they can be
read straight out of the PDK rather than estimated or extracted by Monte
Carlo:

| device | \(A_{VT}\) | \(A_\beta\) |
|---|---|---|
| `nfet_03v3` | 5.05 mV·µm | 0.496 %·µm |
| `pfet_03v3` | 4.71 mV·µm | 0.200 %·µm |

Two details are easy to get wrong and both are handled:

- **The area is not the drawn area.** The PDK uses
  \((L - 150\,\mathrm{nm})\cdot(W + 100\,\mathrm{nm})\). At the 280 nm
  minimum length that leaves only 130 nm of mismatch length, so a
  minimum-length device matches about **1.5× worse** than
  \(A/\sqrt{WL}\) would predict — exactly where a designer is most
  tempted to trust the simple formula.
- **The quoted coefficient is for a pair.** The `0.7071` is
  \(1/\sqrt2\); `sigma_vth()` returns the single-device value, and the
  blocks that compare two devices apply the \(\sqrt2\) themselves.

```python
from moslut.design import sigma_id_rel, choose_length_for_matching

sigma = sigma_id_rel(kit, device="n", gm_id=10, W=10e-6, L=1e-6)

best = choose_length_for_matching(
    kit, device="n", ID=20e-6, gm_id=10, VDS=1.2,
    sigma_id_rel_target=0.02,
)
```

Monte Carlo (`sw_stat_mismatch=1`) is still the way to *validate* these
numbers, but it is not needed to obtain them.

---

# Process corners

Corners are deliberately **not** a fifth interpolation axis. Every
section of `sm141064.spice` defines the same subckt name, so ngspice can
hold only one at a time and `.lib` is resolved before `.control` ever
runs — one netlist per corner is the only option. More to the point,
"thirty percent of the way to `ss`" is not a question anyone asks. The
question is whether the design still meets spec at every corner, which
is an envelope.

Generate them with:

```bash
scripts/run_corners.sh nfet path/to/nfet_template.spice
scripts/run_corners.sh pfet path/to/pfet_template.spice
```

The template is an ordinary xschem-generated netlist with two
placeholders, `@CORNER@` in the `.lib` line and `@OUT@` in the `write`
line. Available corners are `typical`, `ff`, `ss`, `fs`, `sf`.

Then evaluate a design across all of them:

```python
from moslut.corners import CornerSet, worst_case, print_worst_case

corners = CornerSet.load("data", VDD=3.3)

summary = worst_case(lambda kit: ota_5t(kit, ...), corners)

print_worst_case(summary, keys=["Av", "GBW", "PM_est"])
```

`worst_case()` reports each metric's min, max, nominal and spread along
with which corner produced each extreme. A corner in which the design
cannot even be biased is recorded in `summary["failures"]` rather than
aborting the run — that is itself a result, and usually a headroom
problem.

Corners multiply the database, so build them with `--float32`: five
corners of both devices is 2.9 GB rather than 5.8 GB, loaded.

---

# Validity masks

The raw grid reaches down to \(|I_D| \approx 10^{-20}\) A, which is numerical noise rather than device behavior. `MOSLUT.valid` is a boolean mask marking the points worth believing — a current-density floor plus a saturation criterion — and about 56 % of the GF180 3.3 V grid survives the defaults.

The mask is **opt-in everywhere**, so no existing script changes behavior:

```python
op = nmos.lookup_by_gmid(15, L=1e-6, VDS=1.2, use_valid=True)
```

At L = 1 µm and VDS = 1.2 V it narrows the reachable gm/ID from `0.32 … 27.90` to `1.32 … 26.60`: the triode criterion cuts the low end and the current floor the high end. Thresholds are adjustable via `set_valid_criteria()`, and a mask can be assigned directly.

`gmid_range(L=..., VDS=...)` reports the interval that can actually be solved at a design point, which is the honest way to bound a sweep.

---

# Current limitations / planned work

This repository is still an evolving design utility rather than a finished PDK-independent analog design framework.

The main areas for future development include:

- replacing the estimated `ft_est` with an automatically characterized AC-derived `fT`, and folding the overlap terms into it;
- **validating the mismatch model with Monte Carlo** (`sw_stat_mismatch=1`): the coefficients now come from the PDK, but nothing has yet checked that the resulting sigma matches a statistical run;
- **gate resistance and flicker noise**, neither of which the present deck records — `rgatemod`/`trnqsmod` are off and the LUT carries no `KF`/`AF`, so noise is thermal-only with a constant gamma;
- interpolation-accuracy studies to determine the appropriate LUT density, which is a prerequisite to putting error bars on any design-layer number;
- more capacitance-derived metrics and RF-oriented quantities;
- improved metadata/versioning for characterization conditions and model corners;
- process, voltage, temperature, and model-corner support;
- automated characterization directly from Python/ngspice, so the deck itself is generated rather than hand-maintained;
- more block topologies: folded cascode, two-stage Miller-compensated OTA, and switched-capacitor building blocks;
- lazy or memory-mapped loading: `--float32` halves the footprint, but every quantity is still materialized eagerly, which will matter once corners and temperature multiply together;
- temperature as a characterization axis. Unlike corners, temperature *can* be swept inside a single `.control` block, so it is cheaper to add than the corner sweep was.

---

# Reproducing the LUTs

To regenerate the databases, you need the GF180MCU PDK/model files and ngspice available in the environment. The existing Xschem characterization schematics and scripts can be used to produce the ASCII RAW data, after which the Python characterization scripts convert the data into `.npz` LUTs.

The current scripts assume a local PDK installation and therefore contain environment-specific model paths. Those paths should be updated for a different machine or repository layout.

---

# Status

The project currently has a working DC characterization and gm/ID lookup flow for both GF180 3.3 V NFETs and PFETs, including body-bias dependence and intrinsic MOS capacitance-matrix data.

The immediate purpose of this repository is experimentation and analog IC design support: characterize the devices once, then use the resulting LUTs to explore transistor operating points and sizing much more conveniently than repeatedly navigating raw SPICE plots.

---

## Author's note

This project started from hands-on Xschem/ngspice characterization of individual GF180 MOS devices and is being developed alongside analog IC design work. The emphasis is on keeping the connection between the underlying SPICE model and the designer-facing Python interface explicit, inspectable, and easy to extend.
