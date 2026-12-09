from checker.glossary import merge_glossary
from checker.report import Finding


def _ask(message, location):
    return Finding("warning", "ai", message, location=location, line=1, code="AI206", source="ai")


def test_one_item_without_repeats_or_defined_words(tmp_path):
    (tmp_path / "learners").mkdir()
    (tmp_path / "learners" / "reference.md").write_text("Copyleft\n:   Share alike.\n\nPatent\n:   TBD\n")
    findings = [
        _ask("Words to consider: patent, copyleft.", "episodes/a.md"),
        _ask("The term 'Patent' is used without being defined.", "episodes/b.md"),
    ]
    [item] = merge_glossary(findings, tmp_path)
    assert item.message == "Words to consider: patent."


def test_nothing_left_means_no_item(tmp_path):
    (tmp_path / "learners").mkdir()
    (tmp_path / "learners" / "reference.md").write_text("DOI (Digital Object Identifier)\n:   An id.\n")
    assert merge_glossary([_ask("Words to consider: DOI.", "episodes/a.md")], tmp_path) == []
