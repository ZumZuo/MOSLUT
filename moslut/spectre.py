"""
This module is the Spectre path, which lets someone with Cadence
Spectre build their own tables with moslut, including when Spectre runs
on a remote server. It has not been tested against a live Spectre, as
we don't have one, so everything here was written from the Spectre
manuals and from real nutbin files that other projects publish, and it
is tested on files we make ourselves in the same format.

The path has three steps, which may run on different machines:

    write_deck()     writes a folder with a command-line Spectre netlist
                     per length, a POSIX shell script that runs them and
                     a README, on any machine with moslut
    run.sh           runs on the machine with Spectre and needs nothing
                     else (no Python and no moslut), writing one
                     gzip-compressed nutbin file per length
    read()           reads the folder once it is copied back and writes
                     the table through database.write()

characterise() does all three in one go, for when moslut is installed
on the machine that has Spectre.

The netlist
-----------
We run Spectre once per length, as a binned model can change its bin
when the length is swept inside one run, and this also means a long run
can be resumed and copied back in pieces. Each length's netlist sweeps
the body bias, then VDS, then a dc analysis over VGS, with every list of
values written out so that the grid is exactly the profile's. The source
is at ground and the sweeps set source-referenced magnitudes, so for a
PFET the sources are driven with the opposite sign, as in the flows of
Murmann and of pygmid. We save only the operating-point quantities we
use, under their names for BSIM4 in Spectre, and the drain and bulk
nodes, which let read() check that each point is the bias it should be
(the gate's is the sweep itself, which the rawfile always carries).

Signs and units
---------------
ID comes from ids, which is the channel current, and not from id, which
also carries the gate tunnelling current. We take the polarity from the
data rather than assume it: ids must have one sign wherever the current
is large, and ID = s * ids and VTH = s * vth with s that sign, which is
-1 for a PFET in BSIM4. GM, GDS and GMB (from gmbs) are positive for
both polarities, and VDSAT is stored as a magnitude only when its sign
is the same at every point.

Capacitance
-----------
BSIM4 in Spectre reports the 4 x 4 matrix c_ij = dQi/dVj with its signs
(the diagonal positive and the gate row's other entries negative), where
the gate terms already include the overlap and fringing capacitance,
while the junction capacitances cjd and cjs are reported apart from it.
We therefore store the six totals, which are

    CGG_TOT = cgg            CGD_TOT = -cgd          CGS_TOT = -cgs
    CGB_TOT = |cgb|          CDB_TOT = cjd - cdb     CSB_TOT = cjs - csb

and not the intrinsic matrix with CGDO, CGSO, CAPBD and CAPBS. The
reason is that Spectre doesn't give us the intrinsic matrix: its cgd and
cgs already hold the overlap, so storing them as the intrinsic CGD and
CGS would count the overlap twice once a feature adds CGDO to them, and
the intrinsic-only values (cggbo, cgdbo and the rest) are only nine of
the sixteen and are untested. The totals are what the design features
use, so nothing is lost for them. We take the magnitude of cgb, as on a
real Spectre file it took the other sign at about 6 % of the points,
and the design features use the magnitude of every total in any case.

We check the convention on the data before using it. The gate row of a
signed matrix sums to zero, so if |cgg + cgd + cgs + cgb| is small we
take the signed form above, and if instead |cgg - cgd - cgs - cgb| is
small (a model that reports the gate terms as positive values) we use
them as they are, while if neither is small we refuse the folder. In
addition, the deck saves the intrinsic gate terms cggbo, cgdbo and
cgsbo, so we can check that the overlap really is inside cgd and cgs,
which means -cgd - |cgdbo| and -cgs - |cgsbo| are not negative and add
up to about cgg - |cggbo|, and we warn when they don't, or when the
file doesn't have them (as with PSP, whose gate terms leave the overlap
out). Any other quantity of SAVED that the file lacks is named in a
warning as well, and the table leaves out what needs it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

import numpy as np

from . import database, nutbin
from . import pdk as pdk_module


__all__ = [
    "SAVED",
    "SpectreWarning",
    "write_deck",
    "save_deck",
    "read",
    "characterise",
    "spectre_version",
]


# The operating-point quantities the deck saves, under their names for
# BSIM4 in Spectre.
SAVED = (
    "ids", "gm", "gds", "gmbs", "vth", "vdsat",
    "cgg", "cgd", "cgs", "cgb", "cdb", "csb", "cjd", "cjs",
    "cggbo", "cgdbo", "cgsbo",
)

REQUIRED = ("ids", "gm", "gds")

RESULTS = "results"

DECK_INFO = "deck.json"

MANIFEST = "manifest.txt"

# These are our names in the netlist, with a prefix so that they can't
# meet a parameter of the PDK's library.
_GS, _DS, _SB, _L = "moslut_gs", "moslut_ds", "moslut_sb", "moslut_l"

# The sweeps are named without "_" or "-", which Spectre uses in the
# plot names it makes from them.
_SWEEPS = ("swsb", "swds", "swgs")

# We keep each list to 999 values as a precaution, as the plot names we
# have seen give a sweep's index in three digits and we don't know what
# Spectre writes beyond that.
_MOST_VALUES = 999


class SpectreWarning(UserWarning):
    """Something in Spectre's output that is worth a look."""


def _number(value):
    return f"{float(value):.12g}"


def _values(values, indent):
    """A values=[...] list, broken over lines with backslashes."""

    numbers = [_number(v) for v in values]
    lines = []

    for start in range(0, len(numbers), 10):
        lines.append(" ".join(numbers[start:start + 10]))

    joint = " \\\n" + " " * indent

    return "values=[" + joint.join(lines) + "]"


def _length_name(index):
    return f"L{index:03d}"


# ----------------------------------------------------------------------
# The deck
# ----------------------------------------------------------------------

def _device_and_setup(profile, device):
    if not isinstance(profile, pdk_module.Profile):
        profile = pdk_module.load(profile)

    device = device if isinstance(device, pdk_module.Device) else profile.device(device)

    return profile, device, profile.simulator("spectre")


