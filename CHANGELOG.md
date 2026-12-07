# Changelog

## 0.2.0

In this release moslut stops being tied to GF180MCU and ngspice, so a
table can now come from any Process Design Kit (PDK), with ngspice, with
Spectre or from another tool's export. We describe below what changed
since 0.1.0 in the order a user would meet it. The changes that can
move a number or stop a script of 0.1.0 from running are the Pelgrom
coefficients that `DesignKit` no longer assumes, the corrected circuit
blocks and the -ise spelling of the identifiers.

moslut now runs on Python 3.9 and 3.10 as well as on 3.11 and later,
since an older Cadence server may have no newer Python.

### The table format and tables with fewer arrays

The table format is now set down in moslut/database.py and described in
docs/table-format.md, so that a table from any simulator can be read.
A table needs only ID, gm and gds, and everything else is optional,
which means the lookups, the calculator, the comparison, the search,
the plots, the blocks and the interface all work on a reduced table,
and anything that needs an array the table lacks is refused with the
array and the table named (as `MissingQuantity` in Python). In
addition, a table now says itself how it gives each terminal
capacitance and what its saturation boundary is. The tables of 0.1.0
are read as they are, as first-generation tables, so nothing has to be
rebuilt.

### PDK profiles and characterising with ngspice

A PDK is now described by a profile, a TOML file that holds the facts
of its devices apart from how each simulator is set up for them, and
profiles for GF180MCU (gf180mcuD, 3.3 V devices) and SKY130 (sky130A,
1.8 V core devices) ship with moslut. `moslut characterise gf180mcu`
writes the ngspice deck itself and builds the tables in one command,
with a record in each table of the profile it came from. The decks in
decks/ and the scripts in scripts/ that this replaces are gone.
`moslut pdk` lists and shows the profiles, checks a profile against its
PDK with a short ngspice run (`moslut pdk probe`) and prints a starter
profile for another PDK (`moslut pdk template`), and docs/ngspice.md
describes all of it.

### The Spectre path

With Spectre, `moslut spectre deck` writes a deck and a run script that
need only Spectre and a POSIX shell on the server, and
`moslut spectre read` reads the nutbin files it leaves into a table, so
Spectre and moslut can be on different machines. When both are on the
same machine, `moslut characterise --simulator spectre` does all three
steps. This path has not been tested against a live Spectre yet, as we
don't have one, and it was written from the manuals and tested on files
in the same format that we make ourselves. Therefore, the first table
built this way is worth a careful look, which docs/spectre.md says how
to do.

### The CSV importer

`moslut import csv` builds a table from a CSV file with one row per bias
point (such as an export from ADE, an `ocnPrint` from OCEAN or a
`wrdata` from ngspice), where it matches the columns, reads their units
and signs and then checks the table it wrote. A map file can give the
columns, scales and signs that it can't work out itself. A large file is
held as numbers, so a million rows take about 380 MB, and
docs/importing.md has a worked example.

### Finding tables, the Pelgrom constants and the demonstration

The interface and the corners module now find the tables in a folder by
what they record (the device, the technology and the corner) rather
than by their file names, and the interface takes VDD, the defaults of
its forms and its header from the tables. `DesignKit` takes each
device's Pelgrom coefficients and the supply from its tables as well,
where `moslut characterise` records them from the profile, and a value
given to `DesignKit` still wins over the table's. `moslut ui --demo`
opens the interface on a synthetic pair of devices (the law is in
`moslut.synthetic`), so it can be tried without building a table.

In 0.1.0 the Pelgrom coefficients of `DesignKit` defaulted to the
GF180MCU values. A kit whose tables record none and which is given
none now has no mismatch data, so every `sigma_*` raises
`MissingQuantity` and the blocks leave their offset and mismatch
metrics out with a warning. The tables of 0.1.0 record none, so a
script that used them with the old defaults should pass the GF180MCU
coefficients itself, as examples/ota_5t.py and
examples/current_mirror.py now do, to keep the numbers it had.

### The corrected circuit blocks

We corrected three things in the blocks, and the numbers below are for
GF180MCU at the interface's default bias of 50 µA, with the
common-source stage at gm/ID of 12 and L of 1 µm, its load at gm/ID of
10 and L of 2 µm and a load capacitance of 1 pF, and the OTA pair at
gm/ID of 15 and L of 1 µm.

First, a diode-connected device with its source on a rail no longer
counts gmb in its conductance, as its source and bulk are both at AC
ground. The conductance of an NFET diode load (at gm/ID of 10 and L of
1 µm) goes from 692.5 µS to 501.7 µS, the gain of the common-source
stage with a diode load from -0.806 to -1.195 and the mirror pole of
the five-transistor OTA with an NFET pair from 161.9 MHz to 109.9 MHz,
with its phase margin from 85.9° to 83.9°.

Then the common-source C_out now includes the load's own capacitance on
the output node, which is its cgd for a current source and its cgs and
cgb for a diode. This moves the NFET stage with a current-source load
only a little (C_out from 1396 fF to 1427 fF and GBW from 68.4 MHz to
66.9 MHz), but with a diode load C_out goes from 1406 fF to 2784 fF and
GBW from 67.9 MHz to 34.3 MHz.

Last, the fT that a block reports as `ft_in` now divides gm by the
total gate capacitance, overlaps included, on every table that can give
it, rather than by the intrinsic cgg, which lowers it by about 9 % to
16 %. For the common-source NFET it goes from 1.042 GHz to 0.915 GHz,
and for the NFET pair of the five-transistor OTA from 757.3 MHz to
653.6 MHz. A table with only the intrinsic cgg gives `ft_est` with a
warning that it is optimistic, and the device comparison takes the
total gate capacitance in the same way.

In addition, each capacitance metric in the blocks now needs only the
capacitances it reads, so a table without some of them still gives the
rest.

### The -ise spelling

The identifiers now use the British -ise spelling, as the text does.
The module `moslut.characterize` is now `moslut.characterise`, the
command `moslut-characterize` is now `moslut-characterise` and
`moslut.search.optimize()` is now `moslut.search.optimise()`, and the
old names are not kept, so a script that uses them has to be changed.
Names that belong to other projects, such as `scipy.optimize`, keep
their own spelling.

### The moslut command

A single `moslut` command now covers everything, with `moslut info`
and `moslut check` to describe a table and say what looks wrong with
it (a damaged or unreadable table is named), `moslut characterise`,
`moslut pdk`, `moslut spectre`, `moslut import csv` and `moslut ui`.
The commands `moslut-characterise` and `moslut-ui` are still there and
take the same options as `moslut characterise` and `moslut ui`.
`moslut characterise` now takes a profile, while a RAW file that has
already been simulated is still built into a table as in 0.1.0, with
`--raw` (or `--from-raw`) and the new name of the command.

## 0.1.0

The first version, with the GF180MCU tables built from ngspice decks,
device queries by bias or by gm/ID, the circuit blocks, the search,
the corners and the browser interface.
