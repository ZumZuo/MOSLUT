#!/usr/bin/env bash
#
# Simulate one device at one or more process corners and build a
# database for each.
#
# Corners cannot be looped inside ngspice's .control block: every
# section of sm141064.ngspice defines the SAME subckt name (nfet_03v3),
# so only one can be loaded at a time, and .lib is resolved at parse
# time before .control ever runs. One netlist per corner is therefore
# the only way, and that is what this script generates from the
# templates in decks/.
#
# Usage:
#     export PDK_ROOT=/path/to/PDKs       # the directory holding gf180mcuD/
#
#     scripts/run_corners.sh nfet typical
#     scripts/run_corners.sh pfet typical
#     scripts/run_corners.sh nfet         # typical ff ss fs sf
#     scripts/run_corners.sh pfet "typical ff ss"
#
# A corner of one device takes about fifteen minutes to simulate and
# needs about 2 GB for its RAW file, which is deleted once converted.
# The database it leaves is about 550 MB.
#
# Environment:
#     PDK_ROOT           the directory holding gf180mcuD/ (required)
#     NGSPICE            ngspice binary (default: ngspice)
#     PYTHON             interpreter that has moslut installed
#                        (default: python)
#     RAW_DIR, DATA_DIR  where the RAW files and the databases go
#                        (default: raw/ and data/ in the repository)
#     WORK_DIR           where the generated decks and the ngspice logs
#                        go (default: build/corners/)
#     KEEP_RAW=1         keep the RAW files
#     EXTRA_BUILD_ARGS   options for moslut.characterize
#                        (default: --float32)
#
# A deck of your own can be given as the second argument, before the
# corners. It needs the placeholders described at the top of the
# templates, and if it sweeps a different grid, the matching options in
# EXTRA_BUILD_ARGS (see `python -m moslut.characterize --help`).

set -euo pipefail

USAGE="usage: run_corners.sh <nfet|pfet> [template.spice] [corners]"

DEVICE="${1:?$USAGE}"
shift

case "$DEVICE" in
    nfet|pfet) ;;
    *) echo "$USAGE" >&2; exit 2 ;;
esac

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

TEMPLATE="$ROOT/decks/gf180mcu_${DEVICE}_03v3.spice"

if [ $# -gt 0 ] && [ -f "$1" ]; then
    TEMPLATE="$1"
    shift
fi

CORNERS="${1:-typical ff ss fs sf}"

NGSPICE="${NGSPICE:-ngspice}"
PYTHON="${PYTHON:-python}"

RAW_DIR="${RAW_DIR:-$ROOT/raw}"
DATA_DIR="${DATA_DIR:-$ROOT/data}"
WORK_DIR="${WORK_DIR:-$ROOT/build/corners}"

EXTRA_BUILD_ARGS="${EXTRA_BUILD_ARGS:---float32}"

# ----------------------------------------------------------------------
# Check everything that can be checked before a fifteen-minute run.
# ----------------------------------------------------------------------

if [ -z "${PDK_ROOT:-}" ]; then
    echo "PDK_ROOT is not set. It is the directory that holds gf180mcuD/:" >&2
    echo "    export PDK_ROOT=/path/to/PDKs" >&2
    exit 1
fi

MODELS="$PDK_ROOT/gf180mcuD/libs.tech/ngspice"

if [ ! -f "$MODELS/sm141064.ngspice" ]; then
    echo "PDK_ROOT must be the directory that holds gf180mcuD/." >&2
    echo "  PDK_ROOT is: $PDK_ROOT" >&2
    echo "  looked for:  $MODELS/sm141064.ngspice" >&2
    exit 1
fi

if ! command -v "$NGSPICE" > /dev/null; then
    echo "ngspice was not found as '$NGSPICE'; put it on PATH or set NGSPICE." >&2
    exit 1
fi

if ! "$PYTHON" -c "import moslut" 2> /dev/null; then
    echo "'$PYTHON' cannot import moslut. Activate the virtual environment" >&2
    echo "it is installed in, or set PYTHON." >&2
    exit 1
fi

if [ ! -f "$TEMPLATE" ]; then
    echo "No deck template at $TEMPLATE" >&2
    exit 1
fi

mkdir -p "$WORK_DIR" "$RAW_DIR" "$DATA_DIR"

# sed reads & and the delimiter specially in a replacement.
escape() {
    printf '%s' "$1" | sed -e 's/[\\&|]/\\&/g'
}

for corner in $CORNERS; do
    deck="$WORK_DIR/${DEVICE}_${corner}.spice"
    log="$WORK_DIR/${DEVICE}_${corner}.log"
    raw_name="${DEVICE}_${corner}.raw"
    raw="$RAW_DIR/$raw_name"
    npz="$DATA_DIR/gf180_${DEVICE}_3v3_${corner}.npz"

    echo "=== $DEVICE / $corner"

    sed -e "s|@PDK_ROOT@|$(escape "$PDK_ROOT")|g" \
        -e "s|@CORNER@|$(escape "$corner")|g" \
        -e "s|@OUT@|$(escape "$raw_name")|g" \
        "$TEMPLATE" > "$deck"

    if grep -q '@[A-Z_]*@' "$deck"; then
        echo "  the template has a placeholder this script does not fill:" >&2
        grep -n '@[A-Z_]*@' "$deck" >&2
        exit 1
    fi

    rm -f "$raw"

    echo "  simulating; ngspice writes to $log"

    # ngspice runs inside RAW_DIR and the deck names the RAW file
    # without a directory, so the path to it never passes through the
    # deck, where its case and any spaces would be at ngspice's mercy.
    if ! ( cd "$RAW_DIR" && "$NGSPICE" -b "$deck" > "$log" 2>&1 ); then
        echo "  ngspice failed; the last lines of its log:" >&2
        tail -n 15 "$log" >&2
        exit 1
    fi

    if [ ! -s "$raw" ]; then
        echo "  ngspice wrote no RAW file; the last lines of its log:" >&2
        tail -n 15 "$log" >&2
        exit 1
    fi

    # shellcheck disable=SC2086
    "$PYTHON" -m moslut.characterize "$DEVICE" \
        --raw "$raw" --out "$npz" \
        --corner "$corner" \
        $EXTRA_BUILD_ARGS

    # The RAW files are large and the .npz is the durable artifact.
    if [ "${KEEP_RAW:-0}" != "1" ]; then
        rm -f "$raw"
    fi
done

echo
echo "Databases for $DEVICE in $DATA_DIR:"
ls -1 "$DATA_DIR"/gf180_"${DEVICE}"_3v3_*.npz
