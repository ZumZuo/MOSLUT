#!/usr/bin/env bash
#
# Source this file to enter the design environment:
#
#     source environment/setup.sh
#
# It loads the common variables, the tool locations, and the PDK that
# was last selected with `pdk` (GF180MCU if none has been).

_SETUP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

source "$_SETUP_DIR/env.sh"
source "$_SETUP_DIR/tool_paths.sh"

_CURRENT_PDK="$(cat "$_SETUP_DIR/current_pdk" 2>/dev/null || echo gf180mcuD)"
source "$_SETUP_DIR/pdks/${_CURRENT_PDK}.sh"

unset _CURRENT_PDK
