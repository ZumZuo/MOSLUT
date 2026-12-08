# Importing a table from a CSV file

This page describes how a CSV file of simulation results is turned into
a moslut table with `moslut import csv`, for anyone whose flow is not
moslut's own ngspice characterisation, such as an "Export > CSV" from
ADE, an `ocnPrint` from OCEAN or a `wrdata` from ngspice.

## Contents

1. [Objective](#1-objective)
2. [What the importer expects](#2-what-the-importer-expects)
3. [Signs](#3-signs)
4. [A worked example](#4-a-worked-example)
5. [The map file](#5-the-map-file)
6. [A wide-format export](#6-a-wide-format-export)
7. [From Python](#7-from-python)

---

## 1. Objective

A moslut table is the characterisation of one device on a grid of
channel length, body bias, drain voltage and gate voltage, which is
described in [table-format.md](table-format.md). Most simulators can
write their results as text with one row per bias point, so the
importer reads such a file, works out which column is which, brings the
units and the signs to the conventions of the table and writes the
table with `database.write()`. It then runs the same check as
`moslut check` on the new table, so any number that looks wrong is
reported straight away.

---

## 2. What the importer expects

### 2.1 The rows and the columns

The file is in what we call the long format, where every row is one
bias point and every quantity is one column, as in

```
L (um),vsb,vds,vgs,/I0/M0:id,/I0/M0:gm,/I0/M0:gds
0.5,0,0.1,0,7.864999e-15,2.340351e-13,1.238583e-15
0.5,0,0.1,0.1,1.541543e-13,4.586602e-12,2.427626e-14
```

Blank lines and comments (lines starting with `#` or `*`) are skipped.
The header is the first line that has names where the line after it has
numbers in the same number of columns, so the lines that some tools
write above the header (the preamble of Spectre's MDL with
`Analysis Type : dc` and the like, or the `sep=;` line of Excel) are
skipped, and the importer says which lines it skipped. A line further
down that repeats the header, as a tool that writes one block per
length might, is skipped as well. When the first line holds only
numbers, the header is the comment just above it, as `numpy.savetxt()`
writes the header as a comment. The delimiter is found from the header
and the first row, among a comma, a semicolon, a tab and whitespace,
and it can also be given with `--delimiter`. In a file separated by
whitespace, as `ocnPrint` and `wrdata` write them, a unit in brackets
after a name (`gm (S)`) and an expression with spaces in it
(`OP("/M0" "gm")`) are each kept as one header.

The file can be in UTF-8, with or without a byte-order mark, in UTF-16
with a byte-order mark (which is how Excel saves "Unicode text") or in
Latin-1, with either Windows or Unix line endings. It is read in chunks
and turned into numbers as it goes, so a file of a million rows and a
dozen columns was imported in about 4 s with about 400 MB of memory on
the machine we used.

The four axes `L`, `VSB`, `VDS` and `VGS` are columns. `VSB` may be left
out, in which case the table has a single body bias of 0 V, and `L` and
`VDS` may be left out when a single value is given for them, such as
`--set L=1u`. The rows can come in any order, as each one is placed on
the grid by its axis values, but every combination of the axis values
has to appear exactly once. Values that differ by less than 10⁻⁹ of the
span of their axis are taken to be the same point, as exported text is
rounded, and a grid with a point missing or given twice is refused with
the number of such points and an example of each.

Every other column that is recognised is an array of the table, which
needs at least `ID`, `GM` and `GDS` and can carry any of the others in
Section 4 of [table-format.md](table-format.md). `L_EFF` and `CGBO` take
one value per length, so they must not change along the other three
axes. A column that is not recognised is ignored, and the importer
lists it.

### 2.2 Matching the columns

A column is recognised from its header when the header names a moslut
quantity. To find the name, we remove an instance prefix up to the last
`:` (`M0:gm`, `/I0/M1:gm`, `XM1.M0:gm`) and a unit or an instance in
brackets at the end (`gm (S)`, `id [A]`, `Id(M1)`), and we take the
name inside the brackets of an ngspice vector (`@m.xm1.m0[gm]`) or the
last quoted string of an expression once its keyword arguments are left
out (`OP("/I0/M0" "gm")`, `getData("/M0:gm" ?result "dcOpInfo")`). A
slash is taken as the end of a path only when the header starts with
one (`/vgs`, as ADE names a net), so a ratio such as `gm/id` is not
read as `id` and is ignored. What is left is compared with the moslut
names without regard to case, so `gm`, `GDS`, `vdsat` and `cgs_tot` are
recognised as they are, along with these aliases:

| Header | Read as | Why |
|---|---|---|
| `ids` | `ID` | Spectre's channel current, without the junction leakage in `id` |
| `vt` | `VTH` | |
| `gmbs` | `GMB` | as ngspice and Spectre call it |
| `vgsteff` | `VOV` | as BSIM calls it |
| `cjd`, `cjs` | `CAPBD`, `CAPBS` | as Spectre calls them |
| `leff` | `L_EFF` | |
| `vbs` | `VSB` | negated for an NFET, as described in Section 3 |

When two columns would be read as the same quantity (both `id` and
`ids`, for example), the importer stops and asks for the one to use in
the map, which is described in Section 5. The map is also how a column
with any other header is given its name, such as `I(VD)` for the drain
current.

The capacitances need some care. A column headed `cgd` is read as the
intrinsic matrix entry `CGD`, which is what BSIM gives in ngspice, while
Spectre's `cgg`, `cgd` and the like already include the overlap and so
belong in the totals (`CGG_TOT`, `CGD_TOT` and so on, as their
magnitudes), which is explained in Section 5 of
[table-format.md](table-format.md). The importer can't tell which
simulator wrote the file, so it reminds us of this whenever it reads
the matrix from the headers on its own, and the map of Section 4 shows
how the Spectre columns are given as totals.

### 2.3 Numbers and units

A cell is a plain number (`0.0012`, `1.2e-3`) or a number with a scale
factor as SPICE writes it, which is one of `t`, `g`, `meg`, `k`, `m`,
`mil`, `u` (or `µ`), `n`, `p`, `f` and `a`, without regard to case
apart from `a`. As in SPICE, `M` is therefore milli and `MEG` is mega
(Spectre and the suffix notation of OCEAN use `M` for mega, but no
quantity in a table comes near 10⁶, so this doesn't arise in practice).
Letters after the scale factor are a unit and are ignored, so `12.3mS`
is 12.3 × 10⁻³ and `1.2uA` is 1.2 × 10⁻⁶. The atto is read only in
lower case, as Spectre and OCEAN write it, so `15.7a` and `15.7aA` are
15.7 × 10⁻¹⁸ (which a leakage current or a small capacitance often is),
while a capital `A` after a number is the unit of a current, so `0.4A`
is 0.4. When the delimiter is not a comma, a comma in a
number without a point is taken as the decimal point, as some locales
write it (`1,5e-3`). A cell that is not a number is refused with its
line and its column, such as

```
moslut import: Line 9, column 'GM': 'n/a' is not a number.
```

The table is in SI units, and a unit in brackets in the header is
applied, so a column headed `L (um)` is read in micrometres and one
headed `id (uA)` in microamperes, while a unit of the wrong kind, such as
`gm (V)`, is refused. A length axis without a unit that is clearly not
in metres (0.18 to 10, say) is refused with a reminder to give its unit,
as is a voltage axis that reaches beyond 1 kV.

---

## 3. Signs

The table stores both polarities as positive magnitudes on
source-referenced axes, so for a PFET, `VGS` is V<sub>SG</sub>, `VDS` is
V<sub>SD</sub> and `VSB` is V<sub>BS</sub>, where a positive `VSB` is a
reverse bias of the source junction for either device. A simulator
gives a PFET's V<sub>GS</sub>, V<sub>DS</sub> and V<sub>SB</sub> at or
below 0 V, and Spectre gives its `id` and `vth` with a negative sign
(and perhaps its `vdsat`, which we haven't been able to confirm), so for
a PFET the importer

- negates each of the `VGS`, `VDS` and `VSB` axes when all of its values
  are at or below 0 V, and keeps it as it is otherwise,
- takes the magnitude of `ID`, `GM`, `GDS`, `GMB`, `VTH` and `VDSAT`
  when they are negative at most of the points,

while the capacitances, the charges and the other arrays keep the signs
they come with, which for a PFET are those of an NFET. For an NFET
nothing is changed, and an axis that is all negative is only remarked
on. A column headed `vbs` (V<sub>BS</sub>, as Spectre reports it for the
device) is negated for an NFET, whose table stores V<sub>SB</sub>, and
kept as it is for a PFET, whose table stores V<sub>BS</sub>.

Whatever the importer changes is printed and recorded in the table's
`notes`, and a sign given in the map (Section 5) replaces the automatic
handling for that column.

---

## 4. A worked example

We take a PFET swept in ADE with the source at the supply and exported
with one row per point, where the first lines of the file are

```
# PFET sweep, exported from ADE
L (um),vsb,vds,vgs,/I0/M0:id,/I0/M0:gm,/I0/M0:gds,/I0/M0:gmbs,/I0/M0:vth,/I0/M0:cgg,/I0/M0:cgd,/I0/M0:region
0.5,0,-0.1,0,-7.864999e-15,2.340351e-13,1.238583e-15,5.887333e-14,-6.500000e-01,2.654540e-15,-3.724101e-16,2
0.5,0,-0.1,-0.1,-1.541543e-13,4.586602e-12,2.427626e-14,1.153795e-12,-6.500000e-01,2.655019e-15,-3.724446e-16,2
```

The axes and the first five quantities are recognised from their
headers, but `cgg` and `cgd` come from Spectre, so they include the
overlap and are given as totals in the map, `pfet_map.toml`,

```toml
# Spectre gives cgg and cgd with the overlap included, so they are
# stored as totals, and cgd as its magnitude.
[columns]
cgg_tot = "/I0/M0:cgg"
cgd_tot = { column = "/I0/M0:cgd", sign = "abs" }

[meta]
technology = "gf180mcu"
device = "pfet_03v3"
vdd = 3.3
```

and the table is written with

```
$ moslut import csv pfet_sweep.csv -o my_pfet.npz --type pfet --W 2.8u \
    --map pfet_map.toml --set corner=typical
Read pfet_sweep.csv: 2,754 rows, comma-separated

Mapped
  L        'L (um)', in um
  VSB      'vsb', negated
  VDS      'vds', negated
  VGS      'vgs', negated
  ID       '/I0/M0:id', magnitude taken
  GM       '/I0/M0:gm'
  GDS      '/I0/M0:gds'
  GMB      '/I0/M0:gmbs'
  VTH      '/I0/M0:vth', magnitude taken
  CGG_TOT  '/I0/M0:cgg'
  CGD_TOT  '/I0/M0:cgd', magnitude taken, from the map

Ignored
  '/I0/M0:region' (not a moslut name)

Changed
  - VSB was at or below 0 V throughout, so we negated it, as a PFET's VSB is stored as V_BS.
  - VDS was at or below 0 V throughout, so we negated it, as a PFET's VDS is stored as V_SD.
  - VGS was at or below 0 V throughout, so we negated it, as a PFET's VGS is stored as V_SG.
  - ID was negative at 100 % of the points, so we took its magnitude.
  - VTH was negative at 100 % of the points, so we took its magnitude.

Wrote my_pfet.npz, a grid of 3 x 3 x 9 x 34 = 2,754 points

my_pfet.npz
  pfet pfet_03v3 in gf180mcu at corner typical
  ...

What it offers
  yes  sizing by gm/ID, gain, output resistance, current density
  yes  body effect (gmb), for the source follower, the cascode and the telescopic OTA
  ...
  yes  transit frequency fT: gm over the total gate capacitance
  ...

Nothing looks wrong.
```

where the part after "Wrote" is what `moslut check` prints, which is
described in Section 8 of [table-format.md](table-format.md). The exit
status is 0 when the table was written and has no errors, and 1 when the
file could not be imported, in which case the reason is printed on its
own line starting with "moslut import:". A warning from the check (a
current density that is not one a MOSFET can have, for example) doesn't
stop the table from being written, so it is worth reading the report
before using the table.

The numbers in this example come from the analytic model in the tests,
not from a real PDK, which is why the threshold doesn't move with the
length.

---

## 5. The map file

The map file is in TOML and has a `[columns]` table and an optional
`[meta]` table. Each key of `[columns]` is a moslut name (an axis or an
array, without regard to case), and its value is either the header of
the column or a table with any of

- `column`, the header, or the column's number counted from 1 when two
  columns have the same header,
- `unit`, the unit the column is in, such as `"um"`, `"mV"`, `"uA"`,
  `"mS"` or `"fF"`, which has to be one for that quantity,
- `scale`, a number that the column is multiplied by, in place of a
  unit,
- `sign`, which is `-1` to negate the column, `1` to keep it as it is or
  `"abs"` to take its magnitude, and which turns off the automatic
  handling of Section 3 for that column,

so for an ngspice `wrdata` file that gives the drain current as the
current through the drain's voltage source, `i(vd)`, which has the
opposite sign, we could have

```toml
[columns]
VGS = "v(g)"
VDS = "v(d)"
L = { column = "len", unit = "um" }
id = { column = "i(vd)", sign = -1 }
gm = { column = "gm_mS", scale = 1e-3 }
vth = false
```

where a table without `column` (`id = { sign = -1 }`) applies to the
column that is recognised from its header, and `false` leaves a
quantity out of the table even when its column is recognised.

The `[meta]` table takes what `database.write()` takes as meta (Section 6
of [table-format.md](table-format.md)), such as `technology`, `device`,
`model`, `corner`, `vdd`, `temperature` and the mismatch constants,
along with `L`, `VSB` or `VDS` when the file has a single value for
them. A number can be written with a scale factor (`W = "2.8u"`).
On the command line, `--type`, `--W` and `--set key=value` give the same
fields and replace those of the map file, and `source` is the name of
the CSV file unless it is given.

Reading a map file needs `tomllib`, which comes with Python 3.11 and
later, and on an older Python the `tomli` package
(`pip install tomli`).

---

## 6. A wide-format export

Some exports are in the wide format instead, with one column (or one
pair of columns) per value of a swept parameter, which is what the
table view of ADE gives for a parametric sweep. The importer doesn't
read this format, as the swept values are then in the headers rather
than in the rows, so the file has to be turned into the long format
first. The simplest way is usually to have the tool print one line per
bias point, which in OCEAN is a loop over the sweep values that prints
the axis values and the operating-point values of that point (with
`ocnPrint` or `fprintf`) on one line, and for a wide file that we
already have, a few lines of Python with `pandas.melt()` turn the
columns of each sweep value into rows.

---

## 7. From Python

The same import is done in Python with

```python
from moslut.csv_import import import_csv

result = import_csv(
    "pfet_sweep.csv",
    columns={
        "cgg_tot": "/I0/M0:cgg",
        "cgd_tot": {"column": "/I0/M0:cgd", "sign": "abs"},
    },
    meta={"device_type": "pfet", "W": 2.8e-6, "technology": "gf180mcu"},
    output="my_pfet.npz",
)

print(result.report)
```

where `result.path` is the table that was written, `result.report` is
the `Report` of `database.check()` and `result.grid` holds what was
mapped, ignored and changed, and `result` itself can be given to
`MOSLUT()` in place of the path. `read_csv_grid()` reads the file in
the same way and returns the axes and the arrays without writing
anything, and `read_map()` reads a map file into its two tables.
