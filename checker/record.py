"""A running review record: `wbcheck report --record REVIEW.md`.

One markdown file an author can commit, paste into an issue, or hand to the next
person. Each run updates it: what is open, what has been dealt with, and one
history line. Ticks and indented notes that people add are kept.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from checker.ai_review import locate_quote
from checker.author_report import _first_sentence
from checker.glossary import merge_glossary
from checker.report import Finding

_ITEM_RE = re.compile(r"^- \[( |x)\] (.*?) <!-- id:(\w+) -->$")


def _parse(text: str) -> tuple[dict[str, dict], list[str]]:
    items: dict[str, dict] = {}
    history: list[str] = []
    current, in_history = None, False
    for line in text.splitlines():
        if line.startswith("## "):
            current, in_history = None, line == "## History"
        elif match := _ITEM_RE.match(line):
            current = items[match[3]] = {"done": match[1] == "x", "text": match[2], "extra": []}
        elif current is not None and line.startswith("  "):
            current["extra"].append(line)
        elif in_history and line.startswith("- "):
            history.append(line)
    return items, history


def _still_there(item: dict, lesson_dir: Path | None) -> bool:
    """AI wording varies between runs, so an AI item that was not repeated
    stays open while the text it quoted is still in the file."""
    quote = next((x.strip()[2:] for x in item["extra"] if x.strip().startswith("> ")), None)
    file = re.search(r"\(([^():]+):\d+\)", item["text"])
    if not (quote and file and lesson_dir and "AI suggestion" in item["text"]):
        return False
    path = lesson_dir / file[1]
    return path.is_file() and locate_quote(quote, path.read_text(errors="replace")) is not None


def update_record(
    path: Path, findings: list[Finding], title: str, stamp: str, lesson_dir: Path | None = None
) -> str:
    """Merge `findings` into the record at `path`, write it, return a summary."""
    old, history = _parse(path.read_text()) if path.is_file() else ({}, [])
    now: dict[str, dict] = {}
    # whole-lesson points first, so they win when two point at the same text
    findings = merge_glossary(findings, lesson_dir)
    order = sorted(findings, key=lambda f: (f.source == "ai", not (f.code or "") >= "AI209", f.location or ""))
    for f in order:
        if f.severity == "info" or f.stale:
            continue
        kind = "AI suggestion" if f.source == "ai" else "Check"
        quote = " ".join((f.quote or "").split())
        # AI items are identified by the text they point at, not by their wording
        ident = f.id
        if f.source == "ai" and quote:
            key = f"{f.location}|{quote.lstrip('-* ').casefold()}"
            ident = hashlib.sha1(key.encode()).hexdigest()[:12]
        if ident in now:
            continue
        now[ident] = {
            "done": False,
            "text": f"{kind}: {f.message if f.code == 'AI206' else _first_sentence(f.message)} "
            f"({f.location}:{f.line or 1})",
            "extra": [f"  > {quote}"] if quote else [],
        }

    new = [i for i in now if i not in old]
    open_items, done_items = {}, {}
    for ident, item in old.items():
        if item["done"]:
            done_items[ident] = item
        elif ident in now or _still_there(item, lesson_dir):
            # newest wording and line, plus whatever people wrote underneath
            fresh = now.get(ident, item)
            notes = [x for x in item["extra"] if not x.strip().startswith("> ")]
            quotes = [x for x in fresh["extra"] if x.strip().startswith("> ")]
            open_items[ident] = {**fresh, "extra": quotes + notes}
        else:
            done_items[ident] = {**item, "done": True}
    open_items.update({i: now[i] for i in new})
    closed = sum(1 for i in done_items if not old[i]["done"])
    history.append(f"- {stamp}: {len(new)} new, {closed} closed, {len(open_items)} open")

    def block(items: dict[str, dict]) -> list[str]:
        out = []
        for ident, item in items.items():
            out.append(f"- [{'x' if item['done'] else ' '}] {item['text']} <!-- id:{ident} -->")
            out += item["extra"]
        return out or ["Nothing here."]

    out = [
        f"# Review record: {title}",
        "",
        f"Last updated {stamp}. {len(open_items)} open, {len(done_items)} closed.",
        "",
        "Tick a box when you have dealt with an item or decided to leave it. Add a note on an "
        "indented line underneath. Both are kept when this file is updated.",
        "",
        "## Open", "", *block(open_items), "",
        "## Closed", "", *block(done_items), "",
        "## History", "", *history, "",
    ]
    path.write_text("\n".join(out))
    return history[-1][2:]
