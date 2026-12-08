"""
Evaluate a design across process corners.

Corners are deliberately not a fifth interpolation axis, as a corner
is a discrete alternative extraction of the whole model (the GF180MCU
sections are typical, ff, ss, fs and sf), and every section defines
the same subckt name, so ngspice can only hold one at a time. More
importantly, "thirty percent of the way to ss" is not something a
designer wants, as the question is always "does this still meet spec
at every corner", which is an envelope rather than an interpolation.

Therefore, each corner gets its own database and its own DesignKit,
and worst_case() runs a block across all of them and reports the
spread.

Corner variation is systematic, as it shifts the whole die together,
which is a different mechanism from the random device-to-device
mismatch in moslut.design, and the two must be combined rather than
confused.
"""

import re
import string
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import database
from .design import DesignKit
from .lut import MOSLUT, MissingQuantity


__all__ = [
    "CornerSet",
    "Discovery",
    "TablesToChooseFrom",
    "discover",
    "worst_case",
    "print_worst_case",
]


DEFAULT_PATTERN = "gf180_{device}_3v3_{corner}.npz"

# GF180MCU's top-level sections in sm141064.spice, plus the usual
# shorthand for the nominal one.
GF180_CORNERS = ("typical", "ff", "ss", "fs", "sf")

_CORNER_ALIASES = {"tt": "typical", "nom": "typical", "typ": "typical"}

# The first-generation tables don't record their corner, so we take it
# from their name, which is either the old pattern of DEFAULT_PATTERN or
# the one profile.table_name() gives, "<profile>_<device>_<corner>.npz".
_OLD_NAME = re.compile(r"^gf180_(nfet|pfet)_3v3_(?P<corner>.+)$")
_PROFILE_NAME = re.compile(r"^[^_]+_.+_(?P<corner>[^_]+)$")

# The last field of any other name may just as well be a flavour of the
# device, as in my_nfet_lvt.npz, so we take it as the corner only when
# it is one of the corners of the profiles that come with moslut (the
# SKY130 ones are tt, ff, ss, fs and sf) or one of the aliases, in any
# case.
_KNOWN_CORNERS = frozenset((*GF180_CORNERS, *_CORNER_ALIASES))

UNSPECIFIED = "unspecified"


def _corner_from_name(path):
    stem = Path(path).stem

    match = _OLD_NAME.match(stem)

    if match:
        return match.group("corner")

    match = _PROFILE_NAME.match(stem)

    if match and match.group("corner").lower() in _KNOWN_CORNERS:
        return match.group("corner")

    return UNSPECIFIED


class TablesToChooseFrom(ValueError):
    """
    Raised by Discovery.choose() when a folder holds the tables of
    several technologies, or of several devices of one kind, and we
    weren't told which to use. `found` is the sentence that says what is
    in the folder, and `choice` is "technology", "nfet" or "pfet", so
    that a caller with its own options, such as moslut ui, can say in
    its own words how to choose, where the message says it for Python.
    """

    def __init__(self, found, choice, how):
        super().__init__(f"{found} {how}")
        self.found = found
        self.choice = choice


