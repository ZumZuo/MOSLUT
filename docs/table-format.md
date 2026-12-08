# The table format

This page describes what a moslut table holds, for anyone who would like
to bring their own data from ngspice, Spectre or any other simulator,
along with how such a table is written, how it is checked and what each
feature of moslut needs from it.

## Contents

1. [Objective](#1-objective)
2. [The file](#2-the-file)
3. [Conventions](#3-conventions)
4. [The quantities](#4-the-quantities)
5. [Capacitance, parts or totals](#5-capacitance-parts-or-totals)
6. [The description](#6-the-description)
7. [Writing a table](#7-writing-a-table)
8. [Checking a table](#8-checking-a-table)
9. [What each feature needs](#9-what-each-feature-needs)
10. [References](#10-references)

---

## 1. Objective

A table is the characterisation of one device at one process corner,
on a four-dimensional grid of channel length, body bias, drain voltage
and gate voltage, which is stored in a single file. The device is an
n-channel or a p-channel Metal-Oxide-Semiconductor Field-Effect
Transistor (MOSFET), which we call an NFET or a PFET.
Everything in moslut that comes after the file (the lookups by
g<sub>m</sub>/I<sub>D</sub>, the operating-point calculator, the circuit
blocks, the plots and the browser interface) reads the table through
`MOSLUT` and never needs to know which simulator or which Process Design
Kit (PDK) produced the numbers. Therefore, we treat the format of the
file as the contract between a simulator and the rest of the package, so
a table built by moslut's own ngspice characterisation and one written
with `write()` from another simulator's output are the same thing, as
long as both follow the conventions described here.

A table needs very little, which is whether the device is an NFET or a
PFET, its four axes, the width the device was simulated at and three
arrays on the grid (the drain current, the transconductance and the
output conductance), and everything else is optional. A feature that
needs an array the table does not carry either works without it or
says which array and which table it lacks, so a small table can already
be used for sizing by g<sub>m</sub>/I<sub>D</sub>, and the rest can be
added as far as the simulator allows. This is shown for each feature in
Section 9.

The format is defined in `moslut/database.py`, whose module docstring is
the short version of this page, and the same module gives us `write()`
to write a table, `describe()` to read its description without loading
its data and `check()` to report what it offers and what looks wrong with
it. moslut builds its own tables from a PDK profile with ngspice
([ngspice.md](ngspice.md)) or with Spectre ([spectre.md](spectre.md)),
a table from another tool can be brought in with the CSV importer,
`moslut import csv` ([importing.md](importing.md)), and any other table
can be written with `write()`, as in Section 7.

---

## 2. The file

A table is a NumPy `.npz` archive, which is the kind of file that
`numpy.savez()` and `numpy.savez_compressed()` write, and the names of
its members are case-sensitive. The axes, the grid arrays and the
geometry are named in upper case (`L`, `ID`, `W_EFF`) and the rest of the
description in lower case (`device_type`, `vdd`). The members that every
table must have are listed in Table 1.

Table 1. The members that a table must have.

| member | what it is |
|---|---|
| `device_type` | `"nfet"` or `"pfet"` |
| `L`, `VSB`, `VDS`, `VGS` | the axes, each 1-D and strictly increasing |
| `W` | the drawn width the device was simulated at, in m |
| `ID`, `GM`, `GDS` | the drain current, the transconductance and the output conductance on the grid |

Every grid array has the shape (len(L), len(VSB), len(VDS), len(VGS))
and is indexed in that order, so `ID[i, j, k, m]` is the drain current
at `L[i]`, `VSB[j]`, `VDS[k]` and `VGS[m]`, and nothing in moslut
reorders the axes. An array saved in another order, such as (L, VDS,
VSB, VGS), still has the right shape whenever the two axes involved have
the same length, which is why `moslut check` looks at the direction in
which the drain current changes along each axis, although this cannot
tell `VGS` from `VDS` (Section 8).

The `VSB` axis should start at 0, as `lookup_by_gmid()` and `size()`
take V<sub>SB</sub> = 0 unless they are told otherwise, as do the
circuit blocks for a device whose source is on a rail, and a query
outside an axis is refused. `L` is the drawn channel length, as on the
instance line, while `L_EFF` is the length the model computes with.

The grid arrays may be stored as float32 or float64. Storing them as
float32 halves the file and the memory the table takes once it is loaded,
as `MOSLUT` keeps the precision the arrays were stored at, and float32
still carries about seven significant digits, against the three or four
that a compact model is good for. The axes and the geometry are always
read as float64, so that a stored length compares equal to the axis it
came from.

Everything else is optional, which covers the other grid arrays of
Section 4, the geometry that the model reports back (`W_EFF` and `NF` as single
numbers, and `L_EFF` and `CGBO` with one value per length) and the rest
of the description in Section 6. A file written with `write()` has
`schema` set to 2, while a file without `schema` is a first-generation
table, as the GF180MCU tables built before this format are, and it is
read in the same way. A table that gives a schema newer than 2 is
refused, as it may hold something that this version of moslut would
misread.

A member that moslut does not know is left alone, so a file can carry
other arrays alongside the table, and `moslut info` lists them
under "Not read by moslut". We never load a pickled object from a table,
so text such as `device_type` has to be stored as a NumPy string, which
is what `numpy.savez()` makes of a Python `str`.

---

## 3. Conventions

### 3.1 Units

We use SI units throughout, so lengths are in metres, voltages in volts,
currents in amperes, conductances in siemens, capacitances in farads,
charges in coulombs and noise densities in A²/Hz. A length of 0.5 µm is
therefore written as 0.5e-6 and a voltage of 600 mV as 0.6. `write()`
refuses a length axis outside 1 nm to 1 mm, a width outside 1 nm to
0.1 m and a voltage axis that reaches beyond 1 kV, which catches the
usual slip of giving micrometres where metres belong, and `check()` warns
when the current density or g<sub>m</sub>/I<sub>D</sub> is not one that a
MOSFET can have (Section 8).

### 3.2 Signs

Both polarities are stored as positive magnitudes on source-referenced
axes. For a PFET, `VGS` means V<sub>SG</sub>, `VDS` means V<sub>SD</sub>
and `VSB` means V<sub>BS</sub>, so a positive `VSB` is a reverse bias of
the source junction for either device, and `ID`, `GM`, `GDS`, `GMB`,
`VTH` and `VDSAT` are positive exactly as they are for an NFET. A
simulator may give the drain current and the threshold voltage of a PFET
with a negative sign, which has to be removed before the table is
written, as moslut sizes both devices with one code path and only brings
the polarity back when it works out node voltages in `DesignKit.rail()`.
The other arrays of a PFET (`VOV`, `VDSEFF`, `ISUB`, `QINV`, the charges
and the capacitance matrix) keep the signs they would have for an NFET,
which is how BSIM reports them in ngspice, so in the GF180MCU PFET table
`QG` is positive and `QD`, `QS` and `QB` are negative, as they are for
the NFET. The capacitances follow a convention of their own, which is
described in Section 5.

### 3.3 The width

Currents, conductances, capacitances, charges and noise densities are
those of the whole device at the width `W`, and not per unit width. The
per-width quantities (`id_w`, `gm_w`, `gds_w` and `cgg_w`) are formed in
moslut by dividing by the effective width, and when a device is sized,
`size()` scales I<sub>D</sub>, g<sub>m</sub>, g<sub>ds</sub> and
r<sub>o</sub> by the ratio of the sized effective width to the effective
width the table was simulated at. The other width-dependent entries of
its result (the capacitances, the charges, g<sub>mb</sub> and the noise
densities) are still at the simulated width, and they are scaled with
`design.scale_to_width()`, or with `design.cap()` for a capacitance. The
three numbers involved are

- `W`, the drawn width, which is the one on the instance line,
- `W_EFF`, the width the model computes with, which for the Berkeley
  Short-channel IGFET Model (BSIM) is W − 2·NF·WINT, and which is taken
  to be `W` when the table does not give it,
- `NF`, the number of fingers, which is taken to be 1 when the table
  does not give it.

The difference between `W` and `W_EFF` is taken as a fixed offset, so the
drawn width of a sized device is its effective width plus that offset,
and the reasoning behind this is given in
[DESIGN.md §5](../DESIGN.md#5-drawn-and-effective-width).

---

## 4. The quantities

Every array that a table can carry on the grid is listed in Table 2,
grouped as `database.QUANTITIES` groups them. In moslut each one is asked
for by its name in lower case, so the array `GMB` is `lut.get("gmb")` or
`op["gmb"]`, and only the three in the first group are required.

Table 2. The grid arrays.

| group | array | unit | meaning |
|---|---|---|---|
| required | `ID` | A | drain current |
| | `GM` | S | transconductance |
| | `GDS` | S | output conductance |
| bias | `GMB` | S | body transconductance |
| | `VTH` | V | threshold voltage |
| | `VOV` | V | effective gate overdrive (`vgsteff` in BSIM) |
| | `VDSAT` | V | the model's saturation voltage |
| | `VDSEFF` | V | the model's effective drain voltage |
| | `ISUB` | A | impact-ionisation substrate current |
| | `QINV` | C | inversion charge |
| matrix | `CGG` `CGD` `CGS` `CGB` | F | the gate row of the intrinsic capacitance matrix C<sub>xy</sub> = ∂Q<sub>x</sub>/∂V<sub>y</sub> |
| | `CDG` `CDD` `CDS` `CDB` | F | the drain row |
| | `CSG` `CSD` `CSS` `CSB` | F | the source row |
| | `CBG` `CBD` `CBS` `CBB` | F | the bulk row |
| charge | `QG` `QD` `QS` `QB` | C | gate, drain, source and bulk charge |
| extrinsic | `CGDO` | F | gate-drain overlap capacitance |
| | `CGSO` | F | gate-source overlap capacitance |
| | `CAPBD` | F | drain-bulk junction capacitance |
| | `CAPBS` | F | source-bulk junction capacitance |
| total | `CGG_TOT` | F | total gate capacitance |
| | `CGD_TOT` | F | total gate-drain capacitance |
| | `CGS_TOT` | F | total gate-source capacitance |
| | `CGB_TOT` | F | total gate-bulk capacitance |
| | `CDB_TOT` | F | total drain-bulk capacitance |
| | `CSB_TOT` | F | total source-bulk capacitance |
| noise | `STH` | A²/Hz | thermal noise density of the drain current |
| | `SFL` | A²/Hz | flicker noise density of the drain current at 1 Hz |

The geometry along the length axis has one value per entry of `L`, as
shown in Table 3.

Table 3. The arrays along the length axis.

| array | unit | meaning |
|---|---|---|
| `L_EFF` | m | effective channel length |
| `CGBO` | F | gate-bulk overlap capacitance, which is the model's CGBO times L<sub>eff</sub>, so it scales with the length rather than the width |

From the arrays a table carries, moslut derives the quantities in
Table 4. Each of them is offered only when the table carries everything
it is computed from, so a table without `GMB` has no `gmb_gm`, and one
without `CGG` has neither `cgg_w` nor `ft_est`. They are worked out after
interpolation, from the interpolated arrays, so that an operating point
satisfies its own algebra
([DESIGN.md §7.2](../DESIGN.md#72-derivation-after-interpolation)).

Table 4. The derived quantities.

| name | definition | needs |
|---|---|---|
| `gm_id` | g<sub>m</sub>/I<sub>D</sub> | `GM`, `ID` |
| `gm_gds` | g<sub>m</sub>/g<sub>ds</sub> | `GM`, `GDS` |
| `gds_id` | g<sub>ds</sub>/I<sub>D</sub> | `GDS`, `ID` |
| `id_w`, `gm_w`, `gds_w` | I<sub>D</sub>, g<sub>m</sub> and g<sub>ds</sub> per effective width | `ID`, `GM`, `GDS` |
| `ro` | 1/g<sub>ds</sub> | `GDS` |
| `vstar` | V* = 2 I<sub>D</sub>/g<sub>m</sub> | `ID`, `GM` |
| `cgg_w` | C<sub>gg</sub> per effective width | `CGG` |
| `ft_est` | g<sub>m</sub>/(2π C<sub>gg</sub>), with the intrinsic C<sub>gg</sub> | `GM`, `CGG` |
| `gmb_gm` | g<sub>mb</sub>/g<sub>m</sub> | `GMB`, `GM` |
| `cgg_tot` to `csb_tot` | the totals, when they are not stored | their parts (Section 5.3) |
| `ft` | g<sub>m</sub>/(2π C<sub>gg,tot</sub>) | `GM`, and `CGG_TOT` or its parts |

The noise densities `STH` and `SFL` scale with the width as a current
does, and the interface shows them in its Noise section and can plot
them when a table carries them, while the noise figures of the circuit
blocks still come from the kit's constant γ
([DESIGN.md §11](../DESIGN.md#11-noise)).

---

## 5. Capacitance, parts or totals

A table can hold its capacitances in two forms, which we call the parts
and the totals, and it may carry either of them or both.

### 5.1 The parts

This is what a BSIM model reports in ngspice, and what the deck of
`moslut characterise` saves. We have the intrinsic matrix
C<sub>xy</sub> = ∂Q<sub>x</sub>/∂V<sub>y</sub> (`CGG` to `CBB`) with the
signs that the model gives, where the diagonal entries are positive and
the other entries of the gate row negative over most of the bias range,
and every row sums to zero, as charge is conserved. Separately from the
matrix, and as positive values, we have the gate overlap capacitances
`CGDO` and `CGSO` and the junction capacitances `CAPBD` and `CAPBS`.

The parts are only complete with the overlaps, as the intrinsic
gate-drain term falls to about zero in saturation. On the GF180MCU NFET
at g<sub>m</sub>/I<sub>D</sub> = 15 V⁻¹, L = 1 µm and
V<sub>DS</sub> = 1.2 V it is 1.6 × 10⁻¹⁹ F, while the gate-drain overlap
is 4.3 × 10⁻¹⁶ F, so a table with the matrix alone loses almost all of
the Miller effect and gives bandwidths that are optimistic
([DESIGN.md §6.2](../DESIGN.md#62-consequence-for-circuit-analysis)).

### 5.2 The totals

A total is the positive capacitance between two terminals with the
overlap already included, and for the drain-bulk and source-bulk totals
the junction as well. There are six of them, which are `CGG_TOT` (the
whole gate capacitance), `CGD_TOT`, `CGS_TOT`, `CGB_TOT`, `CDB_TOT` and
`CSB_TOT`.

The totals are a form that a table may carry, for example when it comes
from a CSV export of a tool that adds the parts up itself, and they are
also the form that moslut's own Spectre path stores
([spectre.md](spectre.md), section 7). BSIM4 in Spectre reports the
matrix C<sub>xy</sub> = ∂Q<sub>x</sub>/∂V<sub>y</sub> with its signs,
where the gate terms `cgg`, `cgd`, `cgs` and `cgb` already include the
overlap, and it reports the junction capacitances `cjd` and `cjs` apart
from the matrix (this is from the Spectre manuals and from Spectre
output that others have published, as the Spectre path has not been
tested against a live Spectre). Therefore, the Spectre path assembles
the six totals from these, as

```
CGG_TOT = cgg            CGD_TOT = -cgd          CGS_TOT = -cgs
CGB_TOT = |cgb|          CDB_TOT = cjd - cdb     CSB_TOT = cjs - csb
```

rather than storing Spectre's gate terms under the intrinsic names.
moslut has no importer for the `.mat` files of Jespers and Murmann [1].

A capacitance that already includes the overlap must not be stored under
the intrinsic names (`CGD`, `CGS` and so on), as moslut takes those to be
the bare charge-model terms, so it would add `CGDO` to them a second time
or, without `CGDO`, report the bandwidths as optimistic. In the same
way, a node total such as the whole capacitance at the drain,
C<sub>dd</sub>, or at the source, C<sub>ss</sub>, is not a capacitance
between two terminals, as it also holds the gate overlap and the other
junction, so it has no counterpart among the six totals and must not be
stored as `CDB_TOT` or `CSB_TOT`.

### 5.3 Assembling a total from the parts

When a total is not stored and every one of its parts is, moslut
assembles it as

```
CGD_TOT = |CGD| + CGDO              (1)
CGS_TOT = |CGS| + CGSO              (2)
CDB_TOT = |CDB| + CAPBD             (3)
CSB_TOT = |CSB| + CAPBS             (4)
CGG_TOT = |CGG| + CGSO + CGDO       (5)
```

where every part enters as its magnitude, since the off-diagonal terms of
the intrinsic matrix are negative by convention and the physical
capacitance is the sum of the magnitudes. In (5) we leave out the
gate-bulk overlap `CGBO`, as on the GF180MCU NFET it runs from
2.8 × 10⁻²⁰ F at the shortest length to about 10⁻¹⁸ F at the longest,
which at either end is about five orders of magnitude below the gate
capacitance, and it scales with the length rather than the width.
`CGB_TOT` has no such rule, as the grid arrays have no gate-bulk overlap
to add to `CGB`, so it is used only when it is stored.

### 5.4 Stored and assembled totals

A total that is stored is used as it is, even when its parts are stored
too, and one that is not stored is assembled with (1) to (5) when all of
its parts are there. A table may also mix the two, storing `CGG_TOT` and
leaving the other totals to their parts, for example.
`lut.available_totals` gives the form each total comes in, as the name of
the total against None when it is stored, or against the parts it is
assembled from.

The transit frequency is formed from the gate capacitance in two ways,

```
ft     = gm / (2π · CGG_TOT)        (6)
ft_est = gm / (2π · CGG)            (7)
```

where (6) is offered when the table can give `CGG_TOT`, stored or
assembled, and (7) when it carries the intrinsic `CGG`. On the GF180MCU
NFET at the bias of Section 5.1 they are 627 MHz and 728 MHz,
respectively, and both are estimates from the low-frequency capacitance
rather than an f<sub>T</sub> taken from an AC analysis.

### 5.5 What is checked

`check()` looks at the capacitances in three ways. Each row of the
intrinsic matrix has to sum to zero to within 10⁴ times the epsilon of
the storage type, so that a float32 table is judged against its own
round-off, and a row is only flagged when its absolute residual is above
10⁻²¹ F as well. The diagonal entries are expected to be positive and
the other entries of the gate row negative, where only these are judged,
as the other off-diagonal terms (`CDS` and `CSD` among them) do change
sign with the bias in a real model, and even these have the other sign
in places (on the GF180MCU NFET `CDD` is negative and `CGD` positive at
about 14 % and 17 % of the points where their magnitude is above
10⁻¹⁸ F), so a sign is only flagged when it is wrong at more than 95 %
of those points. Lastly, the overlaps, the junctions and the
totals must not be negative at more than 1 % of the grid.

---

## 6. The description

The description is the set of single values that say what the table is,
which `write()` takes as the dictionary `meta`, with the keys in Table 5
matched without regard to case. Only `device_type` and `W` are
required, and the rest is recorded when it is given.

Table 5. The description.

| member | key in `meta` | meaning |
|---|---|---|
| `device_type` | `device_type` | `"nfet"` or `"pfet"` |
| `technology` | `technology` | the PDK the device belongs to |
| `device` | `device` | the device's name as a person would say it |
| `model` | `model` | the model or subcircuit name the simulator was given |
| `corner` | `corner` | the process corner |
| `W` | `W` | the drawn width the device was simulated at, in m |
| `W_EFF` | `W_eff` | the width the model computes with, in m |
| `NF` | `nf` | the number of fingers |
| `vdd` | `vdd` | the nominal supply for this device, in V |
| `temperature` | `temperature` | the simulation temperature, in °C |
| `avt` | `avt` | the threshold mismatch coefficient of one device, in V·m |
| `abeta` | `abeta` | the current-factor mismatch coefficient of one device, in m |
| `mismatch_dl` | `mismatch_dl` | the length subtracted to get the mismatch area, in m |
| `mismatch_dw` | `mismatch_dw` | the width subtracted to get the mismatch area, in m |
| `simulator` | `simulator` | the simulator and its version |
| `source` | `source` | where the numbers came from |
| `profile` | `profile` | the PDK profile the table was built from |
| `profile_sha256` | `profile_sha256` | the hash of that profile |
| `created` | `created` | the date and time the table was written, in UTC |
| `generator` | `generator` | the moslut version that wrote it |
| `notes` | `notes` | anything else worth keeping |

### 6.1 What moslut does with it

The name of the table in messages, `lut.label`, is `device`, or `model`
when there is no `device`, or the file's name without its extension
when there is neither, followed by the corner in brackets when one is
recorded, as in "my_nfet (typical)". `corner` is taken as "unspecified"
when the table does not give it, which `moslut check` notes, and `W_EFF`
and `NF` are taken to be `W` and 1 when they are absent (Section 3.3).

`vdd` and `temperature` are read into `lut.vdd` and `lut.temperature`.
The temperature sets the q/kT limit that `check()` holds
g<sub>m</sub>/I<sub>D</sub> to, and when it is not recorded we take
−40 °C, where that limit is at its highest. The supply is reported by
`moslut check`, and `DesignKit` and `moslut ui` take it as
V<sub>DD</sub> unless one is given (`VDD=` and `--vdd`).

### 6.2 The Pelgrom constants

`avt` and `abeta` are the coefficients of Pelgrom's law [2] for one
device, so that

```
σ(V_TH) = avt   / √((L − mismatch_dl)(W − mismatch_dw))       (8)
σ(β)/β  = abeta / √((L − mismatch_dl)(W − mismatch_dw))       (9)
```

and the difference between two matched devices is √2 times larger. The
two offsets describe the mismatch area that the PDK uses in place of the
drawn area, which for the GF180MCU 3.3 V devices is
(L − 150 nm)(W + 100 nm), so `mismatch_dl` is 150e-9 and `mismatch_dw` is
−100e-9 there ([DESIGN.md §10](../DESIGN.md#10-mismatch)). The constants
a table records are read into `lut.constants` and shown by `moslut info`,
and `DesignKit` takes each device's constants from its table, unless
they are given as arguments (`avt_n`, `avt_p`, `abeta_n`, `abeta_p`,
`mismatch_dl` and `mismatch_dw`), which then win. A kit whose tables
record none and which is given none has no mismatch data, so the
mismatch figures raise `MissingQuantity` and the blocks leave them out
with a warning.

### 6.3 Provenance

`simulator`, `source` and `notes` say where the numbers came from, which
matters as soon as a table is shared. `write()` fills in `created` with
the date and time in UTC, such as "2026-12-07T21:04:13Z" (a table
written by an earlier version gives the date alone), and `generator`
with the moslut version, such as "moslut 0.2.0", unless they are
given. `moslut characterise` records
the `Command:` line of the RAW file's header as `simulator`, which
ngspice fills with its name, version and build date, and as `source`
the profile it wrote the deck from, such as "ngspice deck written by
moslut from the profile gf180mcu.toml", with the name and the SHA-256
of the profile in `profile` and `profile_sha256`, so a table can be
traced back to the exact profile that built it. The hash is taken with
the lines of the profile ended in `\n`, so that a copy with the line
endings of Windows (`\r\n`) gives the same one. A table built from a
RAW file alone records the name of the RAW file with the title of its
first plot as `source`, where any directory in the title is left out,
and the Spectre path records Spectre's version line as `simulator` and
the deck's folder as `source` (or the profile, when the deck was a
temporary one). A table from another simulator can leave `profile` and
`profile_sha256` out. All of these are read into `lut.provenance`, and
`moslut info` prints them.

---

## 7. Writing a table

To write a table, we give `database.write()` the axes, the arrays and the
description as dictionaries. In the example below the arrays come from
the Enz-Krummenacher-Vittoz (EKV) interpolation formula [3] for a 10 µm
wide NFET, which stands in for a simulator so that the example runs on
its own, and in practice they would be read from the simulator's output
and arranged on the grid in the same way.

```python
import numpy as np
from moslut import database

L = np.array([0.5e-6, 1e-6, 2e-6])     # m
VSB = np.array([0.0, 0.4, 0.8])        # V
VDS = np.linspace(0.1, 1.8, 18)        # V
VGS = np.linspace(0.0, 1.8, 181)       # V, in steps of 10 mV

# Every grid array is indexed [L, VSB, VDS, VGS], which is what
# meshgrid gives with indexing="ij".
l, vsb, vds, vgs = np.meshgrid(L, VSB, VDS, VGS, indexing="ij")

# In place of a simulator we use the EKV interpolation formula for a
# 10 um wide NFET, so that the example runs on its own.
W = 10e-6
n, ut, kp = 1.3, 0.0259, 200e-6
vth = 0.45 + 0.4 * (np.sqrt(0.7 + vsb) - np.sqrt(0.7))
lam = 0.05e-6 / l
x = (vgs - vth) / (2 * n * ut)
f = np.logaddexp(0, x)                 # ln(1 + e^x)
i_spec = 2 * n * kp * (W / l) * ut**2

ID = i_spec * f**2 * (1 + lam * vds)
GM = i_spec * f / (n * ut) / (1 + np.exp(-x)) * (1 + lam * vds)
GDS = i_spec * f**2 * lam

database.write(
    "my_nfet.npz",
    axes={"L": L, "VSB": VSB, "VDS": VDS, "VGS": VGS},
    arrays={"ID": ID, "GM": GM, "GDS": GDS, "VTH": vth},
    meta={
        "device_type": "nfet",
        "W": W,
        "device": "my_nfet",
        "corner": "typical",
        "vdd": 1.8,
        "temperature": 27,
        "source": "the EKV formula, as an example",
    },
)
```

The table then loads like any other, and a quantity that it does not
carry is refused with the array and the table named:

```python
from moslut import MOSLUT

lut = MOSLUT.load("my_nfet.npz")
dev = lut.size(ID=50e-6, gm_id=15, L=1e-6, VDS=0.9)

dev["W"], dev["gm_gds"]     # (5.59e-05, 313.5)
dev["gmb"]                  # MissingQuantity: The my_nfet (typical) table does not carry gmb.
```

The names of the axes, the arrays and the `meta` keys are matched without
regard to case, and `dtype` sets the storage precision of the grid
arrays, which is float32 unless `dtype="float64"` is given. The file is
written under its name with `.partial` added and renamed once it is
complete, so an interrupted write doesn't leave half a file behind, and
`write()` returns the path that was written.

Before it writes anything, `write()` checks the structure of the table,
and a table that fails is not written. It refuses

- an axis that is missing, given twice or not one of L, VSB, VDS and VGS,
- an axis that is empty, not 1-D, not finite or not strictly increasing,
- a length axis outside 1 nm to 1 mm and a voltage axis beyond 1 kV,
- an array name it does not know, an array given twice, an array of the
  wrong shape and one that does not hold real numbers,
- a table without `ID`, `GM` or `GDS`,
- a `meta` key it does not know, a key given twice and a number that
  is not finite,
- a `meta` without `device_type` or `W`, a `device_type` other than
  "nfet" and "pfet", a width outside 1 nm to 0.1 m, an `nf` below 1 and
  a `vdd` that is not between 0 and 1 kV,
- a `dtype` other than float32 and float64.

Each refusal is a ValueError that says what is wrong and, in most cases,
how to put it right, while a `dtype` name that NumPy does not know at all
is refused by NumPy with a TypeError. For example, the lengths of the
example given in micrometres, a `GDS` one point short along VGS and an
unknown `meta` key give

```
The L axis runs from 0.5 to 2, which is not a channel length in metres. Lengths are in SI units, so 0.5 um is 0.5e-6.
GDS has shape (3, 3, 18, 180), but the axes make the grid (3, 3, 18, 181). Arrays are indexed [L, VSB, VDS, VGS].
'pdk' is not something a table records. The names are: device_type, technology, device, model, corner, W, W_eff, nf, vdd, temperature, avt, abeta, mismatch_dl, mismatch_dw, simulator, source, profile, profile_sha256, created, generator, notes. Free text goes in 'notes'.
```

Whether the numbers themselves look right is left to `check()`, so
`write()` accepts NaN in an array, a negative drain current or arrays
saved in the wrong order, and it is worth running `moslut check` on every
table that is written.

---

## 8. Checking a table

The `moslut` command has two subcommands for tables, `moslut info` and
`moslut check`, which each take one file or more, and
`python -m moslut` runs the same command.

### 8.1 moslut info

`moslut info` reads only the description, the axes and the headers of the
grid arrays, so it is quick even on a 550 MB table, and it prints what the
table is, its grid and the arrays it carries. On the table of Section 7
it gives

```
$ moslut info my_nfet.npz
my_nfet.npz
  nfet my_nfet at corner typical
  schema 2, 0.231 MB, stored as float32
  W = 10 um
  VDD = 1.8 V, T = 27 C
  source: the EKV formula, as an example
  created: 2026-12-07T21:04:13Z
  generator: moslut 0.2.0

Grid: 3 x 3 x 18 x 181 = 29,322 points
  L      3   500 nm to 2 um
  VSB    3   0 V to 800 mV
  VDS   18   100 mV to 1.8 V
  VGS  181   0 V to 1.8 V

Carries 4 quantities
  id gm gds vth
```

and on the GF180MCU NFET table that the decks used before the profiles
built, it gives

```
$ moslut info data/gf180_nfet_3v3_typical.npz
data/gf180_nfet_3v3_typical.npz
  nfet nfet_03v3 in gf180mcu at corner unspecified
  schema 1, 556 MB, stored as float32
  W = 2.8 um drawn, 2.78 um effective, nf = 1

Grid: 74 x 7 x 33 x 331 = 5,658,114 points
  L     74   280 nm to 9.862 um
  VSB    7   0 V to 1.2 V
  VDS   33   100 mV to 3.3 V
  VGS  331   0 V to 3.3 V

Carries 36 quantities
  id vth vov isub vdsat vdseff cgdo cgso capbd capbs qinv gm gds gmb
  cgg cgd cgs cgb cdg cdd cds cdb csg csd css csb cbg cbd cbs cbb qg qd
  qs qb l_eff cgbo
```

where the 36 quantities are its 34 grid arrays together with `l_eff` and
`cgbo`, and it records no supply, temperature or corner, as it was built
before this format. A table built by `moslut characterise` records these
as well, along with the profile it came from, the version of ngspice and
the Pelgrom constants of the profile. A file that is not a table, or one
that lacks a required member, is reported on its own line, such as
"moslut info: no_gds.npz is not a moslut table: it has no 'GDS'.", and
the exit status is then 1. A table that can be described but has a
defect, such as a newer schema or an array of the wrong shape, is
printed with its defects under "Errors", and the exit status is 1 as
well.

### 8.2 moslut check

`moslut check` loads the whole table, so it takes as long as loading it
does (about 3.6 s for the GF180MCU table above), and to the description it
adds what the table offers and what looks wrong with its numbers. On the
table of Section 7 it gives, after the description,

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

The same table written with the drain current of a PFET as the simulator
gives it, which is negative, ends instead with

```
Looks wrong
  - ID is negative at 100 % of the grid. Both polarities are stored as positive magnitudes, so this looks like the signed current of a PFET.
```

The report has three kinds of finding. An error means that the table
cannot be used at all, which is a file that is not a table, a
structural defect such as an array of the wrong shape, or data that
cannot be read.
A warning, under "Looks wrong", means that some of the numbers look
wrong, which `check()` finds when

- an array is NaN or infinite somewhere on the grid,
- `ID` is negative at more than 1 % of the grid,
- `GM` or `GDS` is zero or negative at more than 2 % of the points that
  carry current (those above a millionth of the largest current),
- the largest current is above 20 mA or below 10 nA per µm of effective
  width, so `ID` may not be in amperes or `W` not in metres,
- g<sub>m</sub>/I<sub>D</sub> goes more than 5 % above the q/kT that the
  temperature allows (38.7 V⁻¹ at 300 K), so `GM` and `ID` are in
  different units or come from different sweeps,
- `ID` does not rise with `VGS` or `VDS`, or does not fall as `VSB` grows,
  at more than 5 % of the neighbouring points that carry current, so the
  arrays may be indexed in another order or an axis may be reversed,
- a row of the intrinsic matrix does not sum to zero, or one of its
  entries has the wrong sign (Section 5.5),
- an overlap, a junction or a total is negative at more than 1 % of the
  grid,
- `GMB` or `VTH` is negative at most of the points that carry current.

A note is only for information, and there is one for an axis with a
single value (every query must then be made at exactly that value), for
a `VGS` step above 25 mV (the drain current is interpolated linearly, which
is coarse in weak inversion), for a table without a corner and for
members that moslut does not read. The direction test cannot tell
`VGS` from `VDS` when the two axes have the same length, as the drain current
rises along both of them, so it is still worth looking at the order of
the arrays by hand.

The exit status of `moslut check` is 0 when no table has an error and 1
when one has, and with `--strict` a warning gives 1 as well. From Python,
`database.check(path)` returns a `Report`, where `.ok` is False when there
is an error, `.errors`, `.warnings` and `.notes` hold the findings,
`.offers` holds the rows of "What it offers" and `str(report)` is the text
that `moslut check` prints. `database.describe(path)` returns the
description that `moslut info` prints as a dictionary.

---

## 9. What each feature needs

Every feature reads the arrays it needs through `lut.has()`,
`lut.require()` or an operating point, and a quantity that is asked for
by name and that a table cannot give raises `MissingQuantity`, which is
a ValueError (and a KeyError, so code that reads `op[name]` and catches
KeyError still works) whose message names the arrays and the table, as
in
"ft needs cgg, cgso and cgdo, which the my_nfet (typical) table does not
carry. A table can store CGG_TOT itself, or the parts cgg, cgso and cgdo
that make it up." What each feature needs and what it does without it is
summarised in Table 6, where the first eight rows are the ones that
`moslut check` reports under "What it offers".

Table 6. What each feature needs, and what it does when the table lacks it.

| feature | needs | without it |
|---|---|---|
| sizing by g<sub>m</sub>/I<sub>D</sub>, `lookup()`, `lookup_by_gmid()`, `size()`, gain, output resistance, current density | `ID`, `GM`, `GDS` | (always there) |
| body effect (g<sub>mb</sub>), in the source follower, the cascode and the telescopic OTA | `GMB` | The blocks take g<sub>mb</sub> = 0 and warn, naming the table, the metrics that move and in which direction, and they leave out the metrics that report g<sub>mb</sub> itself (`gmb`, `gmb_gm`, `body_effect_loss`, `gmb_cas`). The body bias of a pair above the rail comes from the `VSB` axis, so it is applied either way, and a diode-connected device whose source is on a rail needs no g<sub>mb</sub>, as its source and bulk are at the same AC ground. |
| threshold voltage, for the common-mode range of `ota_5t` | `VTH` | `ota_5t` keeps the limit set by its tail and leaves out the other limit and `ICMR`, with a warning. |
| saturation mask, `use_valid=True` | `VDSAT`, else `VOV`, else neither | The mask falls back from `VDSAT` to `VOV` to V* = 2 I<sub>D</sub>/g<sub>m</sub>, and once the mask has been built (by `lut.valid` or a call with `use_valid=True`), `lut.valid_criteria["saturation_from"]` says which one it used ([DESIGN.md §9](../DESIGN.md#9-validity-masks)). |
| terminal capacitances in the blocks, for the Miller effect, poles, bandwidth, slew rate and phase margin | the intrinsic matrix with `CGDO`, `CGSO`, `CAPBD` and `CAPBS`, else `CGS_TOT`, `CGD_TOT`, `CDB_TOT` and `CSB_TOT` (and `CGB_TOT` or `CGB` in the common-source stage, at the mirror node of the 5T OTA and in a source follower whose bulk is tied to its source), stored or assembled from their parts | Each node takes its own entries of the matrix with the overlap and junction terms ([DESIGN.md §12.6](../DESIGN.md#126-node-capacitance)). With the totals and no matrix, a node adds up the terminal totals, which is an upper estimate, and the blocks say so in a warning. With only the intrinsic matrix, the blocks give these metrics and warn that they are optimistic, even with `kit.cgdo_n` or `kit.cgdo_p` set, as these stand in for the gate-drain overlap alone and not for the junctions, so the warning is dropped only where the gate-drain overlap was all that a node lacked. With neither, the blocks leave out `C_in`, `C_out`, `f_3db`, `GBW`, `SR`, `PM_est` and the other metrics that need a capacitance, with one warning naming the arrays and the tables, and their DC, gain, noise and swing results are unchanged. |
| transit frequency `ft` | `GM`, and `CGG_TOT` or `CGG`, `CGSO` and `CGDO` | `ft` is not offered. `ft_est` is, when the table carries `CGG`, and the blocks' `ft_in` takes `ft` whenever the table can give it, else `ft_est` with a warning that it is optimistic, else is left out with a warning. |
| mismatch | `avt`, `abeta` (Section 6.2) | `DesignKit` takes them from the table unless they are given as arguments, and with neither the mismatch figures raise `MissingQuantity` and the blocks leave them out with a warning. The Matching panel of `moslut ui` takes them only from the tables, so it says they are missing. |
| supply voltage | `vdd` | `DesignKit` and `moslut ui` take V<sub>DD</sub> from the tables unless it is given (`VDD=` and `--vdd`). Without it `DesignKit` needs `VDD`, and the interface takes the largest V<sub>DS</sub> of the tables, with a note saying so. |
| a calculator fact, a plotted quantity or an expression | the arrays it names | `calculate()` refuses the fact, and the plots refuse to draw the quantity, before anything is solved or drawn, with the arrays and the table named. |
| NFET against PFET in `moslut.compare` | the arrays of each quantity, in both tables | The defaults of `compare_at()` and `compare_table()` take the total gate capacitance per width (`cgg_tot_w`) and `ft` when both tables can give them, else `cgg_w` and `ft_est` with a warning that they leave out the overlaps, else leave them out with a warning, and the other default quantities that either table lacks are left out with a warning too (which `compare_at()` gives in a `"warnings"` entry and `compare_table()` in each row), while one that is asked for by name is refused. `matched_current()` gives `cgg_ratio` and `ft_ratio` in the same order. |
| noise densities | `STH`, `SFL` | They are not shown, and the noise figures of the blocks are the same either way, as those use the kit's γ. |
| the browser interface | `ID`, `GM`, `GDS` in an NFET and a PFET table | The calculator report marks what a table cannot give with "-", or leaves its section out, with a note that names the table, and a trace that needs a missing array is refused with its message. The tables are found in the directory given with `--data` by the technology, device and corner they record, whatever their names. |

As an example, a source follower on the table of Section 7 (in a
`DesignKit` with a PFET table written in the same way) still gives its
gain, level shift and noise, and it warns

```
the follower's body effect is left out, as the my_nfet (typical) table carries no gmb, so Av and Rout come out high, and gmb, gmb_gm and body_effect_loss are not given
C_out and f_3db are left out, as the my_nfet (typical) table lacks csb_tot and cgs_tot, with no intrinsic terms to stand in for them
```

---

## 10. References

1. P. G. A. Jespers and B. Murmann, *Systematic Design of Analog CMOS
   Circuits Using Pre-Computed Lookup Tables*. Cambridge University
   Press, 2017.
2. M. J. M. Pelgrom, A. C. J. Duinmaijer and A. P. G. Welbers, "Matching
   properties of MOS transistors," *IEEE J. Solid-State Circuits*,
   vol. 24, no. 5, pp. 1433-1440, 1989.
3. C. C. Enz, F. Krummenacher and E. A. Vittoz, "An analytical MOS
   transistor model valid in all regions of operation and dedicated to
   low-voltage and low-current applications," *Analog Integrated
   Circuits and Signal Processing*, vol. 8, pp. 83-114, 1995.
