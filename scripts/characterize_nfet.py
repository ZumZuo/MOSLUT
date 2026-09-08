"""
Build the GF180MCU 3.3 V NFET LUT from its ngspice ASCII RAW sweep.

Thin wrapper over moslut.characterize; the shared logic lives there.

    python scripts/characterize_nfet.py
    python scripts/characterize_nfet.py --plot
    python scripts/characterize_nfet.py --raw other.raw --out other.npz

Reading the RAW file needs several GB of RAM, so build one device at a
time.
"""

from pathlib import Path

from moslut.characterize import main


ROOT = Path(__file__).resolve().parents[1]

DEFAULT_RAW = ROOT / "raw" / "nfet_ascii_l_vgs_vds_vsb_caps_vth.raw"
DEFAULT_OUT = ROOT / "data" / "gf180_nfet_3v3_v0.npz"


if __name__ == "__main__":
    import sys

    argv = sys.argv[1:]

    if not any(arg.startswith("--raw") for arg in argv):
        argv += ["--raw", str(DEFAULT_RAW)]

    if not any(arg.startswith("--out") for arg in argv):
        argv += ["--out", str(DEFAULT_OUT)]

    raise SystemExit(main(["nfet"] + argv))
