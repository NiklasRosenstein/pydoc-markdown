import pytest

from pydoc_markdown.util.misc import escape_curly_brackets, escape_except_blockquotes


def test__escape_except_blockquotes() -> None:
    assert escape_except_blockquotes(
        """
        1 < 2?

        ```
        Yes, 1 < 2.
        ```
        """
    ) == (
        """
        1 &lt; 2?

        ```
        Yes, 1 < 2.
        ```
        """
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("Hello {world}", "Hello \\{world\\}", id="plain-text"),
        pytest.param("Use `{x}` and ``{y} `z` ``", "Use `{x}` and ``{y} `z` ``", id="inline-code"),
        pytest.param("```python\nf'{x}'\n```\n{y}", "```python\nf'{x}'\n```\n\\{y\\}", id="backtick-fence"),
        pytest.param("~~~\n{x}\n~~~\n{y}", "~~~\n{x}\n~~~\n\\{y\\}", id="tilde-fence"),
        pytest.param("Already \\{escaped\\}", "Already \\{escaped\\}", id="already-escaped"),
    ],
)
def test__escape_curly_brackets(text: str, expected: str) -> None:
    assert escape_curly_brackets(text) == expected


def test_escape_html_preserves_tilde_fences_and_long_code_spans() -> None:
    text = '1 < 2\n~~~python\nprint("x < y")\n~~~\nSee ``a < b`` & c.'
    expected = '1 &lt; 2\n~~~python\nprint("x < y")\n~~~\nSee ``a < b`` &amp; c.'
    assert escape_except_blockquotes(text) == expected


@pytest.mark.parametrize("marker", ["`", "~"])
def test_longer_closing_fence(marker: str) -> None:
    block = f"{marker * 3}python\n{{x}} < y\n{marker * 4}"
    assert escape_except_blockquotes(block + "\n<end>") == block + "\n&lt;end&gt;"
    assert escape_curly_brackets(block + "\n{end}") == block + "\n\\{end\\}"


def test_unmatched_backtick_runs_are_prose() -> None:
    assert escape_except_blockquotes("Use ``List<int>` here.") == "Use ``List&lt;int&gt;` here."
