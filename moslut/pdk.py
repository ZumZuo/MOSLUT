"""
This module reads a PDK profile, which is the small TOML file that tells
moslut how to characterise the devices of one Process Design Kit (PDK)
with one or more simulators.

We keep the facts about the devices apart from the facts about each
simulator, so the same profile can drive ngspice on an open PDK and
Spectre on the same or another kit. A profile has these tables:

    [pdk]                 name, description and, optionally, pdk_root
                          (which ngspice takes from the folder of the
                          profile file when it is relative)
    [defaults]            values every device takes unless it sets its
                          own, which are temperature and corners
    [devices.<name>]      one per device, with its type ("nfet" or
                          "pfet"), vdd, W, nf, the grid L, VGS, VDS and
                          VSB, and optionally the mismatch constants
                          avt, abeta, mismatch_dl and mismatch_dw
    [ngspice], [spectre]  one per simulator, with the library line or
                          lines, the corner sections, the instance
                          line, the operating-point path of the device
                          and the length scale

A grid is either a list of values or a table, which is {start, stop,
step} for an even step, or {start, stop, points} with spacing set to
"linear" (the default) or "geometric". All values are in SI units, so a
length of 0.5 um is written 0.5e-6, and the voltages are source-referenced
magnitudes for both polarities, as in the table format.

In the simulator tables, a library line may contain {pdk_root}, which is
the folder the PDK is installed in, and {section}, which is the library
section of the corner being simulated. The instance line connects the
nodes d, g, s and b and contains {model}, {L} and {W}, and may contain
{nf}, which the deck writers fill in, and which it must contain when a
device has nf above 1. "device" is the name under which the simulator
reports the operating point of the transistor, such as m.xm1.m0 in
ngspice for a device inside the X instance XM1, or M1 in Spectre, and
it may contain {model} where that name includes the model's, as
m.xm1.m{model} does on SKY130. "scale" is the unit the instance line's
lengths are written in, which is 1e-6 for a library that sets
".option scale=1.0u" (SKY130) and 1 otherwise.

The profiles that ship with moslut are in moslut/pdks/, and a profile
can also be any file a user writes, which is how a confidential PDK is
described without putting anything of it in this repository.
"""

from __future__ import annotations

import hashlib
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np

from . import scales


__all__ = [
    "Device",
    "Profile",
    "Simulator",
    "SIMULATORS",
    "load",
    "shipped",
    "read_toml",
]


SIMULATORS = ("ngspice", "spectre")

_DEVICE_TYPES = ("nfet", "pfet")

_CONSTANTS = ("avt", "abeta", "mismatch_dl", "mismatch_dw")

_SHIPPED = Path(__file__).resolve().parent / "pdks"


def read_toml(path):
    """Read a TOML file with tomllib, or with tomli before Python 3.11."""

    try:
        import tomllib

    except ModuleNotFoundError:  # Python 3.9 and 3.10
        try:
            import tomli as tomllib

        except ModuleNotFoundError as error:
            raise ModuleNotFoundError(
                "Reading a PDK profile on this Python needs the tomli "
                "package: pip install tomli"
            ) from error

    with open(path, "rb") as handle:
        try:
            return tomllib.load(handle)

        except tomllib.TOMLDecodeError as error:
            raise ValueError(f"{path} is not valid TOML: {error}") from error


# ----------------------------------------------------------------------
# What a profile holds
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class Device:
    """One device of the PDK, as it is characterised."""

    name: str
    type: str
    vdd: float
    W: float
    nf: int
    L: Tuple[float, ...]
    VGS: Tuple[float, ...]
    VDS: Tuple[float, ...]
    VSB: Tuple[float, ...]
    temperature: float
    corners: Tuple[str, ...]
    constants: Dict[str, float] = field(default_factory=dict)

    @property
    def shape(self):
        """The grid of the table, (len(L), len(VSB), len(VDS), len(VGS))."""

        return (len(self.L), len(self.VSB), len(self.VDS), len(self.VGS))


@dataclass(frozen=True)
class Simulator:
    """How one simulator is set up for this PDK."""

    name: str
    library: Tuple[str, ...]
    corners: Dict[str, str]
    instance: str
    device: str
    scale: float = 1.0
    models: Dict[str, str] = field(default_factory=dict)
    options: Tuple[str, ...] = ()

    def model(self, device):
        """The model or subcircuit name that the instance line uses."""

        name = device.name if isinstance(device, Device) else str(device)

        return self.models.get(name, name)

    def section(self, corner):
        """The library section that simulates `corner`."""

        if corner not in self.corners:
            raise ValueError(
                f"The {self.name} setup has no corner '{corner}'. It has: "
                f"{', '.join(self.corners)}."
            )

        return self.corners[corner]

    def library_lines(self, corner, pdk_root):
        """The library lines with the PDK folder and the section put in."""

        section = self.section(corner)

        return [
            line.replace("{pdk_root}", str(pdk_root)).replace(
                "{section}", section
            )
            for line in self.library
        ]

    def device_path(self, device):
        """
        The name under which the simulator reports the device's operating
        point, with {model} filled in, as SKY130's devices sit under a
        name that contains the model's (m.xm1.msky130_fd_pr__nfet_01v8).
        ngspice reports every name in lower case, so we lower it there,
        while Spectre keeps the case it was given.
        """

        path = self.device.replace("{model}", self.model(device))

        return path.lower() if self.name == "ngspice" else path

    def length(self, value):
        """A length in metres as the instance line writes it."""

        return value / self.scale


