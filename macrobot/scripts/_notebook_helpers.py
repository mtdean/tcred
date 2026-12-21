"""Shared bits for the notebook generators under `scripts/_build_notebook_*.py`.

Keeping the boilerplate here lets each generator stay focused on its model's
narrative + cells.
"""
from __future__ import annotations

from pathlib import Path

import nbformat
from nbclient import NotebookClient
from nbformat import v4

REPO_ROOT = Path(__file__).resolve().parents[1]


def md(text: str) -> dict:
    return v4.new_markdown_cell(text.strip("\n"))


def code(text: str) -> dict:
    return v4.new_code_cell(text.strip("\n"))


def build_and_execute(rel_path: str, cells: list[dict], *, timeout: int = 300) -> Path:
    """Write `cells` to `docs/<rel_path>`, execute, and re-write with outputs.

    `rel_path` is relative to `docs/notebooks/`. Returns the absolute output path.
    """
    out = REPO_ROOT / "docs" / "notebooks" / rel_path
    out.parent.mkdir(parents=True, exist_ok=True)
    nb = v4.new_notebook(cells=cells)
    nb.metadata["kernelspec"] = {
        "name": "python3", "display_name": "Python 3", "language": "python",
    }
    nb.metadata["language_info"] = {"name": "python"}
    nbformat.write(nb, out)
    print(f"Wrote skeleton → {out}")
    NotebookClient(
        nb, timeout=timeout, kernel_name="python3",
        resources={"metadata": {"path": str(REPO_ROOT)}},
    ).execute()
    nbformat.write(nb, out)
    print(f"Executed and saved → {out}")
    return out