def _root(profile, setup, pdk_root):
    """
    The folder the PDK is installed in on the machine that runs Spectre,
    with where we took it from ("argument", "profile" or "PDK_ROOT"),
    which is ("", None) when the setup doesn't need it.

    We keep it as the plain string it was given and don't resolve it
    here, as it is a path on that machine, which may well not be this
    one. Spectre expands "~" and environment variables in an include
    path itself, and a Path would be written with backslashes on
    Windows.
    """

    if not any("{pdk_root}" in line for line in setup.library + setup.options):
        return "", None

    for value, source in (
        (pdk_root, "argument"),
        (profile.pdk_root, "profile"),
        (os.environ.get("PDK_ROOT"), "PDK_ROOT"),
    ):
        if value:
            if isinstance(value, os.PathLike):
                value = Path(value).as_posix()

            return str(value), source

    raise ValueError(
        f"The {profile.name} profile's [spectre] library needs the folder "
        f"the PDK is installed in on the machine that runs Spectre. Pass "
        f"--pdk-root, or set pdk_root in the profile's [pdk] table."
    )


def _body(profile, device, setup, corner, root):
    # Any other lines the profile gives go in after the library, with
    # the same two placeholders filled in.
    options = [
        line.replace("{pdk_root}", root).replace(
            "{section}", setup.section(corner)
        )
        for line in setup.options
    ]

    sign = 1 if device.type == "nfet" else -1
    flip = "" if sign == 1 else "-"
    back = "-" if sign == 1 else ""

    instance = (
        setup.instance.replace("{model}", setup.model(device))
        .replace("{L}", _L)
        .replace("{W}", _number(setup.length(device.W)))
        .replace("{nf}", str(device.nf))
    )

    path = setup.device_path(device)
    saves = [f"{path}:{name}" for name in SAVED]
    save_lines = []

    for start in range(0, len(saves), 6):
        save_lines.append(" ".join(saves[start:start + 6]))

    for axis, values in (("VSB", device.VSB), ("VDS", device.VDS), ("VGS", device.VGS)):
        if len(values) > _MOST_VALUES:
            raise ValueError(
                f"{device.name} has {len(values)} values of {axis}, and the "
                f"Spectre deck takes at most {_MOST_VALUES} per sweep."
            )

    lines = [
        f"// moslut characterisation: {profile.name} {device.name} {corner}",
        "simulator lang=spectre",
        "global 0",
        "",
        "// The PDK's models at this corner",
        *setup.library_lines(corner, root),
        *options,
        "",
        f"parameters {_GS}=0 {_DS}=0 {_SB}=0",
        "",
        "// The device, with its source at ground. The sweeps set",
        "// source-referenced magnitudes, which a PFET takes with the",
        "// opposite sign.",
        instance,
        f"moslut_vg (g 0) vsource dc={flip}{_GS}",
        f"moslut_vd (d 0) vsource dc={flip}{_DS}",
        f"moslut_vb (b 0) vsource dc={back}{_SB}",
        "moslut_vs (s 0) vsource dc=0",
        "",
        "save d b",
        "save " + " \\\n     ".join(save_lines),
        "",
        f"moslutOptions options temp={_number(device.temperature)} "
        f"rawfmt=nutbin save=selected",
        "",
        f"{_SWEEPS[0]} sweep param={_SB} {_values(device.VSB, 4)} {{",
        f"  {_SWEEPS[1]} sweep param={_DS} {_values(device.VDS, 6)} {{",
        f"    {_SWEEPS[2]} dc param={_GS} {_values(device.VGS, 8)}",
        "  }",
        "}",
        "",
    ]

    return "\n".join(lines)


def _title(profile, device, corner, index, length):
    return (
        f"// moslut {profile.name} {device.name} {corner} "
        f"L={_number(length)} index={index}"
    )


def _length_netlist(profile, device, setup, corner, index, length):
    # The first line of a Spectre netlist is its title, which Spectre
    # writes into the rawfile, so the file says what it holds.
    return "\n".join(
        [
            _title(profile, device, corner, index, length),
            "simulator lang=spectre",
            f"parameters {_L}={_number(setup.length(length))}",
            'include "device.scs"',
            "",
        ]
    )