@dataclass(frozen=True)
class Profile:
    """A PDK profile, as load() reads it."""

    name: str
    description: str
    path: Path
    sha256: str
    devices: Dict[str, Device]
    simulators: Dict[str, Simulator]
    pdk_root: Optional[str] = None

    def device(self, name):
        if name not in self.devices:
            raise ValueError(
                f"The {self.name} profile has no device '{name}'. It has: "
                f"{', '.join(self.devices)}."
            )

        return self.devices[name]

    def simulator(self, name):
        if name not in self.simulators:
            raise ValueError(
                f"The {self.name} profile has no setup for {name}. It has: "
                f"{', '.join(self.simulators) or 'none'}."
            )

        return self.simulators[name]

    def table_meta(self, device, corner, simulator):
        """
        The meta dict that database.write() takes for a table of `device`
        at `corner` built with `simulator`, which both deck writers use
        so that their tables describe themselves in the same way.
        """

        device = device if isinstance(device, Device) else self.device(device)
        setup = self.simulator(simulator)

        if corner not in device.corners:
            raise ValueError(
                f"{device.name} is characterised at the corners "
                f"{', '.join(device.corners)}, not '{corner}'."
            )

        return {
            "device_type": device.type,
            "technology": self.name,
            "device": device.name,
            "model": setup.model(device),
            "corner": corner,
            "W": device.W,
            "nf": device.nf,
            "vdd": device.vdd,
            "temperature": device.temperature,
            **device.constants,
            "profile": self.name,
            "profile_sha256": self.sha256,
        }

    def table_name(self, device, corner):
        """The file name a table of `device` at `corner` is written under."""

        name = device.name if isinstance(device, Device) else str(device)

        return f"{self.name}_{name}_{corner}.npz"

    def root(self, override=None):
        """
        The folder the PDK is installed in, which is `override` when it
        is given, else the profile's own pdk_root, else the PDK_ROOT
        environment variable.
        """

        for candidate in (override, self.pdk_root, os.environ.get("PDK_ROOT")):
            if candidate:
                return Path(os.path.expandvars(os.path.expanduser(candidate)))

        raise ValueError(
            f"The {self.name} profile needs to know where the PDK is "
            f"installed. Set PDK_ROOT, pass --pdk-root, or set pdk_root in "
            f"the profile's [pdk] table."
        )

    def local_root(self, override=None):
        """
        The folder the PDK is installed in on this machine, as root()
        finds it, but as an absolute path, which the ngspice decks need,
        as ngspice runs in a folder of its own. A relative pdk_root in
        the profile is taken from the folder of the profile file, and a
        relative `override` or PDK_ROOT from the current folder.

        root() itself gives the path as it is written, as the Spectre
        deck may name a folder on another machine.
        """

        root = self.root(override)

        if not root.is_absolute() and not override and self.pdk_root:
            root = self.path.parent / root

        return Path(os.path.abspath(root))


# ----------------------------------------------------------------------
# Reading
# ----------------------------------------------------------------------


def _as_meant(values, bounds):
    """
    ", so 2 um is 2e-6." for a width of 2, with the value given at the
    scale that brings it inside `bounds` (see moslut.scales), or a full
    stop when none does.
    """

    suffix = scales.meant(values, *bounds, ("u", "n"))

    if suffix is None:
        return "."

    return f", so {scales.in_si(values[0], suffix, 'm')}."

def _number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where} must be a number, got {value!r}.")

    if not math.isfinite(value):
        raise ValueError(f"{where} must be finite, got {value!r}.")

    return float(value)


