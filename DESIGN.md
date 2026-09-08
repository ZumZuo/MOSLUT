# Design notes

Everything this utility does, and why it does it that way.

The [README](README.md) is the short tour. This document is the
reference: the characterization procedure, the numerical methods, the
conventions the data obeys, the circuit equations, and — throughout —
the assumptions that are baked in and the places where a number is an
estimate rather than a measurement.

**Contents**

1. [Characterization](#1-characterization)
2. [Reading the RAW file](#2-reading-the-raw-file)
3. [Building the database](#3-building-the-database)
4. [Conventions the data obeys](#4-conventions-the-data-obeys)
5. [Width: drawn and effective](#5-width-drawn-and-effective)
6. [Capacitance](#6-capacitance)
7. [The device layer](#7-the-device-layer)
8. [Inverting gm/ID](#8-inverting-gmid)
9. [Validity masks](#9-validity-masks)
10. [Mismatch](#10-mismatch)
11. [Noise](#11-noise)
12. [Circuit blocks](#12-circuit-blocks)
13. [Design-space search](#13-design-space-search)
14. [Process corners](#14-process-corners)
15. [Testing](#15-testing)
16. [Assumptions, collected](#16-assumptions-collected)

---

## 1. Characterization

### The device under test

A single transistor, biased by three independent sources, with the body
tied to its own supply so body effect can be swept:

```spice
XM1 D G 0 B nfet_03v3 L=L_val W=W_val nf=1
+ ad='int((nf+1)/2) * W/nf * 0.18u'  as='int((nf+2)/2) * W/nf * 0.18u'
+ pd='2*int((nf+1)/2) * (W/nf + 0.18u)'
+ ps='2*int((nf+2)/2) * (W/nf + 0.18u)'
+ nrd='0.18u / W' nrs='0.18u / W' sa=0 sb=0 sd=0
VGS G 0 0
VSB 0 B bulk
VDS D 0 3.3
```

The diffusion geometry (`ad`, `as`, `pd`, `ps`) is not decoration. The
junction capacitances the model reports follow directly from it, so it
encodes a layout assumption: `nf = 1`, unshared diffusions. A folded
device with shared diffusions has roughly half the drain-junction area,
and its `capbd` would be correspondingly smaller. This is the one place
where the database is layout-specific rather than purely a device
property.

### The sweep

Two nested loops around a two-dimensional DC sweep, giving four
dimensions in total:

```spice
while vsb_val le vsb_stop          ; outer: body bias
    while L le L_stop              ; inner: channel length
        alterparam bulk = $&vsb_val
        alterparam L_val = $&L
        reset
        save all + <instance parameters>
        dc vgs 0 3.3 0.01  vds 0.1 3.3 0.1
        set filetype=binary
        write nfet_all.raw
        set appendwrite
        let L = L * L_mul
    end
    let vsb_val = vsb_val + vsb_step
end
```

Two details matter downstream:

- **`alterparam` needs `reset`.** Changing a `.param` does not
  re-evaluate the instance line on its own; `reset` rebuilds the
  circuit so the new `L` actually reaches the device.
- **The loop order is the storage order.** VSB outer, L inner, so plot
  index `i` maps to `(vsb, l) = divmod(i, n_L)`. The builder relies on
  this and checks it: every plot's body-bias vector must match the VSB
  the index implies, or the import aborts naming the plot.

The length ladder is **geometric**, not linear. Short-channel behaviour
changes fast per unit length and slowly once the device is long, so a
constant ratio spends grid points where the curvature is. At 1.08× from
280 nm with a 2.8 µm bound this gives 30 lengths, the last at 2.609 µm.

### What is saved, and why

45 vectors per plot. Beyond the obvious DC and small-signal set:

| saved | why it is worth a column |
|---|---|
| `cgg … cbb` (16) | the full charge-based matrix, so terminal capacitance is available for any configuration rather than just a lumped C |
| `qg qd qs qb` | terminal charges; also the charge-conservation check |
| `cgdo cgso` | gate overlap. **Not** part of the intrinsic matrix, and dominant in saturation — see §6 |
| `capbd capbs` | drain and source junction capacitance |
| `vth vgsteff` | threshold and effective overdrive |
| `vdsat vdseff` | the model's own saturation voltage, so headroom need not be estimated from V* |
| `qinv` | inversion charge, for transit-time work |
| `isub` | impact-ionization substrate current; negligible at low VDS, but it degrades cascode output resistance at high VDS |
| `weff leff nf` | effective geometry — see §5 |
| `cgbo` | gate-bulk overlap, which scales with **length**, not width |

Deliberately not saved: `igidl`, `igisl`, `igs`, `igd`, `igb`, `igcs`,
`igcd` are identically zero on this thick-oxide 3.3 V device. `gcrg`,
`qdef` and `gtau` are zero because `rgatemod` and `trnqsmod` are off;
capturing them would need a different deck, not just a longer `save`
list.

### Binary, not ASCII

`set filetype=binary` is worth taking. The same sweep is roughly half
the bytes, and the reader does no text decoding: 45 vectors × 10 923
points × 210 plots is 826 MB of binary that parses in about a tenth of
a second, against minutes for the ASCII equivalent.

---

## 2. Reading the RAW file

`moslut/ngspice_raw.py`.

An ngspice RAW file is a sequence of self-describing plots. Each has an
ASCII header — `Title`, `Plotname`, `Flags`, `No. Variables`,
`No. Points`, a `Variables:` block — terminated by either `Values:`
(ASCII data) or `Binary:` (raw float64). Appended plots simply
concatenate.

The reader:

- **detects the format per plot** from that terminator, so a legacy
  ASCII file and a new binary one both work with no flag;
- **streams**. `iter_raw_plots()` is a generator that reads one header,
  reads exactly `n_points × n_variables × 8` bytes, yields, and moves
  on. Peak memory is one plot, about 3.9 MB, regardless of file size.
  The earlier implementation called `readlines()` on the whole file,
  which for a gigabyte of ASCII meant tens of millions of Python string
  objects;
- **is point-major**. Binary data is written variable-fastest, so the
  block reshapes to `(n_points, n_variables)` and each column is copied
  out as a contiguous vector;
- **fails loudly on truncation.** A short read reports how many bytes
  were expected against how many arrived rather than silently yielding
  a short array.

`read_raw()` materializes everything into a list for convenience;
`read_ascii_raw()` remains as an alias because that was the original
name.

---

## 3. Building the database

`moslut/characterize.py`. One parameterized builder serves both device
types.

### Recovering the axes

The PFET deck is the mirror of the NFET one: the source sits at the top
rail and the gate and drain are driven below it, so its node voltages
are negative. A single sign, `-1` for a PFET, applied when recovering
the axes, is the entire difference between the two:

```python
VGS = np.unique(sign * first["v(g)"])
VDS = np.unique(sign * first["v(d)"])
expected_vb = -sign * VSB[vsb_idx]
```

Everything after that point is identical, which is why both databases
end up storing positive magnitudes and one API serves both.

### Validation

The build refuses to produce a plausible-looking but wrong database:

- every plot's body bias must equal the VSB its index implies;
- every plot's VGS and VDS grids must match the first plot's;
- the point count must equal `n_VDS × n_VGS`;
- the plot count must equal `n_L × n_VSB` — and when it does not, the
  error works out how many lengths the file implies, because the usual
  cause is a deck whose `L_mul` no longer matches the builder's;
- geometry claimed to be bias-independent must actually be constant
  across the sweep, and per-length geometry must agree between body
  biases;
- every capacitance-matrix row must sum to zero.

That last check is calibrated to the storage precision. Float32 cannot
cancel four terms better than its own epsilon (≈1.2 × 10⁻⁷ relative),
so a fixed float64 threshold would flag every row of a float32
database. The tolerance is `10⁴ × eps` of the stored dtype, and a row
is only reported when it fails both a relative and an absolute test —
residuals of 10⁻²¹ F are round-off, not corruption.

### Storage layout

A `.npz` holding:

- **metadata**: `device_type`, `technology`, `model`, `corner`
- **axes**: `L`, `VSB`, `VDS`, `VGS`, always float64
- **34 quantities** on the `(L, VSB, VDS, VGS)` grid
- **geometry**: `W`, `W_EFF`, `NF` as scalars; `L_EFF` and `CGBO`
  as 1-D arrays along the L axis

Geometry is stored by its actual dimensionality rather than broadcast
to 4-D. `weff` and `nf` do not vary at all; `leff` and `cgbo` vary only
with length. Storing those four as full arrays would cost about 60 MB
to represent 62 distinct numbers. Geometry also stays float64
regardless of the storage dtype, because a length rounded to float32
no longer compares equal to the axis it came from.

### Precision

`--float32` halves the file and, because `MOSLUT` preserves the stored
dtype rather than upcasting, halves the resident memory too: 514 MB
becomes 220 MB per device. The worst relative deviation against a
float64 build is 6 × 10⁻⁸, and `lookup_by_gmid` agrees to six
significant figures. Float32 carries roughly seven digits; a compact
model is worth three or four. The precision is free, and it is what
makes a five-corner set practical — 2.9 GB resident instead of 5.8.

---

## 4. Conventions the data obeys

**Axis order is always `(L, VSB, VDS, VGS)`.** Every stored array, every
interpolator, every index. Nothing in the library reorders it.

**Everything is SI internally.** Metres, volts, amps, siemens, farads,
coulombs. Unit conversion happens only at the display edge — in
`plotting.py` for axis labels and in `ui.py` for tables.

**Both devices store positive magnitudes.** For the PFET the axes are
source-referenced magnitudes: `VGS` means \|V_SG\|, `VDS` means
\|V_SD\|, `VSB` means \|V_BS\|. `ID`, `GM`, `GDS`, `GMB`, `VTH` and
`VOV` are all non-negative for both device types, which is what lets a
single code path size an NMOS and a PMOS.

Polarity re-enters exactly once, in `DesignKit.rail()`:

```python
rail("n") -> (VSS, +1.0)
rail("p") -> (VDD, -1.0)
```

Every node voltage in `blocks.py` is `V_ref + sign × magnitude`. That
is the only place device polarity appears in the whole design layer,
and it is why every block accepts `device="p"` with no separate branch.

**Off-diagonal capacitances keep their true sign.** The stored `cgs` is
negative, as the model reports it, because the matrix rows must sum to
zero. Circuit formulas want magnitudes, so `design.cap()` does the
conversion; the raw arrays are not silently rectified.

---

## 5. Width: drawn and effective

The width in the netlist is not the width the physics uses. BSIM
computes an effective width

```
W_eff = W_drawn - 2 × nf × WINT
```

and this technology gives, from the model cards:

| device | `WINT` | drawn 2.8 µm becomes |
|---|---|---|
| `nfet_03v3` | +10 nm | **2.78 µm** |
| `pfet_03v3` | −10 nm | **2.82 µm** |

The signs are opposite. The NFET is effectively narrower than drawn and
the PFET is effectively wider.

This has three consequences the library now handles explicitly.

**Current density is per effective width.** `id_w`, `gm_w`, `gds_w` and
`cgg_w` all divide by `W_eff`. Using the drawn width is a systematic
0.72 % error on the NFET, in the opposite direction on the PFET.

**Sizing solves for the effective width and reports both.**

```python
W_eff = ID / id_w          # physics
W     = W_eff + dW         # what you draw
```

`size()` returns `W_eff` and `W`, plus `W_char` and `W_char_eff` so
`scale_to_width()` can form the right ratio. The offset is additive and
bias-independent: 20 nm here, `2 × nf × WINT` in general.

**Ratios must be applied to effective width.** A 1:2 mirror built by
doubling the *drawn* width does not copy exactly twice the current,
because the offset does not double with it. `current_mirror()` scales
`W_eff` and adds the offset once, and reports `W_in_eff`/`W_out_eff`
alongside the drawn widths. This is also the physical reason mirrors
are built from identical unit devices in parallel: `m` copies give
exactly `m × W_eff` with no offset error at all.

The complementary width ratio is where the opposite signs show up
plainly. At gm/ID = 10, L = 1 µm, VDS = 1.2 V the PFET must be **4.298×**
wider than the NFET. Normalizing both by drawn width instead gives
4.236 — a 1.4 % error that comes entirely from assuming the two devices
share an offset they do not.

`L_eff` is stored the same way. On this bin it equals the drawn length
to round-off (the residual is about 5 femtometres, from ngspice and the
repeated-multiply ladder disagreeing in the last bits), but it is
recorded rather than assumed.

`cgbo` is the exception that proves the rule: it is `CGBO × L_eff`, so
it scales with **length**, not width. `scale_to_width()` refuses it by
name rather than silently returning a wrong number.

---

## 6. Capacitance

### Two halves, stored separately

BSIM splits each terminal capacitance into an intrinsic charge-model
part and an overlap or junction part. The intrinsic part is what the
`cgg…cbb` matrix holds. The overlap and junction parts are separate
instance quantities.

That split is not a detail. In saturation the channel pinches off from
the drain and the **intrinsic** C_gd collapses toward zero — measured,
about 1.7 × 10⁻¹⁹ F — while the overlap term stays at roughly
4.3 × 10⁻¹⁶ F. The physical gate-drain capacitance in saturation is
almost entirely overlap:

```
C_gd,total = |cgd| + cgdo        C_db,total = |cdb| + capbd
C_gs,total = |cgs| + cgso        C_sb,total = |csb| + capbs
```

Exposed as `cgd_tot`, `cgs_tot`, `cdb_tot`, `csb_tot`, and applied
automatically by `design.cap()`.

### Why it matters

Miller multiplication is proportional to C_gd. Using the intrinsic term
alone makes it vanish. On a common-source stage with a gain of 300:

```
C_in, intrinsic only      86 fF
C_in, with overlap      1784 fF        ~20x
```

Output-side loading matters less when an explicit C_L dominates — the
5 T OTA with a 2 pF load moves about 1.5 % — but for a self-loaded node,
a mirror pole, or any cascaded stage, it is the whole answer.

A database without these terms still loads. Any block built on one
carries a warning saying its bandwidth numbers are optimistic, and
`kit.cgdo_*` remains available as a manual stand-in.

### The layout caveat

`capbd` and `capbs` follow from the deck's `ad`/`as`, which assume
`nf = 1` with unshared diffusions. `capbd/W` is therefore not as
layout-independent as `cgg/W` is. A folded device roughly halves it.

---

## 7. The device layer

`MOSLUT` in `moslut/lut.py`.

### Three kinds of quantity

- **Primitives** come straight from the simulator and are interpolated
  directly. 26 always present, 8 more in an extended database.
- **Derived** quantities are ratios and normalizations — `gm_id`,
  `gm_gds`, `gds_id`, `id_w`, `gm_w`, `gds_w`, `ro`, `vstar`, `cgg_w`,
  `ft_est`, `gmb_gm`.
- **Totals** are the four physical capacitances of §6, offered only
  when both halves are present.

### Derive after interpolating, never before

`lookup()` interpolates primitives with a `RegularGridInterpolator` and
then forms the derived quantity from the interpolated primitives:

```python
gm_id = lookup("gm") / lookup("id")      # yes
gm_id = interpolate(GM / ID)             # no
```

The distinction matters because these ratios are strongly nonlinear.
Interpolating a precomputed `gm/ID` array between grid points returns a
number that is not the ratio of anything — the returned operating point
would not satisfy its own algebra. Deriving afterwards guarantees that
`gm_id × id == gm` for every value the library hands back, which is
what makes it safe to build circuit equations on top.

`get()` returns whole arrays and does cache the derived array, but that
is for plotting and bulk analysis, not for the query path.

---

## 8. Inverting gm/ID

The central operation, and the reason the utility exists: given a
target inversion level rather than a gate voltage, find the operating
point.

### Solve at corners, then interpolate

The naive approach interpolates the `gm/ID` array to the requested
`(L, VSB, VDS)` and then searches that curve. This library does the
opposite, and the order is the point:

1. bracket the request on the `L`, `VSB` and `VDS` axes, giving up to
   eight exact grid corners with interpolation weights;
2. at **each** corner, solve `gm/ID(VGS) = target` along VGS alone;
3. weight-average the resulting operating points.

Step 2 is a one-dimensional root find on real characterized data. The
curve is scanned for a sign change in `gm/ID − target` and refined with
`brentq` on `np.interp` of the sampled `ID` and `GM`. Where numerical
noise produces several crossings the **highest-VGS** one is taken;
gm/ID decreases monotonically with VGS, so the low-VGS crossings are
the subthreshold tail rather than a real operating point.

Every primitive is then evaluated at the solved VGS, so the returned
capacitances and charges belong to the same constant-gm/ID point as the
returned transconductance rather than being interpolated separately.

The contract of step 3 is exact and testable: halfway between two grid
lengths, every accumulated quantity is the arithmetic mean of the two
corner solutions.

### When it cannot be solved

If any bracketing corner cannot reach the target, the whole request
fails. Dropping the failing corner and renormalizing would be worse
than useless — it would silently return a neighbouring corner's answer
with nothing to indicate it. The error instead names the offending
corner in physical units, says which of the up-to-eight it was, and
quotes the range reachable at **every** corner:

```
gm/ID=30 1/V cannot be solved for L=0.6500 um, VSB=0.000 V, VDS=1.200 V:
it failed at corner 1 of 2 (L=0.6002 um, ...). gm/ID reachable at every
bracketing corner is 0.3157 to 27.9 1/V.
```

`gmid_range()` returns that intersection directly, so a sweep can be
clipped rather than driven by exceptions.

### Caching

Corner solutions are memoized on `(gm_id, l, vsb, vds, use_valid)`. A
design sweep re-requests the same fixed load and tail devices thousands
of times; caching collapses those to one solve each and takes a
1575-point OTA sweep from 13.1 s to about 2 s.

---

## 9. Validity masks

The raw grid extends to `|ID| ≈ 10⁻²⁰ A`, which is numerical noise
rather than device behaviour, and into triode where `gds` is
meaningless for small-signal design.

`MOSLUT.valid` marks the points worth believing:

```
id_w > 1 nA/um
AND VDS > max(vov, 0.05 V) + margin
AND gm finite and positive
```

About **56 %** of the GF180 3.3 V grid survives. The thresholds are
adjustable through `set_valid_criteria()` and a mask can be assigned
directly.

The mask is **opt-in everywhere**. Every function that can honour it
takes `use_valid=False`, so nothing changes behaviour by default. At
L = 1 µm, VDS = 1.2 V it narrows the reachable gm/ID from
`0.32 … 27.90` to `1.31 … 26.60` — the triode criterion cuts the low
end, the current floor the high end.

---

## 10. Mismatch

### Read, not estimated

The PDK models mismatch in the `fets_mm` section of `sm141064.spice` by
perturbing each device's threshold and current factor:

```spice
.param par_leff='l-par_l'
.param par_weff='par*(w-par_w)'
.param var_vth='0.7071*par_vth*1e-06/sqrt(par_leff*par_weff)'
.param mis_vth='agauss(0,var_vth,1)'
m0 ... delvto='mis_vth*sw_stat_mismatch' mulu0='1-mis_k*sw_stat_mismatch'
```

That is Pelgrom's law with the coefficients written down, so they can
be read out rather than guessed at or extracted by Monte Carlo:

| device | `par_vth` | `par_k` | A_VT | A_β |
|---|---|---|---|---|
| `nfet_03v3` | 0.007148 | 0.007008 | **5.05 mV·µm** | **0.496 %·µm** |
| `pfet_03v3` | 0.006660 | 0.002833 | **4.71 mV·µm** | **0.200 %·µm** |

### Two traps

**The area is not the drawn area.** The PDK subtracts 150 nm from the
length and adds 100 nm to the width:

```
mismatch_area = (L - 150 nm) × m × (W + 100 nm)
```

At the 280 nm minimum length only 130 nm of mismatch length remains, so
a minimum-length device matches about **1.5× worse** than
`A/sqrt(WL)` predicts — precisely where the simple formula is most
tempting.

**The quoted coefficient is for a pair.** The `0.7071` is `1/√2`.
`sigma_vth()` returns the single-device value; `current_mirror()` and
`differential_pair()` apply the `√2` themselves, landing back on the
PDK's pair figure.

### Using it

```python
sigma_id_rel = sqrt((gm_id × sigma_VT)² + sigma_beta²)
```

The `gm_id` factor on the threshold term is why weak inversion is poor
for current mirrors: the same threshold spread converts into
proportionally more current error the higher gm/ID goes.

`choose_length_for_matching()` sweeps the characterized lengths at
fixed current and gm/ID — which makes W fall out of the LUT, so gate
area becomes a function of L alone — and returns the shortest length
meeting a target, with the whole trade table alongside.

### What this does not cover

Random device-to-device variation only. Global process variation is a
corner sweep (§14), a different mechanism entirely. Monte Carlo with
`sw_stat_mismatch=1` remains the way to *validate* these numbers; it is
not needed to obtain them.

---

## 11. Noise

Thermal noise only:

```
v_n,in² = 4kTγ / gm      [V²/Hz]
```

with γ a constant from the kit. This is the weakest part of the
library and it is worth being explicit about why:

- the LUT carries no noise data at all, so γ cannot vary with bias or
  length as it really does;
- flicker noise needs `KF`/`AF`, which are not stored — and at low
  frequencies flicker usually dominates, so an input-referred noise
  figure from this library is a high-frequency asymptote, not a
  spot noise at 1 kHz;
- gate resistance noise needs `rgatemod=1` and a `ngcon`/`xgw` layout
  description, which the present deck does not provide.

`kit.T` scales `4kT` and nothing else. It does not re-bias the device;
the databases are characterized at the ngspice default temperature.

---

## 12. Circuit blocks

`moslut/blocks.py`. Every function takes a `DesignKit`, sizes its
devices through `size()`, and returns a plain dict: `topology`,
`devices` (the full sizing per instance, never flattened, so
`result["gm"]` is unambiguous), `warnings`, `assumptions`, and scalar
metrics in SI units.

### Ratio form

Gain is written in LUT-native ratios rather than absolute quantities:

```
common source, current-source load:
    Av = -gm_id₁ / (gds_id₁ + gds_id₂)

rather than
    Av = -gm₁ × (ro₁ ∥ ro₂)
```

The two are the same algebra with the branch current cancelled
analytically, and they agree to nine significant figures — the library
asserts this in its tests. The ratio form is the gm/ID methodology
itself: it says the gain depends on inversion level and length, not on
how much current you happen to run.

### Diode-connected bias

A diode connection ties drain to gate, so VDS is not a free input — it
must equal the VGS the model reports at that bias. `diode_bias()`
solves that fixed point:

```python
brentq(lambda v: lookup_by_gmid(gm_id, L=L, VDS=v)["VGS"] - v, lo, hi)
```

Convergence is fast because VGS depends only weakly on VDS. For the
PMOS at gm/ID = 10, L = 1 µm the answer is 0.9402 V. Mirrors, diode
loads and the 5 T OTA all need this before anything can be sized.

### The topologies

| block | what it answers |
|---|---|
| `current_mirror` | how far off is the copy, and how well does it match |
| `diode_load` | what drop and conductance does this load present |
| `common_source` | gain, bandwidth, swing, noise, for resistive / current-source / diode loads |
| `source_follower` | how much gain does the body effect cost |
| `differential_pair` | Gm, linear range, offset |
| `cascode_stage` | how much output resistance, at what headroom |
| `ota_5t` | a complete OTA: gain, GBW, slew, phase margin, ICMR, swing, offset |
| `telescopic_ota` | the same, cascoded — more gain, less swing |

### Three details worth stating

**The mirror does not re-size its output device.** It shares the
input's VGS by construction, so its current is read from the LUT at the
*actual* output bias:

```python
ID_out = lookup("id_w", VGS=M1["VGS"], VDS=VDS_out) × W_out_eff
```

That is the point of the block. It exposes the systematic error caused
by `VDS_out` differing from the diode drop — an error no single `size()`
call can show, and which vanishes only exactly at the diode drop.

**The cascode's body bias is its own drain voltage.** A cascode's source
*is* the input device's drain, so with the bulk at the rail it is
body-biased by exactly `VDS_in`. `cascode_stage()` defaults `VSB_cas`
to that, and clips to the characterized VSB ceiling with a warning when
the stack goes higher.

**The 5 T OTA's bias order is the design content.** There is no circular
dependency once it is done in this order:

1. `V_drop_load = diode_bias(load)` — 0.9402 V
2. `V_out_dc = VDD − V_drop_load` — 2.3598 V
3. size the tail at the chosen `V_tail`
4. `VDS_in = V_out_dc − V_tail`; size the input pair
5. size the load pair at the diode drop

`V_tail` is a free design choice and `V_icm` is *reported*, not
required.

### Output limits and polarity

An n-type stack is limited from below by its own headroom and from
above by its load; a p-type stack is the other way round. Limits are
therefore ordered by value before being labelled, so `V_out_min` is
genuinely the minimum for both polarities.

---

## 13. Design-space search

`moslut/search.py`, deliberately topology-agnostic: it takes any
callable mapping a point to a result dict and knows nothing about
transistors.

### Why an exhaustive grid, not an optimizer

1. **The objective is continuous but not smooth.** `lookup_by_gmid()`
   is a root find on piecewise-linear interpolants blended across grid
   corners, so every grid plane is a gradient discontinuity.
   Finite-difference gradients jump across them and stall. That is a
   property of the data structure, not a tuning problem.
2. **The feasible region has hard walls.** An unreachable gm/ID raises;
   there is no smooth penalty to extrapolate against. A grid handles it
   with `try/except`, a gradient method needs a barrier that distorts
   the answer.
3. **`L` is genuinely discrete.** There are 30 characterized lengths.
   An optimizer returning `L = 0.7263 µm` produces a number the
   designer rounds anyway.
4. **The table is the product.** A designer wants the Pareto front and
   the contour map, not one point. Measured: 1575 full OTA evaluations
   in about two seconds with the corner cache.

The one place a solver wins is one-dimensional constraint satisfaction
along a monotone coordinate — "what gm/ID gives exactly 10.00 MHz at
this length". That is `solve_for()`, and it uses the same `brentq`.

### API shape

Constraints are a plain dict, `{"GBW": (10e6, None)}`: a literal a user
can type without importing anything, JSON-serializable, and it reads
like a spec table. Failed evaluations are **recorded, not skipped**, so
the table stays rectangular and `grid()` can reshape it for a contour
with `nan` marking the unreachable region — which is usually the most
informative part of the map.

When nothing is feasible the error names which constraint binds:

```
No feasible design in 1575 points: GBW>=1e+07 passes 800/1575,
Av>=200 passes 780/1575, ID_tail<=4e-05 passes 1575/1575, all together 0
```

---

## 14. Process corners

`moslut/corners.py`.

### Not an interpolation axis

Two independent reasons.

**It cannot be one.** Every section of `sm141064.spice` — `typical`,
`ff`, `ss`, `fs`, `sf` — defines the same subckt name, so ngspice can
hold exactly one at a time, and `.lib` resolves at parse time before
`.control` ever runs. One netlist per corner is the only option, which
is what `scripts/run_corners.sh` automates by substituting `@CORNER@`
and `@OUT@` into a template.

**It should not be one.** "Thirty percent of the way to `ss`" is not a
question anyone asks. The question is whether the design still meets
spec at every corner. That is an envelope.

### The envelope

`CornerSet` loads a `DesignKit` per corner and `worst_case()` runs a
block across all of them, reporting each metric's min, max, nominal,
spread and *which corner produced each extreme*. A corner in which the
design cannot even be biased is recorded in `failures` rather than
aborting — that is itself a result, and usually a headroom problem.

Measured across real `typical`/`ff`/`ss` simulations of a 1:2 mirror,
the diode drop spans 0.73 V to 0.95 V while `V*` does not move at all —
correct, since `V* = 2/(gm/ID)` is a design input, not an outcome. That
invariant is a useful sanity check on any corner run.

Corners multiply the database, so build them with `--float32`.

---

## 15. Testing

The databases are hundreds of megabytes and are not tracked, so **no
test may depend on them**. 97 of the 119 tests run with no simulation
data at all.

### The synthetic LUT

`tests/conftest.py` writes a ~40 kB `.npz` on the same axes and with
the same quantities, filled from a closed-form EKV-style law:

```
ID = 2n·µCox·(W/L)·φt²·ln²(1 + exp((VGS-VTH)/(2n·φt)))·(1 + λVDS/L)
```

with `GM` **analytically differentiated** rather than
finite-differenced. This makes gm/ID analytically invertible, strictly
monotone decreasing, and bounded by `1/(n·φt) ≈ 29.75 V⁻¹` — the same
qualitative shape the real device has. Tests can then assert exact
values rather than plausible ones.

The fixture reproduces the *awkward* parts of reality on purpose:

- capacitance-matrix rows sum to zero exactly;
- the **intrinsic** C_gd collapses in saturation, so the fixture can
  actually demonstrate the Miller failure that motivates §6 — without
  this it could not;
- the NFET and PFET width offsets have **opposite signs**, so no test
  can accidentally assume they match.

### What is asserted exactly

- the corner solve hits its target gm/ID to 10⁻⁹;
- `lookup_by_gmid` at a grid point equals the corner solve bit-for-bit,
  and at a midpoint equals the arithmetic mean of two corner solves;
- `W_eff × id_w == ID`, `gm == gm_id × ID`, `gds == gm/gm_gds`;
- ratio-form gain equals `Gm × Rout` to nine digits;
- the discretization error against the analytic law shrinks as the VGS
  grid refines — which is how the coarse-grid residual is shown to be
  discretization rather than a bug.

Tests against the real databases are marked `slow` and skip themselves
when `data/` is empty. They pin the reference OTA's operating point so
any device-layer change that moves it is caught.

---

## 16. Assumptions, collected

Every block records the ones that applied in `result["assumptions"]`,
and `print_design()` prints them. The full list:

**Modelled, but approximately**

1. **Single dominant pole** for `f_3db` and `GBW`. `PM_est` includes
   only the mirror pole — no RHP zero, no tail-node pole, no
   load-network zero.
2. **`V*` as headroom metric.** `V* = 2/(gm/ID)`, not the BSIM
   `vdsat` — optimistic in strong inversion, pessimistic in weak. Both
   are now reported, and `vdsat` is available since the extended deck
   records it.
3. **Balanced operating point** in `ota_5t`: both load devices are
   evaluated at the diode drop, exact only at zero differential input.
4. **Square-law ICMR boundary**, `V_D ≥ V_G − V_TH`, though with the
   model's bias-dependent `vth`.
5. **Ideal current sources** in `differential_pair` and
   `cascode_stage`; the real load's `gds` must be added by the caller.
6. **Telescopic headroom** is allocated as `V*` plus 50 mV per device
   rather than solved, and clipped to the characterized VDS floor.

**Not modelled**

7. **Flicker noise, gate resistance, and bias-dependent γ** (§11).
8. **Temperature.** `kit.T` scales noise only; the databases are at one
   temperature. Unlike corners, temperature *can* be swept inside a
   single `.control` block, so it is cheaper to add than corners were.
9. **AC-derived fT.** `ft_est = gm/(2π·Cgg)` uses the intrinsic `Cgg`
   and is an estimate, not an AC simulation.

**Layout-dependent**

10. **Junction capacitance assumes `nf = 1`, unshared diffusions** (§6).
11. **The width offset assumes `nf = 1`**; it is `2 × nf × WINT` in
    general, and `nf` is stored so this can be corrected.

**Numerical**

12. **Interpolation error is not bounded.** Everything inherits the
    LUT's bilinear-in-`(L, VSB, VDS)` and linear-in-`VGS` error. An
    interpolation-accuracy study is the prerequisite to putting error
    bars on any number here.
13. **Mismatch covers random variation only**, and has not been
    cross-checked against a Monte Carlo run.
