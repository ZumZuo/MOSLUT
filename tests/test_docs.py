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
