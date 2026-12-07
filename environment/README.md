# Environment Setup

How to reproduce, on a fresh machine, the design environment `moslut`
was developed in: an open analog IC design flow on the GlobalFoundries
GF180MCU 180 nm and SkyWater SKY130 130 nm processes, using Xschem,
ngspice, Magic, KLayout and Netgen.

This guide is optional. `moslut` itself needs only Python, and building
its lookup tables needs ngspice and a PDK besides — sections 3 and 4
cover those two. The rest — Xschem, Magic, KLayout, Netgen and the
launchers — is the surrounding flow, for anyone who wants the same
setup.

The instructions describe the environment as it was actually built and
verified. Where a simpler route exists that was not the one taken, it is
identified as such.

## Contents

- [What you are building](#what-you-are-building)
- [1. Prerequisites](#1-prerequisites)
- [2. Directory layout](#2-directory-layout)
- [3. Building the tools](#3-building-the-tools)
- [4. Installing the PDKs](#4-installing-the-pdks)
  - [Option A — pre-built with ciel](#option-a--pre-built-with-ciel)
  - [Option B — building Open_PDKs from source](#option-b--building-open_pdks-from-source)
  - [GF180MCU build issues](#gf180mcu-build-issues)
- [5. Configuring the environment](#5-configuring-the-environment)
- [6. Verifying the installation](#6-verifying-the-installation)
- [7. Installing the moslut toolkit](#7-installing-the-moslut-toolkit)
- [8. Working on a project](#8-working-on-a-project)
- [Troubleshooting](#troubleshooting)

---

## What you are building

Two things live in separate places, and keeping them separate is what
makes the environment maintainable:

- **`environment/` in this repository** holds the configuration: the
  environment scripts, the launchers and an `xschemrc`. It is small and
  portable.
- **`EDA_HOME`** holds the tool sources, the compiled tool installation
  and the PDKs. It is several gigabytes of build products, is specific
  to the machine, and is never committed.

`EDA_HOME` defaults to `~/IC_Design`. Set it to something else before
sourcing the environment if you prefer; nothing else needs changing.

---

## 1. Prerequisites

Built and verified on **Ubuntu 26.04** with:

| tool | version | role |
|---|---|---|
| ngspice | 46 | circuit simulation |
| Xschem | 3.4.8 | schematic capture and netlisting |
| Magic | 8.3 | layout editing and extraction |
| KLayout | 0.29 | layout viewing and DRC |
| Netgen | 1.5 | LVS |
| Python | 3.14 | tooling (3.11 or later is sufficient) |

**ngspice 42 or later is required.** Earlier versions do not report the
BSIM4 instance parameters that the characterisation flow saves, and the
`moslut` characterisation deck will fail on them.

Build dependencies:

```bash
sudo apt update
sudo apt install -y \
    build-essential git m4 tcsh csh libx11-dev tcl-dev tk-dev \
    libcairo2-dev mesa-common-dev libglu1-mesa-dev libncurses-dev \
    libxpm-dev libxaw7-dev libreadline-dev flex bison automake \
    autoconf libtool pkg-config python3-dev python3-venv
```

Netgen is available as a package and does not need building:

```bash
sudo apt install -y netgen-lvs
```

---

## 2. Directory layout

```
$EDA_HOME/                     default ~/IC_Design
├── Source/                    tool and PDK source trees
├── Install/                   installation prefix for locally built tools
├── PDKs/                      installed PDKs: gf180mcuD/, sky130A/
└── logs/                      build logs

<this repository>/
├── environment/               this guide, environment scripts, launchers, xschemrc
└── moslut/, tests/, ...       the gm/ID design toolkit (see the top-level README)
```

Create the outer tree and clone the repository wherever you like:

```bash
export EDA_HOME="$HOME/IC_Design"
mkdir -p "$EDA_HOME"/{Source,Install,PDKs,logs}

git clone https://github.com/<user>/<repo>.git
cd <repo>
```

---

## 3. Building the tools

Each tool is built into `$EDA_HOME/Install` rather than system-wide, so
it can be rebuilt or rolled back without touching the distribution.
Distribution packages are fine where the versions are recent enough;
ngspice is the one to watch.

```bash
export EDA_SRC="$EDA_HOME/Source"
export EDA_PREFIX="$EDA_HOME/Install"
cd "$EDA_SRC"
```

**ngspice**

```bash
git clone https://git.code.sf.net/p/ngspice/ngspice ngspice
cd ngspice
./autogen.sh
./configure --prefix="$EDA_PREFIX" --with-x --enable-xspice \
            --enable-cider --with-readline=yes
make -j"$(nproc)"
make install
cd ..
```

**Xschem**

```bash
git clone https://github.com/StefanSchippers/xschem.git
cd xschem
./configure --prefix="$EDA_PREFIX"
make -j"$(nproc)"
make install
cd ..
```

**Magic**

```bash
git clone https://github.com/RTimothyEdwards/magic.git
cd magic
./configure --prefix="$EDA_PREFIX"
make -j"$(nproc)"
make install
cd ..
```

**KLayout** builds in place rather than installing to a prefix, which is
why its launcher adds the build directory to the library path:

```bash
git clone https://github.com/KLayout/klayout.git
cd klayout
./build.sh -j"$(nproc)"
cd ..
```

A packaged KLayout works equally well; if you use one, point
`KLAYOUT_BIN` at it (see [section 5](#5-configuring-the-environment)).

Keep the build output. It is the only useful evidence when something
fails later:

```bash
make -j"$(nproc)" 2>&1 | tee "$EDA_HOME/logs/<tool>-build.log"
```

---

## 4. Installing the PDKs

Both PDKs are installed through
[Open_PDKs](https://github.com/RTimothyEdwards/open_pdks), which
normalises each foundry's data into a common layout:

```
$PDK_ROOT/<pdk>/libs.tech/<tool>/     tool configuration
$PDK_ROOT/<pdk>/libs.ref/             cell libraries
```

The variant names `gf180mcuD` and `sky130A` are Open_PDKs' own and are
what the environment scripts expect.

### Option A — pre-built with ciel

`ciel` (formerly `volare`) distributes pre-built Open_PDKs trees. It is
the fastest route on a fresh machine and avoids the build issues in
[Option B](#gf180mcu-build-issues) entirely.

```bash
pip install ciel
export PDK_ROOT="$EDA_HOME/PDKs"

ciel ls-remote --pdk gf180mcu
ciel enable --pdk gf180mcu <version>

ciel ls-remote --pdk sky130
ciel enable --pdk sky130 <version>
```

**This environment was not built this way**, so the route is documented
as the reproducible option rather than the verified one. The resulting
layout is what the scripts here expect.

### Option B — building Open_PDKs from source

This is how the present environment was built.

```bash
cd "$EDA_SRC"
git clone https://github.com/RTimothyEdwards/open_pdks.git open-pdks
cd open-pdks
```

**SKY130** builds without incident:

```bash
./configure \
    --prefix="$EDA_PREFIX" \
    --enable-sky130-pdk \
    --disable-gf180mcu-pdk

make SHARED_PDKS_PATH="$EDA_HOME/PDKs"
make install
```

**GF180MCU**, D variant only:

```bash
./configure \
    --prefix="$EDA_PREFIX" \
    --enable-gf180mcu-pdk \
    --with-gf180mcu-variants=D \
    --disable-sky130-pdk \
    --disable-avalon-sc-gf180mcu

make SHARED_PDKS_PATH="$EDA_HOME/PDKs"
```

`--disable-avalon-sc-gf180mcu` omits the optional Avalon standard-cell
library, which expects a merged GDS file that is not always present and
is not needed for a transistor-level Xschem/ngspice flow.

### GF180MCU build issues

The GF180MCU recipe and the upstream primitive-library repository have
not always agreed on file layout. Four problems were encountered, each
with a one-line fix in the Open_PDKs GF180MCU makefile. A current
Open_PDKs may have fixed some or all of them upstream; check whether the
symptom appears before applying anything.

**Symbol directory renamed.** The recipe expected
`cells/xschem/symbols`; the repository contains
`cells/xschem/gf180mcu_fd_pr`. The build stops with
`cannot stat .../cells/xschem/symbols`. Change the copy rule to:

```make
cp -rp ${GF180MCU_PR_PATH}/cells/xschem/gf180mcu_fd_pr ${XSCHEM_STAGING_$*}
```

**Missing Xschem menu.** The PDK's own `xschemrc` sources a
`xschem-menu` file that the recipe did not copy. Xschem starts, begins
loading GF180MCU, then fails with
`couldn't read file ".../libs.tech/xschem/xschem-menu"`. Add:

```make
cp -rp ${GF180MCU_PR_PATH}/cells/xschem/xschem-menu ${XSCHEM_STAGING_$*}
```

**Symlinks on a repeated build.** The recipe creates compatibility
symlinks for the ngspice and Xyce model files with plain `ln -s`, which
fails if a previous partial build already created them. Use `ln -sf` for
both, which makes the target safe to re-run.

**`make install` ignores the variant selection.** With
`--with-gf180mcu-variants=D` the generated makefile still declares
`install-D: install-A`, so `make install` tries to install the A variant
that was never built. Invoke the staging installer directly instead:

```bash
cd "$EDA_SRC/open-pdks/gf180mcu"

../common/staging_install.py -std_format \
    -source "$PWD/gf180mcuD" \
    -finalpath "$EDA_HOME/PDKs/gf180mcuD" \
    -variable PDKPATH \
    -link_from none
```

If you apply any of these, the Open_PDKs tree now carries local
modifications. Record them before they are lost:

```bash
cd "$EDA_SRC/open-pdks"
git diff > "$EDA_HOME/open-pdks-local.patch"
```

and inspect `git status` before any `git pull`, `reset`, `checkout` or
`restore` in that tree.

**Verify the install.** These files must exist:

```bash
ls "$EDA_HOME/PDKs/gf180mcuD/libs.tech/ngspice/design.ngspice"
ls "$EDA_HOME/PDKs/gf180mcuD/libs.tech/ngspice/sm141064.ngspice"
ls "$EDA_HOME/PDKs/gf180mcuD/libs.tech/xschem/xschemrc"
ls "$EDA_HOME/PDKs/sky130A/libs.tech/combined/sky130.lib.spice"
ls "$EDA_HOME/PDKs/sky130A/libs.tech/xschem/xschemrc"
```

---

## 5. Configuring the environment

Everything below is in `environment/` in this repository. Enter the
environment from the repository root with:

```bash
source environment/setup.sh
```

This loads the shared variables, the tool locations, and the PDK
selected in a previous session — GF180MCU if none has been.

| file | purpose |
|---|---|
| `environment/setup.sh` | entry point; sources the rest |
| `environment/env.sh` | `EDA_HOME` and friends; the `pdk` function; `PATH` |
| `environment/tool_paths.sh` | where each tool binary lives |
| `environment/pdks/gf180mcuD.sh` | GF180MCU configuration paths |
| `environment/pdks/sky130A.sh` | SKY130 configuration paths |
| `environment/launchers/` | wrappers that enter the environment before each tool |
| `environment/xschemrc` | loads the active PDK's Xschem config; sets the netlist directory |

Exported variables:

| variable | default | meaning |
|---|---|---|
| `EDA_HOME` | `~/IC_Design` | root of the out-of-repository trees |
| `EDA_SRC` | `$EDA_HOME/Source` | tool and PDK sources |
| `EDA_PREFIX` | `$EDA_HOME/Install` | installation prefix; prepended to `PATH` |
| `PDK_ROOT` | `$EDA_HOME/PDKs` | parent of the installed PDKs |
| `PDK` | `gf180mcuD` | the active process |

**Switching PDK:**

```bash
pdk gf180      # GF180MCU, variant D
pdk sky130     # SKY130, variant A
pdk status     # active and configured PDK
```

This re-exports `PDK`, `MAGIC_RC`, `NETGEN_SETUP`, `XSCHEM_PDK_ROOT` and
`KLAYOUT_PATH`, and records the choice in `environment/current_pdk`
(untracked) for the next shell. It affects the current shell only: a tool already
running continues with the PDK it started with, so **restart Xschem
after switching**.

`environment/launchers` is prepended to `PATH`, so `xschem`, `magic`,
`klayout` and `netgen` resolve to the wrappers. Each wrapper sources the
environment itself, so it works from a desktop launcher as well as from
a shell.

If your tools are elsewhere — a packaged KLayout, say — override the
binary path rather than editing anything:

```bash
export KLAYOUT_BIN=/usr/bin/klayout
```

To make the environment permanent, add to `~/.bashrc`:

```bash
source /path/to/<repo>/environment/setup.sh
```

---

## 6. Verifying the installation

```bash
source environment/setup.sh
pdk status
command -v xschem magic klayout netgen
ngspice --version | head -2
```

Then check that each PDK simulates. Create a scratch directory, draw a
single NMOS with a DC sweep, and netlist it from Xschem — or, faster,
run the models directly:

```bash
cd "$(mktemp -d)"

cat > probe.spice <<'EOF'
** GF180MCU model probe
XM1 D G 0 0 nfet_03v3 L=1u W=10u nf=1 ad=0 as=0 pd=0 ps=0
VGS G 0 1.2
VDS D 0 1.65
.include PDK_PATH/design.ngspice
.lib PDK_PATH/sm141064.ngspice typical
.control
op
print @m.xm1.m0[id] @m.xm1.m0[gm] @m.xm1.m0[vth]
.endc
.end
EOF

sed -i "s|PDK_PATH|$PDK_ROOT/gf180mcuD/libs.tech/ngspice|g" probe.spice
ngspice -b probe.spice
```

A working GF180MCU install prints a drain current near 186 uA and a
threshold near 0.69 V. The **first line of a SPICE deck
is always the title**, so the comment at the top is required — without
it ngspice treats the device line as the title and the circuit is empty.

For SKY130 the equivalent model line is:

```spice
.lib $PDK_ROOT/sky130A/libs.tech/combined/sky130.lib.spice tt
```

Two acceptance tests confirmed this environment: a 1.8 V CMOS inverter
on SKY130A, drawn, netlisted, simulated and plotted; and a `nfet_03v3`
I<sub>D</sub>–V<sub>DS</sub> family on GF180MCU D. If either stops
working after a change, debug in this order: `pdk status`, the tool's
startup output, `XSCHEM_PDK_ROOT`, the model includes, the generated
netlist, then the netlist directory.

---

## 7. Installing the moslut toolkit

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The test suite constructs an analytic device model of its own, so it
passes with no simulation data present; the tests that need the real
databases are skipped until those exist.

The characterisation tables are not in the repository, as they are
about 550 MB each. With the environment sourced, `PDK_ROOT` and
`ngspice` are already set, and one command builds both typical
GF180MCU tables, which took 1 min 37 s with three ngspice processes on
a six-core machine:

```bash
moslut characterise gf180mcu --corner typical --jobs 3 --out data
```

[Characterisation](../README.md#characterisation) in the top-level
README and [docs/ngspice.md](../docs/ngspice.md) have the details. The
interface still finds its tables by the names
`gf180_<nfet|pfet>_3v3_<corner>.npz`, so for now we rename the two
tables,

```bash
mv data/gf180mcu_nfet_03v3_typical.npz data/gf180_nfet_3v3_typical.npz
mv data/gf180mcu_pfet_03v3_typical.npz data/gf180_pfet_3v3_typical.npz
```

and then

```bash
moslut ui
```

serves the design interface at `http://127.0.0.1:8765/`.

---

## 8. Working on a project

Design projects live outside this repository, wherever you keep them.
The layout the `xschemrc` here supports is:

```
<project>/
├── README.md          purpose, specification, results
├── schematics/        Xschem .sch and .sym files — the source
├── scripts/           analysis and post-processing
├── docs/              derivations, figures, reports
├── exports/           curated figures and tables
└── simulations/       generated: netlists, RAW files (not tracked)
```

`schematics/` is the source of truth. `simulations/` is generated, is
large, and contains absolute paths, so keep it out of version control;
it is recreated by opening the schematic and netlisting.

`environment/xschemrc` directs netlists into the sibling `simulations/`
directory automatically when a schematic is opened from `schematics/`.

**Reference the PDK models through the Tcl variable, never an absolute
path**, so that schematics netlist correctly on any machine:

| PDK | model include |
|---|---|
| GF180MCU | `.include $::180MCU_MODELS/design.ngspice`<br>`.lib $::180MCU_MODELS/sm141064.ngspice typical` |
| SKY130 | `.lib $::SKYWATER_MODELS/sky130.lib.spice tt` |

The variable expands only if the `code_shown` element carrying the
include has Tcl evaluation enabled:

```
only_toplevel=true
format="tcleval( @value )"
```

Without it the netlist contains the literal variable name and ngspice
cannot find the models.

Corner sections are `typical`, `ff`, `ss`, `fs`, `sf` for GF180MCU and
`tt`, `ff`, `ss`, `sf`, `fs` for SKY130. GF180MCU's `design.ngspice`
also defines the statistical switches `sw_stat_global` and
`sw_stat_mismatch`, both defaulting to 0, so a nominal run is nominal;
set `sw_stat_mismatch=1` for Monte Carlo mismatch analysis.

---

## Troubleshooting

**Xschem loads the wrong PDK.** `pdk` affects the current shell only.
Check `pdk status`, then restart Xschem from a shell where the
environment has been re-sourced.

**A model variable appears unexpanded in the netlist.** The
`code_shown` element is missing `format="tcleval( @value )"`. Inspect
the generated netlist in `simulations/` — it is the fastest way to
confirm what ngspice actually received.

**ngspice cannot find a RAW file.** Netlists are written to the
project's `simulations/` directory, and `write` in a `.control` block is
relative to the working directory, which may not be the same. Use an
absolute path or check where Xschem reported it wrote the netlist.

**`@m.xm1.m0[...]` reports as unavailable.** Either the instance path is
wrong — the device inside the PDK subcircuit is usually `m.x<inst>.m0` —
or the deck's first line was consumed as the SPICE title, leaving the
circuit without that device.

**A tool resolves to the distribution version.** `environment/launchers`
and `$EDA_PREFIX/bin` are prepended to `PATH` when the environment is
sourced. Check with `command -v xschem`; if it points outside the
repository, the environment has not been sourced in that shell.

**Open_PDKs rebuild fails after it previously succeeded.** The tree
probably carries local modifications (see
[GF180MCU build issues](#gf180mcu-build-issues)). Run `git status` and
`git diff` there before any operation that would discard them.
