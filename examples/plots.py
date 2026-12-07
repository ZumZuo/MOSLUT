from pathlib import Path

import matplotlib.pyplot as plt

from moslut import MOSLUT
from moslut.plotting import plot_vs_vgs, plot_vs_gmid, plot_vs_length, plot_body_bias


DATA_DIR = Path(__file__).resolve().parents[1] / "data"

x_axis = ["L", "vgs"]    # gm_id, vgs, vbs, L
y_axis = ["cgg", "vov"]    # see beginning of moslut/lut.py, and lut.available_quantities for what a table gives
gm_id = 10
VDS = 1.2
VSB = 0.0
transistor = "nfet"    # nfet or pfet

if transistor == "nfet":
    lut = MOSLUT.load(DATA_DIR / "gf180mcu_nfet_03v3_typical.npz")
elif transistor == "pfet":
    lut = MOSLUT.load(DATA_DIR / "gf180mcu_pfet_03v3_typical.npz")
else:
    raise NameError("Requested transistor must be either nfet or pfet")

L_values = [0.28e-6, 0.5e-6, 0.7e-6, 1.1e-6, 1.5e-6]  # 0.28-2.8u


for y_quantity in y_axis:

    for x_quantity in x_axis:

        if x_quantity == "L":
            plot_vs_length(
                lut,
                y_quantity,
                gm_id=gm_id,
                VDS=VDS,
                VSB=VSB
            )

        elif x_quantity == "gm_id":
            plot_vs_gmid(
                lut,
                y_quantity,
                L_values=L_values,
                VDS=VDS,
                VSB=VSB,
                gm_id_min=5,
                gm_id_max=25
            )

        elif x_quantity == "vgs":
            plot_vs_vgs(
                lut,
                y_quantity,
                L_values=L_values,
                VDS=VDS,
                VSB=VSB
            )

        elif x_quantity == "vbs":
            plot_body_bias(
                lut,
                y_quantity,
                L_values=L_values,
                gm_id=gm_id,
                VDS=VDS
            )

        else:
            raise NameError("Requested x-axis must be L, gm_id, vgs, vbs")


        plt.title(
            "transistor\n"
            f"VDS = {VDS:.1f} V, "
            f"VSB = {VSB:.1f} V"
        )

        plt.tight_layout()


plt.show()