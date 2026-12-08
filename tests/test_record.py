from checker.record import update_record
from checker.report import Finding


def _check(message, line=3):
    return Finding("warning", "x", message, location="episodes/one.md", line=line, code="WB113")


def test_record_keeps_ticks_and_notes_and_counts_runs(tmp_path):
    path = tmp_path / "REVIEW.md"
    update_record(path, [_check("first"), _check("second")], "Demo", "run 1")
    text = path.read_text().replace("- [ ] Check: first", "- [x] Check: first")
    path.write_text(text.replace("## Closed", "  Karla will do this\n\n## Closed"))

    summary = update_record(path, [_check("first"), _check("third")], "Demo", "run 2")

    out = path.read_text()
    assert summary == "run 2: 1 new, 1 closed, 1 open"
    assert "- [x] Check: first" in out  # a person closed it, so it stays closed
    assert "Karla will do this" in out
    assert "- run 1: 2 new, 0 closed, 2 open" in out


def test_unrepeated_ai_item_stays_open_while_its_text_is_there(tmp_path):
    (tmp_path / "episodes").mkdir()
    (tmp_path / "episodes" / "one.md").write_text("a sentence that is quoted here\n")
    finding = Finding("warning", "ai", "odd", location="episodes/one.md", line=1, code="AI204",
                      quote="a sentence that is quoted here", source="ai")
    path = tmp_path / "REVIEW.md"
    update_record(path, [finding], "Demo", "run 1", tmp_path)
    assert update_record(path, [], "Demo", "run 2", tmp_path).endswith("0 closed, 1 open")
    (tmp_path / "episodes" / "one.md").write_text("rewritten\n")
    assert update_record(path, [], "Demo", "run 3", tmp_path).endswith("1 closed, 0 open")
