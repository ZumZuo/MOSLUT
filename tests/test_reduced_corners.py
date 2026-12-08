"""
Corners whose tables carry different arrays.

A corner's table may carry less than another's, as an imported table
may. The blocks then leave out at that corner what its table can't give
and say so, and the corner envelope has to say the same: which corners
a metric is missing at, and the warnings each corner gave. A table that
lacks an array the evaluation reads is not a corner that could not be
biased, so the MissingQuantity goes through.
"""

import io
import os

import pytest

from conftest import MINIMAL_ARRAYS, TOTALS_ARRAYS, write_lut, write_reduced_lut

from moslut.blocks import common_source
from moslut.corners import CornerSet, print_worst_case, worst_case
from moslut.lut import MissingQuantity


def _corner_set(directory, kinds, nominal="typical"):
    """
    One corner per entry of `kinds`, corner -> "extended", "minimal" or
    "totals", all on the same analytic law, so any spread between them
    comes only from what their tables carry.
    """

    directory.mkdir(parents=True, exist_ok=True)

    for corner, kind in kinds.items():
        for device in ("nfet", "pfet"):
            path = directory / f"gf180_{device}_3v3_{corner}.npz"

            if kind == "extended":
                write_lut(
                    path,
                    device_type=device,
                    model=f"synthetic_{device}",
                    extended=True,
                    corner=corner,
                )
            else:
                write_reduced_lut(
                    path,
                    keep=MINIMAL_ARRAYS if kind == "minimal" else TOTALS_ARRAYS,
                    device_type=device,
                    corner=corner,
                )

    return CornerSet.load(
        directory, VDD=3.3, corners=list(kinds), nominal=nominal
    )


def _common_source(kit):
    return common_source(
        kit,
        device="n",
        load="current_source",
        ID=50e-6,
        gm_id=12.0,
        L=kit.nmos.L[1],
        CL=1e-12,
        gm_id_load=10.0,
        L_load=kit.pmos.L[1],
        V_out_dc=1.65,
    )


def _reads_gmb(kit):
    op = kit.nmos.size(gm_id=12.0, L=kit.nmos.L[1], VDS=1.2, ID=50e-6)

    return {"topology": "probe", "gm": op["gm"], "gmb_gm": op["gmb_gm"]}


@pytest.mark.parametrize("nominal", ["typical", "ss"])
def test_a_missing_array_is_not_a_corner_that_failed(tmp_path, nominal):
    corners = _corner_set(
        tmp_path, {"typical": "extended", "ss": "minimal"}, nominal=nominal
    )

    with pytest.raises(MissingQuantity) as caught:
        worst_case(_reads_gmb, corners)

    assert caught.value.missing == ("gmb",)
    assert "synthetic_nfet (ss)" in str(caught.value)


def test_the_envelope_says_which_corners_a_metric_is_missing_at(tmp_path):
    corners = _corner_set(
        tmp_path,
        {"typical": "minimal", "ff": "extended", "ss": "totals"},
    )

    summary = worst_case(_common_source, corners)
    envelope = summary["envelope"]

    # The nominal table has no capacitance, but the other two do, so
    # their bandwidth is still summarised and says it is not at typical.
    assert "GBW" not in summary["nominal"]
    assert envelope["GBW"]["missing_corners"] == ["typical"]
    assert {envelope["GBW"]["min_corner"], envelope["GBW"]["max_corner"]} \
        <= {"ff", "ss"}

    # What every corner gives is missing nowhere.
    assert envelope["Av"]["missing_corners"] == []

    # The warnings of each corner come along, with the corner in front
    # of a warning that does not hold at every corner.
    nominal_warnings = summary["corners"]["typical"]["warnings"]

    assert nominal_warnings
    assert all(
        f"typical: {text}" in summary["warnings"]
        for text in nominal_warnings
    )


def test_the_keys_of_a_full_set_are_the_nominal_ones(tmp_path):
    corners = _corner_set(
        tmp_path, {"typical": "extended", "ff": "extended", "ss": "extended"}
    )

    summary = worst_case(_common_source, corners)

    assert list(summary["envelope"]) == [
        key for key, value in summary["nominal"].items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        and key in summary["envelope"]
    ]
    assert all(
        entry["missing_corners"] == []
        for entry in summary["envelope"].values()
    )
    assert summary["warnings"] == summary["nominal"].get("warnings", [])


