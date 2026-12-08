"""
Compare what the GF180MCU tables predict with what ngspice simulates.

We do this in three parts. In the first we size single devices from the
tables with MOSLUT.size() over a few values of gm/ID and L, simulate
each one in ngspice at the drawn width and length and the gate voltage
the table found, and compare ID, gm, gds, cgg and gm/ID. In the second
we design the 5T OTA of the README with moslut.blocks.ota_5t, simulate
the same circuit (an operating point, then an AC analysis with the load
capacitance), and compare the gain, the bandwidth and the node voltages
with what the block predicts. In the third we take every block that
reports a capacitance, at the defaults of the interface's forms with an
nfet and a pfet, and compare the capacitance of each of its nodes, with
every other node held, and its bandwidths with the same circuit in
ngspice.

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
from moslut import blocks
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
# 3. The nodes of the blocks
# ----------------------------------------------------------------------

# The forms of the interface's Circuit blocks panel at their defaults on
# GF180MCU, with 0.2 pF on the cascode's output, which the panel leaves
# out, and a MOS tail in place of the follower's ideal one in half of
# its cases. The output of the follower sits 0.4 V from its rail, which
# is the tail's VDS, also when its bulk is tied to its source, where the
# block sizes it at VSB = 0.
COMMON_SOURCE = dict(
    ID=50e-6, gm_id=12.0, L=1e-6, CL=1e-12, gm_id_load=10.0, L_load=2e-6,
)
FOLLOWER = dict(ID=50e-6, gm_id=12.0, L=1e-6, VDS=1.5, CL=1e-12)
FOLLOWER_OUT = 0.4
FOLLOWER_TAIL = dict(gm_id_tail=10.0, L_tail=2e-6, VDS_tail=FOLLOWER_OUT)
CASCODE = dict(
    ID=20e-6, gm_id_in=12.0, L_in=1e-6, gm_id_cas=12.0, L_cas=1e-6,
    VDS_in=0.4, VDS_cas=1.0, CL=0.2e-12,
)
TELESCOPIC = dict(
    ID_tail=20e-6, CL=2e-12, gm_id_in=15.0, L_in=1e-6, gm_id_cas=12.0,
    L_cas=1e-6, gm_id_load=10.0, L_load=1e-6, gm_id_load_cas=10.0,
    L_load_cas=1e-6, gm_id_tail=10.0, L_tail=2e-6, V_tail=0.30,
)


class Bench:
    """
    A block's devices in an ngspice deck, with the DC voltage of each of
    their nodes, from which we measure the capacitance of one node with
    every other node held at its DC voltage, or a transfer function.
    """

    def __init__(self, kit, workdir, pdk_root=None):
        self.kit = kit
        self.workdir = workdir
        self.luts = {"n": kit.nmos, "p": kit.pmos}
        self.spice = {
            "n": Spice(kit.nmos, pdk_root),
            "p": Spice(kit.pmos, pdk_root),
        }
        self.lines = []
        self.dc = {}
        self.printed = {}

    def node(self, which, magnitude):
        """A node `magnitude` volts from the rail of the device `which`."""

        return magnitude if which == "n" else self.kit.VDD - magnitude

    def device(self, which, op, tag, nodes):
        """Add the sized device `op` with `nodes` (d, g, s, b)."""

        for name, W in parts(self.luts[which], op, tag):
            self.lines.append(
                self.spice[which].instance(name, list(nodes), W, op["L"])
            )

    def op_paths(self, which, op, tag, quantities=("gm",)):
        """The operating-point paths of `quantities` of a device's parts."""

        return [
            self.spice[which].op_path(name, quantity)
            for name, _ in parts(self.luts[which], op, tag)
            for quantity in quantities
        ]

    def run(self, lines, stem, sweep, probe, prints=()):
        """
        Run the devices with `lines` added, an operating point and then
        the AC analysis `sweep`, and return the response at `probe`.
        """

        spice = self.spice["n"]

        deck = [
            f"** moslut validation: {stem}",
            *self.lines,
            *lines,
            "",
            *spice.library(),
            *spice.setup.options,
            f".temp {self.kit.nmos.temperature:g}",
            ".control",
            "set num_threads=1",
            "op",
            *(f"print {' '.join(paths)}" for paths in prints if paths),
            f"ac {sweep}",
            f"wrdata {stem}_ac.txt {probe}",
            ".endc",
            ".end",
            "",
        ]

        self.printed = run_ngspice("\n".join(deck), self.workdir, stem)

        data = np.atleast_2d(np.loadtxt(Path(self.workdir) / f"{stem}_ac.txt"))

        return data[:, 0], data[:, 1] + 1j * data[:, 2]

    def total(self, paths):
        """The sum of the printed values at `paths`, from the last run."""

        return sum(self.printed[path.lower()] for path in paths)

    def node_capacitance(self, node, extra=(), stem="node", prints=()):
        """
        The capacitance and conductance of `node`, from an AC current of
        1 A into it at 1 MHz, with every other node of self.dc held at
        its DC voltage by a source and `node` held at its own through a
        large inductor, which is open at 1 MHz.
        """

        lines = [
            f"VH_{other} {other} 0 DC {voltage:.12g}"
            for other, voltage in self.dc.items()
            if other != node
        ]

        lines += [
            f"LBIG {node} hold 1e12",
            f"VHOLD hold 0 DC {self.dc[node]:.12g}",
            f"IAC 0 {node} DC 0 AC 1",
            *extra,
        ]

        freq, H = self.run(
            lines, stem, "lin 3 1meg 3meg", f"v({node})", prints,
        )

        Y = 1.0 / H[0]

        return float(Y.imag / (2.0 * np.pi * freq[0])), float(Y.real)

    def transfer(self, held, lines, probe, stem, start=1.0, stop=1e10):
        """
        The DC gain, the -3 dB frequency, the unity-gain frequency and
        the phase margin of `probe`, with the nodes in `held` held at
        their DC voltages and the sources of `lines` driving the input.
        """

        lines = [
            f"VH_{node} {node} 0 DC {self.dc[node]:.12g}" for node in held
        ] + list(lines)

        freq, H = self.run(lines, stem, f"dec 100 {start:g} {stop:g}", probe)

        magnitude = np.abs(H)
        gain = float(magnitude[0])
        ugf = crossing(freq, magnitude, 1.0) if gain > 1.0 else float("nan")

        # The phase lost from DC to the unity-gain frequency, whichever
        # sign the gain has.
        phase = np.degrees(np.unwrap(np.angle(H)))
        margin = float("nan")

        if np.isfinite(ugf):
            lost = float(np.interp(np.log10(ugf), np.log10(freq), phase))
            margin = 180.0 - abs(lost - phase[0])

        return {
            "Av": gain,
            "f_3db": crossing(freq, magnitude, gain / np.sqrt(2.0)),
            "ugf": ugf,
            "pm": margin,
        }


