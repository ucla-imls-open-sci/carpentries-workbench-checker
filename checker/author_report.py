"""A short report for lesson authors: `wbcheck report --for authors`.

The full report is for people who know the Workbench. This one is for someone
writing their first lesson. It orders work by episode, says where each item is
in words (episode, section, the text itself), keeps automated checks apart
from AI opinions, and limits how many AI points it shows. The markdown also
reads well pasted into a GitHub issue.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from checker.report import Finding

AI_PER_FILE = 3
# Real, but they do not stop anyone from teaching the lesson.
HOUSEKEEPING = {"WB006", "WB115", "WB402", "WB404"}

# code -> (what to do, why it matters to learners)
PLAIN_RULES = {
    "WB112": ("Replace the placeholder text", "Learners would see an unfinished page."),
    "WB113": ("Write this page", "It still holds the starting template, so readers learn nothing from it."),
    "WB114": ("Fill in the missing glossary definitions", "Learners look up unfamiliar words here."),
    "WB115": ("Delete the note the checker left in the file", "It is a reminder for authors, not lesson text."),
    "WB006": (
        "Update the lesson's stage in `config.yaml` when it is ready",
        "It tells readers how finished the lesson is.",
    ),
    "WB402": ("Consider trimming the objectives to four or fewer", "A long list is hard to teach in one episode."),
    "WB404": ("Consider writing out contractions", "Plain forms are easier to read and translate."),
}

# AI rule code -> plain heading. Order is the order of importance.
AI_TOPICS = {
    "AI209": "The story does not hold together",
    "AI211": "Learners never practise this",
    "AI210": "This comes before it is taught",
    "AI212": "Two parts disagree or repeat",
    "AI208": "Check that this is correct",
    "AI201": "A learning goal may be hard to check",
    "AI202": "An exercise may not test what was taught",
    "AI203": "This may not suit the intended learners",
    "AI204": "This may be too much at once",
    "AI205": "The wording may put some readers off",
    "AI206": "Some words may need a definition",
}

_HEADING_RE = re.compile(r"^(#{2,4})\s+(.*\S)")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_TERM_RE = re.compile(r"term ['‘\"“]([^'’\"”]+)['’\"”]", re.IGNORECASE)


def _read_lines(lesson_dir: Path | None, location: str) -> list[str]:
    if lesson_dir is None:
        return []
    path = lesson_dir / location
    if not path.is_file():
        return []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def _episode_order(lesson_dir: Path | None) -> list[str]:
    if lesson_dir is None or not (lesson_dir / "config.yaml").is_file():
        return []
    try:
        config = yaml.safe_load((lesson_dir / "config.yaml").read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return []
    return [f"episodes/{name}" for name in config.get("episodes") or [] if isinstance(name, str)]


def _file_label(location: str, lines: list[str], order: list[str]) -> str:
    title = None
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            if line.startswith("title:"):
                title = line.split(":", 1)[1].strip().strip("\"'")
    if location in order:
        return f"Episode {order.index(location) + 1}: {title or Path(location).stem} (`{location}`)"
    return f"{title} (`{location}`)" if title else f"`{location}`"


def _section(lines: list[str], line: int | None) -> str | None:
    """Heading above `line`, ignoring headings inside code fences."""
    found, fenced = None, False
    for text in lines[: line or 0]:
        if _FENCE_RE.match(text):
            fenced = not fenced
        elif not fenced and (match := _HEADING_RE.match(text)):
            found = match.group(2)
    return found


def _first_sentence(text: str, limit: int = 220) -> str:
    parts = re.split(r"(?<=[.?!])\s+(?=[A-Z])", " ".join(text.split()))
    sentence = parts[0]
    if len(sentence) < 45 and len(parts) > 1:  # "This is misleading." says nothing alone
        sentence = f"{sentence} {parts[1]}"
    sentence = sentence.replace(" — ", ", ").replace("—", ", ")
    return sentence if len(sentence) <= limit else sentence[:limit].rsplit(" ", 1)[0] + " ..."


def _where(f: Finding, lines: list[str], edit_base: str | None) -> str:
    parts = []
    if section := _section(lines, f.line):
        parts.append(f'under "{section}"')
    if f.line:
        label = f"line {f.line}"
        if edit_base:
            label = f"[{label}]({edit_base}/{f.location}?plain=1#L{f.line})"
        parts.append(label)
    elif edit_base and f.location:
        parts.append(f"[open the file]({edit_base}/{f.location})")
    return ", ".join(parts)


def _snippet(f: Finding, lines: list[str]) -> str | None:
    text = f.quote
    if not text and f.line and 0 < f.line <= len(lines):
        text = lines[f.line - 1]
    text = " ".join((text or "").split())
    if not text or text.startswith(("---", ":::", "<!--")):
        return None
    return text if len(text) <= 140 else text[:140].rsplit(" ", 1)[0] + " ..."


def _item(title: str, where: str, snippet: str | None, why: str | None) -> list[str]:
    out = [f"- [ ] **{title}**" + (f" ({where})" if where else "")]
    if snippet:
        out += ["", f"  > {snippet}"]
    if why:
        out += ["", f"  {why}"]
    out.append("")
    return out


def _merge_ai(items: list[Finding]) -> list[tuple[Finding, str]]:
    """One entry per (rule, line); all missing-definition points become one."""
    ranked = list(AI_TOPICS)
    items = sorted(items, key=lambda f: (ranked.index(f.code) if f.code in ranked else len(ranked), f.line or 0))
    merged: list[tuple[Finding, str]] = []
    seen: set[tuple] = set()
    terms: list[str] = []
    for f in items:
        if f.code == "AI206":
            if match := _TERM_RE.search(f.message):
                if match.group(1) not in terms:
                    terms.append(match.group(1))
        # several rules on the same line are one job for the author
        key = ("AI206",) if f.code == "AI206" else ("line", f.line)
        if key not in seen:
            seen.add(key)
            merged.append((f, _first_sentence(f.message)))
    if terms:
        merged = [
            (f, "Words to consider: " + ", ".join(terms) + ".") if f.code == "AI206" else (f, why)
            for f, why in merged
        ]
    return merged


def render_for_authors(
    findings: list[Finding],
    lesson_title: str,
    lesson_dir: Path | None = None,
    edit_base: str | None = None,
    not_reviewed: list[str] | None = None,
    checked: str | None = None,
) -> str:
    """The to-do list as markdown. `edit_base` is a GitHub blob URL on a branch."""
    order = _episode_order(lesson_dir)
    by_file: dict[str, list[Finding]] = {}
    for f in findings:
        by_file.setdefault(f.location or "the lesson", []).append(f)
    files = sorted(by_file, key=lambda loc: (order.index(loc) if loc in order else len(order), loc))
    cache = {loc: _read_lines(lesson_dir, loc) for loc in files}

    fix, optional, consider = [], [], []
    hidden = 0
    for loc in files:
        lines, label = cache[loc], _file_label(loc, cache[loc], order)
        rules = sorted((f for f in by_file[loc] if f.source != "ai"), key=Finding.sort_key)
        for bucket, later in ((fix, False), (optional, True)):
            block = []
            for f in rules:
                if (f.severity == "info" or f.code in HOUSEKEEPING) != later:
                    continue
                title, why = PLAIN_RULES.get(f.code, (_first_sentence(f.message), f.hint))
                block += _item(title, _where(f, lines, edit_base), _snippet(f, lines), why)
            if block:
                bucket += [f"### {label}", ""] + block
        ai = _merge_ai([f for f in by_file[loc] if f.source == "ai"])
        if ai:
            consider += [f"### {label}", ""]
            for f, why in ai[:AI_PER_FILE]:
                topic = AI_TOPICS.get(f.code, "Something to look at")
                label_text = topic + (" (the text changed since the AI read it)" if f.stale else "")
                consider += _item(why.rstrip("."), _where(f, lines, edit_base), _snippet(f, lines), f"{label_text}.")
            hidden += max(0, len(ai) - AI_PER_FILE)

    out = [
        f"**{lesson_title}**",
        "",
        "This is your to-do list for the lesson. Start at the top. You do not need to know the Carpentries tools.",
        "",
        "To change something, open its line link, click the pencil icon on GitHub, edit, and choose "
        "to create a pull request. A comment with your suggested text is fine too.",
        "",
        "A few words: an *episode* is one section of the lesson, like a chapter. An *objective* is "
        "what a learner can do afterwards. A *challenge* is an exercise.",
        "",
        *([f"Checked {checked}.", ""] if checked else []),
        *(
            ["**The AI review did not finish for: " + ", ".join(not_reviewed) + ".** "
             "Nothing about the AI points there means they passed.", ""]
            if not_reviewed
            else []
        ),
        "## Fix these",
        "",
        "Automated checks found these.",
        "",
    ]
    out += fix or ["Nothing to fix.", ""]
    if consider:
        out += [
            "## Talk about these",
            "",
            "An AI reviewer suggested these. Some may be wrong. It is fine to leave the text as it is.",
            "",
        ]
        out += consider
        if hidden:
            out += [f"{hidden} lower-priority AI suggestions are only in the full report.", ""]
    if optional:
        out += ["## Later", ""] + optional
    return "\n".join(out).rstrip() + "\n"
