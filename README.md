# MOS LUT

A gm/ID design toolkit for the **GF180MCU** 3.3 V MOS devices.

Characterize the transistors once with ngspice, then size and analyse
analog circuits in Python — or in a browser, without writing any code
at all. It is an open equivalent of the lookup-table design flow that
tools like Analog Designer's Toolbox provide.

The goal is not to replace SPICE. It is to make transistor-level
exploration fast and repeatable once the devices are characterized.

```python
from moslut import MOSLUT, DesignKit
from moslut.blocks import ota_5t

kit = DesignKit(
    nmos=MOSLUT.load("data/gf180_nfet_3v3_typical.npz"),
    pmos=MOSLUT.load("data/gf180_pfet_3v3_typical.npz"),
    VDD=3.3,
)

ota = ota_5t(
    kit, ID_tail=20e-6, CL=2e-12,
    gm_id_in=15.0,   L_in=1.0e-6,
    gm_id_load=10.0, L_load=1.0e-6,
    gm_id_tail=10.0, L_tail=2.0e-6,
    V_tail=0.30,
)

print(ota["Av"], ota["GBW"], ota["PM_est"])
# 247.5   11.69 MHz   85.9 deg
```

---

## Why gm/ID

Choosing a transistor by V_GS means committing to a bias before you
know what it buys you. Choosing by **gm/ID** — the inversion level —
puts the trade-off in front of you: current efficiency against speed,
gain against headroom, area against matching.

The workflow becomes

> pick gm/ID → pick L → read off I_D/W → get W

and the questions become answerable directly:

> What operating point gives gm/ID = 15 V⁻¹ at L = 0.7 µm and
> V_DS = 1.2 V, and how wide must the device be for 100 µA?

---

## The interface

```bash
moslut-ui
```

opens a local page with everything the library does: operating-point
lookup, device sizing, eight circuit topologies, plots, NFET/PFET
comparison, matching, and corner envelopes. Nothing is sent anywhere —
it binds to localhost and reads your local databases.

| tab | what it does |
|---|---|
| Operating point | every quantity at a bias, by gm/ID or by V_GS |
| Size a device | current + inversion level → W, g_m, r_o, capacitances |
| Circuit blocks | mirrors, common source, followers, cascodes, OTAs |
| Plots | the standard gm/ID plot set, plus design-space maps |
| NFET / PFET | matched-bias comparison |
| Matching | shortest length meeting a mismatch budget |
| Corners | worst-case envelope across process corners |

---

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The test suite synthesizes its own analytic device model, so it passes
with no simulation data present.

To regenerate the databases you also need **ngspice** and the
**GF180MCU** PDK.

---

## Characterizing the devices

Run the Xschem/ngspice sweep (see [DESIGN.md](DESIGN.md#1-characterization)
for the deck), then:

```bash
python scripts/characterize_nfet.py --float32
python scripts/characterize_pfet.py --float32
```

An 826 MB binary RAW file becomes a 220 MB database in about fifteen
seconds. For every process corner at once:

```bash
scripts/run_corners.sh nfet path/to/nfet_template.spice
```

The current databases hold **34 quantities** on a
`(30, 7, 33, 331)` grid — 30 geometric lengths from 0.280 to 2.609 µm,
7 body biases, 33 drain voltages, 331 gate voltages — including the
overlap and junction capacitances, `vdsat`, `qinv`, `isub`, and the
effective geometry.

---

## The library

```
MOSLUT        the characterized device
DesignKit     both devices, the supply, the process constants
blocks        circuit topologies
search        constrained sweeps, optimization, Pareto fronts
compare       NFET against PFET
corners       worst-case envelopes
plotting      the standard plot set
```

### Query a device

```python
nmos.lookup("gm", L=0.7e-6, VDS=1.2, VGS=0.85, VSB=0.2)

op = nmos.lookup_by_gmid(15, L=0.7e-6, VDS=1.2)
op["id_w"], op["gm_gds"], op["VGS"], op["ft_est"]

dev = nmos.size(ID=100e-6, gm_id=15, L=1e-6, VDS=1.2)
dev["W"], dev["W_eff"], dev["gm"], dev["ro"]
```

`lookup_by_gmid` solves for the gate voltage at each surrounding grid
corner and *then* interpolates the operating points — it never
interpolates the gm/ID ratio itself. Derived quantities are always
computed from interpolated primitives, so `gm_id × id == gm` holds for
everything it returns.

### Search the design space

```python
from moslut.search import optimize

study = optimize(
    evaluate,
    variables={"gm_id_in": np.linspace(5, 25, 21), "L_in": kit.nmos.L},
    constraints={"GBW": (10e6, None), "Av": (200.0, None)},
    objective="W_in", sense="min",
)
```

When nothing is feasible it tells you which constraint binds, with pass
counts per constraint.

### Check the corners

```python
from moslut.corners import CornerSet, worst_case, print_worst_case

corners = CornerSet.load("data", VDD=3.3)
print_worst_case(worst_case(lambda kit: ota_5t(kit, ...), corners))
```

---

## Examples

```bash
python examples/ota_5t.py          # size an OTA, then search the space
python examples/current_mirror.py  # accuracy and matching
python examples/compare_devices.py # NFET against PFET
python examples/standard_plots.py  # the canonical gm/ID plot set
python examples/basic.py           # lookup and sizing
```

---

## What the numbers are worth

The library is explicit about this. Every block result carries
`warnings` and `assumptions`, and `print_design()` prints them. Three
things are worth knowing up front:

- **Capacitance includes the overlap and junction terms.** BSIM's
  intrinsic C_gd collapses to ~10⁻¹⁹ F in saturation, so a database
  without the overlap term makes Miller multiplication vanish — on a
  gain-300 stage that understates input capacitance twentyfold. The
  current databases include it; older ones still load and say so.

- **Mismatch uses the PDK's own Pelgrom coefficients**, read out of the
  `fets_mm` section rather than estimated: A_VT = 5.05 mV·µm (NFET) and
  4.71 (PFET), with the PDK's effective area
  `(L − 150 nm)(W + 100 nm)` — which makes minimum-length devices match
  about 1.5× worse than the drawn area suggests.

- **Current density is per *effective* width.** The PDK gives the NFET
  `WINT = +10 nm` and the PFET `−10 nm`, so at a drawn 2.8 µm they are
  2.78 and 2.82 µm wide. Using drawn width for both is a 0.7 % error
  per device and 1.4 % in the complementary ratio.

Noise is thermal-only with a constant γ, there is no flicker noise, and
temperature is not a characterization axis. See
[DESIGN.md §16](DESIGN.md#16-assumptions-collected) for the complete
list.

---

## Documentation

[**DESIGN.md**](DESIGN.md) documents every technique and procedure in
detail — the characterization deck, the RAW reader, the interpolation
and gm/ID inversion, width and capacitance conventions, the mismatch
extraction, each circuit block's equations, why the search is a grid
and the corners are not an axis, the testing strategy, and every
assumption.

---

## Status

Working DC characterization and gm/ID flow for the GF180MCU 3.3 V NFET
and PFET, with body bias, the full capacitance matrix including overlap
and junction terms, PDK mismatch, eight circuit topologies,
design-space search, corner envelopes, and a browser interface.
119 tests, 97 of which need no simulation data.

Planned: AC-derived f_T, Monte Carlo validation of the mismatch model,
flicker noise and gate resistance, temperature as an axis, more
topologies (folded cascode, two-stage Miller), and lazy loading.
