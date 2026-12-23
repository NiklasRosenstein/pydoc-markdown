import html
import re
import typing as t

#: Matches fenced code blocks (backtick or tilde fences) and inline code spans (any number of backticks).
_MARKDOWN_CODE_RE = re.compile(
    r"^[ \t]*(?P<fence>(?P<marker>[`~])(?P=marker){2,})(?!(?P=marker))[^\n]*\n"
    r"[\s\S]*?^[ \t]*(?P=fence)(?P=marker)*[ \t]*$"
    r"|(?<!`)(?P<ticks>`+)(?!`)[\s\S]*?(?<!`)(?P=ticks)(?!`)",
    re.MULTILINE,
)

#: Matches a curly brace that is not already escaped with a backslash.
_UNESCAPED_CURLY_BRACE_RE = re.compile(r"(?<!\\)([{}])")


def _escape_prose(string: str, escape: t.Callable[[str], str]) -> str:
    parts = []
    position = 0
    for match in _MARKDOWN_CODE_RE.finditer(string):
        parts.append(escape(string[position : match.start()]))
        parts.append(match.group())
        position = match.end()
    parts.append(escape(string[position:]))
    return "".join(parts)


def escape_except_blockquotes(string: str) -> str:
    """HTML-escape prose while preserving fenced code blocks and inline code spans."""

    return _escape_prose(string, html.escape)


def escape_curly_brackets(string: str) -> str:
    """
    Escape `{` and `}` with a backslash, except inside fenced code blocks and inline code, and except where they are
    already escaped. MDX (v2 and later) otherwise parses them as JavaScript expressions.
    """

    return _escape_prose(string, lambda text: _UNESCAPED_CURLY_BRACE_RE.sub(r"\\\1", text))