def test_print_worst_case_shows_the_missing_corners_and_warnings(tmp_path):
    corners = _corner_set(
        tmp_path,
        {"typical": "minimal", "ff": "extended"},
    )

    summary = worst_case(_common_source, corners)

    out = io.StringIO()
    print_worst_case(summary, keys=["Av", "GBW", "nothing"], file=out)
    text = out.getvalue()

    gbw = next(line for line in text.splitlines() if line.startswith("GBW"))

    assert "not at typical" in gbw
    assert "nothing" in text and "not reported at any corner" in text
    assert "Warnings" in text
    assert summary["warnings"][0] in text


# ----------------------------------------------------------------------
# Finding the tables by what they contain
# ----------------------------------------------------------------------

def _pair(directory, name, *, corner="typical", **meta):
    """An nfet and pfet pair, named by `name` with {device} in it."""

    directory.mkdir(parents=True, exist_ok=True)

    for device in ("nfet", "pfet"):
        write_reduced_lut(
            directory / name.format(device=device),
            keep=MINIMAL_ARRAYS,
            device_type=device,
            corner=corner,
            meta=meta,
        )


def test_tables_are_grouped_by_what_they_record_not_their_names(tmp_path):
    from moslut.corners import discover

    _pair(tmp_path, "a_{device}.npz", corner="ss")
    _pair(tmp_path, "whatever_{device}_x.npz", corner="ff")

    found = discover(tmp_path)

    assert found.technologies == ["synthetic"]

    technology, pairs = found.choose()

    assert technology == "synthetic"
    assert sorted(pairs) == ["ff", "ss"]
    assert pairs["ss"]["nfet"]["path"].name == "a_nfet.npz"
    assert pairs["ss"]["pfet"]["path"].name == "a_pfet.npz"
    assert found.notes == []

    with pytest.warns(UserWarning, match="ff is taken as the nominal one"):
        corner_set = CornerSet.from_tables(pairs, VDD=3.3)

    assert sorted(corner_set) == ["ff", "ss"]
    assert corner_set["ss"].nmos.device_type == "nfet"


def test_an_unspecified_corner_is_taken_from_the_file_name(tmp_path):
    from moslut.corners import discover

    # The first-generation names, and the names profile.table_name()
    # gives, with tables that don't say their corner.
    _pair(tmp_path, "gf180_{device}_3v3_typical.npz", corner="unspecified")
    _pair(
        tmp_path, "gf180mcu_{device}_03v3_ss.npz",
        corner="unspecified", technology="gf180mcu",
    )

    found = discover(tmp_path)

    assert found.tables["synthetic"].keys() == {"typical"}
    assert found.tables["gf180mcu"].keys() == {"ss"}


def test_a_name_gives_the_corner_only_when_it_ends_in_a_known_one(tmp_path):
    from moslut.corners import discover

    # The last field of these names is the flavour of the device, which
    # would split the pair into two corners that have one device each.
    for device, flavour in (("nfet", "lvt"), ("pfet", "hvt")):
        write_reduced_lut(
            tmp_path / "flavours" / f"my_{device}_{flavour}.npz",
            keep=MINIMAL_ARRAYS, device_type=device, corner="unspecified",
        )

    found = discover(tmp_path / "flavours")

    assert found.tables["synthetic"].keys() == {"unspecified"}
    assert found.unpaired == [] and found.notes == []

    # A corner of the profiles that come with moslut is taken in any
    # case, and is kept as it is written.
    _pair(
        tmp_path / "known", "sky130_{device}_01v8_TT.npz", corner="unspecified"
    )

    assert discover(tmp_path / "known").tables["synthetic"].keys() == {"TT"}


def test_several_technologies_must_be_chosen_between(tmp_path):
    from moslut.corners import discover

    _pair(tmp_path, "one_{device}_tt.npz", technology="sky130")
    _pair(tmp_path, "two_{device}_tt.npz", technology="gf180mcu")

    found = discover(tmp_path)

    assert found.technologies == ["gf180mcu", "sky130"]

    with pytest.raises(ValueError, match=r"gf180mcu, sky130\).*technology="):
        found.choose()

    technology, pairs = found.choose("sky130")

    assert technology == "sky130"
    assert pairs["typical"]["nfet"]["path"].name == "one_nfet_tt.npz"

    with pytest.raises(ValueError, match="No tables of technology 'ihp'"):
        found.choose("ihp")