_RUN = r"""#!/bin/sh
# This runs the moslut characterisation of @DEVICE@ (@PROFILE@, @CORNER@)
# with Spectre, one length at a time, and needs nothing but Spectre and
# the PDK. See README.txt.
#
#     sh run.sh              runs every length that isn't done yet
#     sh run.sh L000 L001    runs only these lengths
#
# SPECTRE names the command (spectre by default) and SPECTRE_FLAGS adds
# options to every run, for example SPECTRE_FLAGS="+aps".

cd "$(dirname "$0")" || exit 1
here=$(pwd)

SPECTRE=${SPECTRE:-spectre}
SPECTRE_FLAGS=${SPECTRE_FLAGS:-}

if ! command -v "$SPECTRE" >/dev/null 2>&1; then
    echo "run.sh: '$SPECTRE' is not on PATH. Set up Cadence first, or set SPECTRE." >&2
    exit 1
fi

# A length is skipped below when its results are there, so results of
# other netlists (from before the deck was written again, say) must not
# be taken for this deck's.
if [ -f @MANIFEST@ ] && ! grep -q "^deck_sha256=@DECK@\$" @MANIFEST@; then
    echo "run.sh: @MANIFEST@ and @RESULTS@/ here are from another deck, as its" >&2
    echo "netlists have changed since they were run. Move them away, or copy" >&2
    echo "the deck into a new folder, and run it again." >&2
    exit 1
fi

mkdir -p @RESULTS@

if [ ! -f @MANIFEST@ ]; then
    {
        echo "moslut_deck=1"
        echo "profile=@PROFILE@"
        echo "profile_sha256=@SHA@"
        echo "deck_sha256=@DECK@"
        echo "device=@DEVICE@"
        echo "corner=@CORNER@"
        echo "lengths=@COUNT@"
    } > @MANIFEST@
fi

version=$("$SPECTRE" -version 2>&1 | head -n 1)
echo "spectre=$version" >> @MANIFEST@
echo "started=$(date)" >> @MANIFEST@

all="@LENGTHS@"

if [ $# -gt 0 ]; then
    lengths="$*"
else
    lengths=$all
fi

failed=0

# The first result tells us whether the device's quantities are in the
# file under the name the deck saved them under (in either case, and
# with "/" or "." between the levels), so that a wrong name costs one
# length rather than the whole run.
checked=0

check_names() {
    if gzip -dc "$here/@RESULTS@/$1.raw.gz" 2>/dev/null | grep -qi -e @IDS@; then
        checked=1
        return 0
    fi

    echo "$1: the results have no @PATH@:ids, so the profile's [spectre] device" >&2
    echo "may not be the name Spectre gives the transistor (an inline subcircuit" >&2
    echo "gives it the name of its own instance, for example). The names that" >&2
    echo "Spectre wrote are near the top of the file, which this shows:" >&2
    echo "    gzip -dc @RESULTS@/$1.raw.gz | head -c 4000" >&2
    echo "The other lengths were not run. Correct the profile, then write the" >&2
    echo "deck again into a new folder and run that." >&2
    exit 1
}

for name in $lengths; do
    out="$here/@RESULTS@/$name"

    if [ ! -f "$name.scs" ]; then
        echo "$name: there is no $name.scs" >&2
        failed=1
        continue
    fi

    # A length is done once its compressed file is complete, as we
    # write it under another name and rename it at the end.
    if [ -s "$out.raw.gz" ] && gzip -t "$out.raw.gz" 2>/dev/null; then
        echo "$name: done before, skipped"
        [ $checked -eq 1 ] || check_names "$name"
        continue
    fi

    rm -rf "$out.raw" "$out.raw.gz" "$out.raw.gz.part" "$out.raw.psf"
    echo "$name: running"

    # shellcheck disable=SC2086
    "$SPECTRE" $SPECTRE_FLAGS -format nutbin -raw "$out.raw" =log "$out.log" "$name.scs"
    status=$?

    if [ $status -ne 0 ] || ! grep -q "completes with 0 errors" "$out.log" 2>/dev/null; then
        echo "$name: spectre failed (exit status $status), see @RESULTS@/$name.log" >&2
        echo "$name failed $(date)" >> @MANIFEST@
        failed=1
        continue
    fi

    if [ ! -f "$out.raw" ] || [ "$(head -c 6 "$out.raw")" != "Title:" ]; then
        echo "$name: spectre did not write a nutbin file at @RESULTS@/$name.raw" >&2
        echo "$name failed $(date)" >> @MANIFEST@
        failed=1
        continue
    fi

    # A disk that is full, say, makes gzip fail, and then the length is
    # not done, although Spectre's own file is left as it is.
    if gzip -c "$out.raw" > "$out.raw.gz.part" && mv "$out.raw.gz.part" "$out.raw.gz"; then
        rm -f "$out.raw"
    else
        rm -f "$out.raw.gz.part"
        echo "$name: compressing @RESULTS@/$name.raw failed" >&2
        echo "$name failed $(date)" >> @MANIFEST@
        failed=1
        continue
    fi

    rm -rf "$out.raw.psf"
    echo "$name done $(date)" >> @MANIFEST@
    echo "$name: done"
    [ $checked -eq 1 ] || check_names "$name"
done

if [ $failed -ne 0 ]; then
    echo "Some lengths failed. Running sh run.sh again retries them and skips the rest." >&2
    exit 1
fi

# When only some lengths were asked for, the others may not be done.
finished=0

for name in $all; do
    if [ -s "@RESULTS@/$name.raw.gz" ]; then
        finished=$((finished + 1))
    fi
done

if [ $finished -lt @COUNT@ ]; then
    echo "$finished of the @COUNT@ lengths are done. Running sh run.sh with no names does the rest."
    exit 0
fi

# moslut sets MOSLUT_LOCAL when it runs this script itself, on the
# machine it is installed on, where there is nothing to copy back.
if [ -n "${MOSLUT_LOCAL:-}" ]; then
    echo "Every length is done."
else
    echo "Every length is done. Copy @RESULTS@/ and @MANIFEST@ back to where moslut is."
fi
"""


_README = """\
moslut characterisation deck for {device} ({profile}, corner {corner})

This folder was written by moslut {version} and runs on any machine
with Spectre and the PDK, without Python or moslut. The netlists include
the PDK's models from

{libraries}

so that path must exist on the machine where Spectre runs (pass
--pdk-root to "moslut spectre deck" if it is somewhere else there).

To run it, copy the folder to the server, then

    cd {folder}
    sh run.sh

which runs Spectre once per length ({count} lengths of {points} points
each) and writes results/L000.raw.gz and so on, along with a log per
length and manifest.txt. If the run stops, running "sh run.sh" again
skips the lengths that are done. "sh run.sh L000 L001" runs only those
lengths, so the work can be split between machines.

When it says that every length is done, copy results/ and manifest.txt
back into this folder on the machine with moslut, for example with

    rsync -av server:{folder}/results server:{folder}/manifest.txt .

and read them into a table with

    moslut spectre read . --profile {profile_arg} --device {device} --corner {corner} -o {table}

The files here are:

    device.scs     the device, the sources, the saves and the sweeps
    L000.scs ...   one netlist per length, which includes device.scs
    run.sh         the run script
    deck.json      the grid, which "moslut spectre read" checks against
"""


def _pattern(path):
    """
    A basic regular expression for grep that matches the device path as
    a whole variable name, in any case (with grep -i) and with "/" or "."
    between the levels.
    """

    parts = []

    for character in path:
        if character in "./":
            parts.append("[./]")
        elif character in "\\[]*^$":
            parts.append("\\" + character)
        else:
            parts.append(character)

    return "[[:space:]]" + "".join(parts)


def _quoted(path):
    """
    `path` as it is typed into the shell that runs the read command on
    this machine. That is sh on Linux and macOS, where shlex.quote()
    quotes it, while on Windows it is cmd or PowerShell, where cmd
    doesn't take single quotes and a backslash is a part of the path, so
    there we put it in double quotes, which no Windows file name can
    hold.
    """

    if os.name == "nt":
        return f'"{path}"'

    return shlex.quote(path)


