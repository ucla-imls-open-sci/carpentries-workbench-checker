from checker.lesson_review import exercise_text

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