def test_the_newer_of_two_same_tables_is_kept_and_the_other_noted(tmp_path):
    from moslut.corners import discover

    _pair(tmp_path, "old_{device}.npz", created="2026-01-01T00:00:00")
    _pair(tmp_path, "new_{device}.npz", created="2026-06-01T00:00:00")

    found = discover(tmp_path)
    _, pairs = found.choose()

    assert pairs["typical"]["nfet"]["path"].name == "new_nfet.npz"
    assert {path.name for path, _ in found.set_aside} == {
        "old_nfet.npz", "old_pfet.npz",
    }
    assert any(
        "old_nfet.npz was set aside" in note and "new_nfet.npz" in note
        for note in found.notes
    )


def _written_at(directory, name, seconds):
    for device in ("nfet", "pfet"):
        path = directory / name.format(device=device)
        os.utime(path, (seconds, seconds))


def test_of_two_tables_created_the_same_day_the_later_written_is_kept(
    tmp_path,
):
    from moslut.corners import discover

    # "created" was only a date before it had the time of day, so two
    # such tables of one day are told apart by when their files were
    # written, and not by their names.
    _pair(tmp_path, "a_{device}.npz", created="2026-12-07")
    _pair(tmp_path, "z_{device}_rebuilt.npz", created="2026-12-07")
    _written_at(tmp_path, "a_{device}.npz", 1_796_000_000)
    _written_at(tmp_path, "z_{device}_rebuilt.npz", 1_796_000_060)

    found = discover(tmp_path)
    _, pairs = found.choose()

    assert pairs["typical"]["nfet"]["path"].name == "z_nfet_rebuilt.npz"
    assert (
        "a_nfet.npz was set aside for z_nfet_rebuilt.npz, a newer table of "
        "the same device (synthetic_nfet) at the same corner (typical)."
        in found.notes
    )

    # The time of day in "created" comes before the file's time, and a
    # date alone is older than any time of the same day.
    _pair(tmp_path, "m_{device}.npz", created="2026-12-07T09:30:00Z")
    _written_at(tmp_path, "m_{device}.npz", 1_795_000_000)

    _, pairs = discover(tmp_path).choose()

    assert pairs["typical"]["nfet"]["path"].name == "m_nfet.npz"


def test_two_tables_that_are_as_new_are_not_called_newer(tmp_path):
    from moslut.corners import discover

    for name in ("a_{device}.npz", "b_{device}.npz"):
        _pair(tmp_path, name, created="2026-12-07T09:30:00Z")
        _written_at(tmp_path, name, 1_796_000_000)

    found = discover(tmp_path)
    _, pairs = found.choose()

    assert pairs["typical"]["nfet"]["path"].name == "a_nfet.npz"
    assert not any("newer" in note for note in found.notes)
    assert (
        "b_nfet.npz was set aside for a_nfet.npz, a table of the same "
        "device (synthetic_nfet) at the same corner (typical) that is as "
        "new, as its name comes first." in found.notes
    )
    assert not found.set_aside_are_older


def _device(directory, name, device, corner="typical", **meta):
    write_reduced_lut(
        directory / name,
        keep=MINIMAL_ARRAYS,
        device_type=device.split("_")[0],
        corner=corner,
        meta={"device": device, "model": device, **meta},
    )


def test_two_devices_of_one_kind_are_both_kept_and_chosen_between(tmp_path):
    from moslut.corners import discover

    for device in ("nfet_03v3", "nfet_06v0", "pfet_03v3", "pfet_06v0"):
        _device(tmp_path, f"gf180mcu_{device}_typical.npz", device)

    found = discover(tmp_path)

    # Neither is set aside, as they are different devices.
    assert found.set_aside == [] and found.notes == []
    assert found.devices("synthetic") == {
        "nfet": ["nfet_03v3", "nfet_06v0"],
        "pfet": ["pfet_03v3", "pfet_06v0"],
    }

    with pytest.raises(
        ValueError,
        match=r"2 nfet devices \(nfet_03v3 and nfet_06v0\)\. Choose one with "
        r"devices=",
    ):
        found.choose()

    _, pairs = found.choose(devices=["nfet_06v0", "pfet_06v0"])

    assert pairs["typical"]["nfet"]["path"].name == (
        "gf180mcu_nfet_06v0_typical.npz"
    )
    assert pairs["typical"]["pfet"]["path"].name == (
        "gf180mcu_pfet_06v0_typical.npz"
    )

    # Naming one is not enough while the other kind has two.
    with pytest.raises(ValueError, match="2 pfet devices"):
        found.choose(devices=["nfet_03v3"])

    with pytest.raises(ValueError, match="No tables of nfet_05v0 in"):
        found.choose(devices=["nfet_05v0", "pfet_03v3"])


