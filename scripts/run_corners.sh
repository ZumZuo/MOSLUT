#!/usr/bin/env bash
#
# Simulate one device across process corners and build a LUT per corner.
#
# Corners cannot be looped inside ngspice's .control block: every
# section of sm141064.spice defines the SAME subckt name (nfet_03v3),
# so only one can be loaded at a time, and .lib is resolved at parse
# time before .control ever runs. One netlist per corner is therefore
# the only way, and that is what this script generates.
#
# The template is an ordinary xschem-generated netlist with two
# placeholders substituted in:
#
#     @CORNER@   -> the .lib section name
#     @OUT@      -> the .raw file the .control block writes
#
# Usage:
#     scripts/run_corners.sh nfet path/to/nfet_template.spice
#     scripts/run_corners.sh pfet path/to/pfet_template.spice "typical ff ss"

set -euo pipefail

DEVICE="${1:?usage: run_corners.sh <nfet|pfet> <template.spice> [corners]}"
TEMPLATE="${2:?usage: run_corners.sh <nfet|pfet> <template.spice> [corners]}"
CORNERS="${3:-typical ff ss fs sf}"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RAW_DIR="$ROOT/raw"
DATA_DIR="$ROOT/data"
WORK_DIR="${WORK_DIR:-$ROOT/build/corners}"

# Must match the deck. Override from the environment if the deck changes.
L_MULTIPLIER="${L_MULTIPLIER:-1.08}"
EXTRA_BUILD_ARGS="${EXTRA_BUILD_ARGS:---float32}"

mkdir -p "$WORK_DIR" "$RAW_DIR" "$DATA_DIR"

for corner in $CORNERS; do
    deck="$WORK_DIR/${DEVICE}_${corner}.spice"
    raw="$RAW_DIR/${DEVICE}_${corner}.raw"
    npz="$DATA_DIR/gf180_${DEVICE}_3v3_${corner}.npz"

    echo "=== $DEVICE / $corner"

    sed -e "s|@CORNER@|$corner|g" -e "s|@OUT@|$raw|g" "$TEMPLATE" > "$deck"

    if ! grep -q "$corner" "$deck"; then
        echo "  template did not substitute @CORNER@; check the placeholder" >&2
        exit 1
    fi

    rm -f "$raw"

    ( cd "$WORK_DIR" && ngspice -b "$deck" )

    python -m moslut.characterize "$DEVICE" \
        --raw "$raw" --out "$npz" \
        --corner "$corner" \
        --l-multiplier "$L_MULTIPLIER" \
        $EXTRA_BUILD_ARGS

    # The RAW files are large and the .npz is the durable artifact.
    if [ "${KEEP_RAW:-0}" != "1" ]; then
        rm -f "$raw"
    fi
done

echo
echo "Built: $(ls -1 "$DATA_DIR"/gf180_${DEVICE}_3v3_*.npz | wc -l) corner databases"
