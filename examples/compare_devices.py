"""
NFET versus PFET at matched bias.

At the same current and the same gm/ID the two devices have the same
transconductance. Everything else (the width, the capacitance, the
speed and the intrinsic gain) differs, and that is what this script
shows.

Run from the repository root:

    python examples/compare_devices.py
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from moslut import MOSLUT
from moslut.compare import (
    compare_at,
    compare_table,
    complementary_width_ratio,
    matched_current,
)
from moslut.design import DesignKit
from moslut.plotting import plot_device_comparison


# Resolved against this file, not the working directory, so the
# example runs from anywhere in the repository.
DATA_DIR = Path(__file__).resolve().parents[1] / "data"

L = 1.0e-6
VDS = 1.2
GM_ID = 10.0


kit = DesignKit(
    nmos=MOSLUT.load(f"{DATA_DIR}/gf180mcu_nfet_03v3_typical.npz"),
    pmos=MOSLUT.load(f"{DATA_DIR}/gf180mcu_pfet_03v3_typical.npz"),
    VDD=3.3,
    name="gf180mcu 3.3 V, TT, 27 C",
)


# ----------------------------------------------------------------------
# One design point, quantity by quantity
# ----------------------------------------------------------------------

print(
    f"gm/ID = {GM_ID:.1f} 1/V, L = {L * 1e6:.3f} um, "
    f"VDS = {VDS:.2f} V\n"
)

comparison = compare_at(
    kit,
    gm_id=GM_ID,
    L=L,
    VDS=VDS,
)

print(f"{'quantity':<10}{'NFET':>14}{'PFET':>14}{'N/P':>9}")

for quantity in (
    "id_w",
    "gm_gds",
    "VGS",
    "vstar",
    "cgg_w",
    "ft_est",
    "gmb_gm",
    "gds_id",
):
    # compare_at() gives only what both tables carry, so cgg_w, ft_est
    # and gmb_gm are missing from a table without the capacitances or
    # gmb, and we skip them.
    if quantity not in comparison:
        continue

    entry = comparison[quantity]

    print(
        f"{quantity:<10}{entry['nfet']:>14.5g}"
        f"{entry['pfet']:>14.5g}{entry['ratio']:>9.3f}"
    )

print()

ratio = complementary_width_ratio(
    kit,
    gm_id=GM_ID,
    L=L,
    VDS=VDS,
)

print(
    f"A PFET must be {ratio:.2f}x wider than an NFET for the same "
    f"current at this bias.\n"
)


# ----------------------------------------------------------------------
# Matched-current sizing
# ----------------------------------------------------------------------

matched = matched_current(
    kit,
    ID=50e-6,
    gm_id=GM_ID,
    L=L,
    VDS=VDS,
)

print("Sized for 50 uA each:")
print(
    f"  W_nfet = {matched['nfet']['W'] * 1e6:.2f} um   "
    f"W_pfet = {matched['pfet']['W'] * 1e6:.2f} um"
)
print(
    f"  gm is the same for both at "
    f"{matched['gm'] * 1e6:.1f} uS "
    f"(solver residual {matched['gm_mismatch_rel']:.1e})"
)
print(
    f"  the PFET has {matched['gain_ratio']:.2f}x the intrinsic gain "
    f"and {matched['ft_ratio']:.2f}x the fT\n"
)


# ----------------------------------------------------------------------
# Across inversion level
# ----------------------------------------------------------------------

print("Width ratio across inversion level:")

for row in compare_table(
    kit,
    gm_id_values=np.arange(5.0, 26.0, 5.0),
    L=L,
    VDS=VDS,
):
    print(
        f"  gm/ID = {row['gm_id']:4.1f}   "
        f"I_D/W ratio = {row['id_w_ratio']:5.2f}   "
        f"gain ratio = {1.0 / row['gm_gds_ratio']:5.2f} (P/N)"
    )


for quantity in ("id_w", "gm_gds", "ft_est", "cgg_w"):
    if not all(kit.device(device).has(quantity) for device in ("n", "p")):
        continue

    plot_device_comparison(
        kit,
        quantity,
        L=L,
        VDS=VDS,
        show_ratio=True,
    )

plt.show()
