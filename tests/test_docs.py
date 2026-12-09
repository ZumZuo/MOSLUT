"""
The interface's messages, the examples and the docs against what the
code does and the way they are written.

These read the source and the Markdown files, so they need no tables.
"""

import ast
import re
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _strings(path):
    """Every string literal of a module, the parts of f-strings included."""

    tree = ast.parse(path.read_text(encoding="utf-8"))

    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


@pytest.mark.parametrize(
    "path",
    sorted(
        str(path.relative_to(ROOT))
        for folder in ("moslut", "examples", "tests")
        for path in (ROOT / folder).glob("*.py")
    ),
)
def test_no_double_hyphen_is_used_as_a_dash(path):
    # The messages, which the interface passes on from the calculator
    # and the plots as well as its own, and the docstrings join their
    # clauses with commas and full stops, as the docs do. The banner of
    # a Spectre log in the tests is Spectre's own.
    dashed = [
        text for text in _strings(ROOT / path)
        if re.search(r"\s--\s", text) and "64bit" not in text
    ]

    assert dashed == []


# The "; " that are code rather than prose, which are the content types of
# the interface's replies and the separator that moslut pdk show puts
# between a simulator's options, as those are netlist lines.
_CODE_SEMICOLONS = {
    ("ui.py", "text/plain; charset=utf-8"),
    ("ui.py", "text/html; charset=utf-8"),
    ("ui.py", "text/javascript; charset=utf-8"),
    ("ui.py", "text/css; charset=utf-8"),
    ("pdk_tools.py", "; "),
}


def _docstrings(tree):
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node,
            (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }


def _prose(module, text):
    """A string literal of a module without the parts of it that are code."""

    if (module, text) in _CODE_SEMICOLONS:
        return ""

    if module == "spectre.py" and text.startswith("#!/bin/sh"):
        # The run.sh template is shell, where "; then" and "; do" close
        # a test or a loop header, while its comments are prose.
        return re.sub(r"; (then|do)\b", "", text)

    if module == "ui_page.py" and text.startswith("<!doctype html>"):
        # The page's style sheet, its script and its HTML entities (such
        # as &middot;) are code, which leaves the help and the labels.
        text = re.sub(r"<(style|script)>.*?</\1>", "", text, flags=re.S)

        return re.sub(r"&#?\w+;", "", text)

    return text


@pytest.mark.parametrize(
    "module", sorted(path.name for path in (ROOT / "moslut").glob("*.py")),
)
def test_no_message_joins_its_clauses_with_a_semicolon(module):
    # The messages, warnings, assumptions and notes that moslut shows
    # join their clauses with commas or full stops, as the docs do, so a
    # "; " in a string literal is only allowed where it is code.
    tree = ast.parse((ROOT / "moslut" / module).read_text(encoding="utf-8"))
    docstrings = _docstrings(tree)

    joined = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and "; " in _prose(module, node.value)
    ]

    assert joined == []


def _in_the_locale_encoding(call):
    """
    Whether a call reads or writes text without naming the encoding, as
    read_text(), write_text(), open() in text mode and a subprocess run
    with text=True do.
    """

    keywords = {keyword.arg: keyword.value for keyword in call.keywords}
    name = getattr(call.func, "attr", getattr(call.func, "id", None))

    if "encoding" in keywords:
        return False

    if name in ("read_text", "write_text"):
        return True

    if name == "open" and isinstance(call.func, ast.Name):
        mode = call.args[1] if len(call.args) > 1 else keywords.get("mode")

        return not (
            isinstance(mode, ast.Constant)
            and isinstance(mode.value, str)
            and "b" in mode.value
        )

    # The open() of a Path takes its mode first, while the open() of a
    # zip archive takes the name of an entry and that of the web browser
    # a URL, so a call is only taken to open text when it is given a
    # mode, and one without "b".
    if name == "open":
        mode = call.args[0] if call.args else keywords.get("mode")

        return (
            isinstance(mode, ast.Constant)
            and isinstance(mode.value, str)
            and set(mode.value) <= set("rwxat+")
        )

    return "text" in keywords or "universal_newlines" in keywords


@pytest.mark.parametrize(
    "source, flagged",
    [
        ("open(path)", True),
        ("open(path, 'w')", True),
        ("open(path, 'rb')", False),
        ("open(path, 'w', encoding='utf-8')", False),
        ("Path(path).open('w')", True),
        ("path.open(mode='r')", True),
        ("path.open('rb')", False),
        ("path.open(mode='wb')", False),
        ("path.open('w', encoding='utf-8')", False),
        ("archive.open(entry)", False),
        ("archive.open('README.txt')", False),
        ("webbrowser.open(url)", False),
        ("path.read_text()", True),
        ("path.write_text(text, encoding='utf-8')", False),
        ("subprocess.run(command, text=True)", True),
    ],
)
def test_the_check_of_the_encoding_finds_text_opened_without_one(
    source, flagged,
):
    call = ast.parse(source, mode="eval").body

    assert _in_the_locale_encoding(call) == flagged


