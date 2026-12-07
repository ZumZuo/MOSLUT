# MOS LUT — Design Reference

Disclaimer: Although the lookup table generation was mostly done by Ziad Elgendy, the rest of this utility has been made by ChatGPT+Claude andit's validity on actual designs hasn't been tested yet.

This document describes the methods implemented in MOS LUT: how the
devices are characterised, how the resulting tables are stored and
queried, the equations behind each circuit block, and the assumptions
that bound the validity of every number the library produces. It is
intended for a reader who needs to trust the results or extend the
implementation. The [README](README.md) is the short introduction.

## Contents

1. [Characterisation](#1-characterisation)
2. [Reading the RAW file](#2-reading-the-raw-file)
3. [Constructing the database](#3-constructing-the-database)
4. [Conventions](#4-conventions)
5. [Drawn and effective width](#5-drawn-and-effective-width)
6. [Capacitance](#6-capacitance)
7. [The device layer](#7-the-device-layer)
8. [Inversion of g<sub>m</sub>/I<sub>D</sub>](#8-inversion-of-gmid)
9. [Validity masks](#9-validity-masks)
10. [Mismatch](#10-mismatch)
11. [Noise](#11-noise)
12. [Circuit blocks](#12-circuit-blocks)
13. [Design-space search](#13-design-space-search)
14. [Process corners](#14-process-corners)
15. [Verification](#15-verification)
16. [Assumptions, collected](#16-assumptions-collected)
17. [References](#17-references)

### Notation

| symbol | meaning |
|---|---|
| g<sub>m</sub>/I<sub>D</sub> | transconductance efficiency, the inversion-level coordinate (V⁻¹) |
| V* | 2 I<sub>D</sub>/g<sub>m</sub>, the g<sub>m</sub>/I<sub>D</sub>-native saturation voltage |
| V<sub>ov</sub> | the model's effective gate overdrive (`vgsteff`) |
| V<sub>dsat</sub> | the model's saturation voltage |
| W, L | drawn width and length |
| W<sub>eff</sub>, L<sub>eff</sub> | effective width and length as the model computes them |
| W<sub>char</sub> | the width at which the device was characterised, 2.8 µm |
| C<sub>xy</sub> | intrinsic charge-based capacitance, ∂Q<sub>x</sub>/∂V<sub>y</sub> |
| C<sub>gd,ovl</sub>, C<sub>gs,ovl</sub> | gate–drain and gate–source overlap capacitance |
| C<sub>db,junc</sub>, C<sub>sb,junc</sub> | drain– and source–bulk junction capacitance |
| A<sub>VT</sub>, A<sub>β</sub> | Pelgrom coefficients for threshold and current factor |

All quantities inside the library are in SI units. For the PFET, V<sub>GS</sub>,
V<sub>DS</sub> and V<sub>SB</sub> denote the source-referenced magnitudes
|V<sub>SG</sub>|, |V<sub>SD</sub>| and |V<sub>BS</sub>|.

---

## 1. Characterisation

### 1.1 Test bench

A single device is biased by three independent sources. The body has its
own supply so that body effect is a characterised dimension rather than
an assumption. For the GF180MCU NFET, the deck that moslut writes from
the `gf180mcu` profile places it as

```spice
XM1 d g 0 b nfet_03v3 L=L_val W=W_val nf=1
+ ad='int((nf+1)/2) * W/nf * 0.18u' as='int((nf+2)/2) * W/nf * 0.18u'
+ pd='2*int((nf+1)/2) * (W/nf + 0.18u)' ps='2*int((nf+2)/2) * (W/nf + 0.18u)'
+ nrd='0.18u / W' nrs='0.18u / W' sa=0 sb=0 sd=0
VGS g 0 0
VSB 0 b bulk
VDS d 0 3.3
```

The diffusion parameters `ad`, `as`, `pd`, `ps` determine the junction
capacitances the model reports, and therefore encode a layout: a single
finger with unshared source and drain diffusions. This is the one respect
in which the database is layout-specific (§6.3).

The decks are not kept in the repository, as moslut writes them from
the PDK profile ([moslut/pdks/gf180mcu.toml](moslut/pdks/gf180mcu.toml)
for GF180MCU, and [docs/ngspice.md](docs/ngspice.md) describes the
profiles), which gives the library lines, the corner sections, the
instance line (the one the PDK's Xschem symbol writes), the path of the
device's operating point and the grid. `moslut characterise` writes one
deck for each device and corner, with the PDK folder, the library
section of the corner and the RAW file filled in, runs ngspice on it
and builds the table. The PFET deck is the mirror image, as it keeps the
source at ground and drives the body, the gate and the drain with
`VBS b 0 bulk`, `VSG 0 g 0` and `VSD 0 d 3.3`, so that every swept
voltage is a positive magnitude for both devices.

### 1.2 Sweep structure

The characterisation is a two-dimensional DC sweep nested inside two
loops, with the body bias outside and the length inside, where the
deck lists every length of the profile's grid in full (abridged here):

```spice
set filetype=binary
set num_threads=1
foreach vsb 0 0.2 0.4 0.6 0.8 1 1.2                ; body bias
  foreach lval 2.8e-07 2.940000000000003e-07 ...   ; channel length, all 74
    alterparam bulk = $vsb
    alterparam L_val = $lval
    reset
    save g d b @m.xm1.m0[id] @m.xm1.m0[gm] ...    ; 38 quantities in all
    dc vgs 0 3.3 0.01 vds 0.1 3.3 0.1
    let lchk = 0
    let lchk = @m.xm1.m0[l]
    if abs(lchk - $lval) > 1e-6 * $lval
      echo "MOSLUT-FAIL requested l=$lval simulated l=$&lchk"
      quit 3
    end
    set curplottitle = "moslut l=$lval vsb=$vsb"
    write gf180mcu_nfet_03v3_typical.raw
    set appendwrite
    destroy all
  end
end
```

`alterparam` changes a `.param` without re-evaluating the instance line;
`reset` rebuilds the circuit so the new length reaches the device.

`set num_threads=1` is there for speed alone. ngspice evaluates BSIM4
devices on several OpenMP threads by default, and with a single
transistor they have nothing to divide: the threads spend the sweep
waking one another. Four plots of this sweep took 18 s by default and
1 s on one thread, and the two files held the same numbers.

The lengths are written out in full rather than stepped inside
ngspice. The decks that were used before the profiles set the length
with `alterparam L_val = $&L`, which ngspice prints to six significant
figures, so their tables were simulated at lengths up to 3.5 × 10⁻⁶
(relative) away from their own L axis, while the L axis of a table
from the profile is exactly what was simulated. With the lengths
rounded as before, the deck gives every array of the old GF180MCU
tables to the last bit (all but the L axis, which they recorded
unrounded), and as it is, the drain current differs from them by at
most 1.5 × 10⁻⁵ (relative).

Each plot is titled with its length and body bias, as
`moslut l=<length> vsb=<body bias>`, and the converter places every
plot by its title rather than by its position in the file (§3.2), so
the plots can come in any order and from several files, and a plot
that is missing, written twice or off the grid is refused.

ngspice carries on without an error when a step of such a loop fails,
and a length outside every bin of the model doesn't stop the loop but
writes the previous plot again under the new title. Therefore, after
each sweep the deck reads back the length the device was simulated at
and quits with exit status 3 when it isn't the length it asked for,
where `let lchk = 0` comes first so that a length that can't be read
does not pass as the previous one. moslut turns that status into an
error naming both lengths, and it also looks in the output of ngspice
for what it prints when a write fails, an `alterparam` is skipped or
the circuit doesn't parse, as these leave the exit status at 0, so a
run that went wrong does not give a table.

With `--jobs N`, the lengths are split between N decks, each writing
its own RAW file, and N ngspice processes run at the same time. One
device at one corner takes about two and a half minutes on one process
and 53 s with `--jobs 3` on a six-core machine, and the two tables are
the same to the last bit. `destroy all` after each write lets ngspice
free the plot it has just written, so its memory doesn't grow over the
run.

The length ladder is geometric. Short-channel behaviour changes rapidly
per unit length and slowly once the device is long; a constant ratio
places grid points where the curvature is. A ratio of 1.05 from 280 nm
to a 10 µm bound yields 74 lengths, the last at 9.862 µm, which the
profile gives as 74 geometric points from 280 nm to 9.862 µm. With
seven body biases that is 518 plots.

### 1.3 Saved quantities

Each plot records 43 vectors, which are the swept gate voltage, the
gate, drain and bulk voltages, the 38 quantities of the device that the
deck saves, and the length check of §1.2, which ngspice writes as a
column flagged with `dims=` (the length at its first point and zeros
after it) that the converter leaves out. Beyond the standard
small-signal set:

| vector | purpose |
|---|---|
| `cgg` … `cbb` | the 16-entry charge-based capacitance matrix, so terminal capacitance is available for any configuration |
| `qg` `qd` `qs` `qb` | terminal charges; also the basis of the charge-conservation check |
| `cgdo` `cgso` `cgbo` | overlap capacitance, stored by the model separately from the intrinsic matrix (§6) |
| `capbd` `capbs` | drain and source junction capacitance |
| `vth` `vgsteff` `vdsat` `vdseff` | threshold, effective overdrive, and the model's own saturation voltages |
| `qinv` | inversion charge |
| `isub` | impact-ionisation substrate current, relevant to cascode output resistance at high V<sub>DS</sub> |
| `weff` `leff` `nf` | effective geometry (§5) |

Gate-leakage components (`igidl`, `igisl`, `igs`, `igd`, `igb`, `igcs`,
`igcd`) are identically zero for this thick-oxide device and are not
saved. Gate resistance (`gcrg`) and NQS quantities (`qdef`, `gtau`) are
zero because `rgatemod` and `trnqsmod` are disabled; enabling them is a
different characterisation, not a longer `save` list.

### 1.4 Output format

Binary RAW (`set filetype=binary`) is used in preference to ASCII. For
this sweep, which is 43 vectors × 10 923 points × 518 plots, the binary
file is 1.9 GB and is parsed in about a second, while the ASCII
equivalent is three times the size and takes over a minute.

### 1.5 Spectre

For a PDK that has Spectre models, `moslut spectre deck` writes the
same characterisation as a folder of command-line Spectre netlists,
from the `[spectre]` table of a profile. Spectre is run once per
length, as a binned model can change its bin when the length is swept
inside one run, and each length's netlist sweeps the body bias, then
V<sub>DS</sub>, then a DC analysis over V<sub>GS</sub>, with every
value of the grid written out. A POSIX shell script, `run.sh`, runs
them on the machine that has Spectre, needing nothing there but Spectre
and the PDK, and writes one gzip-compressed nutbin file per length,
which `moslut spectre read` reads into a table wherever the files are
copied to, while `moslut characterise --simulator spectre` does all
three steps when moslut is installed where Spectre is. BSIM4 in Spectre
reports its capacitance matrix with the overlap already inside the gate
terms and the junction capacitances apart from it, so this path stores
the six totals of §6.1 rather than the parts. It has not been tested
against a live Spectre, and [docs/spectre.md](docs/spectre.md)
describes it in full.

---

## 2. Reading the RAW file

`moslut/ngspice_raw.py`

An ngspice RAW file is a sequence of self-describing plots. Each begins
with an ASCII header (`Title`, `Plotname`, `Flags`, `No. Variables`,
`No. Points`, a `Variables:` block) terminated by `Values:` for ASCII
data or `Binary:` for raw IEEE-754 doubles. Appended plots are
concatenated.

The reader detects the format from the terminator of each plot, so a
legacy ASCII file and a current binary one are handled identically.

`iter_raw_plots()` is a generator. It reads one header, reads exactly
n<sub>points</sub> × n<sub>variables</sub> × 8 bytes, yields the plot, and
proceeds to the next. Peak memory is a single plot (about 3.8 MB for
this sweep) regardless of file length. Binary data is written
point-major, so the block is reshaped to (n<sub>points</sub>,
n<sub>variables</sub>) and each column copied out as a contiguous vector.

A short read is reported as a truncation with the byte counts expected
and received; it is never returned as a shortened array.

---

## 3. Constructing the database

`moslut/characterise.py`

### 3.1 Axis recovery

The PFET bench is the mirror of the NFET bench: the source sits at the
upper rail and the gate and drain are driven below it, so the node
voltages are negative. A single sign — −1 for the PFET — applied when
recovering the axes is the entire difference between the two devices:

```python
VGS = np.unique(sign * first["v(g)"])
VDS = np.unique(sign * first["v(d)"])
expected_vb = -sign * VSB[vsb_idx]
```

All subsequent processing is identical, and both databases store
positive magnitudes.

### 3.2 Validation

The converter refuses to produce a plausible but incorrect database.
A RAW file from moslut's own deck carries the length and the body bias
in the title of each plot (§1.2), so each plot is placed by its title,
the grid is taken from the titles, and a plot written twice, a missing
point, a title off the grid and a required vector that ngspice flagged
as not reported are each refused. The order-based checks that follow
are those for a RAW file from an older deck, without these titles.
Every plot is checked for the body bias its index implies, for a
V<sub>GS</sub>/V<sub>DS</sub> grid identical to the first plot's, and for the
expected point count. The plot count must equal n<sub>L</sub> × n<sub>VSB</sub>;
when it does not, the error states how many lengths the file implies,
since the usual cause is a length ladder that no longer matches the
deck. The converter is told the ladder rather than reading it — a RAW
file records the node voltages of every point but not the parameter the
deck's loop stepped — so a ladder of the wrong size is usually caught
earlier still, by the first plot whose body bias is not the one its
index implies. A sweep read with the other device's sign convention has
no positive gate or drain voltage, and is reported as that. Geometry
declared bias-independent must be constant across each sweep; geometry
that varies only with length must agree across body biases.

Every row of the capacitance matrix must sum to zero. The tolerance is
calibrated to the storage precision — 10⁴ × ε of the stored dtype — and
a row is flagged only if it fails both a relative and an absolute test,
since a residual of 10⁻²¹ F is round-off rather than corruption.

### 3.3 Storage layout

The converter writes the database through `moslut.database.write()`,
which is also how a table from any other source is written, as the file
format is the contract between a simulator and the rest of the package
([docs/table-format.md](docs/table-format.md) describes it in full). The
database is a NumPy `.npz` archive in which only a few members are
required, which are `device_type`, the axes `L`, `VSB`, `VDS` and `VGS`,
the drawn width `W` and the three grid arrays `ID`, `GM` and `GDS`.
Everything else is optional, and from what the deck saves the converter
writes

- the description, with `device_type`, `technology`, `model` and
  `corner`, the `simulator` taken from the `Command:` line of the RAW
  header and the `source`, which is the RAW file's name and the title of
  its first plot, or the profile for a table built from one,
- for a table built from a profile, the profile's name and SHA-256
  (`profile` and `profile_sha256`), the supply, the temperature and the
  Pelgrom constants that the profile gives,
- the axes `L`, `VSB`, `VDS` and `VGS`, always float64,
- 34 quantities on the (L, V<sub>SB</sub>, V<sub>DS</sub>,
  V<sub>GS</sub>) grid,
- the geometry, with `W`, `W_EFF` and `NF` as scalars and `L_EFF` and
  `CGBO` as 1-D arrays along the length axis.

`write()` adds `schema`, which is 2 for the current format, along with
`created` and `generator`. A file without `schema` is a first-generation
table, such as the GF180MCU databases built before `write()` existed,
and it is read in the same way. Before it writes anything, `write()`
checks the structure (the names, the shapes, the strictly increasing
axes and the plausibility of the units), and a table that fails is not
written. It writes under a temporary name and renames the file once it
is complete, so an interrupted conversion doesn't leave half a database
behind, while whether the numbers themselves look right is left to
`moslut check`.

We store the geometry at its true dimensionality, as `W_EFF` and `NF`
are constant and `L_EFF` and `CGBO` vary with the length only, so
broadcasting them to four dimensions would cost about 90 MB to encode
150 distinct values. The geometry stays float64 whatever the storage
precision, so that a stored length compares equal to the axis it came
from.

### 3.4 Precision

With `--float32`, a database is 550 MB rather than 1.3 GB and, because
`MOSLUT` preserves the stored dtype, occupies the same reduced footprint
in memory: about 0.8 GB for a device rather than 1.5 GB. The worst
relative deviation from a float64 build is 6 × 10⁻⁸ and
g<sub>m</sub>/I<sub>D</sub> inversions agree to six significant figures.
Float32 carries about seven significant digits against the three or four
a compact model is good for, and it halves what a set of corners costs:
both devices at five corners are 7.6 GB resident rather than 15 GB.

---

## 4. Conventions

These are the conventions of the table format, so they hold for a table
from any simulator and not only for the ones that `moslut characterise`
builds.

### 4.1 Axis order

Every stored array, every interpolator and every index uses (L,
V<sub>SB</sub>, V<sub>DS</sub>, V<sub>GS</sub>), and nothing in the
library reorders it.

### 4.2 Units

We use SI units throughout, so lengths are in metres, voltages in volts,
currents in amperes, conductances in siemens, capacitances in farads,
charges in coulombs and noise densities in A²/Hz. Currents,
conductances, capacitances, charges and noise densities are those of the
whole device at the width it was simulated at, and not per unit width
(§5 describes how they are scaled). Conversion to engineering units
happens only at the presentation boundary, which is `plotting.py` for
axis labels, `ui.py` for tables and `database.py` for what
`moslut info` prints. `write()` refuses a length or a width that is not
plausible in metres and a voltage that is not plausible in volts, which
catches micrometres given in place of metres.

### 4.3 Sign

Both polarities are stored as positive magnitudes on source-referenced
axes. For a PFET, V<sub>GS</sub>, V<sub>DS</sub> and V<sub>SB</sub> mean
V<sub>SG</sub>, V<sub>SD</sub> and V<sub>BS</sub>, and I<sub>D</sub>,
g<sub>m</sub>, g<sub>ds</sub>, g<sub>mb</sub>, V<sub>TH</sub> and
V<sub>dsat</sub> are positive exactly as they are for an NFET, which is
what allows one code path to size either device. Polarity comes back in
at exactly one point, `DesignKit.rail()`:

```python
rail("n") -> (VSS, +1.0)
rail("p") -> (VDD, -1.0)
```

Every node voltage in `blocks.py` is V<sub>ref</sub> + sign × magnitude,
so every block accepts `device="p"` with no separate branch.
`moslut check` warns when the drain current is negative at more than
1 % of the grid (and says that it looks like the signed current of a
PFET when that is most of the grid), and when g<sub>m</sub> or
g<sub>ds</sub> is not positive, or g<sub>mb</sub> or V<sub>TH</sub> is
negative, where the device carries current.

### 4.4 Capacitance sign

The intrinsic matrix keeps the signs the model reports, where the
diagonal entries are positive and the other entries of the gate row
negative over most of the bias range, and every row sums to zero, as
charge is conserved, so the stored arrays are not rectified. The overlap
and junction capacitances, and the total capacitances of §6.1, are
stored as positive values. Circuit formulas need magnitudes, and
`design.cap()` does that conversion.

---

## 5. Drawn and effective width

The width on the instance line is not the width the model uses. BSIM
computes

> W<sub>eff</sub> = W − 2 · n<sub>f</sub> · WINT

and the GF180MCU model cards set WINT to +10 nm for the NFET and −10 nm
for the PFET. At a drawn width of 2.8 µm the NFET is 2.78 µm wide and the
PFET 2.82 µm. The signs are opposite: one device is effectively narrower
than drawn, the other wider.

Three consequences follow.

**Per-width quantities are per effective width.** I<sub>D</sub>/W,
g<sub>m</sub>/W, g<sub>ds</sub>/W and C<sub>gg</sub>/W divide by W<sub>eff</sub>.
Normalising by the drawn width is a systematic error of 0.72 % on the
NFET, in the opposite direction on the PFET.

**Sizing solves for W<sub>eff</sub> and reports both widths.**

```
W_eff = I_D / (I_D/W)
W     = W_eff + ΔW,        ΔW = 2 · n_f · WINT
```

The offset is additive and bias-independent. `size()` returns `W_eff`,
`W`, and the characterisation widths `W_char` and `W_char_eff`, so that
`scale_to_width()` forms the effective ratio.

**Ratios apply to effective width.** A 1:2 mirror obtained by doubling
the drawn width does not carry twice the current, because the offset
does not double. `current_mirror()` scales W<sub>eff</sub> and adds the
offset once. This is also the physical reason mirrors are laid out as
parallel unit devices: *m* copies give exactly *m* · W<sub>eff</sub>.

The complementary width ratio makes the opposite signs visible. At
g<sub>m</sub>/I<sub>D</sub> = 10 V⁻¹, L = 1 µm, V<sub>DS</sub> = 1.2 V the PFET
requires 4.299× the effective width of the NFET; normalising both by
drawn width gives 4.238, a 1.4 % error arising entirely from assuming a
common offset.

L<sub>eff</sub> is stored on the same basis. On this model bin it equals the
drawn length to within round-off (about 5 fm, from the model and the
repeated-multiply ladder differing in the last bits).

C<sub>gb,ovl</sub> is CGBO · L<sub>eff</sub>: it scales with length, not width.
`scale_to_width()` refuses it by name.

---

## 6. Capacitance

### 6.1 Two components

BSIM separates each terminal capacitance into an intrinsic component,
derived from the charge model and held in the C<sub>xy</sub> matrix, and an
extrinsic component: gate overlap for the gate terminals, junction
capacitance for the bulk terminals. The two are reported separately.

In saturation the channel pinches off at the drain and the intrinsic
C<sub>gd</sub> falls towards zero. On the reference device at
g<sub>m</sub>/I<sub>D</sub> = 15 V⁻¹, L = 1 µm, V<sub>DS</sub> = 1.2 V it is
1.6 × 10⁻¹⁹ F, while C<sub>gd,ovl</sub> is 4.3 × 10⁻¹⁶ F — a factor of
2700. The physical gate–drain capacitance in saturation is almost
entirely overlap.

A table can hold the capacitances in two forms, and it may carry either
of them or both ([docs/table-format.md §5](docs/table-format.md#5-capacitance-parts-or-totals)).
The parts are what BSIM reports in ngspice and what the ngspice deck
saves, which is the intrinsic matrix with the overlap and junction terms
stored separately. The totals (`CGG_TOT`, `CGD_TOT`, `CGS_TOT`, `CGB_TOT`,
`CDB_TOT` and `CSB_TOT`) are positive capacitances between two terminals
with the overlap and, for the drain-bulk and source-bulk totals, the
junction already included, which is a form a table may carry when it
comes from a CSV export, for example, and the form that the Spectre path
of §1.5 stores. A total that is stored is used as it is, and one that
is not stored is assembled from the parts when they are all there:

```
C_gd,total = |C_gd| + C_gd,ovl        C_db,total = |C_db| + C_db,junc
C_gs,total = |C_gs| + C_gs,ovl        C_sb,total = |C_sb| + C_sb,junc
C_gg,total = |C_gg| + C_gs,ovl + C_gd,ovl
```

C<sub>gb,total</sub> has no such rule, as the table has no gate-bulk
overlap on the grid to add to C<sub>gb</sub>, so it is offered only when
it is stored. `MOSLUT.available_totals` gives the form each total comes
in, as None for a stored total or as the parts it is assembled from.

`design.cap()` returns the physical capacitance by default, which is the
stored total when there is one and otherwise the magnitude of the
intrinsic component plus its overlap or junction partner, so a table
with the parts gives exactly the numbers it always gave. With
`intrinsic_only=True` it returns the intrinsic component alone, which a
table that carries only totals cannot give, so there it raises
`MissingQuantity`, as it does when a table gives neither form.

### 6.2 Consequence for circuit analysis

Miller multiplication is proportional to C<sub>gd</sub>. An analysis using
the intrinsic component alone therefore omits it almost entirely. For a
common-source stage with a gain of 313 — 100 µA at
g<sub>m</sub>/I<sub>D</sub> = 15 V⁻¹ and L = 1 µm, under a 2 µm
current-source load at 10 V⁻¹, the output at mid-supply:

| input capacitance | |
|---|---|
| intrinsic C<sub>gd</sub> only | 329 fF |
| with overlap | 6914 fF |

The transit frequency is affected in the same direction: with
C<sub>gg,total</sub> in the denominator, f<sub>T</sub> at the reference
bias is 627 MHz against 728 MHz from the intrinsic C<sub>gg</sub>. Both are
reported, as `ft` and `ft_est` respectively, where `ft` is offered when
the table can give C<sub>gg,total</sub>, stored or assembled, and
`ft_est` when it carries the intrinsic C<sub>gg</sub>.

Where an explicit load capacitance dominates a node the correction is
small — the 5T OTA with a 2 pF load moves by about 1.4 % — but for a
self-loaded node, a mirror pole, or a cascaded stage it is decisive.

The blocks read every capacitance through `design.cap()`, and what they
report depends on what each table can give. When every table gives the
totals, stored or assembled, the Miller effect and the junction loading
are modelled, which the assumptions of the result say. A table with only
the intrinsic matrix still loads, and the blocks built on it warn that
their capacitance-dependent results are optimistic, unless `kit.cgdo_n`
or `kit.cgdo_p` stands in for the gate-drain overlap in a block that
uses it. The kit value is added only for a table that cannot give
C<sub>gd,total</sub>, and on a table that can, it is ignored with a
warning rather than counted twice. A table with no capacitance at all
also loads, and then the blocks leave out C<sub>in</sub>,
C<sub>out</sub>, f<sub>3dB</sub>, GBW, the slew rate, the phase margin
and the other metrics that need a capacitance, with one warning that
names the missing arrays and the tables, while their DC, gain, noise and
swing results are unchanged. The input device's transit frequency
`ft_in` is `ft`, with C<sub>gg,total</sub> in the denominator, on every
table that can give C<sub>gg,total</sub>, stored or assembled, as this
is the capacitance a designer has to drive. Only on a table with the
intrinsic C<sub>gg</sub> alone is it `ft_est`, with a warning that it
leaves out the overlaps and so comes out high, and it is left out with
a warning when the table can give neither. Before this was settled,
`ft_in` was `ft_est` whenever the table carried the intrinsic
C<sub>gg</sub>, and on the GF180MCU tables the change takes the
`ft_in` of the NFET pair of the README's 5T OTA from 757.3 MHz to
653.6 MHz. `design.cap(dev, "cgg")` is the total gate capacitance in
the same way, and `moslut.compare` takes the total
gate capacitance per width (`cgg_tot_w`) and `ft` as its defaults,
with `cgg_w` and `ft_est` in their place, and a warning, only on a
table that carries no overlaps, so at g<sub>m</sub>/I<sub>D</sub> =
10 V⁻¹, L = 1 µm and V<sub>DS</sub> = 1.2 V the f<sub>T</sub> it gives
for the GF180MCU NFET is 1.141 GHz rather than the 1.296 GHz of
`ft_est`.

### 6.3 Layout dependence

C<sub>db,junc</sub> and C<sub>sb,junc</sub> follow from the deck's `ad`, `as`,
`pd`, `ps`, which describe a single-finger device with unshared
diffusions. A folded device with shared diffusions has roughly half the
drain-junction area. These two quantities are therefore not as
layout-independent as the intrinsic matrix.

---

## 7. The device layer

`MOSLUT` in `moslut/lut.py`.

### 7.1 Quantity classes

A quantity belongs to one of three classes, and a table offers only the
ones it can give.

- Primitives are the arrays a table carries, read as the simulator gave
  them and interpolated as stored. Only I<sub>D</sub>, g<sub>m</sub> and
  g<sub>ds</sub> are required, and `MOSLUT.primitives` holds the ones
  that are present, which are 34 in a GF180MCU database built from the
  profile and 3 in the smallest table that loads.
- Derived quantities are ratios and normalisations, which are
  g<sub>m</sub>/I<sub>D</sub>, g<sub>m</sub>/g<sub>ds</sub>,
  g<sub>ds</sub>/I<sub>D</sub>, I<sub>D</sub>/W, g<sub>m</sub>/W,
  g<sub>ds</sub>/W, r<sub>o</sub>, V*, C<sub>gg</sub>/W,
  f<sub>T,est</sub> and g<sub>mb</sub>/g<sub>m</sub>. Each one is offered
  only when the table carries every input it is computed from, so a
  table without g<sub>mb</sub> has no g<sub>mb</sub>/g<sub>m</sub>, and
  one without the intrinsic C<sub>gg</sub> has neither C<sub>gg</sub>/W
  nor f<sub>T,est</sub> = g<sub>m</sub>/2πC<sub>gg</sub>.
- Totals are the physical capacitances of §6.1, each either stored or
  assembled from its parts, and the transit frequency
  f<sub>T</sub> = g<sub>m</sub>/2πC<sub>gg,total</sub> built on them,
  which is offered whenever C<sub>gg,total</sub> is.

`MOSLUT.has()` says whether a table can give a quantity,
`missing_for()` gives the arrays it lacks for one, and `require()`
raises `MissingQuantity` when it cannot give it. `MissingQuantity` is
both a ValueError and a KeyError, and its message names the arrays and
the table, such as "The my_nfet (typical) table does not carry gmb" for
the example table in [docs/table-format.md](docs/table-format.md).
`available_quantities` lists exactly what `has()` allows, and an
operating point from `lookup_by_gmid()` or `size()` holds only those,
where asking it for a quantity the table cannot give raises the same
error rather than a bare KeyError.

### 7.2 Derivation after interpolation

`lookup()` interpolates primitives with a regular-grid multilinear
interpolator and forms derived quantities from the interpolated values:

```python
gm_id = lookup("gm") / lookup("id")      # not interpolate(GM / ID)
```

These ratios are strongly nonlinear in the bias variables. Interpolating
a precomputed ratio between grid points yields a value that is the ratio
of nothing in particular; the operating point would not satisfy its own
algebra. Deriving after interpolation guarantees that
g<sub>m</sub>/I<sub>D</sub> × I<sub>D</sub> = g<sub>m</sub> holds for every
value returned, which the circuit equations depend on.

`get()` returns full arrays for bulk analysis and does cache the derived
array, but the query path never uses it.

### 7.3 Interpolation in length

Interpolation between length grid points is linear in L over a
geometric axis. Quantities that vary as 1/L are therefore approximated
by a chord over each 5 % interval. At a midpoint the difference from
logarithmic interpolation is at most 0.1 % in g<sub>m</sub>/g<sub>ds</sub> and
under 0.04 % in the current densities. This is a known limitation; the
grid spacing keeps it small.

---

## 8. Inversion of g<sub>m</sub>/I<sub>D</sub>

The central operation: given a target inversion level rather than a
gate voltage, find the operating point.

### 8.1 Solve at the corners, then interpolate

The order of operations is the method. Rather than interpolating the
g<sub>m</sub>/I<sub>D</sub> array to the requested (L, V<sub>SB</sub>, V<sub>DS</sub>)
and searching the result, `lookup_by_gmid()`

1. brackets the request on each of the L, V<sub>SB</sub> and V<sub>DS</sub>
   axes, identifying up to eight exact grid corners with multilinear
   weights;
2. at each corner, solves g<sub>m</sub>/I<sub>D</sub>(V<sub>GS</sub>) = target
   along the V<sub>GS</sub> axis alone;
3. forms the weighted average of the resulting operating points.

Step 2 is a one-dimensional root find on characterised data. The sampled
curve is scanned for a sign change of g<sub>m</sub>/I<sub>D</sub> − target
and the root refined by Brent's method on piecewise-linear interpolants
of I<sub>D</sub> and g<sub>m</sub>. Where numerical noise produces more than
one crossing the highest-V<sub>GS</sub> crossing is taken: since
g<sub>m</sub>/I<sub>D</sub> decreases monotonically with V<sub>GS</sub>, lower
crossings lie in the subthreshold tail. All primitives are then
evaluated at the solved V<sub>GS</sub>, so the returned capacitances and
charges belong to the same operating point as the returned
transconductance.

The contract of step 3 is exact: halfway between two grid lengths, every
returned quantity is the arithmetic mean of the two corner solutions.

### 8.2 Unreachable targets

If any bracketing corner cannot reach the target the request fails.
Dropping the corner and renormalising would return a neighbouring
corner's result with no indication. The error names the failing corner
in physical units, its index among the corners, and the range reachable
at every corner:

```
gm/ID=30 1/V cannot be solved for L=0.6500 um, VSB=0.000 V, VDS=1.200 V:
it failed at corner 1 of 2 (L=0.6418 um, VSB=0.000 V, VDS=1.200 V).
gm/ID reachable at every bracketing corner is 0.3157 to 27.9 1/V.
Underlying cause: gm/ID=30 1/V is not available at LUT corner
L=0.6418 um, VSB=0.000 V, VDS=1.200 V. Available range over all grid
points is approximately 0.316 to 27.9 1/V.
```

`gmid_range()` returns that intersection directly. On the reference
device at L = 1 µm, V<sub>DS</sub> = 1.2 V the range is 0.32–27.9 V⁻¹ for
the NFET and 0.44–27.1 V⁻¹ for the PFET.

### 8.3 Memorisation

Corner solutions are cached on (g<sub>m</sub>/I<sub>D</sub>, l, vsb, vds,
use_valid). A design sweep re-requests fixed load and tail devices many
times: the 4662-point OTA sweep of `examples/ota_5t.py` takes about
fifteen seconds starting from an empty cache and under three when
repeated, against more than four minutes with the cache disabled.

---

## 9. Validity masks

The characterised grid extends to |I<sub>D</sub>| ≈ 10⁻²⁰ A and into
triode, where g<sub>ds</sub> has no small-signal meaning. `MOSLUT.valid`
marks the points on which a design should rest:

```
I_D/W > 1 nA/µm
and V_DS > max(V_sat, 0.05 V) + margin,    V_sat = V_dsat, else V_ov, else V*
and g_m finite and positive
```

V<sub>dsat</sub> is the model's own saturation voltage, and it is used
whenever the table carries it. In a table that did not record it,
V<sub>ov</sub> is used as the square-law proxy, which excludes more of
moderate inversion, since V<sub>ov</sub> exceeds V<sub>dsat</sub> there.
A table with neither (one written from another simulator's output, for
instance) still has V* = 2 I<sub>D</sub>/g<sub>m</sub>, which is the
overdrive in strong inversion and about 2nU<sub>T</sub> in weak
inversion, so it is used as the last resort, and the mask therefore
works on any table. Once the mask has been built,
`MOSLUT.valid_criteria["saturation_from"]` records which of the three
was used.

With V<sub>dsat</sub>, 60 % of the NFET grid and 55 % of the PFET grid
satisfy the default criteria. On the same grids V<sub>ov</sub> would
leave 55 % and 51 %, and V* 46 % and 47 %, so V* is the most
conservative of the three, as it lies above both V<sub>dsat</sub> and
V<sub>ov</sub> at every point of both grids that meets the current floor
(on the NFET at L = 1 µm and V<sub>DS</sub> = 1.2 V it is 0.40 V against
a V<sub>dsat</sub> of 0.32 V at g<sub>m</sub>/I<sub>D</sub> = 5 V⁻¹, and
0.11 V against 0.08 V at 18 V⁻¹).

The mask is opt-in. Every function that can honour it accepts
`use_valid=False`, and the default behaviour is unchanged. At L = 1 µm,
V<sub>DS</sub> = 1.2 V the mask narrows the reachable NFET range from
0.32–27.9 V⁻¹ to 0.88–26.6 V⁻¹: the saturation criterion removes the
low end and the current floor the high end.

---

## 10. Mismatch

### 10.1 Source of the coefficients

The GF180MCU model file implements mismatch in its `fets_mm` section as
a perturbation of each device's threshold and current factor:

```spice
.param par_leff='l-par_l'
.param par_weff='par*(w-par_w)'
.param var_vth='0.7071*par_vth*1e-06/sqrt(par_leff*par_weff)'
.param mis_vth='agauss(0,var_vth,1)'
m0 ... delvto='mis_vth*sw_stat_mismatch' mulu0='1-mis_k*sw_stat_mismatch'
```

This is Pelgrom's law [3] with its coefficients stated. They are read
from the model rather than estimated:

| device | par_vth | par_k | A<sub>VT</sub> | A<sub>β</sub> |
|---|---|---|---|---|
| `nfet_03v3` | 0.007148 | 0.007008 | 5.05 mV·µm | 0.496 %·µm |
| `pfet_03v3` | 0.006660 | 0.002833 | 4.71 mV·µm | 0.200 %·µm |

### 10.2 Effective area

The model does not use the drawn area. With par_l = 150 nm and
par_w = −100 nm,

> A<sub>mis</sub> = (L − 150 nm) · m · (W + 100 nm)

At the 280 nm minimum length the mismatch length is 130 nm. A
minimum-length device therefore matches 1.46× worse than A/√(WL) would
predict, at exactly the geometry where the simple form is most often
applied.

### 10.3 Pair and single-device coefficients

The factor 0.7071 is 1/√2: the model's par_vth is the coefficient for
the difference between two devices. `sigma_vth()` returns the
single-device value; `current_mirror()` and `differential_pair()` apply
√2 for the pair.

### 10.4 Use

```
σ(I_D)/I_D = √( (g_m/I_D · σ_VT)² + σ_β² )
```

The factor g<sub>m</sub>/I<sub>D</sub> on the threshold term is why weak
inversion is unfavourable for current mirrors. `choose_length_for_matching()`
sweeps the characterised lengths at fixed current and inversion level,
where W follows from the table and area becomes a function of L alone,
and returns the shortest length meeting a target together with the full
trade-off. For a 20 µA NFET mirror at g<sub>m</sub>/I<sub>D</sub> = 10 V⁻¹, a
2 % target is met at L = 0.95 µm.

### 10.5 Scope

These coefficients describe random device-to-device variation. Global
process variation is a corner analysis (§14). Monte Carlo simulation
with `sw_stat_mismatch=1` remains the means of validating the model's
predictions; it is not required to obtain them.

---

## 11. Noise

Thermal noise only:

> v<sub>n,in</sub>² = 4kTγ / g<sub>m</sub>

with γ a constant from the kit. The limitations are worth stating
plainly:

- the GF180MCU tables carry no noise data, so γ cannot vary with bias or
  length as it does in the model;
- flicker noise requires the model's KF and AF, which are not stored;
  at low frequency flicker noise usually dominates, so any
  input-referred figure from this library is the thermal asymptote, not
  a spot noise at audio frequencies;
- gate-resistance noise requires `rgatemod=1` and a layout description,
  which the deck does not supply.

`kit.T` scales 4kT and nothing else. The databases are characterised at
one temperature.

A table may carry the thermal and flicker noise densities of the drain
current, `STH` and `SFL`, which the interface shows and can plot, but the
blocks do not use them, so their noise figures come from γ whatever the
table holds.

---

## 12. Circuit blocks

`moslut/blocks.py`. Each function accepts a `DesignKit`, sizes its
devices through `size()`, and returns a dictionary: `topology`,
`devices` (the full sizing per instance), `warnings`, `assumptions`, and
scalar metrics in SI units.

### 12.1 Ratio form

Gain is expressed in the table's own ratios rather than in absolute
quantities:

```
common source, current-source load:
    A_v = −(g_m/I_D)₁ / ( (g_ds/I_D)₁ + (g_ds/I_D)₂ )
```

This is identical to −g<sub>m1</sub>(r<sub>o1</sub> ∥ r<sub>o2</sub>) with the
branch current cancelled analytically, and the two agree to nine
significant figures. It is also the substance of the methodology: gain
is a function of inversion level and length, independent of the
absolute current.

### 12.2 Diode-connected bias

A diode-connected device has V<sub>DS</sub> = V<sub>GS</sub>, so its drain
voltage is not a free input. `diode_bias()` solves the fixed point

```python
brentq(lambda v: lookup_by_gmid(gm_id, L=L, VDS=v)["VGS"] − v, lo, hi)
```

which converges rapidly because V<sub>GS</sub> depends weakly on
V<sub>DS</sub>. For the PFET at g<sub>m</sub>/I<sub>D</sub> = 10 V⁻¹, L = 1 µm
the solution is 0.9402 V. Current mirrors, diode loads and the 5T OTA
require this value before any device can be sized.

The small-signal conductance of a diode-connected device is
g<sub>m</sub> + g<sub>ds</sub>. Where its source is on a rail, as for a
diode load or the mirror device of the 5T OTA, its source and bulk are
both at AC ground, so v<sub>bs</sub> = 0 and g<sub>mb</sub> plays no
part, and the blocks don't add it. They did add it before this was
corrected, and on the GF180MCU tables, at the defaults of the
interface's Circuit blocks panel, this made the conductance of the
NFET diode load 692.5 µS rather than 501.7 µS, and put the mirror pole
of the 5T OTA of the README at 161.9 MHz rather than 109.9 MHz, with a
phase margin of 85.9° rather than 83.9°.

### 12.3 Topologies

| block | reports |
|---|---|
| `current_mirror` | systematic copy error, output compliance, output resistance, matching |
| `diode_load` | voltage drop and small-signal conductance |
| `common_source` | gain, bandwidth, swing and noise for resistive, current-source and diode loads |
| `source_follower` | gain and the loss due to body effect |
| `differential_pair` | G<sub>m</sub>, linear range, offset |
| `cascode_stage` | output resistance, gain boost, headroom, non-dominant pole |
| `ota_5t` | gain, GBW, slew rate, phase margin, ICMR, output swing, offset |
| `telescopic_ota` | as above, with cascoded input and load branches |

### 12.4 Bias resolution

**Current mirror.** The output device is not sized independently; it
shares the input device's V<sub>GS</sub> by construction, and its current
is read from the table at the actual output bias:

```
I_out = (I_D/W)(V_GS = V_GS,in, V_DS = V_DS,out) · W_out,eff
```

The result is the systematic error due to V<sub>DS,out</sub> ≠ V<sub>DS,in</sub>,
which vanishes only at the diode drop. Every bias-dependent quantity of
the output device is re-derived at its own bias.

**Cascode.** The cascode's source is the input device's drain. With the
bulk at the rail its body bias is V<sub>DS,in</sub>; `cascode_stage()`
applies this by default and clips to the characterised V<sub>SB</sub>
ceiling with a warning.

**Differential pair in an OTA.** The pair's source is the tail node,
V<sub>tail</sub> above the rail, with the bulk at the rail. Its body bias
is V<sub>tail</sub>. On the reference OTA this shifts the input pair's
V<sub>GS</sub> by 0.11 V and the input common-mode range by 0.1 V relative
to an analysis at zero body bias. The blocks apply it by default;
`VSB_in=0` selects a pair in its own well.

**5T OTA.** The bias resolves without circularity in the order

1. V<sub>drop,load</sub> = `diode_bias(load)`;
2. V<sub>out,DC</sub> = V<sub>DD</sub> − V<sub>drop,load</sub>;
3. tail device sized at the chosen V<sub>tail</sub>;
4. V<sub>DS,in</sub> = V<sub>out,DC</sub> − V<sub>tail</sub>; input pair sized
   at body bias V<sub>tail</sub>;
5. load pair sized at the diode drop.

V<sub>tail</sub> is a design choice; V<sub>ICM</sub> is an output.

### 12.5 Output limits

An n-type stack is limited from below by its own headroom and from
above by its load; a p-type stack the reverse. Limits are ordered by
value before labelling, so `V_out_min` is the minimum for either
polarity.

### 12.6 Node capacitance

The capacitance at the output of the common-source stage is the sum of
what every device connected to it puts there, each read through
`design.cap()` (§6.1), which is the load capacitance C<sub>L</sub>,
the driver's C<sub>db</sub> and C<sub>gd</sub>, and the load device's
own capacitance, which for a current-source load is its C<sub>db</sub>
and C<sub>gd</sub>, as its gate is at AC ground and its drain is on the
output, and for a diode load is its C<sub>db</sub>, C<sub>gs</sub> and
C<sub>gb</sub>, as its gate is the output and its source and bulk are
at AC ground (its C<sub>gd</sub> joins two points of the same node, so
it doesn't count). The load's gate terms were left out before this was
corrected, and on the GF180MCU tables, at the panel's defaults, the
diode-loaded NFET stage had a C<sub>out</sub> of 1406 fF rather than
2784 fF and a GBW of 67.90 MHz rather than 34.30 MHz, while with a
current-source load C<sub>out</sub> moves only from 1396 fF to
1427 fF. At the input,
C<sub>in</sub> = C<sub>gs</sub> + C<sub>gb</sub> + C<sub>gd</sub>(1 + |A<sub>v</sub>|),
so the gate-drain term carries the Miller effect (§6.2).

The outputs of the 5T and telescopic OTAs are summed in the same way,
while some smaller terms are still left out at other nodes, which are
the C<sub>gs</sub> of the source follower's device (between its output
and its gate), the C<sub>gd</sub> of the input device at the middle
node of the cascode, and the gate-bulk and gate-drain terms at the
mirror node of the 5T OTA, so the poles of these nodes come out
somewhat high.

---

## 13. Design-space search

`moslut/search.py`. The module is topology-agnostic: it accepts any
callable mapping a point to a result dictionary.

### 13.1 Exhaustive enumeration

The search enumerates the grid rather than running an optimiser, for
four reasons.

1. The objective is continuous but not differentiable. Inversion of
   g<sub>m</sub>/I<sub>D</sub> is a root find on piecewise-linear
   interpolants blended across grid corners; every grid plane is a
   gradient discontinuity. Finite-difference gradients stall.
2. The feasible region has hard boundaries. An unreachable target
   raises; there is no smooth penalty to extrapolate. A grid handles
   this with exception capture, while a gradient method requires a
   barrier that distorts the optimum.
3. L is discrete: 74 characterised lengths. A continuous optimum is
   rounded to one of them regardless.
4. The enumerated table is the product. The Pareto front and the
   contour map are what a designer uses; an optimiser discards them.
   The 4662 OTA evaluations of the example complete in about fifteen
   seconds.

One-dimensional constraint satisfaction along a monotone variable —
the inversion level that yields exactly a specified bandwidth at a
given length — is solved by Brent's method in `solve_for()`.

### 13.2 Interface

Constraints are a dictionary of ranges, `{"GBW": (10e6, None)}`.
Failed evaluations are recorded rather than dropped, so the table stays
rectangular and `grid()` can reshape it for a contour plot with NaN
marking the infeasible region. When no point is feasible the error
reports the pass count of each constraint individually.

---

## 14. Process corners

`moslut/corners.py`.

### 14.1 Corners are not an axis

Each section of the model file — `typical`, `ff`, `ss`, `fs`, `sf` —
defines the same subcircuit names, so ngspice loads one at a time, and
`.lib` is resolved before `.control` executes. One netlist per corner
is required, and `moslut characterise` writes one for each corner of
the profile.

Independently of that constraint, a corner is not a coordinate to
interpolate between. The design question is whether specification is
met at every corner, which is an envelope.

### 14.2 Envelopes

`CornerSet` loads one `DesignKit` per corner. `worst_case()` evaluates
a block at each and reports, for every metric, the minimum, maximum,
nominal value, spread, and the corner responsible for each extreme. A
corner at which the design cannot be biased is recorded rather than
treated as an error.

Across `typical`, `ff` and `ss` the diode drop of a 1:2 NFET mirror at
g<sub>m</sub>/I<sub>D</sub> = 10 V⁻¹ and L = 1 µm spans 0.73 V to 0.94 V
while V* does not change — as it must not, being 2/(g<sub>m</sub>/I<sub>D</sub>)
and therefore a design input. That invariant is a useful check on any
corner run.

---

## 15. Verification

The databases are not tracked in version control, and the test suite
does not need them: everything but the tests marked `slow` runs on a
synthetic device, and those are skipped when `data/` is absent.

### 15.1 Synthetic device

`tests/conftest.py` constructs a database on the same axes with the same
quantities from a closed-form EKV-style law:

> I<sub>D</sub> = 2nµC<sub>ox</sub>(W/L)φ<sub>t</sub>² ln²(1 + exp((V<sub>GS</sub>−V<sub>TH</sub>)/2nφ<sub>t</sub>)) · (1 + λV<sub>DS</sub>/L)

with g<sub>m</sub> obtained by analytic differentiation. The law makes
g<sub>m</sub>/I<sub>D</sub> analytically invertible, monotone decreasing, and
bounded by 1/(nφ<sub>t</sub>), matching the characterised devices
qualitatively while permitting exact assertions.

The synthetic device reproduces the properties on which the library's
correctness depends: capacitance-matrix rows sum to zero; the intrinsic
C<sub>gd</sub> collapses in saturation, so the Miller failure of §6.2 is
demonstrable; the NFET and PFET width offsets have opposite signs.

### 15.2 Properties asserted

- the corner solve meets its target to 10⁻⁹, and its error against the
  continuous law shrinks as the V<sub>GS</sub> grid is refined;
- at a grid point `lookup_by_gmid` equals the corner solve exactly, and
  at a midpoint equals the mean of two corner solves;
- W<sub>eff</sub> · (I<sub>D</sub>/W) = I<sub>D</sub>, g<sub>m</sub> = (g<sub>m</sub>/I<sub>D</sub>) · I<sub>D</sub>,
  g<sub>ds</sub> = g<sub>m</sub>/(g<sub>m</sub>/g<sub>ds</sub>);
- ratio-form gain equals G<sub>m</sub>R<sub>out</sub> to nine digits;
- every quantity in `available_quantities` is returned by both query
  paths and can be plotted;
- the mirror's output device is self-consistent at its own bias;
- an OTA's input pair carries the tail body bias by default;
- the kit's overlap constant is not added to a database that already
  carries the term.

Tests against the characterised databases are marked `slow`, skip when
`data/` is absent, and pin the reference OTA's operating point.

---

## 16. Assumptions, collected

Each block records the assumptions that applied in `result["assumptions"]`.

**Approximations in the analysis**

1. Single dominant pole for f<sub>3dB</sub> and GBW. At the output of
   the common-source stage every device on the node contributes its
   capacitance, the load device included, while the source follower,
   the cascode and the mirror node of the 5T OTA still leave some
   smaller terms out (§12.6). The 5T OTA's phase margin includes the
   mirror pole only.
2. V* = 2/(g<sub>m</sub>/I<sub>D</sub>) as the headroom metric; optimistic in
   strong inversion, pessimistic in weak. V<sub>dsat</sub> is reported
   alongside.
3. Both load devices of the 5T OTA at the diode drop, exact at zero
   differential input.
4. Square-law upper ICMR bound, V<sub>D</sub> ≥ V<sub>G</sub> − V<sub>TH</sub>,
   with the model's bias-dependent V<sub>TH</sub>.
5. Ideal current sources in `differential_pair` and `cascode_stage`.
6. Telescopic headroom allocated as V* + 50 mV per device rather than
   solved.

**Not modelled**

7. Flicker noise, gate resistance, bias-dependent γ (§11).
8. Temperature. Unlike corners, temperature can be swept within one
   `.control` block.
9. AC-derived f<sub>T</sub>; both `ft` and `ft_est` are g<sub>m</sub>/2πC estimates.

**Layout-dependent**

10. Junction capacitance assumes n<sub>f</sub> = 1 with unshared diffusions (§6.3).
11. The width offset assumes n<sub>f</sub> = 1; it is 2n<sub>f</sub> · WINT in general.

**Numerical**

12. Interpolation error is not bounded; length interpolation is linear
    over a geometric axis (§7.3).
13. Mismatch coefficients are read from the model but not validated
    against Monte Carlo.

**Tables with fewer arrays**

14. On a table without g<sub>mb</sub>, the blocks take g<sub>mb</sub> = 0
    and say so in a warning that names the table and the metrics that
    move, with the direction they move in (a follower's gain and output
    resistance come out high, a cascode's output resistance and gain
    boost low), and they leave out the metrics that report
    g<sub>mb</sub> itself. A diode-connected device whose source is on a
    rail needs no g<sub>mb</sub>, as its source and bulk are at the same
    AC ground (§12.2).
15. On a table with only the intrinsic capacitance matrix, the
    capacitance-dependent metrics are optimistic unless `kit.cgdo_*` or
    `C_*_extra` supply what is missing, and on a table with no
    capacitance they are left out (§6.2).
16. On a table without V<sub>TH</sub>, `ota_5t` gives only the
    common-mode limit set by its tail, and leaves out the other limit and
    the ICMR.
17. `ft_in` divides g<sub>m</sub> by C<sub>gg,total</sub> on every
    table that can give it, and by the intrinsic C<sub>gg</sub>, with a
    warning that the result is optimistic, only on a table that cannot
    (§6.2).
18. On a table without V<sub>dsat</sub>, the validity mask takes
    V<sub>ov</sub> as the saturation voltage, and on one without either
    it takes V*, which is the most conservative of the three (§9).
19. A total capacitance assembled from its parts leaves out the
    gate-bulk overlap, and C<sub>gb,total</sub> is used only when it is
    stored (§6.1).
20. The Pelgrom constants and the supply that a table records are not
    used by `DesignKit`, which takes them as arguments of its own, with
    the GF180MCU coefficients as the defaults (§10).

---

## 17. References

1. F. Silveira, D. Flandre and P. G. A. Jespers, "A g<sub>m</sub>/I<sub>D</sub>
   based methodology for the design of CMOS analog circuits and its
   application to the synthesis of a silicon-on-insulator micropower
   OTA," *IEEE J. Solid-State Circuits*, vol. 31, no. 9, pp. 1314–1319,
   Sep. 1996.
2. P. G. A. Jespers and B. Murmann, *Systematic Design of Analog CMOS
   Circuits Using Pre-Computed Lookup Tables*. Cambridge, U.K.:
   Cambridge University Press, 2017.
3. M. J. M. Pelgrom, A. C. J. Duinmaijer and A. P. G. Welbers, "Matching
   properties of MOS transistors," *IEEE J. Solid-State Circuits*,
   vol. 24, no. 5, pp. 1433–1440, Oct. 1989.
4. C. C. Enz, F. Krummenacher and E. A. Vittoz, "An analytical MOS
   transistor model valid in all regions of operation and dedicated to
   low-voltage and low-current applications," *Analog Integrated
   Circuits and Signal Processing*, vol. 8, pp. 83–114, 1995.
5. BSIM Group, *BSIM4 Technical Manual*, University of California,
   Berkeley.
6. GlobalFoundries, *GF180MCU Open Source PDK*, model file
   `sm141064.spice`.