@dataclass
class Discovery:
    """
    What discover() found in a folder.

    tables      {technology: {corner: {"nfet": {device: info}, "pfet":
                {device: info}}}}, where device is the name of the
                device the table records (or its model when it records
                no device name), info is what database.describe() gives,
                and only corners that have both kinds of device are
                listed
    set_aside   [(path, the path kept instead)] for tables that another
                one of the same technology, corner and device replaced,
                as it is newer (by its schema, then "created", then the
                time its file was written) or as new and first by name
    unpaired    [(technology, corner, device found)] for a corner that
                has only one of the two kinds of device
    skipped     [(path, reason)] for the files that are not tables
    """

    directory: Path
    tables: dict = field(default_factory=dict)
    set_aside: list = field(default_factory=list)
    unpaired: list = field(default_factory=list)
    skipped: list = field(default_factory=list)

    # Why each table of set_aside was set aside, one sentence each, and
    # the ones set aside for a table that is only as new.
    _why: dict = field(default_factory=dict, repr=False)
    _tied: set = field(default_factory=set, repr=False)

    @property
    def set_aside_are_older(self):
        """Whether every table set aside is older than the one kept."""

        return not self._tied

    @property
    def technologies(self):
        return sorted(self.tables)

    def devices(self, technology):
        """{"nfet": [device, ...], "pfet": [...]} of one technology."""

        corners = self.tables.get(technology, {})

        return {
            kind: sorted(
                {name for found in corners.values() for name in found[kind]}
            )
            for kind in ("nfet", "pfet")
        }

    def choose(self, technology=None, *, devices=None):
        """
        The technology to use and its {corner: {"nfet": info, "pfet":
        info}}.

        With one technology in the folder we take it, and with several
        we need to be told which, so we raise TablesToChooseFrom (a
        ValueError) listing them. The same holds for the devices of each
        kind, where `devices` names the ones to use (such as
        ["nfet_03v3", "pfet_03v3"]), and only the corners that have both
        of them are given.
        """

        if not self.tables:
            raise ValueError(
                f"No nfet and pfet tables found in {self.directory}."
            )

        if technology is None:
            if len(self.tables) > 1:
                raise TablesToChooseFrom(
                    f"{self.directory} holds tables of "
                    f"{len(self.tables)} technologies "
                    f"({', '.join(self.technologies)}).",
                    "technology",
                    "Choose one with technology=.",
                )

            technology = self.technologies[0]

        if technology not in self.tables:
            raise ValueError(
                f"No tables of technology '{technology}' in "
                f"{self.directory}. It holds "
                f"{', '.join(self.technologies)}."
            )

        names = self.devices(technology)

        if isinstance(devices, str):
            devices = [devices]

        if devices is not None:
            devices = list(devices)

            unknown = [
                name for name in devices
                if name not in names["nfet"] + names["pfet"]
            ]

            if unknown:
                raise ValueError(
                    f"No tables of {_spoken(unknown)} in "
                    f"{self.directory}. Its {technology} tables are of "
                    f"{_spoken(map(_shown, names['nfet'] + names['pfet']))}."
                )

        chosen = {}

        for kind in ("nfet", "pfet"):
            options = names[kind]

            if devices is not None:
                options = [
                    name for name in options if name in devices
                ] or options

            if len(options) > 1:
                raise TablesToChooseFrom(
                    f"The {technology} tables in {self.directory} are of "
                    f"{len(options)} {kind} devices "
                    f"({_spoken(map(_shown, options))}).",
                    kind,
                    "Choose one with devices=, or keep the tables of each "
                    "device in a folder of its own.",
                )

            chosen[kind] = options[0]

        pairs = {
            corner: {
                kind: found[kind][chosen[kind]] for kind in ("nfet", "pfet")
            }
            for corner, found in self.tables[technology].items()
            if all(chosen[kind] in found[kind] for kind in ("nfet", "pfet"))
        }

        if not pairs:
            raise ValueError(
                f"No corner of the {technology} tables in {self.directory} "
                f"has both {_shown(chosen['nfet'])} and "
                f"{_shown(chosen['pfet'])}."
            )

        return technology, pairs

    @property
    def set_aside_notes(self):
        """Why each table of set_aside was set aside, one sentence each."""

        return [
            self._why.get(
                path,
                f"{Path(path).name} was set aside for {Path(kept).name}.",
            )
            for path, kept in self.set_aside
        ]

    @property
    def notes(self):
        """What was left out and why, one sentence each."""

        notes = self.set_aside_notes

        for technology, corner, device in self.unpaired:
            notes.append(
                f"The {technology} {corner} corner has only the {device} "
                f"table, so it is left out."
            )

        for _, reason in self.skipped:
            notes.append(f"{reason} It was skipped.")

        return notes


def _device_name(info):
    # The tables of one device share this name, which is the one
    # lut.label starts with, the profile's device or else the model. A
    # table that records neither goes with the others that don't.
    return info["device"] or info["model"] or ""


def _shown(name):
    return name or "an unnamed device"


