# Analog IC Design

Analog integrated-circuit design on open process design kits — the
GlobalFoundries GF180MCU 180 nm and SkyWater SKY130 130 nm processes —
using an open tool chain of Xschem, ngspice, Magic, KLayout and Netgen.

The repository holds the reusable tooling developed alongside the design
work, the environment configuration needed to reproduce the flow, and,
as they mature, the design projects themselves.

## Contents

- [Repository layout](#repository-layout)
- [Tools](#tools)
- [Environment](#environment)
  - [Prerequisites](#prerequisites)
  - [Directory conventions](#directory-conventions)
  - [Process design kits](#process-design-kits)
  - [Entering the environment](#entering-the-environment)
  - [Model includes](#model-includes)
- [Projects](#projects)

---

## Repository layout

```
.
├── tools/
│   └── moslut/        gm/ID lookup-table design toolkit (installable)
├── setup/             environment scripts and Xschem configuration
├── projects/          design projects (to be added)
└── README.md
```

Three trees are deliberately absent. Tool sources, the tool installation
prefix and the PDKs are multi-gigabyte build products; they live outside
the repository at a location the environment scripts point to, and are
reproduced from the instructions below rather than committed.

---

## Tools

### moslut — g<sub>m</sub>/I<sub>D</sub> design from lookup tables

[`tools/moslut`](tools/moslut/) characterizes a transistor once with
ngspice and stores every quantity the compact model reports as a dense
table over channel length, body bias, drain voltage and gate voltage.
Design then proceeds by inversion level rather than by gate voltage,
with circuit-block analysis, design-space search and process-corner
envelopes built on the tables. A browser interface exposes all of it
without code.

```bash
pip install -e "tools/moslut[dev]"
pytest tools/moslut
moslut-ui
```

The [README](tools/moslut/README.md) is the introduction and the
[design reference](tools/moslut/DESIGN.md) documents every method and
assumption. The package is self-contained and may be split into its own
repository with `git subtree split --prefix=tools/moslut`.

The current databases characterize the GF180MCU 3.3 V devices.

---

## Environment

### Prerequisites

The flow was built and verified with:

| tool | version | role |
|---|---|---|
| ngspice | 46 | simulation |
| Xschem | 3.4.8 | schematic capture and netlisting |
| Magic | — | layout and extraction |
| KLayout | — | layout viewing and DRC |
| Netgen | — | LVS |
| Python | 3.14 | tooling; 3.9 or later is sufficient |

Each is built from source into a private prefix so that it can be
updated independently of the distribution. Distribution packages work
where their versions are recent enough; ngspice in particular should be
version 42 or later for correct BSIM4 instance-parameter reporting.

### Directory conventions

The environment is parameterized by a single root, `EDA_HOME`, which
holds everything too large or too machine-specific to commit:

```
$EDA_HOME/
├── Source/        tool and PDK source trees
├── Install/       tool installation prefix
├── PDKs/          installed PDKs: gf180mcuD/, sky130A/
├── Launchers/     wrappers that source the environment before each tool
└── logs/
```

`setup/env.sh` defaults `EDA_HOME` to `$HOME/IC_Design` and exports:

| variable | value | purpose |
|---|---|---|
| `EDA_SRC` | `$EDA_HOME/Source` | source trees |
| `EDA_PREFIX` | `$EDA_HOME/Install` | installation prefix; prepended to `PATH` |
| `PDK_ROOT` | `$EDA_HOME/PDKs` | parent of the installed PDKs |
| `PDK` | `gf180mcuD` or `sky130A` | the active process |

To relocate the build trees, set `EDA_HOME` before sourcing the
environment. Nothing else needs to change.

### Process design kits

Both PDKs are installed through [Open_PDKs](https://github.com/RTimothyEdwards/open_pdks),
which normalizes the foundry data into a common layout under
`$PDK_ROOT/<pdk>/libs.tech/<tool>/` and `libs.ref/`. The variant names
`gf180mcuD` and `sky130A` are Open_PDKs' own.

**GF180MCU.** Configure Open_PDKs for the D variant only, build, and
install into `PDK_ROOT`:

```bash
cd "$EDA_SRC/open-pdks"

./configure \
    --prefix="$EDA_PREFIX" \
    --enable-gf180mcu-pdk \
    --with-gf180mcu-variants=D \
    --disable-sky130-pdk \
    --disable-avalon-sc-gf180mcu

make SHARED_PDKS_PATH="$PDK_ROOT"
make install
```

The GF180MCU Xschem recipe in Open_PDKs has not always agreed with the
layout of the upstream primitive-library repository, and a build may
need its file-copy rules adjusted before the Xschem symbols and the
model testbenches install. If the installation completes but Xschem
cannot find `gf180mcu_fd_pr`, the staging installer can be invoked
directly on the built tree:

```bash
cd "$EDA_SRC/open-pdks/gf180mcu"

../common/staging_install.py -std_format \
    -source "$PWD/gf180mcuD" \
    -finalpath "$PDK_ROOT/gf180mcuD" \
    -variable PDKPATH \
    -link_from none
```

**SKY130.** The same procedure with the SKY130 options:

```bash
./configure \
    --prefix="$EDA_PREFIX" \
    --enable-sky130-pdk \
    --disable-gf180mcu-pdk

make SHARED_PDKS_PATH="$PDK_ROOT"
make install
```

**Pre-built alternative.** Both PDKs are also distributed pre-built by the
`ciel` package manager (formerly `volare`), which installs the same
Open_PDKs layout into `PDK_ROOT` without a source build:

```bash
pip install ciel
ciel ls-remote --pdk gf180mcu
ciel enable --pdk gf180mcu <version>
ciel enable --pdk sky130 <version>
```

This route was not used to build the present environment and is
included as the reproducible option for a fresh machine. The resulting
directory layout is compatible with the scripts here.

A correct installation places the model files at:

```
$PDK_ROOT/gf180mcuD/libs.tech/ngspice/design.ngspice
$PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice
$PDK_ROOT/sky130A/libs.tech/combined/sky130.lib.spice
```

### Entering the environment

```bash
source setup/setup.sh
```

loads the common variables, the tool locations, and the PDK selected in
a previous session (GF180MCU if none). The active PDK is switched with

```bash
pdk gf180      # GF180MCU, variant D
pdk sky130     # SKY130, variant A
pdk status
```

which exports `PDK`, the tool-specific configuration paths
(`MAGIC_RC`, `NETGEN_SETUP`, `XSCHEM_PDK_ROOT`, `KLAYOUT_PATH`), and
records the choice for the next shell. Launch tools through the wrappers
in `$EDA_HOME/Launchers`, which source the environment first; the Xschem
wrapper also loads `setup/xschemrc`, which in turn loads the active
PDK's own Xschem configuration.

Switching PDKs re-exports the variables in the current shell only. A
tool that was already running continues to use the PDK it started with.

### Model includes

Each PDK's Xschem configuration defines a Tcl variable holding the path
to its models. Schematics reference that variable rather than an
absolute path, so they netlist correctly on any machine where the
environment has been set up:

| PDK | variable | model include |
|---|---|---|
| GF180MCU | `$::180MCU_MODELS` | `.include $::180MCU_MODELS/design.ngspice`<br>`.lib $::180MCU_MODELS/sm141064.ngspice typical` |
| SKY130 | `$::SKYWATER_MODELS` | `.lib $::SKYWATER_MODELS/sky130.lib.spice tt` |

The variable is expanded only if the `code_shown` element carrying the
include has Tcl evaluation enabled:

```
format="tcleval( @value )"
```

Without it, the generated netlist contains the literal variable name and
ngspice fails to find the models. GF180MCU corner sections are `typical`,
`ff`, `ss`, `fs` and `sf`; SKY130 corners are `tt`, `ff`, `ss`, `sf` and
`fs`.

`design.ngspice` also sets the GF180MCU statistical switches. Both
`sw_stat_global` and `sw_stat_mismatch` default to 0, so a nominal
simulation is exactly that; set `sw_stat_mismatch=1` for Monte Carlo
mismatch analysis.

---

## Projects

Design projects will be added under `projects/` as they are completed.
Each follows one layout:

```
projects/<name>/
├── README.md          purpose, specification, results
├── schematics/        Xschem .sch and .sym files — the source
├── scripts/           analysis and post-processing
├── docs/              derivations, figures, reports
├── exports/           curated figures and tables
└── simulations/       generated: netlists, RAW files (not tracked)
```

`schematics/` is the source of truth. `simulations/` is generated by
Xschem, holds files that are large and that carry absolute paths, and
is excluded from version control; it is recreated by opening the
schematic and netlisting. The Xschem configuration in `setup/xschemrc`
directs netlists to the sibling `simulations/` directory automatically
when a schematic is opened from `schematics/`.
