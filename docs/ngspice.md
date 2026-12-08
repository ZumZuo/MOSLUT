# Characterising with ngspice

This page describes how we build moslut tables with ngspice from an
open Process Design Kit (PDK), which covers installing the tools, the
PDK profiles that ship with moslut, the `moslut characterise` command,
checking a profile with `moslut pdk probe` and writing a profile for
another open PDK.

## Contents

1. [Objective](#1-objective)
2. [Installing ngspice and an open PDK](#2-installing-ngspice-and-an-open-pdk)
3. [The profiles that ship with moslut](#3-the-profiles-that-ship-with-moslut)
4. [Characterising a device](#4-characterising-a-device)
5. [Checking a profile with moslut pdk probe](#5-checking-a-profile-with-moslut-pdk-probe)
6. [Writing a profile for another open PDK](#6-writing-a-profile-for-another-open-pdk)
7. [When the probe reports a problem](#7-when-the-probe-reports-a-problem)

---

## 1. Objective

A moslut table is the characterisation of one device at one corner on
a grid of channel length, body bias, drain voltage and gate voltage
(the format itself is described in [table-format.md](table-format.md)).
To build one with ngspice, moslut needs to know how the PDK is loaded,
how a transistor of it is placed in a netlist, under which name ngspice
reports its operating point and which grid we would like, and these
facts are kept in a small TOML file which we call a PDK profile. The
profile keeps the facts about the devices (the type, the supply, the
width and the grid) apart from the facts about each simulator (the
library line, the corner sections, the instance line, the device path
and the length scale), so the same devices can also be described for
Spectre on another machine, which is covered in [spectre.md](spectre.md).

The profile format is described in the docstring of `moslut/pdk.py`,
and in this page we go through how a profile is used and checked.

---

## 2. Installing ngspice and an open PDK

We need ngspice 42 or later, as earlier versions do not report all of
the operating-point quantities a table holds, and an open PDK
installed under one folder, which moslut finds through the `PDK_ROOT`
environment variable (or the `--pdk-root` option, or `pdk_root` in the
profile's `[pdk]` table). The layout is the one that ciel (formerly
volare) and Open_PDKs give, which is

```
$PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice
$PDK_ROOT/sky130A/libs.tech/ngspice/sky130.lib.spice
```

The full setup of the open-source Electronic Design Automation (EDA)
tools that we use (ngspice, Xschem, Magic, KLayout and Netgen), with
the PDKs and the environment variables, is described in
[environment/README.md](../environment/README.md), and for moslut it
is enough to follow its sections on ngspice and on the PDKs and then
set

```bash
export PDK_ROOT=/path/to/PDKs
```

A relative `PDK_ROOT` or `--pdk-root` is taken from the current folder,
and a relative `pdk_root` in a profile from the folder of the profile
file, so a profile can sit next to its PDK and name it as, for example,
`pdk_root = "pdks"`. The path can't have a space in it, as ngspice
reads the file name of a library line only up to the first space, even
in quotes, so a PDK in such a folder is reached through a link from a
path without spaces.

If ngspice is not on `PATH`, both `moslut characterise` and
`moslut pdk probe` take its location with `--ngspice`, or from the
`MOSLUT_NGSPICE` environment variable when the option is not given.

---

## 3. The profiles that ship with moslut

`moslut pdk list` gives the profiles that ship with moslut, and
`moslut pdk show PROFILE` gives everything in one of them, with the
number of points on each grid and the size of the table it implies.
Two open PDKs ship:

- `gf180mcu`, the GlobalFoundries GF180MCU kit (`gf180mcuD`), with
  `nfet_03v3` and `pfet_03v3` at the corners typical, ff, ss, fs and
  sf. This is the setup that the existing GF180 tables were built
  with, which is W = 2.8 um, 74 lengths from 280 nm to about 9.9 um in
  steps of x1.05, VSB from 0 to 1.2 V in 0.2 V steps, VDS from 0.1 to
  3.3 V in 0.1 V steps and VGS from 0 to 3.3 V in 10 mV steps, so
  5,658,114 points per array and a table of about 550 MB. Its devices
  also carry the Pelgrom constants of the PDK's mismatch section.
- `sky130`, the SkyWater SKY130 kit (`sky130A`), with `nfet_01v8` and
  `pfet_01v8` at the corners tt, ff, ss, fs and sf, as
  `sky130.lib.spice` names them.

For SKY130, `moslut pdk show sky130` gives (for the NFET, and the PFET
is the same)

```
  nfet_01v8 (nfet)
    vdd          1.8 V
    W            4 um, nf = 1
    temperature  27 C
    L            40 values from 0.15 um to 10 um, geometric (x1.114)
    VSB          7 values from 0 V to 0.6 V, step 0.1 V
    VDS          36 values from 0.05 V to 1.8 V, step 0.05 V
    VGS          181 values from 0 V to 1.8 V, step 0.01 V
    grid         40 x 7 x 36 x 181 = 1,824,480 points per array
    table        about 248 MB per corner (34 arrays in float32, before compression)
    corners      tt, ff, ss, fs, sf
    mismatch     none given
```

We chose this grid from the model files of the PDK. The model bins of
both devices cover L from 0.15 um to 100 um, with edges at 0.15, 0.18,
0.25, 0.5, 1, 2, 4, 8 and 20 um, and both have a bin for W from 3 um to
5 um, so we characterise at W = 4 um, which keeps the width well inside
one bin for every length. The lengths run on a geometric ladder of 40
values from the shortest length of the smallest bin up to 10 um, which
is about 11 % from one length to the next. The SKY130 library sets
`.option scale=1.0u`, so its instance line writes lengths in
micrometres and the profile's `scale` is 1e-6 (writing L = 0.15u there
instead makes ngspice scale it a second time, which gives
"could not find a valid modelname").

The SKY130 profile gives no Pelgrom constants. The mismatch files of
the PDK (for example `sky130_fd_pr__nfet_01v8__mismatch.corner.spice`)
vary vth0, voff, nfactor, toxe and other parameters together, each
with its own slope, so the threshold mismatch of one device is a mix of
several of them, and we would need a Monte Carlo run to give avt and
abeta reliably. A table without them works for everything apart from
the mismatch estimates, and for these the constants have to be given
to `DesignKit` (as avt_n, avt_p, abeta_n and abeta_p), as the mismatch
figures otherwise say that the constants are missing.

---

## 4. Characterising a device

A profile is turned into tables with

```
moslut characterise PROFILE [--device NAME ...] [--corner NAME ...]
                            [--simulator ngspice|spectre] [--pdk-root DIR]
                            [--out DIR] [--keep-raw] [--jobs N]
                            [--ngspice PATH]
```

where `PROFILE` is the name of a shipped profile or the path of a TOML
file. Without `--device` or `--corner`, every device of the profile is
characterised at every one of its corners, and each pair gives one
table, which is written to the folder given by `--out` (the current
folder by default) under the name
`<profile>_<device>_<corner>.npz`, for example
`sky130_nfet_01v8_tt.npz`. Each table records the profile it came
from (its name and the SHA-256 of the file), the device, the model, the
corner, the width, the supply and the temperature, along with the
version of ngspice and the source of the data, and `moslut check` is
run on each table as it is written, so a table that comes out wrong is
reported straight away. `--keep-raw` keeps the RAW files that ngspice
wrote next to the tables, which are otherwise deleted once the table is
built, in place of any RAW files that an earlier run of the same table
kept, and `--jobs N` shares each sweep between N ngspice processes,
which is worth doing on a machine with several cores as each ngspice
process runs on a single thread.

While it runs, the command works in a hidden folder inside the output
folder, named after the table (for example
`.sky130_nfet_01v8_tt-1a2b3c4d`), which is removed once the table is
written. The table is only moved to its name in the output folder once
it has passed its checks, so a table that is refused never replaces
an earlier one. When ngspice fails, the folder keeps the deck and the
log, and when the table can't be built or doesn't pass its checks, it
keeps the RAW files and the refused table as well, so the table can be
built again with `--from-raw`, and in both cases the error names the
folder, which can be deleted once we have looked at it. A run that is
stopped from outside, by Ctrl-C, `kill` or a terminal that was closed,
stops its ngspice processes and removes the folder, or with
`--keep-raw` keeps it and says where it is. As ngspice says nothing
when it can't write its RAW file, the command warns before it starts
when the output folder has less free space than the RAW files and the
table need, which is about 2.7 GB for a GF180 table.

The time it takes depends mostly on the size of the grid and on how
long the PDK takes to load:

- A GF180 table takes about two and a half minutes with the grid above
  on one ngspice process, as its library loads in a fraction of a
  second and almost all of the time is spent in the sweep. With
  `--jobs 3` on a six-core machine, a table took 53 s, and
  `moslut characterise gf180mcu --corner typical --jobs 3` built both
  typical tables in 1 min 37 s, with a peak memory of about 2 GB, which
  is the building and checking of the table rather than ngspice.
- The SKY130 library takes about 34 s to load in each ngspice process,
  which is paid once for each process rather than for each sweep, so
  with `--jobs` it is paid by every process. We timed 20 of the 280 sweeps
  of a SKY130 table (one length and body bias each, over the whole
  VGS and VDS grid), which took 2.6 s together, so a whole SKY130
  table should take about 70 s to 80 s, and its RAW file is about
  2.2 MB per sweep, which is about 610 MB for the whole table before
  it is converted.

A table that was already simulated can be rebuilt from its RAW file,
without running ngspice again, with the `--from-raw RAW` form of the
command, which keeps the build options that `moslut-characterise` took
before (`moslut characterise --from-raw --help` lists them). With
`--profile` it also needs `--device` and `--corner`, as the RAW file
doesn't record the corner it was simulated at. Without `--profile` it
needs the device type, `--model`, `--technology` and `--width` instead,
as the RAW file doesn't record which PDK or width it was simulated with
either, and `--device-path` when ngspice reported the device at another
name than `m.xm1.m0`.

The corners are the names in the profile's `[defaults]` (or in a
device's own table), and the `[ngspice] corners` table maps each of
them to the section of the library that simulates it, so

```toml
corners = { tt = "tt", ff = "ff", ss = "ss", fs = "fs", sf = "sf" }
```

for SKY130 and `typical = "typical"` and so on for GF180.

---

## 5. Checking a profile with moslut pdk probe

Before we characterise with a profile, and in particular with a new
one, it is helpful to check it against the PDK, which takes a fraction
of a second per device for GF180 and about 40 s per device for SKY130,
against minutes or hours for a full characterisation that may turn out
to be wrong. This is what

```
moslut pdk probe PROFILE [--device NAME] [--corner NAME] [--pdk-root DIR]
```

does. For each device it first checks, without ngspice, that the
library files exist and have a section for every corner. Then it
writes a small deck with the profile's library line and instance line
and runs one operating point at the shortest length of the grid and
one at the longest, and it checks what ngspice reports against the
profile:

1. The library loads, and ngspice prints none of the lines that
   `moslut characterise` stops at, which are its error lines and what
   it prints when a step of the deck fails. A model parameter that
   ngspice doesn't know only gives
   "unrecognized parameter (x) - ignored", which is common in model
   cards written for other simulators and does no harm, so both let it
   through.
2. The device is at the path the profile gives, which we compare with
   what `listing e` shows. ngspice names a device inside a subcircuit
   by the path of the subcircuit and the element inside it, in lower
   case, so it is `m.xm1.m0` on GF180 and
   `m.xm1.msky130_fd_pr__nfet_01v8` on SKY130.
3. The scale of the profile is the one the library sets with
   `.option scale`, and 1 when it sets none.
4. The shortest and the longest lengths and the width come back from
   the model as asked, which they don't when the scale is wrong or a
   length is outside the model bins.
5. Every operating-point quantity the table uses exists for the
   device. We test this with `show <device> : <names>`, where ngspice
   prints `?????????` for a name the device doesn't have, as a name it
   doesn't know in a save list only gives a column of zeros without
   any warning. id, gm and gds are needed, while the others (gmbs,
   vth, the capacitances, the charges and so on) only give an
   optional array each.
6. The drain current and the transconductance are positive at a bias
   in saturation (60 % of vdd on the gate and half of it on the drain).

A quantity that exists but is exactly 0 at the probe's bias is noted,
as the model may give it as 0 everywhere. The exit status is 1 when
anything needs changing. `--keep DIR` leaves the decks and the ngspice
logs in DIR to look at, as `probe.spice` and `probe.log` in a folder
for each device, with `probe-retry.spice` and `probe-retry.log` beside
them when the probe ran again at the path where it found the device.

For SKY130, with ngspice 46 and sky130A, this gives

```
sky130 nfet_01v8 (ngspice, corner tt), 36.0 s
  ok       sky130.lib.spice has the sections tt, ff, ss, fs, sf for the corners tt, ff, ss, fs, sf
  ok       the library loads
  ok       the device is at m.xm1.msky130_fd_pr__nfet_01v8, as the profile says
  ok       the scale is 1e-06, which the library sets with .option scale
  ok       L = 0.15 um and 10 um at W = 4 um come out as asked, so the grid is inside the model bins
  ok       all 38 operating-point names the table uses exist
  note     qinv is exactly 0 at this bias, which the model may give everywhere
  ok       at VGS = 1.08 V, VDS = 0.9 V and L = 0.15 um, id = 0.0004875 A and gm = 0.001814 S

sky130 pfet_01v8 (ngspice, corner tt), 37.4 s
  ok       sky130.lib.spice has the sections tt, ff, ss, fs, sf for the corners tt, ff, ss, fs, sf
  ok       the library loads
  ok       the device is at m.xm1.msky130_fd_pr__pfet_01v8, as the profile says
  ok       the scale is 1e-06, which the library sets with .option scale
  ok       L = 0.15 um and 10 um at W = 4 um come out as asked, so the grid is inside the model bins
  ok       all 38 operating-point names the table uses exist
  note     cgbo, qinv are exactly 0 at this bias, which the model may give everywhere
  ok       at VGS = 1.08 V, VDS = 0.9 V and L = 0.15 um, id = 0.0001107 A and gm = 0.0005123 S

The ngspice setup of the profile works.
```

The two notes are what we expect from these models, as SKY130 runs
with tnoimod=1, where the model doesn't compute qinv, and the PFET has
no gate-bulk overlap. A table leaves out any array other than ID, GM
and GDS that is 0 at every point, as a quantity the model doesn't
compute is reported this way, so the SKY130 tables don't carry qinv,
while cgbo is kept, as it is one value of the model per length rather
than a result at each bias. For `gf180mcu` it gives

```
gf180mcu nfet_03v3 (ngspice, corner typical), 0.02 s
  ok       sm141064.ngspice has the sections typical, ff, ss, fs, sf for the corners typical, ff, ss, fs, sf
  ok       the library loads
  ok       the device is at m.xm1.m0, as the profile says
  ok       the scale is 1, as the library sets no scale
  ok       L = 0.28 um and 9.862 um at W = 2.8 um come out as asked, so the grid is inside the model bins
  ok       all 38 operating-point names the table uses exist
  ok       at VGS = 1.98 V, VDS = 1.65 V and L = 0.28 um, id = 0.0006057 A and gm = 0.0005636 S

gf180mcu pfet_03v3 (ngspice, corner typical), 0.02 s
  ok       sm141064.ngspice has the sections typical, ff, ss, fs, sf for the corners typical, ff, ss, fs, sf
  ok       the library loads
  ok       the device is at m.xm1.m0, as the profile says
  ok       the scale is 1, as the library sets no scale
  ok       L = 0.28 um and 9.862 um at W = 2.8 um come out as asked, so the grid is inside the model bins
  ok       all 38 operating-point names the table uses exist
  ok       at VGS = 1.98 V, VDS = 1.65 V and L = 0.28 um, id = 0.0002313 A and gm = 0.0002747 S

The ngspice setup of the profile works.
```

---

## 6. Writing a profile for another open PDK

To start a profile for another PDK, we print the template and fill it
in:

```bash
moslut pdk template > mypdk.toml
```

The template has comments that say what each value is, and everything
in angle brackets has to be filled in before the file loads (as
printed it doesn't load, so it can't be used by mistake). Then
`moslut pdk show mypdk.toml` shows the grids and the table size, and
`moslut pdk probe mypdk.toml` checks the setup against the PDK. The
parts that need some care are the following.

- The library line is what a schematic of the PDK uses to load the
  models, with `{pdk_root}` for the PDK folder and `{section}` for the
  corner's section, for example
  `.lib "{pdk_root}/sky130A/libs.tech/ngspice/sky130.lib.spice" {section}`.
  A PDK that needs a second file (GF180 also includes
  `design.ngspice`) takes a list of lines.
- The instance line is easiest to take from the PDK's Xschem symbol
  of the device, for example
  `$PDK_ROOT/sky130A/libs.tech/xschem/sky130_fd_pr/nfet_01v8.sym`,
  whose `format` gives the line the schematic writes. We copy it with
  the nodes d, g, s and b, put `{model}`, `{L}`, `{W}` and `{nf}` where
  it has `@model`, `@L`, `@W` and `@nf`, and keep the areas, the
  perimeters and the other parameters as the symbol's `template`
  works them out, as the junction capacitances depend on them. A PDK
  of plain `.model` cards rather than subcircuits takes
  `M1 d g s b {model} L={L} W={W}` with the device path `m1`, and
  `nf={nf}` only when the model takes it, which BSIM3 doesn't.
- The device path is the name of the device's operating point. When
  the instance line places a subcircuit `XM1`, it is `m.xm1.` followed
  by the name of the element inside the subcircuit, which the PDK
  chooses (`m0` in GF180 and `m` plus the model name in SKY130, which
  is why the SKY130 profile writes it as `m.xm1.m{model}`). We don't
  need to find it by hand, as the probe reads it from `listing e` and
  says which path to use.
- The scale is 1e-6 when the library sets `.option scale=1.0u`, and
  then the instance line writes lengths in micrometres, and it is 1
  otherwise. A `grep -r "option scale" $PDK_ROOT/<pdk>/libs.tech/ngspice`
  answers it, and the probe checks it too.
- The width and the lengths should stay inside the model bins. The
  bins are in the model files as `lmin`, `lmax`, `wmin` and `wmax` of
  each `.model`, and a W well inside one bin, rather than on an edge,
  keeps every length on the same width bin.

A profile can be anywhere on disk, so a profile for a PDK under a
non-disclosure agreement stays with the PDK and nothing of it has to be
put in this repository.

---

## 7. When the probe reports a problem

Each problem the probe reports says what it found and what the profile
should have instead. For example, with the device path of the GF180
profile changed to `m.xm1.m1`, the probe gives

```
gf180mcu nfet_03v3 (ngspice, corner typical), 0.04 s
  ok       sm141064.ngspice has the sections typical, ff, ss, fs, sf for the corners typical, ff, ss, fs, sf
  ok       the library loads
  problem  the device is at m.xm1.m0 (model nfet_03v3), not at m.xm1.m1, so the profile's [ngspice] device should be "m.xm1.m0"
  ok       the scale is 1, as the library sets no scale
           with the device read at m.xm1.m0:
  ok       L = 0.28 um and 9.862 um at W = 2.8 um come out as asked, so the grid is inside the model bins
  ok       all 38 operating-point names the table uses exist
  ok       at VGS = 1.98 V, VDS = 1.65 V and L = 0.28 um, id = 0.0006057 A and gm = 0.0005636 S

The probe found a problem with nfet_03v3, and docs/ngspice.md, section 7, says what to do about each.
```

so the fix is to set `device = "m.xm1.m0"` in `[ngspice]`. When the
path is wrong, the probe runs once more at the path ngspice gave, so
the rest of the checks are still done. The problems we expect, and what
to do about each, are:

- The netlist doesn't load. ngspice reads the library lines and the
  instance line together, so either may be wrong, and the probe prints
  the errors that ngspice gave, with the line it couldn't read. "could
  not find a valid modelname" means that no model bin takes the
  shortest length at this width, which is either a length or a width
  outside the bins or, more likely when nothing loads at all, a wrong
  scale (the length is scaled twice, or not at all). With the GF180
  profile set to `scale = 1e-6`, for example, the probe gives

  ```
  gf180mcu nfet_03v3 (ngspice, corner typical), 0.02 s
    ok       sm141064.ngspice has the sections typical, ff, ss, fs, sf for the corners typical, ff, ss, fs, sf
    problem  the netlist doesn't load (ngspice exit status 1)
             Error on line 1576 or its substitute:
             m.xm1.m0 d g s b nfet_03v3 ad= 5.040000000000000e-07 as= 5.040000000000000e-07 delvto= 0.0000000 ...
             could not find a valid modelname
             Simulation interrupted due to error!
             Error: incomplete or empty netlist
             no model bin takes L = 0.28 um and W = 2.8 um, so either these are outside the bins or the scale is wrong (it is 1e-6 when the library sets .option scale=1.0u, else 1)

  The probe found a problem with nfet_03v3, and docs/ngspice.md, section 7, says what to do about each.
  ```

  "unknown subckt" means that the instance line places a subcircuit
  that the library doesn't define, which is what the template's line
  gives for a PDK of plain `.model` cards, and "unknown parameter"
  means that the instance line gives a parameter that the model
  doesn't take, such as `nf` for BSIM3, and section 6 says what the
  line is for such a PDK.

  A file that cannot be found means that `PDK_ROOT` or the library
  line is wrong, and the probe checks this before running ngspice.
- A corner has no library section. The `[ngspice] corners` table names
  a section that the library file doesn't define, and the probe lists
  the sections it looked for.
- The device is somewhere else. The probe gives the path to use.
- The scale doesn't match the library's. When the netlist loads, the
  probe gives the scale to use from the `.option scale` that the
  library sets. When the scale is so far off that the netlist doesn't
  load, the probe can only say that the scale may be wrong, and the
  `grep` of section 6 answers it.
- The longest length didn't simulate. The grid goes past the last
  model bin, so the `stop` of L should come down. ngspice doesn't stop
  in this case during a sweep but carries on with the previous length,
  which is why we check it before characterising.
- A quantity is missing. When id, gm or gds is missing, no table can be
  built, which most likely means that the device path points at
  something other than the transistor. Any other missing name only
  means that the table won't carry that array, and the features that
  need it will say so. This is expected for older models, as BSIM3,
  for example, has no vgsteff, vdseff, isub or qinv and lacks several
  of the capacitances under these names, so its table has no cdb or csb
  and the blocks leave out the bandwidths that need them, which
  `moslut check` says.
