"""
Compare what the GF180MCU tables predict with what ngspice simulates.

We do this in two parts. In the first we size single devices from the
tables with MOSLUT.size() over a few values of gm/ID and L, simulate
each one in ngspice at the drawn width and length and the gate voltage
the table found, and compare ID, gm, gds, cgg and gm/ID. In the second
we design the 5T OTA of the README with moslut.blocks.ota_5t, simulate
the same circuit (an operating point, then an AC analysis with the load
capacitance), and compare the gain, the bandwidth and the node voltages
with what the block predicts.

It needs the tables gf180mcu_nfet_03v3_typical.npz and
gf180mcu_pfet_03v3_typical.npz in data/, ngspice on the PATH and the
PDK under PDK_ROOT, and it takes about ten seconds. Run it from anywhere,

    PDK_ROOT=/path/to/PDKs python examples/validate_against_spice.py

docs/validation.md gives the results of one run and discusses them.
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from moslut import MOSLUT, DesignKit
from moslut import pdk as _pdk
from moslut.blocks import ota_5t
from moslut.design import cap


DATA_DIR = Path(__file__).resolve().parents[1] / "data"

PROFILE = "gf180mcu"

# The single devices are sized for 10 uA at half the supply, with the
# source and the body together.
ID = 10e-6
VSB = 0.0
GM_ID = (5.0, 10.0, 15.0, 20.0)
LENGTHS = (0.28e-6, 0.5e-6, 1.0e-6, 3.0e-6)

# The widest device the GF180MCU models are binned for (their largest
# wmax is 100 um). A wider device, which weak inversion at a long length
# asks for, is simulated as that many devices in parallel, as one would
# draw it with fingers.
WMAX = 100e-6

# The OTA of the README.
OTA = dict(
    ID_tail=20e-6,
    CL=2e-12,
    gm_id_in=15.0,
    L_in=1.0e-6,
    gm_id_load=10.0,
    L_load=1.0e-6,
    gm_id_tail=10.0,
    L_tail=2.0e-6,
    V_tail=0.30,
)

# ngspice prints a scalar as "name = value" after an op.
_PRINTED = re.compile(r"^\s*(\S+)\s*=\s*([-+0-9.eE]+)\s*$")


# ----------------------------------------------------------------------
# The deck
# ----------------------------------------------------------------------

def load_tables():
    """The nfet and pfet tables, which must come from the GF180MCU profile."""

    tables = {
        kind: MOSLUT.load(DATA_DIR / f"{PROFILE}_{kind}_03v3_typical.npz")
        for kind in ("nfet", "pfet")
    }

    for kind, lut in tables.items():
        if lut.technology != PROFILE or lut.device_type != kind:
            raise ValueError(
                f"{lut.path} is a {lut.technology} {lut.device_type} table, "
                f"not a {PROFILE} {kind} one."
            )

    return tables


class Spice:
    """
    The pieces of an ngspice deck for the devices of one table, which we
    take from the PDK profile the table was built with, so the library
    lines, the instance line and the device path are the ones the
    characterisation used.
    """

    def __init__(self, lut, pdk_root=None):
        self.profile = _pdk.load(PROFILE)
        self.setup = self.profile.simulator("ngspice")
        self.device = self.profile.device(lut.device)
        self.root = self.profile.root(pdk_root)
        self.corner = lut.corner

        # The instance line names the device XM1 and the profile reports
        # it as m.xm1.m0, so we find a renamed device by putting its own
        # name in place of xm1.
        self.template = self.setup.instance.strip()
        self.name = self.template.split()[0]
        self.path = self.setup.device_path(self.device)

    def library(self):
        return self.setup.library_lines(self.corner, self.root)

    def instance(self, name, nodes, W, L):
        """The instance line for a device `name` with `nodes` (d, g, s, b)."""

        text = (
            self.template.replace("{model}", self.setup.model(self.device))
            .replace("{L}", repr(float(self.setup.length(L))))
            .replace("{W}", repr(float(self.setup.length(W))))
            .replace("{nf}", str(self.device.nf))
        )

        lines = text.splitlines()
        tokens = lines[0].split()
        tokens[0] = name
        tokens[1:5] = nodes
        lines[0] = " ".join(tokens)

        return "\n".join(lines)

    def op_path(self, name, quantity):
        path = self.path.replace(self.name.lower(), name.lower(), 1)

        return f"@{path}[{quantity}]"


def run_ngspice(deck, workdir, stem):
    """
    Run `deck` in batch mode and return what it printed as a dict of
    name to value, with the deck's own folder for any files it writes.
    """

    deck_path = Path(workdir) / f"{stem}.cir"
    deck_path.write_text(deck)

    result = subprocess.run(
        ["ngspice", "-b", str(deck_path)],
        cwd=workdir,
        capture_output=True,
        text=True,
        timeout=300,
    )

    if result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).splitlines()[-30:])
        raise RuntimeError(f"ngspice failed on {deck_path}:\n{tail}")

    values = {}

    for line in result.stdout.splitlines():
        match = _PRINTED.match(line)

        if match:
            values[match.group(1).lower()] = float(match.group(2))

    return values


# ----------------------------------------------------------------------
# 1. Single devices
# ----------------------------------------------------------------------

def size_points(lut, gm_ids=GM_ID, lengths=LENGTHS, at_char_width=False):
    """
    Size the device at every (gm/ID, L) the table can reach, and return
    the points it can't as (gm/ID, L, reason).

    With `at_char_width` we choose the current at each point so that the
    width comes out as the width the table was characterised at, which
    leaves out the width scaling and so measures the interpolation alone.
    """

    vds = lut.vdd / 2
    sized, skipped = [], []

    for L in lengths:
        for gm_id in gm_ids:
            try:
                current = ID

                if at_char_width:
                    point = lut.lookup_by_gmid(gm_id, L=L, VDS=vds, VSB=VSB)
                    current = point["id_w"] * lut.W_eff

                op = lut.size(ID=current, gm_id=gm_id, L=L, VDS=vds, VSB=VSB)
            except ValueError as error:
                skipped.append((gm_id, L, str(error)))
                continue

            sized.append(op)

    return sized, skipped


def parts(lut, op, k):
    """
    The instance names and drawn widths that make up the sized device
    `op`, which is one device, or several in parallel when it is wider
    than the widest model bin (WMAX). The parts share the effective
    width equally, so together they have the effective width that the
    table solved for, and each one is drawn wider by the table's offset
    dW, as a single device is.
    """

    count = int(np.ceil(op["W"] / WMAX))

    if count == 1:
        return [(f"XM{k}", op["W"])]

    W = op["W_eff"] / count + lut.dW

    return [(f"XM{k}_{j}", W) for j in range(1, count + 1)]


def simulate_devices(lut, sized, workdir, pdk_root=None):
    """
    Simulate every sized device of `sized` in one deck, each with its own
    gate and drain sources, and return the simulated values in the same
    order.

    The source and the body are at ground. For a PFET the gate and the
    drain go below ground by the magnitudes the table holds, as the
    characterisation deck does it.
    """

    spice = Spice(lut, pdk_root)
    sign = -1.0 if lut.device_type == "pfet" else 1.0

    lines = [f"** moslut validation: {lut.label}", ""]
    prints = []

    for k, op in enumerate(sized, start=1):
        lines += [
            f"VG{k} g{k} 0 {sign * op['VGS']:.12g}",
            f"VD{k} d{k} 0 {sign * op['VDS']:.12g}",
        ]

        for name, W in parts(lut, op, k):
            lines.append(
                spice.instance(name, [f"d{k}", f"g{k}", "0", "0"], W, op["L"])
            )
            prints.append(
                "print " + " ".join(
                    spice.op_path(name, q)
                    for q in ("id", "gm", "gds", "cgg", "cgdo", "cgso")
                )
            )

    lines += [
        "",
        *spice.library(),
        *spice.setup.options,
        f".temp {lut.temperature:g}",
        "",
        ".control",
        "set num_threads=1",
        "op",
        *prints,
        ".endc",
        ".end",
        "",
    ]

    values = run_ngspice("\n".join(lines), workdir, lut.device_type)
    simulated = []

    for k, op in enumerate(sized, start=1):
        def value(q, op=op, k=k):
            return sum(
                values[spice.op_path(name, q).lower()]
                for name, _ in parts(lut, op, k)
            )

        ID_sim = abs(value("id"))
        gm = value("gm")

        simulated.append({
            "ID": ID_sim,
            "gm": gm,
            "gds": value("gds"),
            # The same total as the table's cgg_tot, which is the
            # magnitudes of the intrinsic cgg and the two overlaps
            # (each of which has the same sign in every part).
            "cgg": abs(value("cgg")) + abs(value("cgdo")) + abs(value("cgso")),
            "gm_id": gm / ID_sim,
        })

    return simulated


def predicted_device(op):
    """What the table predicts for a sized device, at its sized width."""

    return {
        "ID": op["ID"],
        "gm": op["gm"],
        "gds": op["gds"],
        "cgg": cap(op, "cgg"),
        "gm_id": op["gm_id"],
    }


def relative_error(predicted, simulated):
    """The error of the prediction relative to the simulation, in percent."""

    return 100.0 * (predicted - simulated) / simulated


def compare_devices(lut, workdir, pdk_root=None, gm_ids=GM_ID, lengths=LENGTHS,
                    at_char_width=False):
    """Size, simulate and compare, and return the rows and the skipped points."""

    sized, skipped = size_points(lut, gm_ids, lengths, at_char_width)
    simulated = simulate_devices(lut, sized, workdir, pdk_root) if sized else []
    rows = []

    for op, sim in zip(sized, simulated):
        table = predicted_device(op)
        rows.append({
            "gm_id_target": op["gm_id"],
            "L": op["L"],
            "W": op["W"],
            "parts": int(np.ceil(op["W"] / WMAX)),
            "VGS": op["VGS"],
            "table": table,
            "sim": sim,
            "error": {q: relative_error(table[q], sim[q]) for q in table},
        })

    return rows, skipped


def print_devices(lut, rows, skipped, at_char_width=False):
    if at_char_width:
        print(f"{lut.label} at the characterisation width, "
              f"W = {lut.W * 1e6:g} um, VDS = {lut.vdd / 2:g} V, VSB = {VSB:g} V")
    else:
        print(f"{lut.label}, ID = {ID * 1e6:g} uA, VDS = {lut.vdd / 2:g} V, "
              f"VSB = {VSB:g} V")
    print()
    print("Relative error of the table against ngspice, (table - sim)/sim in %")
    print()
    print("| gm/ID (1/V) | L (um) | W (um) | VGS (V) | ID | gm | gds | cgg "
          "| gm/ID sim (1/V) |")
    print("|---:|---:|---:|---:|---:|---:|---:|---:|---:|")

    for row in rows:
        e = row["error"]
        W = f"{row['W'] * 1e6:.2f}"

        if row["parts"] > 1:
            W += f" ({row['parts']} in parallel)"

        print(
            f"| {row['gm_id_target']:.0f} | {row['L'] * 1e6:.2f} "
            f"| {W} | {row['VGS']:.3f} "
            f"| {e['ID']:+.1f} | {e['gm']:+.1f} | {e['gds']:+.1f} "
            f"| {e['cgg']:+.1f} | {row['sim']['gm_id']:.2f} |"
        )

    for gm_id, L, reason in skipped:
        print(f"Skipped gm/ID = {gm_id:g} 1/V at L = {L * 1e6:g} um: {reason}")

    errors = np.array([[row["error"][q] for q in ("ID", "gm", "gds", "cgg")]
                       for row in rows])

    if len(errors):
        worst = np.max(np.abs(errors), axis=0)
        median = np.median(np.abs(errors), axis=0)
        print()
        print(
            "Median |error|: "
            + ", ".join(f"{q} {v:.1f} %" for q, v in zip(("ID", "gm", "gds", "cgg"), median))
        )
        print(
            "Largest |error|: "
            + ", ".join(f"{q} {v:.1f} %" for q, v in zip(("ID", "gm", "gds", "cgg"), worst))
        )

    print()


# ----------------------------------------------------------------------
# 2. The 5T OTA
# ----------------------------------------------------------------------

def simulate_ota(kit, ota, workdir, pdk_root=None):
    """
    Simulate the OTA at the block's widths, lengths and bias voltages,
    with M1 and M2 the NFET input pair, M3 (diode) and M4 the PFET
    mirror and M5 the tail. The input pair's body is at ground, as the
    block assumes. We drive the inputs differentially, half the AC
    signal on each, so the transfer from the inputs to the output is the
    differential gain.
    """

    n = Spice(kit.nmos, pdk_root)
    p = Spice(kit.pmos, pdk_root)
    VDD = kit.VDD

    lines = [
        "** moslut validation: the 5T OTA of the README",
        "",
        n.instance("XM1", ["x", "inp", "tail", "0"], ota["W_in"], ota["L_in"]),
        n.instance("XM2", ["out", "inn", "tail", "0"], ota["W_in"], ota["L_in"]),
        p.instance("XM3", ["x", "x", "vdd", "vdd"], ota["W_load"], ota["L_load"]),
        p.instance("XM4", ["out", "x", "vdd", "vdd"], ota["W_load"], ota["L_load"]),
        n.instance("XM5", ["tail", "bias", "0", "0"], ota["W_tail"], ota["L_tail"]),
        f"VDD vdd 0 {VDD:.12g}",
        f"VB bias 0 {ota['V_bias_tail']:.12g}",
        f"VP inp 0 DC {ota['V_icm']:.12g} AC 0.5",
        f"VN inn 0 DC {ota['V_icm']:.12g} AC 0.5 180",
        f"CL out 0 {OTA['CL']:.12g}",
        "",
        *n.library(),
        *n.setup.options,
        f".temp {kit.nmos.temperature:g}",
        "",
        ".control",
        "set num_threads=1",
        "op",
        "print v(out) v(x) v(tail)",
        "print " + " ".join(
            n.op_path(name, q) for name in ("XM1", "XM2", "XM5")
            for q in ("id", "gm", "gds")
        ),
        "print " + " ".join(
            p.op_path(name, q) for name in ("XM3", "XM4")
            for q in ("id", "gm", "gds")
        ),
        "ac dec 100 1 10g",
        "wrdata ota_ac.txt v(out)",
        ".endc",
        ".end",
        "",
    ]

    values = run_ngspice("\n".join(lines), workdir, "ota")

    data = np.loadtxt(Path(workdir) / "ota_ac.txt")
    freq = data[:, 0]
    H = data[:, 1] + 1j * data[:, 2]

    return values, freq, H, n, p


def crossing(freq, magnitude, level):
    """
    The frequency where `magnitude` first falls through `level`,
    interpolated on log axes, or NaN when it doesn't.
    """

    below = np.nonzero(magnitude < level)[0]

    if not len(below) or below[0] == 0:
        return float("nan")

    i = below[0]
    x = np.log10(freq[i - 1:i + 1])
    y = np.log10(magnitude[i - 1:i + 1])

    return float(10 ** np.interp(np.log10(level), y[::-1], x[::-1]))


def compare_ota(kit, workdir, pdk_root=None):
    """Design the OTA, simulate it and return (quantity, unit, predicted, simulated) rows."""

    ota = ota_5t(kit, **OTA)
    values, freq, H, n, p = simulate_ota(kit, ota, workdir, pdk_root)

    def op(name, q, spice):
        return values[spice.op_path(name, q).lower()]

    magnitude = np.abs(H)
    Av = float(magnitude[0])
    f_3db = crossing(freq, magnitude, Av / np.sqrt(2.0))
    ugf = crossing(freq, magnitude, 1.0)

    # The phase starts at zero, as the output follows the input on M1's
    # side, so the phase margin is 180 degrees plus the phase at the
    # unity-gain frequency.
    phase = np.degrees(np.unwrap(np.angle(H)))
    pm = 180.0 + float(np.interp(np.log10(ugf), np.log10(freq), phase))

    rows = [
        ("I_tail", "uA", ota["ID_tail"] * 1e6, abs(op("XM5", "id", n)) * 1e6),
        ("V_tail", "V", ota["V_tail"], values["v(tail)"]),
        ("V_out", "V", ota["V_out_dc"], values["v(out)"]),
        ("V_x (mirror node)", "V", ota["V_out_dc"], values["v(x)"]),
        ("gm of M1", "uS", ota["Gm"] * 1e6, op("XM1", "gm", n) * 1e6),
        ("gds of M2", "nS", ota["gds_in"] * 1e9, op("XM2", "gds", n) * 1e9),
        ("gds of M4", "nS", ota["gds_load"] * 1e9, op("XM4", "gds", p) * 1e9),
        ("Av", "V/V", ota["Av"], Av),
        ("f_3dB", "kHz", ota["f_3db"] / 1e3, f_3db / 1e3),
        ("GBW (Av f_3dB)", "MHz", ota["GBW"] / 1e6, Av * f_3db / 1e6),
        ("GBW (unity-gain frequency)", "MHz", ota["GBW"] / 1e6, ugf / 1e6),
        ("Phase margin", "deg", ota["PM_est"], pm),
    ]

    return ota, rows


def print_ota(ota, rows):
    print("The 5T OTA of the README, "
          f"W_in = {ota['W_in'] * 1e6:.2f} um, W_load = {ota['W_load'] * 1e6:.2f} um, "
          f"W_tail = {ota['W_tail'] * 1e6:.2f} um, "
          f"V_icm = {ota['V_icm']:.3f} V, V_bias_tail = {ota['V_bias_tail']:.3f} V")
    print()
    print("| Quantity | Unit | Predicted | Simulated | Error (%) |")
    print("|---|---|---:|---:|---:|")

    for name, unit, predicted, simulated in rows:
        print(
            f"| {name} | {unit} | {predicted:.4g} | {simulated:.4g} "
            f"| {relative_error(predicted, simulated):+.1f} |"
        )

    print()


# ----------------------------------------------------------------------

def main():
    if shutil.which("ngspice") is None:
        sys.exit("ngspice is not on the PATH.")

    tables = load_tables()

    with tempfile.TemporaryDirectory(prefix="moslut-validate-") as workdir:
        for at_char_width in (False, True):
            for lut in tables.values():
                rows, skipped = compare_devices(
                    lut, workdir, at_char_width=at_char_width
                )
                print_devices(lut, rows, skipped, at_char_width)

        kit = DesignKit(nmos=tables["nfet"], pmos=tables["pfet"], VDD=3.3)
        ota, rows = compare_ota(kit, workdir)
        print_ota(ota, rows)


if __name__ == "__main__":
    main()