def _held_output(node, voltage):
    """Hold a node's DC through a large inductor, which is open in the AC."""

    return [f"LBIG_{node} {node} hold_{node} 1e15",
            f"VHOLD_{node} hold_{node} 0 DC {voltage:.12g}"]


def check_common_source(kit, which, load, workdir, pdk_root=None):
    """The output node and the bandwidths of a common-source stage."""

    other = "p" if which == "n" else "n"
    options = dict(COMMON_SOURCE)

    # A resistor needs no load device, and a diode sets the output by
    # itself, while the other two have it at half the supply.
    if load == "resistive":
        del options["gm_id_load"], options["L_load"]

    if load != "diode":
        options["V_out_dc"] = kit.VDD / 2

    stage = blocks.common_source(kit, device=which, load=load, **options)

    bench = Bench(kit, workdir, pdk_root)
    m1 = stage["devices"]["M1"]

    bench.dc = {
        "in": bench.node(which, m1["VGS"]),
        "out": stage["V_out_dc"],
        "rin": bench.node(which, 0.0),
        "rout": bench.node(other, 0.0),
    }

    bench.device(which, m1, "1", ["out", "in", "rin", "rin"])

    if load == "current_source":
        ml = stage["devices"]["MLOAD"]
        bench.dc["gl"] = bench.node(other, ml["VGS"])
        bench.device(other, ml, "L", ["out", "gl", "rout", "rout"])

    elif load == "diode":
        bench.device(other, stage["devices"]["MLOAD"], "L",
                     ["out", "out", "rout", "rout"])

    else:
        bench.lines.append(f"RL out rout {stage['R']:.12g}")

    load_cap = [f"CL out 0 {COMMON_SOURCE['CL']:.12g}"]

    C_out, _ = bench.node_capacitance("out", load_cap, f"cs_{which}_{load}")

    held = [node for node in bench.dc if node not in ("in", "out")]

    t = bench.transfer(
        held,
        [f"VIN in 0 DC {bench.dc['in']:.12g} AC 1", *load_cap,
         *_held_output("out", stage["V_out_dc"])],
        "v(out)", f"cs_{which}_{load}_ac",
    )

    name = f"common_source, {which}fet, {load.replace('_', '-')} load"

    # A current-source load has a pole in the hundreds of kHz.
    unit, scale = ("kHz", 1e3) if load == "current_source" else ("MHz", 1e6)

    return [
        (name, "C_out", "fF", stage["C_out"] * 1e15, C_out * 1e15),
        (name, "f_3db", unit, stage["f_3db"] / scale, t["f_3db"] / scale),
        (name, "GBW", "MHz", stage["GBW"] / 1e6, t["Av"] * t["f_3db"] / 1e6),
    ]


