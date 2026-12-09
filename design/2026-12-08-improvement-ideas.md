# Improvement ideas after the 2026-12-08 session

Test lesson: UC-OSPO-Network/oss-license-workshop at 1c7c17b, model qwen3:30b.

## Reference problems to score changes against

From a human-checked external review. Use these until #29 gives a real golden set.

| Problem the review should find | Whole-lesson pass today |
|---|---|
| Valentina's goal changes between episodes 3 and 4 | found |
| Camila never reaches a decision the learner sees | found in some runs |
| Santiago does not finish the release | missed in last run, false "goal changed" |
| Learners never practise finding a dependency's license | missed (0 of 16 objectives flagged) |

## Next, in order

1. Objectives: use the same "model quotes facts, code decides" method as the story check. Ask for what each exercise hands to the learner, and compare it with what the objective says the learner finds or produces.
2. Remove repeats in the whole-lesson pass (the same AI210 point came out three times).
3. Stop reading a lesson learned ("he assumed X") as a changed goal.
4. Run the same pass with a frontier model and gpt-oss:20b, to separate model limits from prompt limits.
5. Rule check: a challenge whose solution is empty or only a comment.
6. Merge glossary points across the whole lesson, not only within an episode.
7. Let an author dismiss a finding with a reason from the record, and keep it dismissed.

## Later

- Watch two or three first-time authors use `--for authors` and the record.
- Decide whether `--whole-lesson` runs as part of a plain `wbcheck review`.
- Mark stale AI findings when an earlier episode or the glossary changes, not only their own file.
- A plain-language pass over model wording before it reaches the author report.
- Check UC risk ratings or policy claims against the cited source (found by hand today).

## Related issues

#27 (lesson-level pass), #29 (golden set), #66 (Ollama context).

## Iteration 1 (2026-12-08): narrow questions

Scored with `scripts/score_lesson_review.py` on oss-license-workshop at 1c7c17b.

| Target | qwen3:30b, 3 runs | gpt-oss:20b, 2 runs |
|---|---|---|
| Valentina's goal changes | 3/3 | 0/2 |
| Camila never decides | 3/3 | 0/2 |
| Santiago never finishes | 0/3 | 0/2 |
| License lookup handed to learners | 3/3 | 0/2 |
| False alarms tracked | 0 | 0 |
| Seconds per run | about 230 | about 325 |

Runs with the same model gave the same findings, so repeat runs say little
about reliability. All tuning used one lesson: the next test is a second lesson
with its own list of confirmed problems (#29). Not yet run on a Claude model.

Santiago's miss may be fair: a quiz solution does answer who decides. The
"learners never add a license" problem shows up under objective practice.