def _why_set_aside(other, kept):
    """
    The note for a table that `kept` replaced in discover(), which says
    which table was used in its place and why, so that the one set aside
    can be moved out of the folder or kept knowingly.
    """

    other_name = Path(other["path"]).name
    kept_name = Path(kept["path"]).name

    device = _device_name(kept)
    corner = kept.get("corner")

    same = "the same device"
    if device:
        same += f" ({device})"

    same += " at the same corner"
    if corner and corner != UNSPECIFIED:
        same += f" ({corner})"

    # A table of the same device that was characterised at another
    # width, or with another model, is not the same table, so we say
    # how it differs.
    differs = []

    if other["model"] != kept["model"]:
        differs.append(
            f"made with the model {kept['model']} rather than "
            f"{other['model']}"
            if other["model"] and kept["model"] else "made with another model"
        )

    if other["W"] != kept["W"]:
        differs.append(
            f"characterised at W = {_microns(kept['W'])} rather than "
            f"{_microns(other['W'])}"
            if other["W"] and kept["W"] else "characterised at another width"
        )

    how = f", {' and '.join(differs)}" if differs else ""

    if _newness(other) == _newness(kept):
        return (
            f"{other_name} was set aside for {kept_name}, a table of "
            f"{same} that is as new{how}, as its name comes first."
        )

    return (
        f"{other_name} was set aside for {kept_name}, a newer table of "
        f"{same}{how}."
    )


def _microns(width):
    return f"{width * 1e6:.4g} µm"


def _newness(info):
    # A newer schema wins, then the later "created", which is an ISO
    # date and time so it sorts as text, and a table that has none comes
    # last. A table written before "created" had the time of day in it
    # gives the date alone, which sorts before any time of the same day,
    # and two tables written on the same day by such a version are told
    # apart by the time their files were last written.
    try:
        written = Path(info["path"]).stat().st_mtime

    except OSError:
        written = 0.0

    return (
        info["schema"],
        info["provenance"].get("created", ""),
        written,
    )


def discover(directory):
    """
    Find the tables in a folder by what they contain.

    We read every *.npz with database.describe(), which reads only the
    small members and so takes milliseconds per file, and group the
    tables by technology, corner and device. The corner is the one the
    table records, and for a table that doesn't record one (the
    first-generation tables say "unspecified") it is taken from the
    file name when the name ends in a corner we know, and is otherwise
    left as "unspecified". A file that is not a table, or is damaged,
    is listed in `skipped` rather than stopping the search.
    """

    directory = Path(directory)
    found = Discovery(directory)

    candidates = {}

    for path in sorted(directory.glob("*.npz")):
        try:
            info = database.describe(path)

        except (ValueError, OSError) as error:
            found.skipped.append((path, str(error)))
            continue

        if info["defects"]:
            found.skipped.append(
                (
                    path,
                    f"{path.name} cannot be loaded: "
                    + " ".join(info["defects"]),
                )
            )
            continue

        corner = info["corner"]

        if corner in (None, "", UNSPECIFIED):
            corner = _corner_from_name(path)

        info["corner"] = corner

        # Two tables of different devices of one kind, such as the
        # 3.3 V and the 6 V NFET, are both kept, and only another table
        # of the same device at the same corner is set aside.
        key = (
            info["technology"] or UNSPECIFIED,
            corner,
            info["device_type"],
            _device_name(info),
        )

        candidates.setdefault(key, []).append(info)

    chosen = {}

    for key, infos in candidates.items():
        # The sort is stable, so of two tables that are as new as each
        # other, the one whose name comes first is kept.
        infos = sorted(infos, key=_newness, reverse=True)
        chosen[key] = infos[0]

        for other in infos[1:]:
            found.set_aside.append((other["path"], infos[0]["path"]))
            found._why[other["path"]] = _why_set_aside(other, infos[0])

            if _newness(other) == _newness(infos[0]):
                found._tied.add(other["path"])

    grouped = {}

    for (technology, corner, kind, name), info in sorted(chosen.items()):
        grouped.setdefault(
            (technology, corner), {"nfet": {}, "pfet": {}}
        )[kind][name] = info

    for (technology, corner), devices in grouped.items():
        if not (devices["nfet"] and devices["pfet"]):
            found.unpaired += [
                (technology, corner, kind)
                for kind in ("nfet", "pfet")
                if devices[kind]
            ]
            continue

        found.tables.setdefault(technology, {})[corner] = devices

    return found