def _grid(spec, where):
    """Turn a list or a {start, stop, step | points} table into values."""

    if isinstance(spec, list):
        values = np.array([_number(v, f"{where}[{i}]") for i, v in enumerate(spec)])

    elif isinstance(spec, dict):
        unknown = set(spec) - {"start", "stop", "step", "points", "spacing"}

        if unknown:
            raise ValueError(
                f"{where} has {', '.join(sorted(unknown))}, which a grid "
                f"doesn't take. A grid is a list, or a table with start, "
                f"stop and either step or points (and spacing)."
            )

        for key in ("start", "stop"):
            if key not in spec:
                raise ValueError(f"{where} needs {key}.")

        start = _number(spec["start"], f"{where}.start")
        stop = _number(spec["stop"], f"{where}.stop")

        if ("step" in spec) == ("points" in spec):
            raise ValueError(f"{where} needs either step or points, not both.")

        if "step" in spec:
            step = _number(spec["step"], f"{where}.step")

            if step <= 0 or stop < start:
                raise ValueError(
                    f"{where} must run upwards with a positive step."
                )

            # Rounding the count keeps a step that doesn't divide the span
            # exactly in binary from losing the last point.
            count = int(round((stop - start) / step)) + 1

            # We round to 12 decimals, as 0.1 * 33 would otherwise give
            # 3.3000000000000003 V, and a deck should write what was meant.
            values = np.round(start + step * np.arange(count), 12)

            if values[-1] > stop + 1e-9 * max(abs(stop), step):
                values = values[:-1]

        else:
            points = spec["points"]

            if isinstance(points, bool) or not isinstance(points, int) or points < 1:
                raise ValueError(f"{where}.points must be a whole number >= 1.")

            spacing = spec.get("spacing", "linear")

            if spacing == "linear":
                values = np.linspace(start, stop, points)

            elif spacing == "geometric":
                if start <= 0 or stop <= 0:
                    raise ValueError(
                        f"{where} is geometric, so start and stop must be "
                        f"positive."
                    )

                values = np.geomspace(start, stop, points)

            else:
                raise ValueError(
                    f"{where}.spacing must be 'linear' or 'geometric', got "
                    f"{spacing!r}."
                )

    else:
        raise ValueError(
            f"{where} must be a list of values or a table with start, stop "
            f"and step or points."
        )

    if values.size == 0:
        raise ValueError(f"{where} has no values.")

    if values.size > 1 and not np.all(np.diff(values) > 0):
        raise ValueError(f"{where} must be strictly increasing.")

    return tuple(float(v) for v in values)


def _device(name, table, defaults, where):
    known = {
        "type", "vdd", "W", "nf", "L", "VGS", "VDS", "VSB", "temperature",
        "corners", *_CONSTANTS,
    }
    unknown = set(table) - known

    if unknown:
        raise ValueError(
            f"{where} has {', '.join(sorted(unknown))}, which a device "
            f"doesn't take. The keys are: {', '.join(sorted(known))}."
        )

    merged = {**defaults, **table}

    for key in ("type", "vdd", "W", "L", "VGS", "VDS"):
        if key not in merged:
            raise ValueError(f"{where} needs {key}.")

    kind = str(merged["type"]).lower()

    if kind not in _DEVICE_TYPES:
        raise ValueError(f"{where}.type must be 'nfet' or 'pfet', got {kind!r}.")

    W = _number(merged["W"], f"{where}.W")

    if not 1e-9 <= W <= 1e-1:
        raise ValueError(
            f"{where}.W = {W:g} is not a width in metres"
            + _as_meant([W], scales.WIDTHS)
        )

    L = _grid(merged["L"], f"{where}.L")

    if L[0] < 1e-9 or L[-1] > 1e-3:
        raise ValueError(
            f"{where}.L runs from {L[0]:g} to {L[-1]:g}, which is not a length "
            f"in metres" + _as_meant([L[0], L[-1]], scales.LENGTHS)
        )

    nf = merged.get("nf", 1)

    if isinstance(nf, bool) or not isinstance(nf, int) or nf < 1:
        raise ValueError(f"{where}.nf must be a whole number >= 1.")

    corners = merged.get("corners", ["typical"])

    if isinstance(corners, str) or not all(isinstance(c, str) for c in corners):
        raise ValueError(f"{where}.corners must be a list of names.")

    return Device(
        name=name,
        type=kind,
        vdd=_number(merged["vdd"], f"{where}.vdd"),
        W=W,
        nf=nf,
        L=L,
        VGS=_grid(merged["VGS"], f"{where}.VGS"),
        VDS=_grid(merged["VDS"], f"{where}.VDS"),
        VSB=_grid(merged.get("VSB", [0.0]), f"{where}.VSB"),
        temperature=_number(merged.get("temperature", 27.0), f"{where}.temperature"),
        corners=tuple(corners),
        constants={
            key: _number(merged[key], f"{where}.{key}")
            for key in _CONSTANTS
            if key in merged
        },
    )


