"""
Current-mirror accuracy and matching.

Two effects decide how well a mirror copies current, and they pull in
opposite directions:

    systematic error   the output device sits at a different VDS than
                       the diode-connected input, so it carries a
                       different current. Longer L reduces it.

    random mismatch    threshold and beta spread, which scale as
                       1/sqrt(area). Larger area reduces it, and weak
                       inversion makes it worse because the threshold
                       term is multiplied by gm/ID. The PDK's area
                       subtracts 150 nm from L, so short devices match
                       markedly worse than the drawn area suggests.

Run from the repository root:

    python examples/current_mirror.py
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from moslut import MOSLUT
from moslut.blocks import current_mirror
from moslut.design import DesignKit, choose_length_for_matching


# Resolved against this file, not the working directory, so the
# example runs from anywhere in the repository.
DATA_DIR = Path(__file__).resolve().parents[1] / "data"

ID_IN = 20e-6
RATIO = 2.0
GM_ID = 10.0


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


kit = DesignKit(
    nmos=MOSLUT.load(f"{DATA_DIR}/gf180mcu_nfet_03v3_typical.npz"),
    pmos=MOSLUT.load(f"{DATA_DIR}/gf180mcu_pfet_03v3_typical.npz"),
    VDD=3.3,
    name="gf180mcu 3.3 V, TT, 27 C",
    **GF180_PELGROM,
)


# ----------------------------------------------------------------------
# Systematic error against output compliance
# ----------------------------------------------------------------------

print(
    f"1:{RATIO:.0f} NMOS mirror, I_in = {ID_IN * 1e6:.0f} uA, "
    f"gm/ID = {GM_ID:.0f} 1/V\n"
)

for L in (0.5e-6, 1.0e-6, 2.0e-6):
    print(f"L = {L * 1e6:.3f} um")

    for VDS_out in (0.3, 0.5, 1.0, 2.0, 3.0):
        mirror = current_mirror(
            kit,
            device="n",
            ID_in=ID_IN,
            gm_id=GM_ID,
            L=L,
            ratio=RATIO,
            VDS_out=VDS_out,
        )

        flag = " (below saturation)" if mirror["warnings"] else ""

        print(
            f"  VDS_out = {VDS_out:.2f} V   "
            f"I_out = {mirror['ID_out'] * 1e6:7.3f} uA   "
            f"error = {mirror['mirror_error'] * 100:+7.3f} %"
            f"{flag}"
        )

    print(
        f"  diode drop {mirror['V_diode']:.4f} V, "
        f"V_out_min {mirror['V_out_min']:.3f} V, "
        f"r_out {mirror['ro_out'] / 1e6:.3f} Mohm\n"
    )


# ----------------------------------------------------------------------
# Length chosen for a matching target
# ----------------------------------------------------------------------

TARGET = 0.02

chosen = choose_length_for_matching(
    kit,
    device="n",
    ID=ID_IN,
    gm_id=GM_ID,
    VDS=1.2,
    sigma_id_rel_target=TARGET,
)

print(
    f"Shortest length reaching sigma(I_D)/I_D <= {TARGET * 100:.0f} %: "
    f"L = {chosen['L'] * 1e6:.4f} um, W = {chosen['W'] * 1e6:.2f} um, "
    f"area = {chosen['area'] * 1e12:.2f} um^2"
)
print(
    "  Pelgrom coefficients come from the PDK's own fets_mm section, "
    "and\n  the area is its effective (L-150nm)*(W+100nm), not the "
    "drawn area.\n"
)

print("Length trade:")

for row in chosen["table"][::4]:
    print(
        f"  L = {row['L'] * 1e6:6.4f} um   "
        f"W = {row['W'] * 1e6:6.2f} um   "
        f"sigma = {row['sigma_id_rel'] * 100:6.3f} %   "
        f"gm/gds = {row['gm_gds']:5.0f}   "
        f"area = {row['area'] * 1e12:6.2f} um^2"
    )


# ----------------------------------------------------------------------
# Plots
# ----------------------------------------------------------------------

fig, ax = plt.subplots()

sweep = np.linspace(0.15, 3.3, 60)

for L in (0.5e-6, 1.0e-6, 2.0e-6):
    errors = []

    for VDS_out in sweep:
        errors.append(
            100.0
            * current_mirror(
                kit,
                device="n",
                ID_in=ID_IN,
                gm_id=GM_ID,
                L=L,
                ratio=RATIO,
                VDS_out=VDS_out,
            )["mirror_error"]
        )

    ax.plot(sweep, errors, label=f"L = {L * 1e6:.3f} um")

ax.axhline(0.0, color="k", linewidth=0.6)

ax.set_xlabel("$V_{DS,out}$ [V]")
ax.set_ylabel("systematic mirror error [%]")
ax.grid(True)
ax.legend()
ax.set_title("Mirror error vanishes only at the diode drop")


fig, ax = plt.subplots()

table = chosen["table"]

ax.plot(
    [row["L"] * 1e6 for row in table],
    [row["sigma_id_rel"] * 100 for row in table],
    "o-",
)

ax.axhline(
    TARGET * 100,
    color="tab:red",
    linestyle="--",
    label=f"target {TARGET * 100:.0f} %",
)

ax.set_xscale("log")
ax.set_xlabel("$L$ [$\\mu$m]")
ax.set_ylabel("$\\sigma(I_D)/I_D$ [%]")
ax.grid(True, which="both")
ax.legend()
ax.set_title("Matching improves with length (PDK Pelgrom coefficients)")

plt.show()
