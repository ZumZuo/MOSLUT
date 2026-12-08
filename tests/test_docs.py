"""
The interface's messages, the examples and the docs against what the
code does and the way they are written.

These read the source and the Markdown files, so they need no tables.
"""

import ast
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
    ["moslut/ui.py", "moslut/synthetic.py", *sorted(
        str(path.relative_to(ROOT)) for path in (ROOT / "examples").glob("*.py")
    )],
)
def test_no_double_hyphen_is_used_as_a_dash(path):
    # The interface's messages and the examples' docstrings join their
    # clauses with commas and full stops, as the docs do.
    dashed = [text for text in _strings(ROOT / path) if " -- " in text]

    assert dashed == []
