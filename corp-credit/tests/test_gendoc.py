"""write_doc: generated docs are rewritten only when their content changes, not just their date."""
from corpcredit.gendoc import write_doc


def test_new_file_is_written(tmp_path):
    p = tmp_path / "docs" / "x.md"
    assert write_doc(p, "# X (generated 2026-12-20)\nbody\n")
    assert p.read_text().startswith("# X (generated 2026-12-20)")


def test_date_only_change_is_skipped(tmp_path):
    p = tmp_path / "x.md"
    write_doc(p, "# X (generated 2026-12-20 by `tool`)\nbody\n")
    assert not write_doc(p, "# X (generated 2026-12-21 by `tool`)\nbody\n")
    assert "2026-12-20" in p.read_text()  # date stays with the content it describes


def test_timestamps_are_stamps_too(tmp_path):
    p = tmp_path / "x.md"
    write_doc(p, "generated 2026-12-20T07:03:11.5+00:00 · rows 5\n")
    assert not write_doc(p, "generated 2026-12-21 07:04 · rows 5\n")


def test_content_change_is_written_with_new_date(tmp_path):
    p = tmp_path / "x.md"
    write_doc(p, "# X (generated 2026-12-20)\nrows: 5\n")
    assert write_doc(p, "# X (generated 2026-12-21)\nrows: 6\n")
    assert p.read_text() == "# X (generated 2026-12-21)\nrows: 6\n"