def _canonical(corner):
    """A corner's name in lower case, with typical's aliases as typical."""

    lowered = str(corner).lower()

    return _CORNER_ALIASES.get(lowered, lowered)


def _same_corner(corner, names):
    """
    `corner` if it is one of `names`, else the one of them that is the
    same in another case, else typical for one of its aliases, else the
    one that is the same corner under another name, else None.
    """

    if corner in names:
        return corner

    match = next(
        (name for name in names if name.lower() == str(corner).lower()), None
    )

    if match is None and _canonical(corner) in names:
        match = _canonical(corner)

    if match is None:
        match = next(
            (
                name for name in names
                if _canonical(name) == _canonical(corner)
            ),
            None,
        )

    return match


def _tables_in(directory, technology, devices, corners):
    """
    The {corner: {"nfet": path, "pfet": path}} that discover() finds in
    a folder, and {corner: [what is absent]} for each corner asked for
    that it doesn't find. A corner asked for is found under its own name
    or under any name of the same corner, as in "tt" for "typical", and
    with none asked for, we ask for every corner of the technology.
    """

    found = discover(directory)
    technology, pairs = found.choose(technology, devices=devices)

    for note in found.notes:
        warnings.warn(note, stacklevel=3)

    paths = {
        corner: {kind: info["path"] for kind, info in pair.items()}
        for corner, pair in pairs.items()
    }

    if corners is None:
        # A corner with one kind of device is in the notes already, so
        # what is left is a corner with tables of other devices only.
        corners = list(found.tables[technology])

    chosen = {
        kind: _device_name(next(iter(pairs.values()))[kind])
        for kind in ("nfet", "pfet")
    }

    kept = {}
    missing = {}

    for corner in corners:
        match = _same_corner(corner, paths)

        if match is not None:
            kept[match] = paths[match]
            continue

        # Either the corner has tables of other devices only, or it has
        # one kind of device, or nothing at all.
        place = _same_corner(corner, found.tables[technology])

        if place is not None:
            at = found.tables[technology][place]
            have = [kind for kind in at if chosen[kind] in at[kind]]
        else:
            have = [
                kind for name, place, kind in found.unpaired
                if name == technology
                and _canonical(place) == _canonical(corner)
            ]

        missing[corner] = [
            f"{_shown(chosen[kind])} table"
            for kind in ("nfet", "pfet")
            if kind not in have
        ]

    return kept, missing


def _tables_named(directory, pattern, corners):
    """
    The {corner: {"nfet": path, "pfet": path}} named by `pattern`, and
    {corner: [absent paths]} for the corners whose files are not there.
    With no corners asked for, we ask for every corner that the name of
    a file in the folder gives, for either device.
    """

    if corners is None:
        corners = _corners_named(directory, pattern)

    paths = {}
    missing = {}

    for corner in corners:
        named = {
            device: directory / pattern.format(device=device, corner=corner)
            for device in ("nfet", "pfet")
        }

        absent = [str(path) for path in named.values() if not path.exists()]

        if absent:
            missing[corner] = absent
        else:
            paths[corner] = named

    return paths, missing


def _nominal_of(corners):
    """
    The nominal corner of a set given none, which is typical, else tt,
    else any corner whose name is one of these in another case or one of
    typical's aliases (TT, Typical, nom or typ). With none of these we
    take the first corner and warn, as the interface shows the nominal
    corner and worst_case() measures the spread against it.
    """

    names = list(corners)

    for name in ("typical", "tt"):
        if name in names:
            return name

    for name in names:
        if _canonical(name) == "typical":
            return name

    if len(names) > 1:
        warnings.warn(
            f"None of the corners {_spoken(names)} is typical, tt or nom, "
            f"so {names[0]} is taken as the nominal one. Give nominal= "
            f"to choose another.",
            stacklevel=3,
        )

    return names[0]


