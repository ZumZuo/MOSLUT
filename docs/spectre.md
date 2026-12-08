# Characterising with Spectre

This page describes how someone with Cadence Spectre can build their own
moslut tables, for any Process Design Kit (PDK) that has Spectre models,
including the case where Spectre runs on a remote server and moslut runs
on a laptop.

We should say plainly before anything else that this path has not been
tested against a live Spectre, as we don't have one. It was written from
the Spectre manuals and from real nutbin files that other projects
publish, and it is tested on files that we make ourselves in the same
format, with the names and signs that BSIM4 in Spectre uses. Therefore,
the first table built this way is worth a careful look (section 8 says
what to look at), and we would be glad to hear how it went.

## Contents

1. [Objective](#1-objective)
2. [Writing a profile](#2-writing-a-profile)
3. [Writing the deck](#3-writing-the-deck)
4. [Running it on the server](#4-running-it-on-the-server)
5. [Reading the results into a table](#5-reading-the-results-into-a-table)
6. [The one-command path](#6-the-one-command-path)
7. [Signs, units and capacitance](#7-signs-units-and-capacitance)
8. [If something looks wrong](#8-if-something-looks-wrong)

---

## 1. Objective

A table is the characterisation of one device at one corner, on a grid
of channel length L, body bias VSB, drain voltage VDS and gate voltage
VGS (the format is in [table-format.md](table-format.md)). To build one
with Spectre, we split the work into three steps, which may run on
different machines:

1. `moslut spectre deck` writes a folder with one command-line Spectre
   netlist per length, a POSIX shell script `run.sh` that runs them and
   a `README.txt`. This runs on any machine with moslut.
2. `sh run.sh` runs on the machine with Spectre, and needs nothing but
   Spectre and the PDK there (no Analog Design Environment, no Python
   and no moslut). It writes one gzip-compressed nutbin file per length.
3. `moslut spectre read` reads those files, once they are copied back,
   and writes the table.

When moslut is installed on the machine that has Spectre, the three
steps can also be done by one command (section 6).

## 2. Writing a profile

A PDK profile is the small TOML file that tells moslut about the PDK's
devices and how each simulator is set up for them (it is described in
the docstring of `moslut/pdk.py`). For a confidential PDK, the profile
stays on our own machine and nothing of the PDK goes into moslut. A
starting point is printed by

```sh
moslut pdk template --simulator spectre > mypdk.toml
```

The devices and their grids are the same for every simulator, and the
Spectre part goes in a `[spectre]` table, such as

```toml
[spectre]
library = ['include "{pdk_root}/models/spectre/toplevel.scs" section={section}']
corners = { typical = "tt", ff = "ff", ss = "ss" }
instance = "M1 (d g s b) {model} l={L} w={W} nf={nf}"
device = "M1"
scale = 1
models = { nfet_03v3 = "nch_33", pfet_03v3 = "pch_33" }
```

where the keys are

- `library`, the line or lines that include the models, in Spectre's
  own syntax. `{pdk_root}` is replaced with the folder the PDK is
  installed in on the machine that runs Spectre, and `{section}` with
  the section of the corner being simulated.
- `corners`, which maps each of our corner names onto the library
  section that simulates it.
- `instance`, the transistor's instance line, which must connect the
  nodes d, g, s and b and contain `{model}`, `{L}` and `{W}` (and may
  contain `{nf}`). We put the length in as a netlist parameter, so the
  line must take `l=` as an expression. If the PDK doesn't work out the
  junction areas itself, they belong here as well (ad, as, pd and ps),
  as without them the junction capacitances are zero.
- `device`, the name under which Spectre reports the transistor's
  operating point. It is the instance name for a plain MOSFET, and for a
  PDK that wraps the device in a subcircuit it is the path to the
  MOSFET inside it, such as `X1.M0`. The exception is an inline
  subcircuit, which commercial PDKs often use to wrap BSIM4 (the
  `*_mac` models of some PDKs are such subcircuits), as its MOSFET takes
  the name of the subcircuit's instance itself, `X1`, rather than
  `X1.M0`. The PDK's documentation usually says which kind its
  subcircuits are, and `run.sh` checks the name on the first length it
  runs (section 4), so a wrong name costs one length rather than the
  whole run.
- `scale`, the unit that the instance line's lengths are written in,
  which is 1 when the library takes metres and 1e-6 when it sets
  `scale=1u`.
- `models`, the model or subcircuit name of each device, when it is not
  the device's own name.
- `options`, which is optional, any other lines the netlist needs after
  the library lines, where `{pdk_root}` and `{section}` are filled in as
  well.

## 3. Writing the deck

The deck is written with

```sh
moslut spectre deck mypdk.toml --device nfet_03v3 --corner typical \
    --pdk-root /path/to/pdk/on/the/server -o nfet_typical
```

where `--pdk-root` is where the PDK is on the server, which may well
differ from anything on our own machine. It goes into the include lines
just as it is given, so `~` and environment variables such as `$HOME`
are left for Spectre to expand on the server (which it does in include
paths), as long as they are quoted so that our own shell doesn't expand
them first, as in `--pdk-root '~/pdks'`. Without `--pdk-root`, the
profile's `pdk_root` is used, and then the `PDK_ROOT` environment
variable, where the command warns, as `PDK_ROOT` is where the PDK is on
our own machine. The folder then holds

- `device.scs`, the netlist proper, with the library, the transistor,
  the sources, the saves and the sweeps,
- `L000.scs`, `L001.scs` and so on, one per length, each of which sets
  the length and includes `device.scs`,
- `run.sh`, `README.txt`, and `deck.json`, which records the grid so
  that reading the results later can check that they match it.

If the folder already holds results, the deck is written over it only
when its netlists are the same as before, so that a run that stopped
can carry on, and otherwise the command refuses, as `run.sh` would take
the old results for those of the new deck. A deck written after the
profile has changed therefore goes into a new folder, or the old
`results/` and `manifest.txt` are deleted first.

We run Spectre once per length, as a binned model can change its bin
when the length is swept inside one run, and this also lets a long run
be resumed and copied in pieces. Each length's netlist sweeps VSB, then
VDS inside it, and then a dc analysis over VGS, with every value of the
grid written out in full, so the grid is exactly the profile's. The
source is at ground and the sweeps set source-referenced magnitudes, so
for a PFET the sources are driven with the opposite sign. We save only
the drain and bulk nodes and the operating-point quantities we use,
which are ids, gm, gds, gmbs, vth, vdsat, cgg, cgd, cgs, cgb, cdb, csb,
cjd, cjs, cggbo, cgdbo and cgsbo (their BSIM4 names in Spectre).

## 4. Running it on the server

We copy the folder to the server, for example with

```sh
scp -r nfet_typical server:work/
```

and then run it there, after setting up Cadence as we usually would,

```sh
ssh server
cd work/nfet_typical
sh run.sh
```

The script runs `spectre -format nutbin -raw results/L000.raw =log
results/L000.log L000.scs` for each length, checks that Spectre ended
with "completes with 0 errors" and wrote a nutbin file, compresses the
file with gzip and moves on to the next length (a length where gzip
fails, on a full disk for example, counts as failed). It writes
`manifest.txt` as it goes, which records the profile and its hash,
Spectre's version line and when each length was done or failed. Two
environment variables change how Spectre is called, which are
`SPECTRE`, the command (spectre by default), and `SPECTRE_FLAGS`, which
is added to every run (for example `SPECTRE_FLAGS="+aps"`). For a long
run it is helpful to start it under `nohup` or in a `tmux` session, so
that it carries on after we log out.

If the run stops, or a length fails, running `sh run.sh` again skips
every length whose compressed file is complete and does the rest. A
length's file is written under another name and renamed only once it is
complete, so a run that was cut off half way never looks finished. We
can also run a few lengths only, such as `sh run.sh L000 L001`, which
lets the work be split between machines that share the folder, and the
script then ends by saying how many of the lengths are done so far.

The script also checks two things so that a mistake doesn't cost the
whole run. Once the first length is done, it checks that the file has
the transistor's ids under the profile's `device` name (in either
case, and with `/` or `.` between the levels), and if it doesn't, it
stops there and says where to look for the names that Spectre did
write. In addition, the manifest records a hash of the netlists, and
`run.sh` stops before running anything when the manifest in the folder
is from other netlists, which is what happens when a new deck is
copied over the folder of an old one on the server.

The output is one file per length, and its size can be worked out
from the grid. Each point carries 20 values (the VGS sweep, the two
nodes and the 17 quantities) of 8 bytes each, which is 160 bytes. For
the grid we use for GF180MCU, which is 74 x 7 x 33 x 331 (L, VSB, VDS,
VGS), each length has 76 461 points, which is about 12 MB before
compression, and the whole run is about 0.9 GB. gzip takes it down to
about 0.7 GB, which is the ratio of 78 % that we measured on ngspice's
float64 output for the same grid, as the values themselves don't
compress much. The three intrinsic terms cggbo, cgdbo and cgsbo are
used only for the check in section 7, and they are about 15 % of this.

Once `run.sh` says that every length is done, we copy the results back
into the deck's folder on our own machine,

```sh
rsync -av server:work/nfet_typical/results server:work/nfet_typical/manifest.txt nfet_typical/
```

where rsync has the advantage that it can be run again to pick up where
a copy that was cut off stopped, and it copies only the lengths that
are new, so we can also copy the results while the run is still going.

## 5. Reading the results into a table

The table is then written with

```sh
moslut spectre read nfet_typical --profile mypdk.toml --device nfet_03v3 \
    --corner typical -o mypdk_nfet_03v3_typical.npz
```

which reads every length's file, checks that it is the deck and grid of
this profile and device, and that each plot is the bias it should be
(the plot names give the sweep indices, the first variable is VGS and
the drain and bulk nodes give VDS and VSB), and refuses a length that
is missing or truncated with a message that says which one. It then
converts the quantities as in section 7, writes the table through
`database.write()` with the profile's description of the device,
Spectre's version line from the manifest and the folder it came from,
and prints the report of `moslut check`. The default name of the table
is the profile's own, `<pdk>_<device>_<corner>.npz`, in the deck's
folder, and `--dtype float64` keeps the full precision at twice the
size.

A length that `run.sh` says has failed is refused as well, even when
Spectre left a complete file for it, as an error in the log may mean
that some points didn't converge. In addition, the reader checks that
`manifest.txt` is that of this deck (its device, its corner and the
hash of its netlists) and that each file's title, which Spectre takes
from the first line of the netlist, names the length it is read for,
so that the results of another corner, or of a deck that has changed
since, are refused rather than read under the wrong name.

The transistor's quantities are looked for under the name that the deck
saved them under, and if Spectre wrote that name with `/` in place of
`.` or in another case, they are read under it with a warning. When
they aren't there at all, the message gives the name we looked for and
the variables that the file has. Correcting the profile's `device` then
needs the deck to be written again and run again, as the deck saved the
quantities under the name it had.

The reader takes nutbin in either byte order, as it works out the order
from the data rather than assuming it, and nutascii as well, with or
without gzip. Where Spectre gives a quantity as NaN or infinity, which
it may do at a point that didn't converge, the table keeps the value as
it is, and the reader warns with the number of such points and the bias
of the first one.

## 6. The one-command path

When moslut is installed on the machine that has Spectre, the three
steps are done by

```sh
moslut characterise mypdk.toml --simulator spectre --device nfet_03v3 \
    --corner typical --pdk-root /path/to/pdk --out tables/
```

which writes the deck into a temporary folder, runs `run.sh` there,
reads the results and writes the table into `tables/`. As Spectre then
runs on this machine, in the deck's own folder, a relative `--pdk-root`
or `PDK_ROOT` is taken from the current folder, and a relative
`pdk_root` in the profile from the profile's folder, as for ngspice
([ngspice.md](ngspice.md) §2), and the deck names the absolute path. With
`--keep-raw` the deck and its results are kept next to the table, in a
folder named after it, which is worth doing for a first run so that
the logs are there to look at. Running the command again then carries
on where the last run stopped, as long as the deck is the same, while
a deck that has changed (after an edit of the profile, say) has its old
results deleted and is run again. Spectre is called as `run.sh` calls
it, so `SPECTRE` names the command when it is set (and `SPECTRE_FLAGS`
is added to every run), and otherwise it is `spectre` on the PATH. When
neither is there, the command says so and points at the split path of
sections 3 to 5. From Python, the same is
`moslut.spectre.characterise(profile, device, corner, pdk_root=...,
out_dir=..., keep_raw=...)`.

## 7. Signs, units and capacitance

All values are in SI units, as Spectre reports them, and the table
follows the conventions of [table-format.md](table-format.md), where
both polarities are stored as positive magnitudes on source-referenced
axes.

ID comes from ids, which is the channel current, and not from id, which
also carries the gate tunnelling current (on a real Spectre file, id
was 78 uA at a bias where the channel current was zero). We take the
polarity from the data rather than assume it, so ids must have one sign
wherever the current is large, and ID = s ids and VTH = s vth, where s
is that sign. For BSIM4 in Spectre, s is -1 for a PFET, and if a PFET
gives a positive ids we still take its magnitude and warn about it. GM,
GDS and GMB (which comes from gmbs) are positive for both polarities,
and VDSAT is stored as a magnitude only when its sign is the same at
every point.

For the capacitances, BSIM4 in Spectre reports the matrix c_ij =
dQi/dVj with its signs, where the diagonal is positive and the gate
row's other entries are negative, and where the gate terms already
include the overlap and fringing capacitance, while the junction
capacitances cjd and cjs are reported apart from the matrix. We
therefore store the six totals of table-format.md section 5.2, which
are

    CGG_TOT = cgg            CGD_TOT = -cgd          CGS_TOT = -cgs
    CGB_TOT = |cgb|          CDB_TOT = cjd - cdb     CSB_TOT = cjs - csb

where we take the magnitude of cgb, as on a real Spectre file it took
the other sign at about 6 % of the points, which would otherwise make
`moslut check` warn about a negative capacitance, and moslut uses the
magnitude of every total in any case. We store these totals and not
the intrinsic matrix with the overlaps and junctions apart (CGDO,
CGSO, CAPBD and CAPBS), as Spectre doesn't give us the intrinsic
matrix. Its cgd and cgs already hold the overlap, so storing them as
the intrinsic CGD and CGS would count the overlap twice wherever moslut
adds CGDO to them, and the intrinsic-only values it does report
(cggbo, cgdbo and the rest) are only nine of the sixteen. The circuit
blocks, however, take the capacitance of each node from the rows of the
matrix when a table carries them ([DESIGN.md §12.6](../DESIGN.md#126-node-capacitance)),
so on a Spectre table they fall back to adding up the totals, which
overstates a drain whose gate is held by its transcapacitance to the
bulk (by 26 % to 64 % on GF180 in ngspice), and the blocks say so in a
warning. The bandwidths of a Spectre table are therefore on the safe
side. Saving the drain and source rows as well is left until the deck
can be checked against a live Spectre, as it depends on whether these
rows hold the overlap as the gate row does.

We check these conventions on the data before using them. The gate row
of a signed matrix sums to zero, so if the median of |cgg + cgd + cgs +
cgb| / cgg is below 0.1 % we take the signed form above. If instead
|cgg - cgd - cgs - cgb| is small, which is what a model that reports
the gate terms as positive values gives, we use them as they are and
warn, and if neither is small the folder is refused. In addition, the
deck saves the intrinsic gate terms cggbo, cgdbo and cgsbo, so we can
check that the overlap is inside cgd and cgs, which it should be. The
gate-drain overlap -cgd - |cgdbo| and the gate-source overlap -cgs -
|cgsbo| must not be negative, and added together they should be within
2 % of cgg of the whole gate overlap cgg - |cggbo| (the small gate-bulk
overlap makes up the rest), and we warn when they aren't. We also warn
when the gate-drain overlap is about zero everywhere, which would mean
that the totals lack the overlap, and when cjd or cjs is zero
everywhere, which usually means that the instance line needs the
junction areas or that the PDK models the junctions as separate
devices.

These conventions are those of BSIM4. A PDK whose devices use PSP or
BSIM-CMG reports some quantities under other names (gmb for gmbs, for
example) and with overlaps and junctions split in other ways, which this
path doesn't handle yet. The reader refuses a file without ids, gm and
gds, with a message that says which of them it can't find and lists
the variables that the file does have, while for any other quantity of
the deck that is missing it warns, with the same list, and leaves out
of the table what needs it. When cggbo, cgdbo or cgsbo is missing, the
check of the overlap above can't be made, and the reader warns that the
gate totals may then hold only the intrinsic part (PSP, for example,
reports the overlap apart from its gate terms), which would make the
bandwidths that moslut works out from them optimistic.

## 8. If something looks wrong

The first things to look at are the warnings that `moslut spectre read`
prints and the report of `moslut check` on the table, which covers the
units, the signs, transposed axes and a capacitance matrix that doesn't
add up. Plotting gm/ID against VGS and ID against VDS for a few lengths
is also a quick way to see whether the numbers are sensible.

If we would like to report a problem, the most useful things to send
are

- the `manifest.txt` of the run, which gives Spectre's version and what
  was run,
- the output of `moslut check` on the table, or the error that `moslut
  spectre read` gave,
- the log of one length (`results/L000.log`), and `device.scs` with
  the library lines taken out if the PDK is confidential,
- if possible, the first few kilobytes of one result file, which hold
  its header (`zcat results/L000.raw.gz | head -c 4000`), as this shows
  the names Spectre gave the saved quantities.

None of these contain model parameters, so they can be shared even for
a confidential PDK, although it is worth looking through the log before
sending it.
