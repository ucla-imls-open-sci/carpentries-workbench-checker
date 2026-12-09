"""The objectives check: the model quotes, code decides."""

from checker.lesson_review import LessonReview, Objective, _derived, _finder, _trace, div_stack, objective_gap

EPISODE = """\
## Finding a license

After this episode, learners can find the license of a dependency.

::: challenge

### Check the table

Open the table below and read the license column.

| Package | License |
|---|---|
| requests | Apache-2.0 |

:::
"""


def _lesson(tmp_path):
    (tmp_path / "episodes").mkdir()
    (tmp_path / "episodes" / "01-a.md").write_text(EPISODE)
    return _finder(tmp_path, ["episodes/01-a.md"])


def _obj(**kw):
    base = dict(
        where="episodes/01-a.md", objective="learners can find the license of a dependency",
        learner_must="find a dependency's license", exercise="Check the table",
        task_quote="Open the table below and read the license column.", handed_quote="",
    )
    return Objective(**{**base, **kw})


def test_practised_objective_has_no_gap(tmp_path):
    assert objective_gap(_obj(), *_lesson(tmp_path)) is None


def test_exercise_that_hands_over_the_answer_is_a_gap(tmp_path):
    gap = objective_gap(_obj(handed_quote="| requests | Apache-2.0 |"), *_lesson(tmp_path))
    assert gap and "already gives learners" in gap and "Apache-2.0" in gap


def test_invented_handed_quote_counts_for_nothing(tmp_path):
    assert objective_gap(_obj(handed_quote="The answer is MIT."), *_lesson(tmp_path)) is None


def test_no_exercise_is_a_gap(tmp_path):
    gap = objective_gap(_obj(exercise="none", task_quote=""), *_lesson(tmp_path))
    assert gap and gap.startswith("No exercise makes learners do this")


def test_invented_task_quote_is_a_gap(tmp_path):
    assert objective_gap(_obj(task_quote="Go and look it up on PyPI."), *_lesson(tmp_path))


def test_gap_becomes_practice_finding_and_trace_counts_it(tmp_path):
    found, stack_of = _lesson(tmp_path)
    review = LessonReview(characters=[], objectives=[_obj(handed_quote="| requests | Apache-2.0 |")], findings=[])
    (finding,) = _derived(review, found, stack_of)
    assert finding.kind == "practice" and finding.file == "episodes/01-a.md"
    assert "Objectives not practised: 1 of 1" in _trace(review, found, stack_of)


SOLUTION_EPISODE = """\
## Finding a license

A license is a legal document that grants permissions to other people.

::: challenge

### Find the license

Look up the license of requests.

::: solution

It is Apache-2.0, because requests uses that license.

:::

:::
"""


def test_answer_in_a_solution_block_is_not_handed_over(tmp_path):
    (tmp_path / "episodes").mkdir()
    (tmp_path / "episodes" / "01-a.md").write_text(SOLUTION_EPISODE)
    found, stack_of = _finder(tmp_path, ["episodes/01-a.md"])
    o = _obj(
        task_quote="Look up the license of requests.",
        handed_quote="It is Apache-2.0, because requests uses that license.",
    )
    assert stack_of(o.handed_quote) == ["challenge", "solution"]
    assert objective_gap(o, found, stack_of) is None


def test_teaching_text_outside_the_exercise_is_not_handed_over(tmp_path):
    (tmp_path / "episodes").mkdir()
    (tmp_path / "episodes" / "01-a.md").write_text(SOLUTION_EPISODE)
    found, stack_of = _finder(tmp_path, ["episodes/01-a.md"])
    o = _obj(
        task_quote="Look up the license of requests.",
        handed_quote="A license is a legal document that grants permissions",
    )
    assert objective_gap(o, found, stack_of) is None


def test_div_stack_closes_blocks():
    assert div_stack("::: challenge\n\n:::\n\ntext\n", 5) == []