def write_deck(profile, device, corner=None, pdk_root=None):
    """
    The files of a Spectre characterisation of `device` at `corner`, as
    a dict of file name -> text, which save_deck() writes into a folder.

    `profile` is a Profile or what pdk.load() takes, and `pdk_root` is
    the folder the PDK is installed in on the machine that runs Spectre,
    which defaults to the profile's pdk_root and then to PDK_ROOT. It
    goes into the include lines as it is given, so "~" and "$HOME" are
    left for Spectre to expand on that machine.
    """

    from . import __version__

    profile, device, setup = _device_and_setup(profile, device)
    corner = corner or device.corners[0]

    # This checks the corner against both the device and the setup.
    profile.table_meta(device, corner, "spectre")
    setup.section(corner)

    root, _ = _root(profile, setup, pdk_root)
    files = {"device.scs": _body(profile, device, setup, corner, root)}
    names = []

    for index, length in enumerate(device.L):
        name = _length_name(index)
        names.append(name)
        files[f"{name}.scs"] = _length_netlist(
            profile, device, setup, corner, index, length
        )

    deck_sha256 = _deck_sha256(files)
    path = setup.device_path(device)
    replacements = {
        "@PATH@": path,
        "@IDS@": shlex.quote(_pattern(path) + ":ids"),
        "@DEVICE@": device.name,
        "@PROFILE@": profile.name,
        "@CORNER@": corner,
        "@SHA@": profile.sha256,
        "@DECK@": deck_sha256,
        "@COUNT@": str(len(names)),
        "@LENGTHS@": " ".join(names),
        "@RESULTS@": RESULTS,
        "@MANIFEST@": MANIFEST,
    }
    run = _RUN

    for key, value in replacements.items():
        run = run.replace(key, value)

    files["run.sh"] = run

    # The read command runs in the deck's folder on this machine, so it
    # names the profile by its full path here rather than as it was
    # given, which was relative to where this ran.
    files["README.txt"] = _README.format(
        device=device.name,
        profile=profile.name,
        profile_arg=(
            _quoted(str(Path(profile.path).resolve()))
            if profile.path else profile.name
        ),
        corner=corner,
        version=__version__,
        libraries="\n".join(
            "    " + line for line in setup.library_lines(corner, root)
        ),
        folder="@FOLDER@",
        count=len(names),
        points=len(device.VSB) * len(device.VDS) * len(device.VGS),
        table=profile.table_name(device, corner),
    )

    files[DECK_INFO] = json.dumps(
        {
            "moslut_deck": 1,
            "profile": profile.name,
            "profile_sha256": profile.sha256,
            "deck_sha256": deck_sha256,
            "device": device.name,
            "device_type": device.type,
            "corner": corner,
            "device_path": setup.device_path(device),
            "L": list(device.L),
            "VSB": list(device.VSB),
            "VDS": list(device.VDS),
            "VGS": list(device.VGS),
            "lengths": names,
            "saved": list(SAVED),
        },
        indent=1,
    ) + "\n"

    return files


def _deck_sha256(files):
    """A hash of the netlists, which are what decide the results."""

    digest = hashlib.sha256()

    for name in sorted(name for name in files if name.endswith(".scs")):
        digest.update(f"{name}\0{files[name]}\0".encode("utf-8"))

    return digest.hexdigest()


def _holds_other_results(files, folder):
    """
    True when `folder` holds results that were run from other netlists
    than those in `files`, which run.sh would skip as done and read()
    would take for the new deck's.
    """

    folder = Path(folder)
    results = folder / RESULTS
    manifest = folder / MANIFEST

    if not manifest.is_file() and not (results.is_dir() and any(results.iterdir())):
        return False

    # A manifest without the hash is from before we wrote it, and run.sh
    # refuses it as it can't tell which netlists it was run from.
    if manifest.is_file():
        ran = _manifest(folder).get("deck_sha256")

        if not ran or ran[0] != _deck_sha256(files):
            return True

    netlist = re.compile(r"(device|L\d{3,})\.scs")
    old = {
        path.name: path.read_bytes() for path in folder.iterdir()
        if netlist.fullmatch(path.name)
    }
    new = {
        name: text.encode("utf-8") for name, text in files.items()
        if name.endswith(".scs")
    }

    return old != new


def save_deck(files, folder):
    """
    Write the files of write_deck() into `folder` and return it. A folder
    that holds results already is written over only when they were run
    from these same netlists, so that a run can carry on, and otherwise
    it is refused, as run.sh would skip those lengths as done.
    """

    folder = Path(folder)

    if folder.is_dir() and _holds_other_results(files, folder):
        raise ValueError(
            f"{folder} holds the results of another deck (its manifest or "
            f"its netlists differ from these). Delete its {RESULTS}/ and "
            f"{MANIFEST}, or write the deck into a new folder."
        )

    folder.mkdir(parents=True, exist_ok=True)

    for name, text in files.items():
        path = folder / name

        # The README names the folder, which only we know here. We write
        # bytes so that the lines end in "\n" on Windows as well, where
        # write_text() would end them in "\r\n", which sh can't run and
        # which breaks the backslash at the end of a netlist line.
        text = text.replace("@FOLDER@", folder.resolve().name)
        path.write_bytes(text.encode("utf-8"))

        if name.endswith(".sh"):
            path.chmod(0o755)

    return folder


# ----------------------------------------------------------------------
# Reading the results
# ----------------------------------------------------------------------

def _manifest(folder):
    path = Path(folder) / MANIFEST
    entries = {}

    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                entries.setdefault(key.strip(), []).append(value.strip())

    return entries


def spectre_version(folder):
    """
    Spectre's version line for the results in `folder`, from the
    manifest the run script writes, else from a log, else "spectre".
    """

    folder = Path(folder)
    versions = [v for v in _manifest(folder).get("spectre", []) if v]

    if versions:
        version = versions[-1]
        return version if "spectre" in version.lower() else f"spectre {version}"

    for log in sorted((folder / RESULTS).glob("*.log")):
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[:40]:
            if re.search(r"spectre.*version|version.*spectre", line, re.I):
                return line.strip()

            if re.match(r"\s*Version\s+\d", line):
                return f"spectre {line.strip()}"

    return "spectre"


def _failed(folder):
    """The lengths whose last entry in the manifest says they failed."""

    path = Path(folder) / MANIFEST
    last = {}

    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.match(r"(L\d{3,}) (done|failed)\b", line)

            if match:
                last[match.group(1)] = match.group(2)

    return {name for name, status in last.items() if status == "failed"}


def _result_file(folder, name, failed=()):
    """
    The result of the length `name`, which is None when there is none.
    run.sh writes the compressed file only once a length is done, while
    it leaves Spectre's own file in place when a length fails, so we
    take an uncompressed file (from a deck run by hand, say) only when
    the manifest doesn't say that the length failed.
    """

    for base in (Path(folder) / RESULTS, Path(folder)):
        for suffix in (".raw.gz", ".raw"):
            path = base / f"{name}{suffix}"

            if path.is_file() and (suffix == ".raw.gz" or name not in failed):
                return path

    return None


def _close(found, wanted):
    wanted = np.asarray(wanted, dtype=float)

    return found.shape == wanted.shape and np.allclose(
        found, wanted, rtol=1e-6, atol=1e-9
    )


def _plot_indices(name):
    """The sweep indices in a plot name such as swsb-001_swds-012_swgs."""

    return [int(index) for index in re.findall(r"-(\d+)(?=_)", name)]


_TITLE = re.compile(r"moslut\s+(.*?)\s+L=(\S+)\s+index=(\d+)\s*$")