def test_a_kind_with_one_device_needs_no_choice(tmp_path):
    from moslut.corners import discover

    for corner in ("tt", "ss"):
        for device in ("nfet_01v8", "nfet_01v8_lvt", "pfet_01v8"):
            _device(tmp_path, f"sky130_{device}_{corner}.npz", device, corner)

    # The lvt device is only at tt, so its pair is only there.
    (tmp_path / "sky130_nfet_01v8_lvt_ss.npz").unlink()

    found = discover(tmp_path)

    assert found.set_aside == []

    _, pairs = found.choose(devices="nfet_01v8_lvt")

    assert list(pairs) == ["tt"]
    assert pairs["tt"]["nfet"]["device"] == "nfet_01v8_lvt"
    assert pairs["tt"]["pfet"]["device"] == "pfet_01v8"

    _, pairs = found.choose(devices=["nfet_01v8"])

    assert list(pairs) == ["ss", "tt"]


def test_a_table_of_the_same_device_at_another_width_is_not_the_same(
    tmp_path,
):
    from moslut.corners import discover

    _pair(tmp_path, "narrow_{device}.npz", W=1e-6, created="2026-12-01")
    _pair(tmp_path, "wide_{device}.npz", W=10e-6, created="2026-12-07")

    found = discover(tmp_path)

    assert (
        "narrow_nfet.npz was set aside for wide_nfet.npz, a newer table of "
        "the same device (synthetic_nfet) at the same corner (typical), "
        "characterised at W = 10 µm rather than 1 µm." in found.notes
    )
    assert found.set_aside_are_older


def test_a_table_that_names_no_device_is_not_given_an_empty_name(tmp_path):
    from moslut.corners import _why_set_aside

    def info(name, W, created):
        path = tmp_path / name
        path.write_bytes(b"")

        return {
            "path": path, "schema": 2, "device": None, "model": None,
            "W": W, "provenance": {"created": created},
        }

    assert _why_set_aside(
        info("a.npz", 1e-6, "2026-12-01"), info("b.npz", 2e-6, "2026-12-07")
    ) == (
        "a.npz was set aside for b.npz, a newer table of the same device "
        "at the same corner, characterised at W = 2 µm rather than 1 µm."
    )


def test_a_table_made_with_another_model_says_which(tmp_path):
    from moslut.corners import _why_set_aside

    def info(name, model, created):
        path = tmp_path / name
        path.write_bytes(b"")

        return {
            "path": path, "schema": 2, "device": "nfet_03v3",
            "model": model, "W": 2e-6, "corner": "tt",
            "provenance": {"created": created},
        }

    assert _why_set_aside(
        info("old.npz", "nfet_03v3", "2026-12-01"),
        info("new.npz", "nfet_03v3_mc", "2026-12-07"),
    ) == (
        "old.npz was set aside for new.npz, a newer table of the same "
        "device (nfet_03v3) at the same corner (tt), made with the model "
        "nfet_03v3_mc rather than nfet_03v3."
    )


def test_a_newer_schema_wins_over_a_later_date(tmp_path):
    from moslut.corners import discover

    _pair(tmp_path, "two_{device}.npz", created="2026-01-01T00:00:00")

    for device in ("nfet", "pfet"):
        # A first-generation table, which has no schema member, made
        # after the schema-2 one.
        write_lut(
            tmp_path / f"one_{device}.npz",
            device_type=device,
            model=f"synthetic_{device}",
        )

    found = discover(tmp_path)
    _, pairs = found.choose()

    assert pairs["typical"]["nfet"]["path"].name == "two_nfet.npz"
    assert pairs["typical"]["nfet"]["schema"] == 2