@pytest.mark.parametrize(
    "module", sorted(path.name for path in (ROOT / "moslut").glob("*.py")),
)
def test_text_files_are_read_and_written_as_utf_8(module):
    # Without an encoding Python takes the locale's, which is cp1252 on
    # most Windows machines, so the logs, manifests and decks that moslut
    # reads and writes there would not be the UTF-8 they are everywhere
    # else, and a byte that cp1252 has no character for would stop it.
    tree = ast.parse((ROOT / "moslut" / module).read_text(encoding="utf-8"))

    lines = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _in_the_locale_encoding(node)
    ]

    assert lines == []


# A line of "What it offers", as moslut check prints it.
_OFFER = re.compile(r"^  (yes|no)\s+(.+?)(?::\s(.*))?$")

DOCS = ["README.md", "docs/table-format.md", "docs/importing.md"]


@pytest.mark.parametrize("doc", DOCS)
def test_the_check_output_the_docs_quote_names_what_check_prints(
    doc, extended_nfet_path, minimal_nfet_path,
):
    from moslut import database

    # The features are the same whatever a table carries, and only
    # whether each is there and the detail change.
    features = {
        feature
        for path in (extended_nfet_path, minimal_nfet_path)
        for feature, _, _ in database.check(path).offers
    }

    quoted = [
        match.group(2)
        for line in (ROOT / doc).read_text(encoding="utf-8").splitlines()
        if (match := _OFFER.match(line))
    ]

    assert quoted
    assert [feature for feature in quoted if feature not in features] == []


@pytest.mark.parametrize(
    "path", sorted((ROOT / "examples").glob("*.py")), ids=lambda path: path.name,
)
def test_the_examples_take_the_pelgrom_constants_from_the_tables(path):
    # The tables the examples read record them, and a constant given to
    # DesignKit wins over the table's, so an example that passed the
    # GF180MCU ones would carry them over to another PDK's tables.
    tree = ast.parse(path.read_text(encoding="utf-8"))

    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", getattr(node.func, "attr", None))
            == "DesignKit"
        ):
            continue

        given = {keyword.arg for keyword in node.keywords}

        assert None not in given, "a DesignKit(**...) hides what it gives"
        assert not given & {
            "avt_n", "avt_p", "abeta_n", "abeta_p",
            "mismatch_dl", "mismatch_dw",
        }


def _anchors(text):
    """The anchors GitHub gives the headings of a Markdown page."""

    anchors = set()
    seen = {}
    fenced = False

    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced

        if fenced or not line.startswith("#"):
            continue

        title = line.lstrip("#").strip()
        title = re.sub(r"<[^>]+>", "", title)
        slug = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")

        count = seen.get(slug, 0)
        seen[slug] = count + 1
        anchors.add(slug if count == 0 else f"{slug}-{count}")

    return anchors


@pytest.mark.parametrize(
    "doc",
    [
        "README.md", "DESIGN.md", "docs/table-format.md",
        "docs/importing.md", "docs/user-guide.md", "environment/README.md",
    ],
)
def test_the_links_within_a_page_reach_a_heading(doc):
    # A heading reworded changes its anchor, and the contents and the
    # links that point at it have to follow.
    text = (ROOT / doc).read_text(encoding="utf-8")
    anchors = _anchors(text)

    links = re.findall(r"\]\(#([^)]+)\)", text)

    assert links
    assert [link for link in links if link not in anchors] == []


PAGES = sorted(
    str(path.relative_to(ROOT))
    for path in [
        ROOT / "README.md", ROOT / "DESIGN.md", ROOT / "CHANGELOG.md",
        ROOT / "environment" / "README.md", *(ROOT / "docs").glob("*.md"),
    ]
)


@pytest.mark.parametrize("doc", PAGES)
def test_the_links_to_other_files_reach_them(doc):
    # The user guide links to sections of DESIGN.md and to its
    # screenshots, and the other pages to each other, so a file that
    # is moved or a heading that is reworded in one page has to be
    # followed in the pages that point at it. A link in a code block is
    # an example, not a link.
    page = ROOT / doc
    prose = []
    fenced = False

    for line in page.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced:
            prose.append(line)

    broken = []

    for target in re.findall(r"\]\(([^)\s]+)\)", "\n".join(prose)):
        if target.startswith(("#", "http://", "https://", "mailto:")):
            continue

        path, _, anchor = target.partition("#")
        linked = page.parent / path

        if not linked.exists():
            broken.append(target)
        elif anchor and linked.suffix == ".md":
            if anchor not in _anchors(linked.read_text(encoding="utf-8")):
                broken.append(target)

    assert broken == []


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize("name", ["data", "raw"])
def test_a_link_to_the_tables_is_ignored_as_a_folder_is(tmp_path, name):
    # A pattern that ends in a slash matches only a folder, so a link
    # named data, which a worktree may well have to the tables, showed
    # as untracked and git add -A took it. We try the .gitignore in a
    # repository of its own, as the checkout's own exclude file may
    # ignore the link already.
    if not (ROOT / ".gitignore").is_file():
        pytest.skip("needs the checkout's .gitignore")

    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "-q", str(repository)], check=True)
    shutil.copy(ROOT / ".gitignore", repository / ".gitignore")
    (tmp_path / "tables").mkdir()

    try:
        (repository / name).symlink_to(
            tmp_path / "tables", target_is_directory=True
        )
    except OSError:
        pytest.skip("can't make a link here")

    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=repository, capture_output=True, text=True, check=True,
    )

    assert status.stdout.splitlines() == ["?? .gitignore"]
