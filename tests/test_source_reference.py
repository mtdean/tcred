"""Source documentation guard: every registered source carries the metadata and docstring the
generated reference (docs/source_reference.md) is built from."""
from __future__ import annotations

from corpcredit import source_reference
from corpcredit.registry import all_sources


def test_every_source_is_documented():
    missing = []
    for s in all_sources():
        doc, _urls = source_reference.module_info(s)
        if len(doc.strip().splitlines()) < 3:
            missing.append(f"{s.name}: module docstring under 3 lines")
        for attr in ("title", "segment", "url", "cadence", "granularity", "history"):
            if not getattr(s, attr):
                missing.append(f"{s.name}: empty {attr}")
        if not s.tables:
            missing.append(f"{s.name}: no tables")
    assert not missing, "\n".join(missing)


def test_reference_builds_with_a_card_per_source(tmp_path):
    out = source_reference.build(tmp_path / "ref.md")
    text = out.read_text()
    for s in all_sources():
        assert f"## {s.name.replace('_', '-')}" in text
    assert "## At a glance" in text


def test_daily_list_and_run_log_parsing(tmp_path):
    sh = tmp_path / "update.sh"
    sh.write_text('DAILY=(etf_holdings fred warn)\n')
    assert source_reference.daily_sources(sh) == {"etf_holdings", "fred", "warn"}
    runs = tmp_path / "runs.jsonl"
    runs.write_text('{"ts": "2026-01-01", "source": "fred", "status": "updated"}\n'
                    '{"ts": "2026-01-02", "source": "fred", "status": "error"}\n')
    r = source_reference.last_runs(runs)["fred"]
    assert r["last"]["status"] == "error" and r["last_ok"]["ts"] == "2026-01-01"