def test_files_that_are_not_tables_are_noted_and_skipped(tmp_path):
    from moslut.corners import discover

    _pair(tmp_path, "good_{device}.npz")
    (tmp_path / "broken.npz").write_bytes(b"not a zip archive")
    _pair(tmp_path / "unused", "x_{device}.npz")

    write_reduced_lut(
        tmp_path / "lonely_nfet_ff.npz", keep=MINIMAL_ARRAYS, corner="ff",
    )

    found = discover(tmp_path)
    _, pairs = found.choose()

    assert list(pairs) == ["typical"]
    assert [path.name for path, _ in found.skipped] == ["broken.npz"]
    assert found.unpaired == [("synthetic", "ff", "nfet")]

    notes = " ".join(found.notes)

    assert "broken.npz is not a moslut table" in notes
    assert "It was skipped." in notes
    assert "only the nfet table" in notes


def test_an_empty_folder_says_so(tmp_path):
    from moslut.corners import discover

    with pytest.raises(ValueError, match="No nfet and pfet tables found"):
        discover(tmp_path).choose()


def test_the_named_pattern_still_loads(tmp_path):
    from moslut.corners import DEFAULT_PATTERN, GF180_CORNERS

    _pair(tmp_path, "gf180_{device}_3v3_typical.npz")

    assert "typical" in GF180_CORNERS

    corner_set = CornerSet.load(tmp_path, VDD=3.3, pattern=DEFAULT_PATTERN)

    assert list(corner_set) == ["typical"]


# ----------------------------------------------------------------------
# CornerSet.load finds the tables by what they record
# ----------------------------------------------------------------------

def _characterised(directory, profile, devices, corners, **meta):
    """Tables under the names `moslut characterise <profile>` gives."""

    for corner in corners:
        for device in devices:
            _device(
                directory, f"{profile}_{device}_{corner}.npz", device, corner,
                technology=profile, **meta,
            )


def test_load_finds_the_tables_that_characterise_writes(tmp_path):
    _characterised(
        tmp_path, "gf180mcu", ("nfet_03v3", "pfet_03v3"), ("typical", "ss"),
    )

    corner_set = CornerSet.load(tmp_path, VDD=3.3)

    assert sorted(corner_set) == ["ss", "typical"]
    assert corner_set.nominal == "typical"
    assert corner_set["ss"].nmos.device == "nfet_03v3"
    assert corner_set["ss"].pmos.device == "pfet_03v3"
    assert corner_set.missing == {}


def test_load_chooses_the_technology_and_the_devices(tmp_path):
    _characterised(
        tmp_path, "sky130", ("nfet_01v8", "nfet_01v8_lvt", "pfet_01v8"),
        ("tt", "ff"),
    )
    _characterised(tmp_path, "gf180mcu", ("nfet_03v3", "pfet_03v3"), ("ss",))

    with pytest.raises(ValueError, match="gf180mcu, sky130"):
        CornerSet.load(tmp_path, VDD=1.8)

    with pytest.raises(ValueError, match="2 nfet devices"):
        CornerSet.load(tmp_path, VDD=1.8, technology="sky130")

    corner_set = CornerSet.load(
        tmp_path, VDD=1.8, technology="sky130", devices=["nfet_01v8_lvt"],
    )

    assert sorted(corner_set) == ["ff", "tt"]
    assert corner_set.nominal == "tt"
    assert corner_set["tt"].nmos.device == "nfet_01v8_lvt"


def test_load_takes_the_rebuilt_tables_over_the_first_generation(tmp_path):
    for device in ("nfet", "pfet"):
        write_lut(
            tmp_path / f"gf180_{device}_3v3_typical.npz",
            device_type=device,
            model=f"{device}_03v3",
            technology="gf180mcu",
            corner="unspecified",
        )

    _characterised(
        tmp_path, "gf180mcu", ("nfet_03v3", "pfet_03v3"), ("typical",),
    )

    with pytest.warns(UserWarning) as caught:
        corner_set = CornerSet.load(tmp_path, VDD=3.3)

    assert [str(warning.message) for warning in caught] == [
        f"gf180_{device}_3v3_typical.npz was set aside for "
        f"gf180mcu_{device}_03v3_typical.npz, a newer table of the same "
        f"device ({device}_03v3) at the same corner (typical)."
        for device in ("nfet", "pfet")
    ]

    assert corner_set["typical"].nmos.path.name == (
        "gf180mcu_nfet_03v3_typical.npz"
    )