def _check_one_supply(pairs):
    """
    Raise ValueError when the corners' tables record different supplies,
    which we read with describe() so that no table is loaded for it. A
    table that records none is left to DesignKit, which says so.
    """

    at = {}

    for corner, devices in pairs.items():
        for entry in devices.values():
            info = (
                entry if isinstance(entry, dict) and "vdd" in entry
                else database.describe(
                    entry["path"] if isinstance(entry, dict) else entry
                )
            )

            if info["vdd"] is not None:
                corners = at.setdefault(info["vdd"], [])

                if corner not in corners:
                    corners.append(corner)

    if len(at) > 1:
        recorded = ", ".join(
            f"{vdd:g} V at {_spoken(corners)}"
            for vdd, corners in sorted(at.items())
        )

        raise ValueError(
            f"VDD is required, as the tables of the corners record "
            f"different supplies ({recorded})."
        )


def _corners_named(directory, pattern):
    """The corners in the names of the files that `pattern` matches."""

    fields = [
        (literal, name)
        for literal, name, _, _ in string.Formatter().parse(pattern)
    ]

    if "corner" not in [name for _, name in fields]:
        raise ValueError(f"The pattern '{pattern}' has no {{corner}}.")

    expression = ""

    for literal, name in fields:
        expression += re.escape(literal)

        if name == "device":
            expression += "(?:nfet|pfet)"
        elif name == "corner":
            # The same corner wherever the pattern names it.
            expression += (
                "(?P=corner)" if "?P<corner>" in expression
                else "(?P<corner>.+)"
            )

    corners = set()

    for path in directory.glob(pattern.format(device="*", corner="*")):
        match = re.fullmatch(
            expression, path.relative_to(directory).as_posix()
        )

        if match:
            corners.add(match.group("corner"))

    return sorted(corners)


class CornerSet:
    """
    One DesignKit per process corner, sharing a supply and constants.
    """

    def __init__(self, kits, *, nominal=None):
        if not kits:
            raise ValueError("A CornerSet needs at least one corner.")

        self.kits = dict(kits)

        if nominal is None:
            nominal = _nominal_of(self.kits)

        if nominal not in self.kits:
            raise ValueError(
                f"Nominal corner '{nominal}' is not one of "
                f"{sorted(self.kits)}."
            )

        self.nominal = nominal

    @classmethod
    def load(
        cls,
        directory,
        *,
        VDD=None,
        technology=None,
        devices=None,
        corners=None,
        pattern=None,
        nominal=None,
        require_all=False,
        **kit_options,
    ):
        """
        Build a CornerSet from the tables in a folder.

        We find the tables by the technology, device and corner each one
        records, with discover(), so they keep the names that moslut
        characterise gives them, and `technology` and `devices` choose
        between several as Discovery.choose() does. Whatever discover()
        set aside or left out is given as a warning.

        Given a `pattern`, we find the tables by their file names
        instead, where the pattern is formatted with `device` ("nfet" or
        "pfet") and `corner`, and DEFAULT_PATTERN is the naming of the
        first-generation tables.

        `corners` names the corners to load, and every corner found is
        loaded when it is not given. A corner whose tables are not all
        there is listed in `missing` and left out with a warning, unless
        require_all is set, so a partially characterised project still
        works. VDD is taken from the tables unless it is given, as in
        from_tables().
        """

        directory = Path(directory)

        if pattern is None:
            paths, missing = _tables_in(
                directory, technology, devices, corners
            )
        else:
            if technology is not None or devices is not None:
                raise ValueError(
                    "technology and devices choose between the tables "
                    "that are found by what they record, so they can't "
                    "be given with a pattern."
                )

            paths, missing = _tables_named(directory, pattern, corners)

        if require_all and missing:
            detail = ", ".join(
                f"{corner} ({_spoken(absent)})"
                for corner, absent in missing.items()
            )

            raise ValueError(f"Missing corner databases: {detail}.")

        if not paths and pattern is None:
            raise ValueError(
                f"None of the corners {list(missing)} is among the tables "
                f"in {directory}."
            )

        if not paths:
            raise ValueError(
                f"No corner databases matched '{pattern}' under "
                f"{directory}."
                + (f" Looked for corners {list(missing)}." if missing else "")
            )

        if missing:
            corners = _spoken(missing)

            warnings.warn(
                f"The {corners} corner is left out, as it has no pair of "
                f"tables in {directory}."
                if len(missing) == 1
                else f"The {corners} corners are left out, as they have no "
                f"pair of tables in {directory}.",
                stacklevel=2,
            )

        self = cls.from_tables(
            paths, VDD=VDD, nominal=nominal, **kit_options
        )
        self.missing = missing

        return self

    @classmethod
    def from_tables(cls, pairs, *, VDD=None, nominal=None, **kit_options):
        """
        Build a CornerSet from {corner: {"nfet": path, "pfet": path}},
        as Discovery.choose() gives (an info from describe() is taken
        for its "path").

        VDD is taken from the tables unless it is given, as DesignKit
        takes it, and every corner's tables have to record the same
        supply, as the corners share one.
        """

        def path_of(entry):
            return entry["path"] if isinstance(entry, dict) else entry

        if VDD is None:
            _check_one_supply(pairs)

        kits = {
            corner: DesignKit(
                nmos=MOSLUT.load(path_of(devices["nfet"])),
                pmos=MOSLUT.load(path_of(devices["pfet"])),
                VDD=VDD,
                corner=corner,
                **kit_options,
            )
            for corner, devices in pairs.items()
        }

        self = cls(kits, nominal=nominal)
        self.missing = {}

        return self

    # ------------------------------------------------------------------
    # Access
    # ------------------------------------------------------------------

    def _resolve(self, corner):
        # A corner loaded under the alias itself (files named
        # *_tt.npz) must win over the alias, otherwise it becomes
        # unreachable by its own name. Any other name is found in any
        # case and under typical's aliases, as the nominal corner is, so
        # "typical" finds a corner loaded as TT.
        key = str(corner)

        match = _same_corner(key, self.kits)

        return key if match is None else match

    def __getitem__(self, corner):
        key = self._resolve(corner)

        if key not in self.kits:
            raise KeyError(
                f"Corner '{corner}' is not loaded. Available: "
                f"{sorted(self.kits)}."
            )

        return self.kits[key]

    def __iter__(self):
        return iter(self.kits)

    def __len__(self):
        return len(self.kits)

    def items(self):
        return self.kits.items()

    @property
    def nominal_kit(self):
        return self.kits[self.nominal]

    def __repr__(self):
        return (
            f"CornerSet({sorted(self.kits)}, "
            f"nominal={self.nominal})"
        )


