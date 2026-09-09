#!/usr/bin/env bash
# SkyWater 130 nm, Open_PDKs variant A.

export PDK="sky130A"
export SKY130_ROOT="$PDK_ROOT/$PDK"

export MAGIC_RC="$SKY130_ROOT/libs.tech/magic/sky130A.magicrc"
export NETGEN_SETUP="$SKY130_ROOT/libs.tech/netgen/sky130A_setup.tcl"
export XSCHEM_PDK_ROOT="$SKY130_ROOT/libs.tech/xschem"
export KLAYOUT_PDK_ROOT="$SKY130_ROOT/libs.tech/klayout"
export KLAYOUT_PATH="$KLAYOUT_PDK_ROOT"
