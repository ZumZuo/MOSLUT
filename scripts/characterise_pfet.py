"""
Build the GF180MCU 3.3 V PFET database from an ngspice RAW sweep you
already have -- one written by decks/gf180mcu_pfet_03v3.spice, or by
the same test bench netlisted from a schematic.

Thin wrapper over moslut.characterise; the shared logic lives there.
To simulate and convert in one step, use scripts/run_corners.sh.

    python scripts/characterise_pfet.py --float32
    python scripts/characterise_pfet.py --float32 --plot
    python scripts/characterise_pfet.py --raw other.raw --out other.npz

The defaults read raw/pfet_all.raw and write
data/gf180_pfet_3v3_typical.npz. The builder holds the whole
database in memory while it fills it: about 1 GB as float32 and twice
that as float64 for the grid the decks sweep.
"""

from pathlib import Path

from moslut.characterise import main


ROOT = Path(__file__).resolve().parents[1]

DEFAULT_RAW = ROOT / "raw" / "pfet_all.raw"
DEFAULT_OUT = ROOT / "data" / "gf180_pfet_3v3_typical.npz"


if __name__ == "__main__":
    import sys

    argv = sys.argv[1:]

    if not any(arg.startswith("--raw") for arg in argv):
        argv += ["--raw", str(DEFAULT_RAW)]

    if not any(arg.startswith("--out") for arg in argv):
        argv += ["--out", str(DEFAULT_OUT)]

    raise SystemExit(main(["pfet"] + argv))
