#!/usr/bin/env bash
#
# Common environment for the analog design flow.
#
# EDA_HOME is the directory holding the tool installation, the tool
# sources and the PDKs. It is deliberately NOT this repository: those
# trees are gigabytes of build products and are never committed. Set
# EDA_HOME before sourcing this file to relocate them; the default is
# the layout this environment was built with.

export EDA_HOME="${EDA_HOME:-$HOME/IC_Design}"

export EDA_SRC="$EDA_HOME/Source"
export EDA_PREFIX="$EDA_HOME/Install"
export PDK_ROOT="$EDA_HOME/PDKs"
export EDA_LOGS="$EDA_HOME/logs"

# The directory holding this script, so the launchers and the per-PDK
# files are found wherever the repository is checked out.
_SETUP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# The launchers and the local tool prefix go first, so that a tool
# built here shadows a distribution package of the same name. Both are
# removed first, so re-sourcing this file does not lengthen PATH.
PATH=$(echo "$PATH" | awk -v RS=: -v ORS=: \
    -v L="$_SETUP_DIR/launchers" -v B="$EDA_PREFIX/bin" \
    '$0 != L && $0 != B && $0 != ""')
export PATH="$_SETUP_DIR/launchers:$EDA_PREFIX/bin:${PATH%:}"

export PKG_CONFIG_PATH="$EDA_PREFIX/lib/pkgconfig:$EDA_PREFIX/lib64/pkgconfig"

# pdk -- select the active process design kit for this shell.
#
#   pdk gf180      GF180MCU, variant D
#   pdk sky130     SKY130, variant A
#   pdk status     report the active and the configured PDK
#
# The choice is remembered in environment/current_pdk (untracked) and
# restored by setup.sh in later shells.
pdk() {
    local selected

    case "${1:-}" in
        sky130|sky130A)   selected="sky130A" ;;
        gf180|gf180mcuD)  selected="gf180mcuD" ;;
        status)
            echo "Active PDK:     ${PDK:-none}"
            echo "Configured PDK: $(cat "$_SETUP_DIR/current_pdk" 2>/dev/null || echo none)"
            return 0
            ;;
        *)
            echo "usage: pdk {sky130|gf180|status}" >&2
            return 1
            ;;
    esac

    printf '%s\n' "$selected" > "$_SETUP_DIR/current_pdk"
    source "$_SETUP_DIR/pdks/${selected}.sh"
    echo "Active PDK: $PDK"
}