def check_follower(kit, which, tied, tail, workdir, pdk_root=None):
    """
    The output node and f_3db of a source follower, with its bulk tied
    to its source or at the rail, and with a MOS tail or an ideal one.
    """

    options = dict(FOLLOWER, **(FOLLOWER_TAIL if tail else {}))
    options["VSB"] = 0.0 if tied else FOLLOWER_OUT

    stage = blocks.source_follower(
        kit, device=which, bulk_to_source=tied, **options,
    )

    bench = Bench(kit, workdir, pdk_root)
    m1 = stage["devices"]["M1"]
    sign = 1.0 if which == "n" else -1.0

    bench.dc = {
        "out": bench.node(which, FOLLOWER_OUT),
        "dr": bench.node(which, FOLLOWER_OUT + FOLLOWER["VDS"]),
        "rin": bench.node(which, 0.0),
    }

    bench.device(which, m1, "1", ["dr", "in", "out", "out" if tied else "rin"])

    if tail:
        mt = stage["devices"]["MTAIL"]
        bench.dc["tg"] = bench.node(which, mt["VGS"])
        bench.device(which, mt, "T", ["out", "tg", "rin", "rin"])

    else:
        # An ideal tail carries the current from the output to the rail.
        ends = "out rin" if which == "n" else "rin out"
        bench.lines.append(f"ITAIL {ends} DC {FOLLOWER['ID']:.12g}")

    load_cap = [f"CL out 0 {FOLLOWER['CL']:.12g}"]

    # The gate follows the output exactly, as the block takes it to.
    follow = [
        "EG in shift out 0 1",
        f"VSHIFT shift 0 DC {sign * m1['VGS']:.12g}",
    ]

    stem = (
        f"follower_{which}_{'tied' if tied else 'rail'}_"
        f"{'mos' if tail else 'ideal'}"
    )

    C_out, _ = bench.node_capacitance("out", load_cap + follow, stem)

    held = [node for node in bench.dc if node != "out"]

    t = bench.transfer(
        held,
        [f"VIN in 0 DC {bench.dc['out'] + sign * m1['VGS']:.12g} AC 1",
         *load_cap, *_held_output("out", bench.dc["out"])],
        "v(out)", stem + "_ac",
    )

    name = (
        f"source_follower, {which}fet, "
        f"{'bulk tied to source' if tied else 'bulk at the rail'}, "
        f"{'MOS' if tail else 'ideal'} tail"
    )

    return [
        (name, "C_out", "fF", stage["C_out"] * 1e15, C_out * 1e15),
        (name, "f_3db", "MHz", stage["f_3db"] / 1e6, t["f_3db"] / 1e6),
    ]


