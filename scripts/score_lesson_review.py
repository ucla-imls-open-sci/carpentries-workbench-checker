"""Score the whole-lesson review against problems a person has confirmed.

    python scripts/score_lesson_review.py <oss-license-workshop> --model qwen3:30b --runs 3

The targets are for UC-OSPO-Network/oss-license-workshop at commit 1c7c17b. A
model gives different answers on different runs, so report hits out of N runs,
never one run. Set OLLAMA_HOST to use a remote machine.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from checker.lesson_review import review_lesson  # noqa: E402

# name -> (code, words that must all appear in the finding's message or quote)
SHOULD_FIND = {
    "Valentina's goal changes": ("AI209", ("Valentina", "goal changes")),
    "Camila never decides": ("AI209", ("Camila", "never see")),
    "Santiago never finishes": ("AI209", ("Santiago", "never see")),
    "license lookup handed to learners": ("AI211", ("already gives the answer", "Find the license")),
}
SHOULD_NOT = {
    "false: Santiago goal changes": ("AI209", ("Santiago", "goal changes")),
    "false: Camila goal changes": ("AI209", ("Camila", "goal changes")),
    "false: LGPL/GPL fit never practised": ("AI211", ("Decide whether a dependency",)),
}


def _hit(findings, code, words) -> bool:
    return any(f.code == code and all(w in f"{f.message} {f.quote}" for w in words) for f in findings)


def main() -> int:
    """Run the review N times and print how often each target was hit."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lesson", type=Path)
    parser.add_argument("--backend", default="ollama")
    parser.add_argument("--model")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--show", action="store_true", help="print each run's findings")
    args = parser.parse_args()

    totals = dict.fromkeys([*SHOULD_FIND, *SHOULD_NOT], 0)
    counts, seconds, done = [], [], 0
    for run in range(args.runs):
        start = time.time()
        try:
            _, findings, _ = review_lesson(args.lesson, args.backend, model=args.model)
        except Exception as exc:  # noqa: BLE001
            print(f"run {run + 1} failed: {exc}")
            continue
        done += 1
        seconds.append(time.time() - start)
        counts.append(len(findings))
        for name, (code, words) in {**SHOULD_FIND, **SHOULD_NOT}.items():
            totals[name] += _hit(findings, code, words)
        if args.show:
            for f in findings:
                print(f"  {f.code} {Path(f.location).name}:{f.line} {f.message[:150]}")
    print(f"\n{args.model or args.backend}: {done} of {args.runs} runs completed")
    for name, count in totals.items():
        print(f"  {name:36} {count}/{done}")
    if done:
        print(f"  findings per run {counts}, seconds per run {[round(s) for s in seconds]}")
    return 0 if done else 1


if __name__ == "__main__":
    raise SystemExit(main())
