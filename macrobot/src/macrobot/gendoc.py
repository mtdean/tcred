"""Write generated docs without daily churn.

The daily jobs regenerate several docs/*.md files whose title carries
"(generated YYYY-MM-DD ...". Rewriting them when only that stamp moved leaves a diff in git every
morning with nothing new in it. `write_doc` skips the write in that case, so a doc changes (and
its date moves) only when its content does.
"""
from __future__ import annotations

import re
from pathlib import Path

_STAMP = re.compile(
    r"generated \d{4}-\d{2}-\d{2}"
    r"(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
)


def _strip_stamp(text: str) -> str:
    return _STAMP.sub("generated <date>", text)


def write_doc(path: Path, text: str) -> bool:
    """Write `text` to `path` unless only the generated-date stamp differs. True if written."""
    path = Path(path)
    if path.exists() and _strip_stamp(path.read_text()) == _strip_stamp(text):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True