def test_load_finds_a_corner_asked_for_under_another_of_its_names(tmp_path):
    _characterised(
        tmp_path, "gf180mcu", ("nfet_03v3", "pfet_03v3"), ("typical", "ff"),
    )

    with pytest.warns(
        UserWarning,
        match="The ss corner is left out, as it has no pair of tables in",
    ):
        corner_set = CornerSet.load(tmp_path, VDD=3.3, corners=["TT", "ss"])

    assert list(corner_set) == ["typical"]
    assert corner_set.missing == {
        "ss": ["nfet_03v3 table", "pfet_03v3 table"],
    }

    with pytest.raises(
        ValueError,
        match=r"Missing corner databases: ss \(nfet_03v3 table and "
        r"pfet_03v3 table\)\.",
    ):
        CornerSet.load(
            tmp_path, VDD=3.3, corners=["typical", "ss"], require_all=True,
        )

    with pytest.raises(ValueError, match=r"None of the corners \['ss'\]"):
        CornerSet.load(tmp_path, VDD=3.3, corners=["ss"])


def test_the_slow_tests_read_the_tables_that_characterise_writes():
    from conftest import REAL_LUT_NAMES

    from moslut import pdk
    from moslut.corners import DEFAULT_PATTERN

    # The tables the slow tests take first are the ones the README
    # builds, and the first-generation ones are taken after them.
    profile = pdk.load("gf180mcu")

    assert REAL_LUT_NAMES[0] == {
        kind: profile.table_name(f"{kind}_03v3", "typical")
        for kind in ("nfet", "pfet")
    }
    assert REAL_LUT_NAMES[1] == {
        kind: DEFAULT_PATTERN.format(device=kind, corner="typical")
        for kind in ("nfet", "pfet")
    }


def test_a_pattern_is_not_given_with_a_technology(tmp_path):
    from moslut.corners import DEFAULT_PATTERN

    _pair(tmp_path, "gf180_{device}_3v3_typical.npz")

    with pytest.raises(ValueError, match="can't be given with a pattern"):
        CornerSet.load(
            tmp_path, VDD=3.3, pattern=DEFAULT_PATTERN, technology="synthetic"
        )


def test_a_pattern_finds_the_corners_its_files_have(tmp_path):
    _characterised(
        tmp_path, "sky130", ("nfet_01v8", "pfet_01v8"), ("tt", "ff", "ss"),
        vdd=1.8,
    )
    (tmp_path / "sky130_pfet_01v8_ss.npz").unlink()

    with pytest.warns(UserWarning) as caught:
        corner_set = CornerSet.load(
            tmp_path, pattern="sky130_{device}_01v8_{corner}.npz",
        )

    # tt is loaded and is the nominal corner, rather than GF180's typical
    # being looked for and ff taken in its place.
    assert sorted(corner_set) == ["ff", "tt"]
    assert corner_set.nominal == "tt"
    assert corner_set.missing == {
        "ss": [str(tmp_path / "sky130_pfet_01v8_ss.npz")],
    }
    assert [str(warning.message) for warning in caught] == [
        f"The ss corner is left out, as it has no pair of tables in "
        f"{tmp_path}."
    ]


def test_a_pattern_that_matches_no_file_says_so(tmp_path):
    with pytest.raises(
        ValueError,
        match=r"No corner databases matched 'x_\{device\}_\{corner\}\.npz' "
        r"under .*\.$",
    ):
        CornerSet.load(tmp_path, VDD=3.3, pattern="x_{device}_{corner}.npz")

    with pytest.raises(ValueError, match=r"Looked for corners \['ff'\]\."):
        CornerSet.load(
            tmp_path, VDD=3.3, pattern="x_{device}_{corner}.npz",
            corners=["ff"],
        )

    with pytest.raises(ValueError, match="has no {corner}"):
        CornerSet.load(tmp_path, VDD=3.3, pattern="x_{device}.npz")


def test_the_supply_is_taken_from_the_tables(tmp_path):
    from moslut.corners import discover

    _characterised(
        tmp_path / "one", "sky130", ("nfet_01v8", "pfet_01v8"), ("tt", "ff"),
        vdd=1.8,
    )

    assert {kit.VDD for _, kit in CornerSet.load(tmp_path / "one").items()} \
        == {1.8}

    _, pairs = discover(tmp_path / "one").choose()

    assert CornerSet.from_tables(pairs).nominal_kit.VDD == 1.8
    assert CornerSet.from_tables(pairs, VDD=1.62).nominal_kit.VDD == 1.62

    # The corners share one supply, so tables that differ need one given.
    _characterised(
        tmp_path / "two", "sky130", ("nfet_01v8", "pfet_01v8"), ("ss",),
        vdd=1.62,
    )
    _characterised(
        tmp_path / "two", "sky130", ("nfet_01v8", "pfet_01v8"), ("tt",),
        vdd=1.8,
    )

    with pytest.raises(
        ValueError,
        match=r"VDD is required, as the tables of the corners record "
        r"different supplies \(1.62 V at ss, 1.8 V at tt\)\.",
    ):
        CornerSet.load(tmp_path / "two")

    assert sorted(CornerSet.load(tmp_path / "two", VDD=1.8)) == ["ss", "tt"]