def check_cascode(kit, which, workdir, pdk_root=None):
    """The middle node, the second pole, the output and f_3db of a cascode."""

    stage = blocks.cascode_stage(kit, device=which, **CASCODE)

    bench = Bench(kit, workdir, pdk_root)
    m1, m2 = stage["devices"]["M1"], stage["devices"]["M2"]

    bench.dc = {
        "x": bench.node(which, CASCODE["VDS_in"]),
        "out": bench.node(which, CASCODE["VDS_in"] + CASCODE["VDS_cas"]),
        "g1": bench.node(which, m1["VGS"]),
        "g2": stage["V_bias_cas"],
        "rin": bench.node(which, 0.0),
    }

    bench.device(which, m1, "1", ["x", "g1", "rin", "rin"])
    bench.device(which, m2, "2", ["out", "g2", "x", "rin"])

    gm2 = bench.op_paths(which, m2, "2", ("gm", "gmbs"))

    C_x, _ = bench.node_capacitance(
        "x", stem=f"cascode_{which}_x", prints=[gm2],
    )

    # The second pole with the simulated gm + gmb of the cascode, as the
    # block computes it.
    f_p2 = bench.total(gm2) / (2.0 * np.pi * C_x)

    load_cap = [f"CL out 0 {CASCODE['CL']:.12g}"]

    C_out, _ = bench.node_capacitance("out", load_cap, f"cascode_{which}_out")

    t = bench.transfer(
        ["g2", "rin"],
        [f"VIN g1 0 DC {bench.dc['g1']:.12g} AC 1", *load_cap,
         *_held_output("out", bench.dc["out"])],
        "v(out)", f"cascode_{which}_ac", start=1e-2, stop=1e9,
    )

    name = f"cascode_stage, {which}fet"

    return [
        (name, "C_x", "fF", stage["C_x"] * 1e15, C_x * 1e15),
        (name, "f_p2", "MHz", stage["f_p2"] / 1e6, f_p2 / 1e6),
        (name, "C_out", "fF", stage["C_out"] * 1e15, C_out * 1e15),
        (name, "f_3db", "kHz", stage["f_3db"] / 1e3, t["f_3db"] / 1e3),
    ]


def check_ota_5t(kit, which, workdir, pdk_root=None):
    """The output and mirror nodes of the 5T OTA, and its bandwidths."""

    other = "p" if which == "n" else "n"
    ota = ota_5t(kit, input_device=which, **OTA)

    bench = Bench(kit, workdir, pdk_root)
    m1, m3, m5 = (ota["devices"][name] for name in ("M1", "M3", "M5"))

    bench.dc = {
        "out": ota["V_out_dc"],
        "x": ota["V_out_dc"],
        "tail": bench.node(which, ota["V_tail"]),
        "inp": ota["V_icm"],
        "inn": ota["V_icm"],
        "bias": ota["V_bias_tail"],
        "rin": bench.node(which, 0.0),
        "rld": bench.node(other, 0.0),
    }

    bench.device(which, m1, "1", ["x", "inp", "tail", "rin"])
    bench.device(which, m1, "2", ["out", "inn", "tail", "rin"])
    bench.device(other, m3, "3", ["x", "x", "rld", "rld"])
    bench.device(other, m3, "4", ["out", "x", "rld", "rld"])
    bench.device(which, m5, "5", ["tail", "bias", "rin", "rin"])

    load_cap = [f"CL out 0 {OTA['CL']:.12g}"]

    C_out, _ = bench.node_capacitance("out", load_cap, f"ota_{which}_out")

    gm3 = bench.op_paths(other, m3, "3")

    C_mirror, _ = bench.node_capacitance(
        "x", load_cap, f"ota_{which}_x", prints=[gm3],
    )

    f_p_mirror = bench.total(gm3) / (2.0 * np.pi * C_mirror)

    t = bench.transfer(
        ["bias", "rin", "rld"],
        [f"VP inp 0 DC {ota['V_icm']:.12g} AC 0.5",
         f"VN inn 0 DC {ota['V_icm']:.12g} AC 0.5 180", *load_cap],
        "v(out)", f"ota_{which}_ac",
    )

    name = f"ota_5t, {which}fet input"

    return [
        (name, "C_out", "fF", ota["C_out"] * 1e15, C_out * 1e15),
        (name, "C_mirror", "fF", ota["C_mirror"] * 1e15, C_mirror * 1e15),
        (name, "f_p_mirror", "MHz", ota["f_p_mirror"] / 1e6, f_p_mirror / 1e6),
        (name, "GBW", "MHz", ota["GBW"] / 1e6, t["ugf"] / 1e6),
        (name, "f_3db", "kHz", ota["f_3db"] / 1e3, t["f_3db"] / 1e3),
        (name, "SR", "V/us", ota["SR"] / 1e6, OTA["ID_tail"] / C_out / 1e6),
        (name, "PM_est", "deg", ota["PM_est"], t["pm"]),
    ]