def _check_title(path, found, wanted):
    """
    Check that a result's title, which Spectre takes from the first line
    of the netlist, names the deck, the corner and the length that we
    read it for. A title that isn't one of ours is passed over, as we
    don't know that every Spectre keeps it.
    """

    got = _TITLE.search(found or "")

    if not got:
        return

    want = _TITLE.search(wanted)

    try:
        same_length = np.isclose(float(got.group(2)), float(want.group(2)), rtol=1e-9)

    except ValueError:
        same_length = False

    if (
        not same_length
        or got.group(3) != want.group(3)
        or got.group(1).split() != want.group(1).split()
    ):
        raise ValueError(
            f"{path.name} says it holds '{found.strip()}', where this deck's "
            f"{path.name.split('.')[0]} is '{wanted}', so it comes from "
            f"another deck or length."
        )


def _normal(name):
    return name.replace("/", ".").lower()


def _device_prefix(variables, device_path):
    """
    The name the file gives the device's quantities under, which is the
    one the deck saved them under, or failing that one that differs from
    it only in case or in "/" for "." between the levels (BAG maps one
    onto the other, which suggests that Spectre may write it so). The
    deck saves the quantities of one device only, so this can't pick up
    another device.
    """

    if f"{device_path}:ids" in variables:
        return device_path

    for variable in variables:
        prefix, _, name = variable.rpartition(":")

        if name == "ids" and _normal(prefix) == _normal(device_path):
            return prefix

    return device_path


def _read_length(path, device, device_path, index, title, hint=""):
    """
    The saved quantities of one length, each of shape (VSB, VDS, VGS),
    with the variables of the first plot and the name the device's
    quantities were found under.
    """

    n_vsb, n_vds, n_vgs = len(device.VSB), len(device.VDS), len(device.VGS)
    sign = 1.0 if device.type == "nfet" else -1.0

    plots = nutbin.read(path)
    _check_title(path, plots[0].title, title)

    # Spectre may add plots of its own (an operating point, say), so we
    # keep those of our VGS sweep when they can be told apart.
    ours = [
        plot for plot in plots
        if plot.variables[0] == _GS or f"{_SWEEPS[2]}'" in plot.name
    ]
    plots = ours or plots

    if len(plots) != n_vsb * n_vds:
        raise ValueError(
            f"{path.name} has {len(plots)} plots, but the grid has "
            f"{n_vsb} x {n_vds} = {n_vsb * n_vds} (VSB x VDS), so the run "
            f"for this length didn't finish."
        )

    found = {}
    device_path = _device_prefix(plots[0].variables, device_path)

    for position, plot in enumerate(plots):
        j, k = divmod(position, n_vds)
        where = f"{path.name}, plot {position} ('{plot.name}')"

        indices = _plot_indices(plot.name)

        if len(indices) >= 2 and indices[-2:] != [j, k]:
            raise ValueError(
                f"{where} has the sweep indices {indices[-2:]}, where we "
                f"expected [{j}, {k}]."
            )

        if plot.points != n_vgs or not _close(plot.data[:, 0], device.VGS):
            raise ValueError(
                f"{where} doesn't sweep VGS over the profile's "
                f"{n_vgs} values."
            )

        expected = {
            "g": sign * np.asarray(device.VGS),
            "d": np.full(n_vgs, sign * device.VDS[k]),
            "b": np.full(n_vgs, -sign * device.VSB[j]),
        }

        for node, values in expected.items():
            if node in plot and not _close(plot.get(node), values):
                raise ValueError(
                    f"{where}: the {node} node is not at the bias of "
                    f"VSB = {device.VSB[j]:g} V, VDS = {device.VDS[k]:g} V, "
                    f"so the plots are not in the order we expect."
                )

        for name in SAVED:
            variable = f"{device_path}:{name}"
            present = variable in plot

            if position == 0:
                if present:
                    found[name] = np.empty((n_vsb, n_vds, n_vgs))

            elif present != (name in found):
                raise ValueError(
                    f"{where} {'has' if present else 'has no'} {variable}, "
                    f"unlike plot 0."
                )

            if present:
                found[name][j, k, :] = plot.get(variable)

    missing = [name for name in REQUIRED if name not in found]

    if missing:
        raise ValueError(
            f"{path.name} has no {', '.join(f'{device_path}:{m}' for m in missing)}. "
            f"Its variables are: {', '.join(plots[0].variables)}. {hint}"
        )

    return found, plots[0].variables, device_path


def _fraction(mask):
    return float(np.count_nonzero(mask)) / max(mask.size, 1)


def _polarity(ids, device, warn):
    """The sign s with ID = s * ids, taken from the data."""

    size = np.abs(ids)
    finite = np.isfinite(size)

    if not np.any(finite):
        raise ValueError("ids is NaN or infinite at every point.")

    strong = finite & (size >= 0.1 * np.max(size[finite]))
    positive = _fraction(ids[strong] > 0)

    if positive >= 0.99:
        sign = 1.0
    elif positive <= 0.01:
        sign = -1.0
    else:
        raise ValueError(
            f"ids takes both signs where the current is large "
            f"({100 * positive:.0f} % positive), so we can't tell the "
            f"polarity."
        )

    expected = 1.0 if device.type == "nfet" else -1.0

    if sign != expected:
        warn(
            f"ids is {'positive' if sign > 0 else 'negative'} for this "
            f"{device.type}, which is not what BSIM4 in Spectre gives, so "
            f"we took its magnitude. Check that the profile's device type "
            f"is right."
        )

    return sign


def _positive(name, values, warn):
    """GM, GDS and GMB, which must be positive at most points."""

    if _fraction(values < 0) > 0.5:
        warn(f"{name} is negative at most points, so we reversed its sign.")
        return -values

    return values


