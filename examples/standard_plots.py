from pathlib import Path

import matplotlib.pyplot as plt

from moslut import MOSLUT
from moslut.plotting import plot_vs_gmid


DATA_DIR = Path(__file__).resolve().parents[1] / "data"

DEVICES = {
    "GF180 3.3-V NFET": MOSLUT.load(
        DATA_DIR / "gf180mcu_nfet_03v3_typical.npz"
    ),
    "GF180 3.3-V PFET": MOSLUT.load(
        DATA_DIR / "gf180mcu_pfet_03v3_typical.npz"
    ),
}

VDS = 1.2
VSB = 0.0

L_INDICES = [0, 4, 8, 12, 16]

QUANTITIES = [
    "gm_gds",
    "id_w",
    "VGS",
    "gmb_gm",
    "cgg_w",
    "ft_est",
]


for device_name, lut in DEVICES.items():

    L_values = [
        lut.L[i]
        for i in L_INDICES
    ]

    for quantity in QUANTITIES:

        # gmb_gm, cgg_w and ft_est need arrays that a table may not
        # carry, so we skip what this one can't give.
        if quantity != "VGS" and not lut.has(quantity):
            print(f"{device_name}: the {lut.label} table can't give {quantity}")
            continue

        plot_vs_gmid(
            lut,
            quantity,
            L_values=L_values,
            VDS=VDS,
            VSB=VSB,
            gm_id_min=5,
            gm_id_max=25,
        )

        plt.title(
            f"{device_name}\n"
            f"VDS = {VDS:.1f} V, "
            f"VSB = {VSB:.1f} V"
        )

        plt.tight_layout()


plt.show()