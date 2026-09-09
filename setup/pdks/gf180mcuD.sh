#!/usr/bin/env bash
# GlobalFoundries 180 nm MCU, Open_PDKs variant D.

export PDK="gf180mcuD"
export GF180_ROOT="$PDK_ROOT/$PDK"

export MAGIC_RC="$GF180_ROOT/libs.tech/magic/gf180mcuD.magicrc"
export NETGEN_SETUP="$GF180_ROOT/libs.tech/netgen/gf180mcuD_setup.tcl"
export XSCHEM_PDK_ROOT="$GF180_ROOT/libs.tech/xschem"
export KLAYOUT_PDK_ROOT="$GF180_ROOT/libs.tech/klayout"
export KLAYOUT_PATH="$KLAYOUT_PDK_ROOT"
