"""One glossary item for the whole lesson.

The episode review sees one episode at a time, so it asks for the same
definition again and again, sometimes for a word the glossary already has.
Reports and the review record show one list instead.
"""

from __future__ import annotations

import re
from pathlib import Path

from checker.report import Finding

PREFIX = "Words to consider: "
_OPEN, _CLOSE = "'\u2018\"\u201c", "'\u2019\"\u201d"
_QUOTED_RE = re.compile(
    rf"(?:term|entry for|definition for|define)\s+[{_OPEN}]([^{_CLOSE}]{{2,60}})[{_CLOSE}]", re.I
)


def terms_in(finding: Finding) -> list[str]:
    """The words a glossary finding asks for."""
    if finding.message.startswith(PREFIX):
        return [t.strip() for t in finding.message[len(PREFIX) :].rstrip(".").split(", ") if t.strip()]
    # older saved results name the word only in prose
    return list(dict.fromkeys(_QUOTED_RE.findall(f"{finding.message} {finding.hint or ''}")))


def defined_terms(lesson_dir: Path | None) -> set[str]:
    """Casefolded words that `learners/reference.md` already defines."""
    path = lesson_dir / "learners" / "reference.md" if lesson_dir else None
    if not path or not path.is_file():
        return set()
    lines = path.read_text(errors="replace").splitlines()
    out: set[str] = set()
    for term, definition in zip(lines, lines[1:]):
        body = definition[1:].strip() if definition.startswith(":") and not definition.startswith(":::") else ""
        if term.strip() and body and body.upper().rstrip(".") not in ("TBD", "TODO"):
            name = term.strip().strip("*").casefold()
            out.add(name)
            out.add(re.sub(r"\s*\(.*?\)", "", name))
    return out


def merge_glossary(findings: list[Finding], lesson_dir: Path | None = None) -> list[Finding]:
    """`findings` with every AI glossary point folded into one lesson-wide item."""
    ai = [f for f in findings if f.code == "AI206"]
    if not ai:
        return findings
    known = defined_terms(lesson_dir)
    words: dict[str, str] = {}
    unnamed = []
    for f in ai:
        if f.stale:
            continue
        found = terms_in(f)
        if not found:
            unnamed.append(f)
        for word in found:
            if word.casefold() not in known:
                words.setdefault(word.casefold(), word)
    rest = [f for f in findings if f.code != "AI206"] + unnamed
    if words:
        rest.append(Finding(
            "warning", "ai", PREFIX + ", ".join(words.values()) + ".", location="learners/reference.md",
            hint="Define the ones your learners may not know, or ignore the rest.", line=1,
            code="AI206", source="ai", scope="whole lesson",
        ))
    return rest