def _capacitances(raw, warn):
    """The six totals, after checking which convention the data has."""

    gate = ("cgg", "cgd", "cgs", "cgb")

    if not all(name in raw for name in gate):
        warn("The gate capacitances were not saved, so the table has none.")
        return {}

    cgg, cgd, cgs, cgb = (raw[name] for name in gate)
    finite = np.isfinite(cgg)
    usable = finite & (cgg > 1e-3 * np.max(np.abs(cgg[finite]), initial=0.0))

    if not np.any(usable):
        warn("cgg is zero everywhere, so the table has no capacitances.")
        return {}

    # A point where Spectre wrote NaN is left out of the medians.
    scale = cgg[usable]
    signed = np.nanmedian(np.abs((cgg + cgd + cgs + cgb)[usable]) / scale)
    positive = np.nanmedian(np.abs((cgg - cgd - cgs - cgb)[usable]) / scale)

    if signed < 1e-3 and signed <= positive:
        off = -1.0
    elif positive < 1e-3:
        off = 1.0
        warn(
            "The gate capacitances are positive values rather than "
            "BSIM4's signed dQ/dV, so we used them as they are."
        )
    else:
        raise ValueError(
            f"The gate row of the capacitance matrix doesn't close in "
            f"either sign convention (the median of |cgg + cgd + cgs + "
            f"cgb| / cgg is {signed:.2g}, and with the signs reversed "
            f"{positive:.2g}), so we can't tell how this model reports "
            f"its capacitances."
        )

    totals = {
        "CGG_TOT": cgg,
        "CGD_TOT": off * cgd,
        "CGS_TOT": off * cgs,
        # cgb takes the other sign at some points, and the magnitude is
        # what the design features use.
        "CGB_TOT": np.abs(cgb),
    }

    for total, intrinsic, junction in (
        ("CDB_TOT", "cdb", "cjd"),
        ("CSB_TOT", "csb", "cjs"),
    ):
        if intrinsic in raw and junction in raw:
            totals[total] = off * raw[intrinsic] + raw[junction]

            if np.max(np.abs(raw[junction])) < 1e-21:
                warn(
                    f"{junction} is zero everywhere, so {total} has no "
                    f"junction capacitance. The instance line may need "
                    f"the junction areas (ad, as, pd, ps), or the PDK may "
                    f"model the junctions as separate devices."
                )

        else:
            warn(
                f"{intrinsic} or {junction} was not saved, so the table "
                f"has no {total}."
            )

    _check_overlap(raw, totals, usable, warn)

    return totals


def _check_overlap(raw, totals, usable, warn):
    """
    Where the intrinsic gate terms were saved as well, check that the
    overlap is inside the totals and that the parts add up.
    """

    missing = [name for name in ("cggbo", "cgdbo", "cgsbo") if name not in raw]

    if missing:
        warn(
            f"Without {', '.join(missing)}, we can't check that cgd and cgs "
            f"include the overlap, so the gate totals may hold only the "
            f"intrinsic part (as with PSP, which reports the overlap apart "
            f"from them), which would make the bandwidths optimistic."
        )
        return

    cgg = totals["CGG_TOT"]
    tolerance = 1e-3 * np.abs(cgg) + 1e-20

    overlap_gd = totals["CGD_TOT"] - np.abs(raw["cgdbo"])
    overlap_gs = totals["CGS_TOT"] - np.abs(raw["cgsbo"])
    overlap_gg = cgg - np.abs(raw["cggbo"])

    for name, overlap in (("gate-drain", overlap_gd), ("gate-source", overlap_gs)):
        below = _fraction((overlap < -tolerance)[usable])

        if below > 0.01:
            warn(
                f"The {name} total is smaller than its intrinsic part at "
                f"{100 * below:.1f} % of the points, so the overlap is not "
                f"where we expect it and the totals may be wrong."
            )

    gate_drain = np.nanmedian(totals["CGD_TOT"][usable])

    if np.nanmedian(overlap_gd[usable]) <= 1e-3 * gate_drain:
        warn(
            "cgd is about equal to its intrinsic part cgdbo, so the "
            "overlap capacitance does not seem to be included in it, "
            "which BSIM4 in Spectre does include. The totals may lack the "
            "overlap."
        )

    apart = np.abs(overlap_gg - overlap_gd - overlap_gs) > 0.02 * np.abs(cgg) + 1e-20
    share = _fraction(apart[usable])

    if share > 0.01:
        warn(
            f"cgg - cggbo differs from the gate-drain and gate-source "
            f"overlaps added together by more than 2 % of cgg at "
            f"{100 * share:.1f} % of the points, so the overlap-inclusive "
            f"and intrinsic values don't agree."
        )


def _check_manifest(folder, info, profile, device, corner):
    """
    Check that the manifest run.sh wrote is that of this deck, so that we
    don't read the results of another corner or of netlists that have
    changed since, which have the same grid.
    """

    first = {key: values[0] for key, values in _manifest(folder).items()}

    for key, wanted in (
        ("profile", profile.name), ("device", device.name), ("corner", corner),
    ):
        if key in first and first[key] != wanted:
            raise ValueError(
                f"The results in {folder} are from a run for {key} "
                f"'{first[key]}' (as {MANIFEST} says), not '{wanted}'."
            )

    if info is None:
        return

    # Older manifests have no hash of the netlists, and for them the
    # profile's hash is the nearest we have.
    for key in ("deck_sha256", "profile_sha256"):
        if key in first and info.get(key):
            if first[key] != info[key]:
                raise ValueError(
                    f"The results in {folder} were run from other netlists "
                    f"than the deck there now ({MANIFEST} has {key} "
                    f"{first[key][:12]}..., and {DECK_INFO} has "
                    f"{info[key][:12]}...), so they may not be for this "
                    f"grid or instance line. Put back the deck they were "
                    f"run from, or run this one in a new folder."
                )

            return


def _report_nan(raw, device, warn):
    """Warn about each quantity that Spectre gave as NaN or infinity."""

    for quantity, values in raw.items():
        bad = ~np.isfinite(values)

        if not np.any(bad):
            continue

        i, j, k, m = np.argwhere(bad)[0]
        warn(
            f"{quantity} is NaN or infinite at {np.count_nonzero(bad)} of "
            f"the {bad.size} points, the first at L = {device.L[i]:g} m, "
            f"VSB = {device.VSB[j]:g} V, VDS = {device.VDS[k]:g} V and "
            f"VGS = {device.VGS[m]:g} V, which may be where Spectre didn't "
            f"converge. The table keeps these points as they are."
        )


