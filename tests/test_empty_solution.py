from checker.lesson_check import _empty_solutions


def test_solution_with_only_a_comment_or_heading_is_empty():
    body = ":::: challenge\nQ\n::: solution\n## Answer\n<!--\nlater\n-->\n:::\n::::\n"
    assert _empty_solutions(body) == [3]


def test_solution_with_text_code_or_a_nested_block_is_not_empty():
    text = "::: solution\nBecause.\n:::\n"
    code = "::: solution\n```r\n<!-- x -->\n```\n:::\n"
    nested = "::: solution\n:::: callout\nNote.\n::::\n:::\n"
    assert _empty_solutions(text + code + nested) == []
