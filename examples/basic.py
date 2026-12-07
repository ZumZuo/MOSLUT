from pathlib import Path

from moslut import MOSLUT


DATA_DIR = Path(__file__).resolve().parents[1] / "data"

nmos = MOSLUT.load(
    DATA_DIR / "gf180mcu_nfet_03v3_typical.npz"
)

pmos = MOSLUT.load(
    DATA_DIR / "gf180mcu_pfet_03v3_typical.npz"
)


Current_Consumption = 10e-6
gm_id = 10
L = 2e-6
VDS = 1.5
VSB = 0.0
transistor = "nfet"    # nfet, pfet or both


def print_summary(name, lut):
    print(name)
    print("-" * len(name))
    print(f"W_char : {lut.W * 1e6:.2f} um")
    print(f"L      : {len(lut.L)} points")
    print(f"VSB    : {len(lut.VSB)} points")
    print(f"VDS    : {len(lut.VDS)} points")
    print(f"VGS    : {len(lut.VGS)} points")
    print()


def print_operating_point(name, lut):
    op = lut.lookup_by_gmid(
        gm_id=gm_id,
        L=L,
        VDS=VDS,
        VSB=VSB,
    )

    print(f"{name} operating point")
    print("-" * 28)
    print(f"L       = {op['L'] * 1e6:.3f} um")
    print(f"VDS     = {op['VDS']:.3f} V")
    print(f"VGS     = {op['VGS']:.3f} V")
    # A table has to carry only ID, gm and gds, so we print vth, vov and
    # gmb/gm only when the table has them, as the GF180 tables do.
    if "vth" in op:
        print(f"VTH     = {op['vth']:.3f} V")
    if "vov" in op:
        print(f"VOV     = {op['vov']:.3f} V")
    print(f"gm/ID   = {op['gm_id']:.2f} 1/V")
    print(f"ID/W    = {op['id_w']:.3f} uA/um")
    print(f"gm/gds  = {op['gm_gds']:.1f}")
    if "gmb_gm" in op:
        print(f"gmb/gm  = {op['gmb_gm']:.3f}")
    print(f"Vstar   = {op['vstar']:.3f} V")
    print()


def print_sizing(name, lut):
    device = lut.size(
        ID=Current_Consumption,
        gm_id=gm_id,
        L=L,
        VDS=VDS,
        VSB=VSB,
    )

    print(f"{name} sized for ID = {Current_Consumption * 1e6:.2f} uA")
    print("-" * 28)
    print(f"W       = {device['W'] * 1e6:.2f} um")
    print(f"L       = {device['L'] * 1e6:.3f} um")
    print(f"gm      = {device['gm'] * 1e3:.3f} mS")
    print(f"ro      = {device['ro'] / 1e3:.1f} kohm")
    print(f"gm*ro   = {device['gm_gds']:.1f}")
    print()

if transistor == "both":

    for name, lut in [
        ("GF180 3.3-V NFET", nmos),
        ("GF180 3.3-V PFET", pmos),
    ]:
        #print_summary(name, lut)
        print_operating_point(name, lut)
        print_sizing(name, lut)

elif transistor == "nfet":
    #print_summary("GF180 3.3-V NFET", nmos)
    print_operating_point("GF180 3.3-V NFET", nmos)
    print_sizing("GF180 3.3-V NFET", nmos)

elif transistor == "pfet":
    #print_summary("GF180 3.3-V PFET", pmos)
    print_operating_point("GF180 3.3-V PFET", pmos)
    print_sizing("GF180 3.3-V PFET", pmos)

else:
    raise NameError("Requested transistor must be either nfet, pfet or both")