def read(folder, profile, device, corner=None, out=None, *, dtype="float32",
         warn=None, source=None):
    """
    Read the results of a Spectre deck in `folder` and write the table.

    Parameters
    ----------
    folder : path-like
        The deck's folder, with results/ and manifest.txt copied back
        into it (or the results folder itself).

    profile, device, corner
        The profile (a Profile or what pdk.load() takes), the device's
        name and the corner, which must be those the deck was written
        for. The corner defaults to the device's first.

    out : path-like, optional
        The table to write, which defaults to profile.table_name() in
        `folder`.

    dtype : {"float32", "float64"}
        The storage precision, as for database.write().

    warn : callable, optional
        Called with the text of each warning, which defaults to
        warnings.warn with SpectreWarning.

    source : str, optional
        What the table records as its source, which defaults to the
        folder.

    Returns
    -------
    pathlib.Path
        The table that was written, which database.check() has passed.
    """

    if warn is None:
        def warn(text):
            warnings.warn(text, SpectreWarning, stacklevel=3)

    folder = Path(folder)
    profile, device, setup = _device_and_setup(profile, device)
    corner = corner or device.corners[0]
    meta = profile.table_meta(device, corner, "spectre")

    info_path = folder / DECK_INFO
    device_path = profile_path = setup.device_path(device)
    info = None

    if info_path.is_file():
        info = json.loads(info_path.read_text(encoding="utf-8"))

        for key, wanted in (
            ("profile", profile.name), ("device", device.name), ("corner", corner),
        ):
            if info.get(key) != wanted:
                raise ValueError(
                    f"{folder} holds a deck for {key} '{info.get(key)}', "
                    f"not '{wanted}'."
                )

        for axis in ("L", "VSB", "VDS", "VGS"):
            if not _close(np.asarray(info[axis]), getattr(device, axis)):
                raise ValueError(
                    f"The deck in {folder} has another {axis} grid than "
                    f"the profile's {device.name}, so the profile has "
                    f"changed since the deck was written."
                )

        if info.get("profile_sha256") != profile.sha256:
            warn(
                "The profile has changed since the deck was written, "
                "although the grid is the same."
            )

        device_path = info.get("device_path", device_path)

    _check_manifest(folder, info, profile, device, corner)

    # What to say when the device's quantities aren't in a file, where
    # correcting the profile helps only once the deck is written again,
    # as the deck saved them under the name it had then.
    if info is None:
        hint = (
            f"We looked for {device_path}, which the profile's [spectre] "
            f"device gives."
        )
    else:
        hint = (
            f"We looked for {device_path}, the name {DECK_INFO} says the "
            f"deck saved them under."
        )

    if device_path != profile_path:
        hint += (
            f" The profile now gives {profile_path}, which takes effect "
            f"only once the deck is written again with moslut spectre "
            f"deck and run again."
        )
    else:
        hint += (
            " If that isn't the name Spectre gives the transistor (an "
            "inline subcircuit gives it the name of its own instance, for "
            "example), correct the profile's [spectre] device, then write "
            "the deck again with moslut spectre deck and run it again."
        )

    names = [_length_name(index) for index in range(len(device.L))]
    failed = _failed(folder)
    paths = [_result_file(folder, name, failed) for name in names]
    missing = [name for name, path in zip(names, paths) if path is None]

    if missing:
        failures = [name for name in missing if name in failed]
        raise ValueError(
            f"{folder} has no results for {len(missing)} of the "
            f"{len(device.L)} lengths ({', '.join(missing[:5])}"
            f"{', ...' if len(missing) > 5 else ''})"
            + (
                f", where run.sh says that {', '.join(failures[:5])}"
                f"{', ...' if len(failures) > 5 else ''} failed (see "
                f"{RESULTS}/{failures[0]}.log)"
                if failures else ""
            )
            + ". Run sh run.sh again on the server, which does only what "
            "is missing, and copy results/ back."
        )

    shape = device.shape
    raw = {}
    lengths = {}

    for index, path in enumerate(paths):
        found, variables, found_under = _read_length(
            path, device, device_path, index,
            _title(profile, device, corner, index, device.L[index]), hint,
        )

        if index == 0:
            first = variables

            if found_under != device_path:
                warn(
                    f"Spectre wrote the device's quantities under "
                    f"{found_under}, where the deck saved them under "
                    f"{device_path}, so we read them under that name."
                )

        for quantity, values in found.items():
            raw.setdefault(quantity, np.zeros(shape))[index] = values
            lengths.setdefault(quantity, set()).add(index)

    lost = [q for q in raw if len(lengths[q]) != len(paths)]

    if lost:
        raise ValueError(
            f"Some lengths have {', '.join(lost)} and others don't, so the "
            f"results come from different decks."
        )

    _report_nan(raw, device, warn)

    # A model other than BSIM4 may not give every quantity we save, or
    # give it under another name (PSP's gmb for gmbs, say).
    absent = [name for name in SAVED if name not in raw]

    if absent:
        warn(
            f"{paths[0].name} has no "
            f"{', '.join(f'{found_under}:{name}' for name in absent)}, so "
            f"the table leaves out what needs "
            f"{'it' if len(absent) == 1 else 'them'}. Its variables are: "
            f"{', '.join(first)}."
        )

    sign = _polarity(raw["ids"], device, warn)

    arrays = {
        "ID": sign * raw["ids"],
        "GM": _positive("gm", raw["gm"], warn),
        "GDS": _positive("gds", raw["gds"], warn),
    }

    if "gmbs" in raw:
        arrays["GMB"] = _positive("gmbs", raw["gmbs"], warn)

    if "vth" in raw:
        arrays["VTH"] = sign * raw["vth"]

    if "vdsat" in raw:
        vdsat = raw["vdsat"]
        finite = vdsat[np.isfinite(vdsat)]

        if np.all(finite >= 0) or np.all(finite <= 0):
            arrays["VDSAT"] = np.abs(vdsat)

        else:
            warn("vdsat takes both signs, so the table leaves it out.")

    arrays.update(_capacitances(raw, warn))

    meta.update(
        simulator=spectre_version(folder),
        source=source or str(folder.resolve()),
        notes=(
            "Built from Spectre nutbin output by moslut.spectre. The "
            "capacitances are Spectre's totals, with cjd and cjs added to "
            "the drain-bulk and source-bulk terms."
        ),
    )

    out = Path(out) if out is not None else folder / profile.table_name(device, corner)

    database.write(
        out,
        axes={"L": device.L, "VSB": device.VSB, "VDS": device.VDS, "VGS": device.VGS},
        arrays=arrays,
        meta=meta,
        dtype=dtype,
    )

    report = database.check(out)

    for text in report.warnings:
        warn(f"check: {text}")

    if report.errors:
        raise ValueError(
            f"The table {out} was written but check() finds errors:\n"
            + report.format()
        )

    return out


# ----------------------------------------------------------------------
# The one-command path
# ----------------------------------------------------------------------