def test_tables_that_record_no_supply_need_one_given(tmp_path):
    for device in ("nfet", "pfet"):
        write_lut(
            tmp_path / f"gf180_{device}_3v3_typical.npz",
            device_type=device,
            model=f"synthetic_{device}",
        )

    with pytest.raises(ValueError, match="VDD is required, as the"):
        CornerSet.load(tmp_path)

    assert CornerSet.load(tmp_path, VDD=3.3).nominal_kit.VDD == 3.3


def test_a_corner_without_the_chosen_devices_is_said_to_be_missing(
    tmp_path,
):
    _characterised(
        tmp_path, "gf180mcu", ("nfet_03v3", "pfet_03v3"), ("typical",),
    )
    _characterised(
        tmp_path, "gf180mcu", ("nfet_06v0", "pfet_06v0"),
        ("typical", "ff"),
    )

    with pytest.warns(UserWarning, match="The ff corner is left out"):
        corner_set = CornerSet.load(
            tmp_path, VDD=3.3, devices=["nfet_03v3", "pfet_03v3"],
        )

    assert list(corner_set) == ["typical"]
    assert corner_set.missing == {
        "ff": ["nfet_03v3 table", "pfet_03v3 table"],
    }

    # The same when it is asked for under another of its names, while
    # the pfet_03v3 table at another name of a corner is found.
    _device(
        tmp_path, "gf180mcu_pfet_03v3_ss.npz", "pfet_03v3", "ss",
        technology="gf180mcu",
    )

    with pytest.warns(UserWarning) as caught:
        corner_set = CornerSet.load(
            tmp_path, VDD=3.3, devices=["nfet_03v3", "pfet_03v3"],
            corners=["TT", "FF", "SS"],
        )

    assert [str(warning.message) for warning in caught] == [
        "The gf180mcu ss corner has only the pfet table, so it is left out.",
        f"The FF and SS corners are left out, as they have no pair of "
        f"tables in {tmp_path}.",
    ]

    assert corner_set.missing == {
        "FF": ["nfet_03v3 table", "pfet_03v3 table"],
        "SS": ["nfet_03v3 table"],
    }


# ----------------------------------------------------------------------
# The nominal corner
# ----------------------------------------------------------------------

class _Kit:
    pass


@pytest.mark.parametrize(
    "names, nominal",
    [
        (("FF", "SS", "TT"), "TT"),
        (("fast", "nom", "slow"), "nom"),
        (("ff", "Typical"), "Typical"),
        (("TYP", "ss"), "TYP"),
        (("SS", "TT"), "TT"),
        # typical wins over its aliases, as it did.
        (("tt", "typical"), "typical"),
    ],
)
def test_the_nominal_corner_is_found_in_any_case_and_alias(names, nominal):
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        corner_set = CornerSet({name: _Kit() for name in names})

    assert corner_set.nominal == nominal

    # A corner is found by the same names as the nominal one is, unless
    # another corner has the name itself.
    others = {name.lower() for name in names if name != nominal}

    for name in ("typical", "TT", "tt", "Nom"):
        if name.lower() not in others:
            assert corner_set[name] is corner_set.nominal_kit, name


def test_a_nominal_corner_that_is_not_found_is_said_to_be_taken():
    import warnings

    kits = {name: _Kit() for name in ("tm", "wp", "ws")}

    with pytest.warns(
        UserWarning,
        match=r"None of the corners tm, wp and ws is typical, tt or nom, so "
        r"tm is taken as the nominal one\. Give nominal= to choose another\.",
    ):
        corner_set = CornerSet(kits)

    assert corner_set.nominal == "tm"

    # Given, or with no other corner to choose, there is nothing to say.
    with warnings.catch_warnings():
        warnings.simplefilter("error")

        assert CornerSet(kits, nominal="ws").nominal == "ws"
        assert CornerSet({"ss": _Kit()}).nominal == "ss"
