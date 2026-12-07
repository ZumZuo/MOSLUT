"""
Size a five-transistor OTA, then search the design space.

Three stages:

    1. size one OTA by hand and print the whole operating point
    2. search (gm/ID, L, I_tail) for the smallest input device meeting
       a gain-bandwidth and gain specification
    3. plot the power/GBW Pareto front and a gm/ID vs length gain map

Run from the repository root:

    python examples/ota_5t.py
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from moslut import MOSLUT
from moslut.blocks import ota_5t
from moslut.design import DesignKit, print_design
from moslut.plotting import plot_gmid_length_map, plot_pareto
from moslut.search import optimise, pareto_front


# Resolved against this file, not the working directory, so the
# example runs from anywhere in the repository.
DATA_DIR = Path(__file__).resolve().parents[1] / "data"

CL = 2e-12


# The first-generation tables in data/ carry no Pelgrom coefficients, so
# we give the GF180MCU 3.3 V ones here, as moslut/pdks/gf180mcu.toml has
# them. A table built with "moslut characterise gf180mcu" carries them
# and the kit takes them from it.
GF180_PELGROM = dict(
    avt_n=5.0543508e-09,
    avt_p=4.709286e-09,
    abeta_n=4.9553568e-09,
    abeta_p=2.0032143e-09,
    mismatch_dl=1.5e-7,
    mismatch_dw=-1.0e-7,
)


# GBW and SR come from the terminal capacitances, so this example needs
# tables that carry them, as the GF180 tables here do. On a table with
# only ID, gm and gds the OTA leaves them out with a warning.
kit = DesignKit(
    nmos=MOSLUT.load(f"{DATA_DIR}/gf180mcu_nfet_03v3_typical.npz"),
    pmos=MOSLUT.load(f"{DATA_DIR}/gf180mcu_pfet_03v3_typical.npz"),
    VDD=3.3,
    name="gf180mcu 3.3 V, TT, 27 C",
    **GF180_PELGROM,
)

print(kit)
print()


# ----------------------------------------------------------------------
# 1. One OTA, sized by hand
# ----------------------------------------------------------------------

ota = ota_5t(
    kit,
    input_device="n",
    ID_tail=20e-6,
    CL=CL,
    gm_id_in=15.0,
    L_in=1.0e-6,
    gm_id_load=10.0,
    L_load=1.0e-6,
    gm_id_tail=10.0,
    L_tail=2.0e-6,
    V_tail=0.30,
)

print_design(ota)


# ----------------------------------------------------------------------
# 2. Search for the smallest input device meeting the spec
# ----------------------------------------------------------------------

def evaluate(**point):
    return ota_5t(
        kit,
        ID_tail=point["ID_tail"],
        CL=CL,
        gm_id_in=point["gm_id_in"],
        L_in=point["L_in"],
        gm_id_load=10.0,
        L_load=1.0e-6,
        gm_id_tail=10.0,
        L_tail=2.0e-6,
        V_tail=0.30,
    )


study = optimise(
    evaluate,
    variables={
        "gm_id_in": np.linspace(5.0, 25.0, 21),
        "L_in": kit.nmos.L,
        "ID_tail": np.array([10e-6, 20e-6, 40e-6]),
    },
    constraints={
        "GBW": (10e6, None),
        "Av": (200.0, None),
        "ID_tail": (None, 40e-6),
    },
    objective="W_in",
    sense="min",
)

print(
    f"Swept {study['n_points']} points, "
    f"{study['n_evaluated']} evaluated, "
    f"{study['n_feasible']} feasible."
)

for key, count in study["feasibility"].items():
    if not key.startswith("__"):
        print(f"  {key:<10} passes {count}/{study['n_points']}")

print()

best = study["best"]
point = study["point"]

print("Smallest input device meeting the spec")
print(
    f"  gm/ID_in = {point['gm_id_in']:.1f} 1/V   "
    f"L_in = {point['L_in'] * 1e6:.4f} um   "
    f"I_tail = {point['ID_tail'] * 1e6:.1f} uA"
)
print(
    f"  W_in = {best['W_in'] * 1e6:.2f} um   "
    f"Av = {best['Av']:.0f} V/V ({best['Av_db']:.1f} dB)   "
    f"GBW = {best['GBW'] / 1e6:.2f} MHz   "
    f"SR = {best['SR'] / 1e6:.2f} V/us   "
    f"P = {best['power'] * 1e6:.1f} uW"
)
print()


# ----------------------------------------------------------------------
# 3. Pareto front and design-space map
# ----------------------------------------------------------------------

front = pareto_front(
    study["feasible"],
    {"power": "min", "GBW": "max"},
)

print(f"Pareto front, power vs GBW ({len(front)} designs)")

for row in front.rows():
    print(
        f"  P = {row['power'] * 1e6:6.1f} uW   "
        f"GBW = {row['GBW'] / 1e6:6.2f} MHz   "
        f"Av = {row['Av']:5.0f}   "
        f"gm/ID = {row['gm_id_in']:.1f}   "
        f"L = {row['L_in'] * 1e6:.3f} um"
    )

plot_pareto(
    study["table"],
    x="power",
    y="GBW",
    sense_x="min",
    sense_y="max",
    annotate="gm_id_in",
)

plot_gmid_length_map(
    kit.nmos,
    "gm_gds",
    VDS=1.2,
)

plt.show()
