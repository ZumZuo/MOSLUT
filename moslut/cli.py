"""
This is the moslut command, which gathers the command-line tools of the
package under one name:

    moslut info FILE...          what a table holds
    moslut check FILE...         what a table offers and what looks wrong
    moslut ui ...                the browser interface
    moslut characterise ...      tables built with ngspice from a PDK profile
    moslut pdk ...               list, show, probe and start PDK profiles
    moslut spectre deck|read     the Spectre deck and its results
    moslut import csv FILE       a table from a CSV export

For `moslut info` we read only the small members of a table and the
headers of its grid arrays, so it takes milliseconds even on a 550 MB
table, while `moslut check` loads the whole table and takes as long as
loading it does. The last two hand the rest of the command line to
moslut.ui.main() and moslut.characterise.main() as it is, which is why
they take the same options as moslut-ui and moslut-characterise, and
those two commands are still there.

The exit status is 0 when everything went well and 1 when a file is not
a table that moslut can load or the check found an error (or a warning,
with --strict), while argparse gives 2 for a command line it can't make
sense of.
"""

import argparse
import sys

from . import __version__, database


def _ui(arguments):
    from .ui import main as ui_main

    return ui_main(arguments, prog="moslut ui")


def _characterise(arguments):
    from .characterise import main as characterise_main

    return characterise_main(arguments, prog="moslut characterise")


# These subcommands pass the rest of the command line on as it is, along
# with what `moslut --help` says about them.
_PASSED_ON = {
    "ui": (_ui, "open the browser interface (options as for moslut-ui)"),
    "characterise": (
        _characterise,
        "build tables from a PDK profile with ngspice, or from a RAW "
        "file with --from-raw (options as for moslut-characterise)",
    ),
}


def _add_spectre(commands):
    from .spectre import add_commands

    add_commands(commands)


def _info(args):
    status = 0
    printed = False

    for path in args.files:
        try:
            info = database.describe(path)

        except ValueError as error:
            print(f"moslut info: {error}", file=sys.stderr)
            status = 1
            continue

        except database.UNREADABLE as error:
            print(
                f"moslut info: {database.unreadable(path, error)}",
                file=sys.stderr,
            )
            status = 1
            continue

        lines = database.format_description(info)

        # A defect means that MOSLUT won't load the table, and the
        # description alone wouldn't show it.
        if info["defects"]:
            lines += ["", "Errors"]
            lines += [f"  - {defect}" for defect in info["defects"]]
            status = 1

        if printed:
            print()

        print("\n".join(lines))
        printed = True

    return status


def _check(args):
    status = 0

    for index, path in enumerate(args.files):
        report = database.check(path)

        if index:
            print()

        print(report.format(), end="")

        if report.errors or (args.strict and report.warnings):
            status = 1

    return status


def _add_pdk(commands):
    from .pdk_tools import add_parser

    add_parser(commands)


def _parser():
    parser = argparse.ArgumentParser(
        prog="moslut",
        description=(
            "gm/ID lookup tables for CMOS design: describe and check a "
            "table, build one from a simulation, or open the interface."
        ),
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"moslut {__version__}",
    )

    commands = parser.add_subparsers(dest="command", metavar="command")

    info = commands.add_parser(
        "info",
        help="describe tables without loading their data",
        description=(
            "Describe each table from its headers, without loading its "
            "data: the device, the grid, the arrays it carries and what "
            "it records about itself."
        ),
    )
    info.add_argument("files", nargs="+", metavar="FILE", help="a table")
    info.set_defaults(run=_info)

    check = commands.add_parser(
        "check",
        help="say what tables offer and what looks wrong with them",
        description=(
            "Load each table, say which features its arrays support and "
            "report what looks wrong with its numbers. The exit status "
            "is 1 when a table has errors."
        ),
    )
    check.add_argument("files", nargs="+", metavar="FILE", help="a table")
    check.add_argument(
        "--strict",
        action="store_true",
        help="exit with status 1 on warnings too",
    )
    check.set_defaults(run=_check)

    _add_pdk(commands)
    _add_spectre(commands)

    # main() hands these on before parsing, so they are here only to be
    # listed by --help.
    for name, (run, text) in _PASSED_ON.items():
        command = commands.add_parser(name, help=text, add_help=False)
        command.add_argument("arguments", nargs=argparse.REMAINDER)
        command.set_defaults(
            run=lambda args, run=run: run(args.arguments)
        )

    imports = commands.add_parser(
        "import",
        help="build a table from another tool's results",
        description="Build a table from another tool's results.",
    )
    formats = imports.add_subparsers(
        dest="format",
        metavar="format",
        required=True,
    )

    from_csv = formats.add_parser(
        "csv",
        help="a CSV file with one row per bias point",
        description=(
            "Build a table from a CSV file with one row per bias point, "
            "where the axes L, VSB, VDS and VGS and the quantities are "
            "columns. It prints which columns were read as what, which "
            "were ignored and what was changed, and then the check of the "
            "table. The format is described in docs/importing.md."
        ),
    )
    from_csv.add_argument("file", metavar="FILE", help="the CSV file")
    from_csv.add_argument(
        "-o",
        "--output",
        required=True,
        metavar="OUT.npz",
        help="the table to write",
    )
    from_csv.add_argument(
        "--type",
        choices=("nfet", "pfet"),
        help="the device type (or device_type in the map's [meta])",
    )
    from_csv.add_argument(
        "--W",
        metavar="WIDTH",
        help="the drawn width, such as 2.8u or 2.8e-6 (or W in [meta])",
    )
    from_csv.add_argument(
        "--map",
        metavar="MAP.toml",
        help="a TOML file with a [columns] table and an optional [meta] table",
    )
    from_csv.add_argument(
        "--delimiter",
        metavar="D",
        help="comma, semicolon, tab or whitespace (found from the file "
        "when not given)",
    )
    from_csv.add_argument(
        "--set",
        action="append",
        metavar="KEY=VALUE",
        help="a description field such as technology=gf180mcu or "
        "vdd=3.3, or a single L, VSB or VDS (repeatable)",
    )
    from_csv.add_argument(
        "--float64",
        action="store_true",
        help="store the arrays as float64 rather than float32",
    )
    from_csv.set_defaults(run=_import_csv)

    return parser


def _import_csv(args):
    from .csv_import import command

    return command(args)


def main(argv=None):
    """Run the moslut command and return its exit status."""

    argv = list(sys.argv[1:] if argv is None else argv)

    # argparse would take options such as --help that follow these for
    # its own, so we hand the rest of the line on before parsing it.
    if argv and argv[0] in _PASSED_ON:
        run, _ = _PASSED_ON[argv[0]]

        return run(argv[1:])

    parser = _parser()

    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()

        return 0

    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