def _simulator(name, table, where):
    known = {"library", "corners", "instance", "device", "scale", "models", "options"}
    unknown = set(table) - known

    if unknown:
        raise ValueError(
            f"{where} has {', '.join(sorted(unknown))}, which a simulator "
            f"setup doesn't take. The keys are: {', '.join(sorted(known))}."
        )

    for key in ("library", "corners", "instance", "device"):
        if key not in table:
            raise ValueError(f"{where} needs {key}.")

    library = table["library"]
    library = (library,) if isinstance(library, str) else tuple(library)

    if not library or not all(isinstance(line, str) for line in library):
        raise ValueError(f"{where}.library must be a line or a list of lines.")

    corners = table["corners"]

    if not isinstance(corners, dict) or not corners:
        raise ValueError(
            f"{where}.corners must be a table of corner = library section."
        )

    instance = table["instance"]

    for placeholder in ("{model}", "{L}", "{W}"):
        if placeholder not in instance:
            raise ValueError(
                f"{where}.instance must contain {placeholder}, which the deck "
                f"writer fills in."
            )

    scale = _number(table.get("scale", 1.0), f"{where}.scale")

    if scale <= 0:
        raise ValueError(f"{where}.scale must be positive.")

    options = table.get("options", [])
    options = (options,) if isinstance(options, str) else tuple(options)

    return Simulator(
        name=name,
        library=library,
        corners={str(k): str(v) for k, v in corners.items()},
        instance=str(instance),
        device=str(table["device"]),
        scale=scale,
        models={str(k): str(v) for k, v in table.get("models", {}).items()},
        options=options,
    )


def shipped():
    """The names of the profiles that ship with moslut."""

    return sorted(path.stem for path in _SHIPPED.glob("*.toml"))


def load(name_or_path):
    """
    Read a profile, given either the path of a TOML file or the name of
    a profile that ships with moslut (see shipped()).
    """

    path = Path(name_or_path)

    if not path.is_file():
        candidate = _SHIPPED / f"{name_or_path}.toml"

        if candidate.is_file():
            path = candidate

        else:
            raise ValueError(
                f"No profile file at {name_or_path}, and no shipped profile "
                f"of that name. The shipped ones are: "
                f"{', '.join(shipped()) or 'none'}."
            )

    raw = path.read_bytes()
    data = read_toml(path)

    unknown = set(data) - {"pdk", "defaults", "devices", *SIMULATORS}

    if unknown:
        raise ValueError(
            f"{path.name} has the table(s) {', '.join(sorted(unknown))}, which "
            f"a profile doesn't have. The tables are pdk, defaults, devices, "
            f"{', '.join(SIMULATORS)}."
        )

    pdk = data.get("pdk", {})
    unknown = set(pdk) - {"name", "description", "pdk_root"}

    if unknown:
        raise ValueError(
            f"{path.name} [pdk] has {', '.join(sorted(unknown))}, which it "
            f"doesn't take. The keys are: description, name, pdk_root."
        )

    defaults = data.get("defaults", {})
    unknown = set(defaults) - {"temperature", "corners"}

    if unknown:
        raise ValueError(
            f"{path.name} [defaults] has {', '.join(sorted(unknown))}, but "
            f"only temperature and corners go there."
        )

    devices = data.get("devices", {})

    if not devices:
        raise ValueError(f"{path.name} has no [devices.<name>] table.")

    devices = {
        name: _device(name, table, defaults, f"{path.name} [devices.{name}]")
        for name, table in devices.items()
    }

    simulators = {
        name: _simulator(name, data[name], f"{path.name} [{name}]")
        for name in SIMULATORS
        if name in data
    }

    for name, setup in simulators.items():
        # The table records the profile's nf, so a device of several
        # fingers needs {nf} in the instance line, as it would otherwise
        # be simulated with one.
        if "{nf}" not in setup.instance:
            for device in devices.values():
                if device.nf != 1:
                    raise ValueError(
                        f"{path.name} [devices.{device.name}] has nf = "
                        f"{device.nf}, but the [{name}] instance line has no "
                        f"{{nf}}, so the device would be simulated with one "
                        f"finger. Put nf={{nf}} in the instance line, or "
                        f"leave nf at 1."
                    )

        # A model given for a device the profile doesn't have is most
        # likely a misspelt device, which would otherwise be simulated
        # with its own name as the model.
        unknown = set(setup.models) - set(devices)

        if unknown:
            raise ValueError(
                f"{path.name} [{name}] models has {', '.join(sorted(unknown))}, "
                f"which is not a device of the profile. The devices are: "
                f"{', '.join(devices)}."
            )

    # The hash is taken with the lines ended in "\n", so that a copy of
    # the profile checked out or edited on Windows, where they end in
    # "\r\n", has the same hash as it has on Linux.
    return Profile(
        name=str(pdk.get("name", path.stem)),
        description=str(pdk.get("description", "")),
        path=path,
        sha256=hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(),
        devices=devices,
        simulators=simulators,
        pdk_root=pdk.get("pdk_root"),
    )