def characterise(profile, device, corner=None, *, pdk_root=None, out_dir=".",
                 keep_raw=False, spectre=None, dtype="float32",
                 warn=None):
    """
    Write the deck, run it with Spectre on this machine, read the results
    and write the table into `out_dir`, for when moslut is installed on
    the machine that has Spectre. Returns the table's path.

    With keep_raw the deck and its results are kept in out_dir, in a
    folder named after the table, and otherwise they are deleted. A run
    in a folder that is kept carries on where the last one stopped, as
    long as the deck is the same, and starts again when it isn't.

    `spectre` is the command, which defaults to what SPECTRE names and
    then to spectre on the PATH, as for run.sh.
    """

    named = spectre is None and bool(os.environ.get("SPECTRE"))

    if spectre is None:
        spectre = os.environ.get("SPECTRE") or "spectre"

    command = shutil.which(spectre)

    if command is None:
        raise RuntimeError(
            (
                f"SPECTRE names '{spectre}', which is not a command here"
                if named else f"'{spectre}' is not on PATH"
            )
            + ", so moslut can't run Spectre here. "
            "If Spectre is on another machine, write the deck here with "
            "'moslut spectre deck', run its run.sh where Spectre is, copy "
            "the results back and read them with 'moslut spectre read' "
            "(see docs/spectre.md)."
        )

    profile, device, setup = _device_and_setup(profile, device)

    # Spectre runs here, in the deck's own folder, so a relative root is
    # taken from the current folder, or a profile's from the profile's
    # folder, as for ngspice, where `moslut spectre deck` keeps the path
    # as it is written for the machine that will run it.
    if _root(profile, setup, pdk_root)[0]:
        pdk_root = profile.local_root(pdk_root)

    corner = corner or device.corners[0]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    table = out_dir / profile.table_name(device, corner)

    if keep_raw:
        folder = out_dir / (Path(table.name).stem + "_spectre")
        cleanup = None
    else:
        cleanup = tempfile.TemporaryDirectory(prefix="moslut-spectre-")
        folder = Path(cleanup.name)

    try:
        files = write_deck(profile, device, corner, pdk_root)

        # The folder of an earlier run is ours, and when the deck has
        # changed since (after an edit of the profile, say), its results
        # are of no use, so we start it again. Otherwise run.sh carries
        # on where that run stopped.
        if keep_raw and folder.is_dir() and _holds_other_results(files, folder):
            shutil.rmtree(folder)
            message = (
                f"The deck has changed since {folder} was run, so we "
                f"deleted its results and ran it again."
            )

            if warn is None:
                warnings.warn(message, SpectreWarning, stacklevel=2)
            else:
                warn(message)

        save_deck(files, folder)

        # The script is run from its own folder, so we give its name
        # alone, which also holds when out_dir is relative, and
        # MOSLUT_LOCAL keeps it from asking us to copy the results back.
        environment = dict(os.environ, SPECTRE=command, MOSLUT_LOCAL="1")
        result = subprocess.run(["sh", "run.sh"], env=environment, cwd=folder)

        if result.returncode != 0:
            raise RuntimeError(
                f"The Spectre run failed (run.sh exit status "
                f"{result.returncode}). "
                + (
                    f"The logs are in {folder / RESULTS}."
                    if keep_raw
                    else "Run again with --keep-raw to keep the logs."
                )
            )

        # A temporary folder is gone once we return, so the table
        # records where the deck came from instead.
        source = None if keep_raw else (
            f"a Spectre run by moslut.spectre.characterise from {profile.path}"
        )

        return read(
            folder, profile, device, corner, table, dtype=dtype, warn=warn,
            source=source,
        )

    finally:
        if cleanup is not None:
            cleanup.cleanup()


# ----------------------------------------------------------------------
# The command line
# ----------------------------------------------------------------------

def _print_warning(text):
    print(f"warning: {text}", file=sys.stderr)


def _deck_command(args):
    try:
        profile, _, setup = _device_and_setup(args.profile, args.device)
        files = write_deck(profile, args.device, args.corner, args.pdk_root)
        root, source = _root(profile, setup, args.pdk_root)
        folder = save_deck(files, args.output)

    except (ValueError, OSError, ModuleNotFoundError) as error:
        print(f"moslut spectre deck: {error}", file=sys.stderr)
        return 1

    # PDK_ROOT is where the PDK is on this machine, which is right only
    # when Spectre runs here or the server has the PDK at the same path.
    if source == "PDK_ROOT":
        _print_warning(
            f"The deck takes the PDK folder from this machine's PDK_ROOT, "
            f"{root}, which must also be where the PDK is on the machine "
            f"that runs Spectre (pass --pdk-root if it isn't)."
        )

    print(
        f"Wrote {len(files)} files to {folder}. Copy the folder to the "
        f"machine with Spectre and run 'sh run.sh' there (see README.txt)."
    )

    return 0


def _read_command(args):
    try:
        path = read(
            args.folder, args.profile, args.device, args.corner, args.output,
            dtype=args.dtype, warn=_print_warning,
        )

    except (ValueError, OSError) as error:
        print(f"moslut spectre read: {error}", file=sys.stderr)
        return 1

    print(database.check(path).format(), end="")
    print(f"Wrote {path}")

    return 0


def add_commands(commands):
    """Add "moslut spectre deck" and "moslut spectre read" to `commands`."""

    spectre = commands.add_parser(
        "spectre",
        help="write a Spectre deck, or read its results into a table",
        description=(
            "The Spectre path: write a deck that runs anywhere Spectre "
            "is, then read what it writes into a table. See "
            "docs/spectre.md."
        ),
    )
    steps = spectre.add_subparsers(dest="step", metavar="step")
    spectre.set_defaults(run=lambda args: spectre.print_help() or 2)

    deck = steps.add_parser(
        "deck",
        help="write the netlists and the run script into a folder",
        description=(
            "Write a folder with one Spectre netlist per length, a POSIX "
            "shell script that runs them and a README."
        ),
    )
    deck.add_argument("profile", metavar="PROFILE", help="a profile file or name")
    deck.add_argument("--device", required=True, metavar="NAME")
    deck.add_argument("--corner", metavar="NAME", help="default: the device's first")
    deck.add_argument(
        "--pdk-root", metavar="DIR",
        help="where the PDK is on the machine that runs Spectre",
    )
    deck.add_argument("-o", "--output", required=True, metavar="DIR")
    deck.set_defaults(run=_deck_command)

    reader = steps.add_parser(
        "read",
        help="read a deck's results into a table",
        description=(
            "Read the nutbin files a deck's run script wrote and write "
            "the table through database.write(), then check it."
        ),
    )
    reader.add_argument("folder", metavar="DIR", help="the deck's folder")
    reader.add_argument("--profile", required=True, metavar="PROFILE")
    reader.add_argument("--device", required=True, metavar="NAME")
    reader.add_argument("--corner", metavar="NAME")
    reader.add_argument("-o", "--output", metavar="TABLE.npz")
    reader.add_argument(
        "--dtype", choices=("float32", "float64"), default="float32",
    )
    reader.set_defaults(run=_read_command)

    return spectre