def check_telescopic(kit, which, workdir, pdk_root=None):
    """The output node of the telescopic OTA, and its bandwidths."""

    other = "p" if which == "n" else "n"
    ota = blocks.telescopic_ota(kit, input_device=which, **TELESCOPIC)

    bench = Bench(kit, workdir, pdk_root)
    m1, m2, m3, m4, m5 = (
        ota["devices"][name] for name in ("M1", "M2", "M3", "M4", "M5")
    )

    # The stack leaves headroom to spare, and we give each cascode half
    # of it, as the block doesn't say where the output sits.
    below = ota["V_tail"] + m1["VDS"] + m2["VDS"]
    above = kit.VDD - m4["VDS"] - m3["VDS"]

    out = bench.node(which, 0.5 * (below + above))

    bench.dc = {
        "op": out,
        "on": out,
        "xp": bench.node(which, ota["V_tail"] + m1["VDS"]),
        "xn": bench.node(which, ota["V_tail"] + m1["VDS"]),
        "yp": bench.node(other, m4["VDS"]),
        "yn": bench.node(other, m4["VDS"]),
        "tail": bench.node(which, ota["V_tail"]),
        "inp": ota["V_icm"],
        "inn": ota["V_icm"],
        "g2": ota["V_bias_cas"],
        "g3": bench.node(other, m4["VDS"] + m3["VGS"]),
        "g4": bench.node(other, m4["VGS"]),
        "g5": bench.node(which, m5["VGS"]),
        "rin": bench.node(which, 0.0),
        "rld": bench.node(other, 0.0),
    }

    for side in ("p", "n"):
        x, y, o = f"x{side}", f"y{side}", f"o{side}"

        bench.device(which, m1, "1" + side, [x, f"in{side}", "tail", "rin"])
        bench.device(which, m2, "2" + side, [o, "g2", x, "rin"])
        bench.device(other, m3, "3" + side, [o, "g3", y, "rld"])
        bench.device(other, m4, "4" + side, [y, "g4", "rld", "rld"])

    bench.device(which, m5, "5", ["tail", "g5", "rin", "rin"])

    load_cap = [
        f"CLP op 0 {TELESCOPIC['CL']:.12g}",
        f"CLN on 0 {TELESCOPIC['CL']:.12g}",
    ]

    C_out, _ = bench.node_capacitance(
        "op", load_cap, f"telescopic_{which}_out",
    )

    t = bench.transfer(
        ["g2", "g3", "g4", "g5", "rin", "rld"],
        [f"VP inp 0 DC {ota['V_icm']:.12g} AC 0.5",
         f"VN inn 0 DC {ota['V_icm']:.12g} AC 0.5 180", *load_cap,
         *_held_output("op", out), *_held_output("on", out)],
        "v(on,op)", f"telescopic_{which}_ac", start=1e-2,
    )

    name = f"telescopic_ota, {which}fet input"

    return [
        (name, "C_out", "fF", ota["C_out"] * 1e15, C_out * 1e15),
        (name, "GBW", "MHz", ota["GBW"] / 1e6, t["ugf"] / 1e6),
        (
            name, "SR", "V/us", ota["SR"] / 1e6,
            TELESCOPIC["ID_tail"] / C_out / 1e6,
        ),
        (name, "f_3db", "kHz", ota["f_3db"] / 1e3, t["f_3db"] / 1e3),
    ]


def compare_blocks(kit, workdir, pdk_root=None):
    """
    Every check of part 3, as (block, metric, unit, predicted,
    simulated) rows.
    """

    rows = []

    for which in ("n", "p"):
        for load in ("current_source", "diode", "resistive"):
            rows += check_common_source(kit, which, load, workdir, pdk_root)

        for tied in (False, True):
            for tail in (False, True):
                rows += check_follower(
                    kit, which, tied, tail, workdir, pdk_root,
                )

        rows += check_cascode(kit, which, workdir, pdk_root)
        rows += check_ota_5t(kit, which, workdir, pdk_root)
        rows += check_telescopic(kit, which, workdir, pdk_root)

    return rows


def print_blocks(rows):
    print("The nodes of the blocks at the interface's defaults")
    print()
    print("| Block | Metric | Unit | Predicted | Simulated | Error (%) |")
    print("|---|---|---|---:|---:|---:|")

    def number(value):
        return f"{value:.0f}" if abs(value) >= 1e3 else f"{value:#.4g}"

    for name, metric, unit, predicted, simulated in rows:
        print(
            f"| {name} | {metric} | {unit} | {number(predicted)} "
            f"| {number(simulated)} "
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

        print_blocks(compare_blocks(kit, workdir))


if __name__ == "__main__":
    main()