# ----------------------------------------------------------------------
# Worst-case analysis
# ----------------------------------------------------------------------

def worst_case(evaluate, corner_set, *, keys=None, on_error="record"):
    """
    Run one design across every corner and report the envelope.

    Parameters
    ----------
    evaluate : callable
        Takes a DesignKit and returns a block result dict.

    corner_set : CornerSet

    keys : iterable of str, optional
        Metrics to summarise. Defaults to every scalar key that any
        corner's result carries, the nominal corner's first.

    on_error : {"record", "raise"}
        "record" keeps a corner that fails to size in "failures"
        rather than aborting, which is itself a result, as a design
        that cannot be biased at ss has a headroom problem. A table that
        lacks an array is not such a failure, as no bias would do any
        better, so MissingQuantity is raised either way.

    Returns
    -------
    dict
        "nominal"  : the nominal corner's result
        "corners"  : corner name -> result
        "failures" : corner name -> error message
        "warnings" : the corners' own warnings, each given once, with
                     the corners it holds at in front of it unless it
                     holds at every corner
        "envelope" : key -> {"min", "min_corner", "max", "max_corner",
                             "nominal", "spread", "spread_rel",
                             "missing_corners"}, where missing_corners
                     lists the corners that did not report the metric,
                     so the envelope is taken over the others only
    """

    if on_error not in ("record", "raise"):
        raise ValueError(
            f"on_error must be 'record' or 'raise', got '{on_error}'."
        )

    results = {}
    failures = {}

    for corner, kit in corner_set.items():
        try:
            results[corner] = evaluate(kit)

        except MissingQuantity:
            raise

        except ValueError as error:
            if on_error == "raise":
                raise

            failures[corner] = str(error)

    if corner_set.nominal not in results:
        raise ValueError(
            f"The nominal corner '{corner_set.nominal}' could not be "
            f"evaluated: {failures.get(corner_set.nominal)}"
        )

    nominal_result = results[corner_set.nominal]

    if keys is None:
        # A corner whose table carries more than the nominal one's may
        # report a metric the nominal result leaves out, so we take
        # every corner's keys, the nominal corner's first and in its
        # order.
        keys = []

        for result in [nominal_result, *results.values()]:
            keys += [
                key
                for key, value in result.items()
                if _is_number(value) and key not in keys
            ]

    envelope = {}

    for key in keys:
        samples = {
            corner: result[key]
            for corner, result in results.items()
            if _is_number(result.get(key))
            and np.isfinite(result[key])
        }

        if not samples:
            continue

        low_corner = min(samples, key=samples.get)
        high_corner = max(samples, key=samples.get)

        low = samples[low_corner]
        high = samples[high_corner]

        centre = samples.get(corner_set.nominal)

        envelope[key] = {
            "min": float(low),
            "min_corner": low_corner,
            "max": float(high),
            "max_corner": high_corner,
            "nominal": float(centre) if centre is not None else np.nan,
            "spread": float(high - low),
            "spread_rel": (
                float((high - low) / abs(centre))
                if centre
                else np.nan
            ),
            "missing_corners": [
                corner for corner in results if corner not in samples
            ],
        }

    return {
        "topology": nominal_result.get("topology"),
        "nominal": nominal_result,
        "nominal_corner": corner_set.nominal,
        "corners": results,
        "failures": failures,
        "warnings": _gather_warnings(results),
        "envelope": envelope,
        "n_evaluated": len(results),
    }


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _gather_warnings(results):
    """
    The warnings of every corner's result, each given once. A warning
    that holds at every corner is given as it is, and any other has
    the corners it holds at in front of it, so that a metric left out
    at one corner is not read as left out at all of them.
    """

    texts = []

    for result in results.values():
        texts += [
            text for text in result.get("warnings", []) if text not in texts
        ]

    gathered = []

    for text in texts:
        at = [
            corner for corner, result in results.items()
            if text in result.get("warnings", [])
        ]

        if len(at) == len(results):
            gathered.append(text)
        else:
            gathered.append(f"{_spoken(at)}: {text}")

    return gathered


