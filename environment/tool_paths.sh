#!/usr/bin/env bash
#
# Where each tool binary lives. The launchers read these so that a
# tool can be rebuilt or relocated without editing anything else.

export MAGIC_BIN="${MAGIC_BIN:-$EDA_PREFIX/bin/magic}"
export XSCHEM_BIN="${XSCHEM_BIN:-$EDA_PREFIX/bin/xschem}"
export KLAYOUT_BIN="${KLAYOUT_BIN:-$EDA_SRC/klayout/build-release/klayout}"
export NETGEN_BIN="${NETGEN_BIN:-/usr/bin/netgen-lvs}"
