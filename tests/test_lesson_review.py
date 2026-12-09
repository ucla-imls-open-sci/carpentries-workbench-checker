from checker.lesson_review import _asked, exercise_text

EPISODE = """::: objectives
- Create a release.
:::

## Make a release

1. Click Releases.

```bash
pixi init
# a comment, not a heading
```

```output
not typed
```

::: callout
1. Not practice.
:::

:::: challenge
Why tag it?
::: solution
Hidden answer.
:::
::::
"""


def test_practice_is_challenges_and_follow_along_steps():
    objectives, practice = exercise_text(EPISODE)
    assert objectives == "- Create a release."
    assert "Why tag it?" in practice and "1. Click Releases." in practice and "## Make a release" in practice
    assert "pixi init" in practice and "not typed" not in practice
    assert "Hidden answer" not in practice and "Not practice" not in practice


def test_a_quote_that_joins_separate_steps_still_counts():
    steps = "1. Create a tag such as v0.1.0.\n2. Add release notes.\n3. Publish the release."
    assert _asked("Create a tag such as v0.1.0.\nPublish the release.", steps)
    assert not _asked("Create a tag such as v0.1.0.\nSomething never written.", steps)
    assert not _asked("", steps)