def _spoken(names):
    """["a", "b", "c"] -> "a, b and c"."""

    names = list(names)

    if len(names) <= 1:
        return "".join(names)

    return ", ".join(names[:-1]) + " and " + names[-1]


def print_worst_case(summary, *, keys=None, file=None):
    """
    Print a corner envelope as a table.
    """

    def emit(text=""):
        print(text, file=file)

    emit(
        f"{summary['topology']} across "
        f"{summary['n_evaluated']} corners "
        f"(nominal {summary['nominal_corner']})"
    )
    emit("-" * 78)

    if keys is None:
        keys = list(summary["envelope"])

    emit(
        f"{'metric':<16}{'min':>13} {'@':<8}"
        f"{'nominal':>13}{'max':>13} {'@':<8}{'spread':>9}"
    )

    for key in keys:
        entry = summary["envelope"].get(key)

        if entry is None:
            emit(f"{key:<16}  not reported at any corner")
            continue

        spread = (
            f"{entry['spread_rel'] * 100:8.1f}%"
            if np.isfinite(entry["spread_rel"])
            else "        -"
        )

        emit(
            f"{key:<16}{entry['min']:>13.5g} "
            f"{entry['min_corner']:<8}"
            f"{entry['nominal']:>13.5g}"
            f"{entry['max']:>13.5g} "
            f"{entry['max_corner']:<8}{spread:>9}"
            + (
                f"  not at {_spoken(entry['missing_corners'])}"
                if entry.get("missing_corners")
                else ""
            )
        )

    if summary["failures"]:
        emit()
        emit("Corners that could not be evaluated")

        for corner, message in summary["failures"].items():
            emit(f"  {corner}: {message[:100]}")

    if summary.get("warnings"):
        emit()
        emit("Warnings")

        for text in summary["warnings"]:
            emit(f"  {text}")
