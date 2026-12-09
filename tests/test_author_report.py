from checker.author_report import AI_PER_FILE, render_for_authors
from checker.report import Finding


def _lesson(tmp_path):
    (tmp_path / "episodes").mkdir()
    (tmp_path / "config.yaml").write_text("episodes:\n- one.md\n")
    (tmp_path / "episodes" / "one.md").write_text(
        "---\ntitle: 'First Steps'\n---\n\n## Real section\n\n```\n## not a heading\n```\n\n| TODO | TODO |\n"
    )
    return tmp_path


def _ai(code, line, message):
    return Finding("warning", "ai", message, location="episodes/one.md", line=line, code=code, source="ai")


def test_item_names_episode_section_text_and_link(tmp_path):
    finding = Finding("error", "placeholder", "x", location="episodes/one.md", line=11, code="WB112")
    out = render_for_authors([finding], "Demo", _lesson(tmp_path), "https://github.com/o/r/blob/main")
    assert "Episode 1: First Steps" in out
    assert 'under "Real section"' in out
    assert "> | TODO | TODO |" in out
    assert "blob/main/episodes/one.md?plain=1#L11" in out
    assert "WB112" not in out


def test_ai_points_are_merged_capped_and_labelled(tmp_path):
    findings = [_ai("AI206", n, "The term 'patent' is used without a definition.") for n in (5, 6)]
    findings += [_ai("AI204", n, "Too much here.") for n in range(1, 7)]
    out = render_for_authors(findings, "Demo", _lesson(tmp_path))
    assert "## Talk about these" in out
    assert out.count("- [ ]") == AI_PER_FILE + 1  # the glossary item has its own place
    assert out.count("Words to consider: patent") == 1
    assert "lower-priority AI suggestions" in out
    assert "Nothing to fix." in out


def test_works_without_lesson_files():
    out = render_for_authors([_ai("AI206", 3, "The term 'IP' is unexplained.")], "Demo")
    assert "**Words to consider: IP**" in out


def test_a_bare_verdict_keeps_the_next_sentence():
    out = render_for_authors([_ai("AI208", 3, "This is misleading. Compilers link libraries.")], "Demo")
    assert "**This is misleading. Compilers link libraries**" in out


def test_unfinished_review_and_housekeeping_are_shown_honestly(tmp_path):
    note = Finding("warning", "x", "x", location="episodes/one.md", line=11, code="WB115")
    out = render_for_authors([note], "Demo", _lesson(tmp_path), not_reviewed=["two.md"])
    assert "did not finish for: two.md" in out
    assert out.index("Nothing to fix.") < out.index("## Later")
