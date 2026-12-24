# -*- coding: utf8 -*-
# Copyright (c) 2019 Niklas Rosenstein
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to
# deal in the Software without restriction, including without limitation the
# rights to use, copy, modify, merge, publish, distribute, sublicense, and/or
# sell copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
# FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
# IN THE SOFTWARE.

import dataclasses
import io
import re
import tokenize
import typing as t

import docspec

from pydoc_markdown.contrib.processors.sphinx import generate_sections_markdown
from pydoc_markdown.interfaces import Processor, Resolver

_MARKDOWN_FENCE_RE = re.compile(r"^(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
_MarkdownFence = t.Tuple[str, int, int]


def _split_markdown_blockquote_prefix(line: str) -> t.Tuple[str, int]:
    line = line.lstrip()
    depth = 0
    while line.startswith(">"):
        depth += 1
        line = line[1:]
        if line.startswith((" ", "\t")):
            line = line[1:]
        line = line.lstrip()
    return line, depth


def _get_markdown_fence(line: str) -> t.Optional[_MarkdownFence]:
    content, blockquote_depth = _split_markdown_blockquote_prefix(line)
    match = _MARKDOWN_FENCE_RE.match(content)
    if not match:
        return None
    fence = match.group("fence")
    if fence[0] == "`" and "`" in match.group("info"):
        return None
    return fence[0], len(fence), blockquote_depth


def _is_markdown_fence_closer(line: str, fence: _MarkdownFence) -> bool:
    character, minimum_length, blockquote_depth = fence
    stripped, candidate_blockquote_depth = _split_markdown_blockquote_prefix(line)
    stripped = stripped.strip()
    return (
        len(stripped) >= minimum_length
        and all(value == character for value in stripped)
        and candidate_blockquote_depth == blockquote_depth
    )


# Only recognize extended entries in sections with an entry-oriented grammar.
_NAME = r"\*{0,2}[^\W\d]\w*"
_NAMED_ENTRY_RE = re.compile(rf"(?P<names>{_NAME}(?:\s*,\s*{_NAME})*)(?:\s+\((?P<type>.+)\))?")
_TYPE_ENTRY_RE = re.compile(r"[^\W\d]\w*(?:\.\w+)*(?:\[.*\])?")


def _split_entry_header(line: str) -> t.Optional[t.Tuple[str, str]]:
    """Split at the first colon outside brackets, parentheses and strings."""
    if ":" not in line:
        return None
    depth = 0
    try:
        for token in tokenize.generate_tokens(io.StringIO(line).readline):
            if token.type != tokenize.OP:
                continue
            if token.string in ("(", "[", "{"):
                depth += 1
            elif token.string in (")", "]", "}"):
                depth -= 1
            elif token.string == ":" and depth == 0:
                position = token.start[1]
                if position + 1 == len(line) or line[position + 1].isspace():
                    return line[:position].rstrip(), line[position + 1 :].strip()
                return None
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    return None


def _parse_google_entry(keyword: str, line: str) -> t.Optional[t.Tuple[t.List[str], t.Optional[str], str]]:
    if keyword not in ("Arguments", "Attributes", "Methods", "Returns", "Yields", "Raises", "Warns"):
        return None
    split = _split_entry_header(line)
    if split is None:
        return None
    header, description = split
    if keyword in ("Arguments", "Attributes", "Methods"):
        match = _NAMED_ENTRY_RE.fullmatch(header)
        if match:
            return [name.strip() for name in match["names"].split(",")], match["type"], description
    elif _TYPE_ENTRY_RE.fullmatch(header):
        return [header], None, description
    return None


@dataclasses.dataclass
class GoogleProcessor(Processor):
    """
    This class implements the preprocessor for Google and PEP 257 docstrings. It converts
    docstrings formatted in the Google docstyle to Markdown syntax.

    References:

    * https://sphinxcontrib-napoleon.readthedocs.io/en/latest/example_google.html
    * https://www.python.org/dev/peps/pep-0257/

    Example:

    ```
    Attributes:
        module_level_variable1 (int): Module level variables may be documented in
            either the ``Attributes`` section of the module docstring, or in an
            inline docstring immediately following the variable.

            Either form is acceptable, but the two should not be mixed. Choose
            one convention to document module level variables and be consistent
            with it.

    Todo:
        * For module TODOs
        * You have to also use ``sphinx.ext.todo`` extension
    ```

    Renders as:

    Attributes:
        module_level_variable1 (int): Module level variables may be documented in
            either the ``Attributes`` section of the module docstring, or in an
            inline docstring immediately following the variable.

            Either form is acceptable, but the two should not be mixed. Choose
            one convention to document module level variables and be consistent
            with it.

    Todo:
        * For module TODOs
        * You have to also use ``sphinx.ext.todo`` extension

    Relative indentation in section bodies is preserved. In `Example:` and `Examples:` sections, an indented body
    without a fenced code block remains a Markdown literal block, unless it starts with prose followed by a more
    deeply indented block, in which case only the nested block is rendered as a literal block. Structural
    Google-style indentation is removed from fenced code blocks so that their fences render correctly.

    @doc:fmt:google
    """

    _param_res = [
        re.compile(r"^(?P<param>\S+):\s+(?P<desc>.+)$"),
        re.compile(r"^(?P<param>\S+)\s+\((?P<type>[^)]+)\):\s+(?P<desc>.+)$"),
        re.compile(r"^(?P<param>\S+)\s+--\s+(?P<desc>.+)$"),
        re.compile(r"^(?P<param>\S+)\s+\{\[(?P<type>\S+)\]\}\s+--\s+(?P<desc>.+)$"),
        re.compile(r"^(?P<param>\S+)\s+\{(?P<type>\S+)\}\s+--\s+(?P<desc>.+)$"),
    ]

    _keywords_map = {
        "Args:": "Arguments",
        "Arguments:": "Arguments",
        "Attributes:": "Attributes",
        "Example:": "Example",
        "Examples:": "Examples",
        "Keyword Args:": "Arguments",
        "Keyword Arguments:": "Arguments",
        "Methods:": "Methods",
        "Note:": "Notes",
        "Notes:": "Notes",
        "Other Parameters:": "Arguments",
        "Parameters:": "Arguments",
        "Return:": "Returns",
        "Returns:": "Returns",
        "Raises:": "Raises",
        "References:": "References",
        "See Also:": "See Also",
        "Todo:": "Todo",
        "Warning:": "Warnings",
        "Warnings:": "Warnings",
        "Warns:": "Warns",
        "Yield:": "Yields",
        "Yields:": "Yields",
    }

    def check_docstring_format(self, docstring: str) -> bool:
        for section_name in self._keywords_map:
            if section_name in docstring:
                return True
        return False

    def process(self, modules: t.List[docspec.Module], resolver: t.Optional[Resolver]) -> None:
        docspec.visit(modules, self._process)

    @staticmethod
    def _get_indentation(line: str) -> int:
        leading_whitespace = line[: len(line) - len(line.lstrip())]
        return len(leading_whitespace.expandtabs(4))

    @classmethod
    def _remove_indentation(cls, line: str, indentation: int) -> str:
        leading_length = len(line) - len(line.lstrip())
        leading_whitespace = line[:leading_length].expandtabs(4)
        return leading_whitespace[min(len(leading_whitespace), indentation) :] + line[leading_length:]

    @classmethod
    def _has_nested_literal_block(cls, raw_lines: t.List[str], section_indent: int) -> bool:
        """
        Check if a line at *section_indent* is followed, after a blank line, by a more deeply indented line.
        """

        seen_section_line = False
        previous_blank = False
        for raw_line in raw_lines:
            if not raw_line.strip():
                previous_blank = True
                continue
            indent = cls._get_indentation(raw_line)
            if indent <= section_indent:
                seen_section_line = True
            elif seen_section_line and previous_blank:
                return True
            previous_blank = False
        return False

    @classmethod
    def _is_description_continuation(cls, line: str, section_indent: int) -> bool:
        return (
            bool(line.strip())
            and cls._get_indentation(line) > section_indent
            and _get_markdown_fence(line) is None
            and re.match(r"^\s*(?:[-+*]|\d{1,9}[.)]|>)(?:\s|$)", line) is None
        )

    @classmethod
    def _expand_parameter_groups(cls, keyword: str, raw_lines: t.List[str], section_indent: int) -> t.List[str]:
        """Copy a shared description for each name before line-based formatting."""
        if keyword not in ("Arguments", "Attributes", "Methods"):
            return raw_lines

        expanded: t.List[str] = []
        fence: t.Optional[_MarkdownFence] = None
        index = 0
        while index < len(raw_lines):
            raw_line = raw_lines[index]
            line = raw_line.strip()
            if fence is not None:
                if _is_markdown_fence_closer(line, fence):
                    fence = None
            else:
                fence = _get_markdown_fence(line)
                if fence is None and "," in line and cls._get_indentation(raw_line) == section_indent:
                    entry = _parse_google_entry(keyword, line)
                    if entry is not None and len(entry[0]) > 1:
                        names, type_name, description = entry
                        end = index + 1
                        while end < len(raw_lines) and (
                            not raw_lines[end].strip() or cls._get_indentation(raw_lines[end]) > section_indent
                        ):
                            end += 1
                        body = raw_lines[index + 1 : end]
                        # Keep trailing section spacing outside the duplicated descriptions.
                        while body and not body[-1].strip():
                            body = body[:-1]
                        if not description and not cls._is_description_continuation(
                            body[0] if body else "", section_indent
                        ):
                            expanded.append(raw_line)
                            index += 1
                            continue
                        prefix = raw_line[: len(raw_line) - len(raw_line.lstrip())]
                        type_suffix = f" ({type_name})" if type_name is not None else ""
                        for name in names:
                            expanded.append(f"{prefix}{name}{type_suffix}: {description}".rstrip())
                            expanded.extend(body)
                        expanded.extend(raw_lines[index + 1 + len(body) : end])
                        index = end
                        continue
            expanded.append(raw_line)
            index += 1
        return expanded

    def _format_section(self, keyword: str, raw_lines: t.List[str]) -> t.List[str]:
        section_indent = min((self._get_indentation(line) for line in raw_lines if line.strip()), default=0)
        has_codeblock = any(_get_markdown_fence(line) is not None for line in raw_lines)
        is_example = keyword in ("Example", "Examples")

        if is_example and not has_codeblock:
            # Prose at the section indent followed by a more deeply indented block: render the prose as text and
            # the nested block as a literal block, like in any other section.
            if self._has_nested_literal_block(raw_lines, section_indent):
                return [
                    "  " + self._remove_indentation(line, section_indent).rstrip() if line.strip() else "  "
                    for line in raw_lines
                ]
            # Otherwise the indented, unfenced Examples section is a Markdown literal block. Keep its indentation.
            return [line if line else "  " for line in raw_lines]

        raw_lines = self._expand_parameter_groups(keyword, raw_lines, section_indent)
        result: t.List[t.Optional[str]] = []
        markdown_fence: t.Optional[_MarkdownFence] = None
        codeblock_indent = 0
        codeblock_prefix = ""
        after_parameter = False
        continuation_indent: t.Optional[int] = None
        pending_description = False

        for raw_index, raw_line in enumerate(raw_lines):
            line = raw_line.strip()
            normalized_line = self._remove_indentation(raw_line, section_indent).rstrip()

            if markdown_fence is not None:
                result.append(codeblock_prefix + self._remove_indentation(raw_line, codeblock_indent).rstrip())
                if _is_markdown_fence_closer(line, markdown_fence):
                    markdown_fence = None
                continue

            markdown_fence = _get_markdown_fence(line)
            if markdown_fence is not None:
                preserve_indent = 2 if markdown_fence[2] else 0
                codeblock_indent = min(max(section_indent - preserve_indent, 0), self._get_indentation(raw_line))
                rebased = self._remove_indentation(raw_line, codeblock_indent).rstrip()
                rebased_indent = self._get_indentation(rebased)
                container_content_indent: t.Optional[int] = None
                for previous_index in range(len(result) - 1, -1, -1):
                    previous = result[previous_index]
                    if previous is None or not previous.strip():
                        continue
                    previous_indent = self._get_indentation(previous)
                    if previous_indent > rebased_indent:
                        continue
                    is_nested = self._get_indentation(raw_line) > self._get_indentation(raw_lines[previous_index])
                    list_match = re.match(r"^\s*(?:[-+*]|\d{1,9}[.)])(?:[ \t]+|$)", previous)
                    if list_match and is_nested:
                        container_content_indent = len(list_match.group().expandtabs(4))
                        if list_match.end() == len(previous):
                            container_content_indent += 1
                    admonition_match = re.match(r"^\s*(?:!!!|\?{3}\+?)(?:[ \t]+|$)", previous)
                    if admonition_match and is_nested:
                        container_content_indent = previous_indent + 4
                    break
                codeblock_prefix = (
                    " " * max(container_content_indent - rebased_indent, 0)
                    if container_content_indent is not None and rebased_indent
                    else ""
                )
                result.append(codeblock_prefix + rebased)
                continue

            if pending_description:
                previous_parameter = result[-1]
                assert previous_parameter is not None
                result[-1] = previous_parameter + " " + line
                # Retain the raw-line index used by fenced-block indentation logic.
                result.append(None)
                continuation_indent = self._get_indentation(raw_line)
                pending_description = False
                continue

            entry = None
            if self._get_indentation(raw_line) == section_indent:
                entry = _parse_google_entry(keyword, line)
            if entry is not None:
                names, type_name, description = entry
                # A description on the next line must actually be indented prose.
                next_line = raw_lines[raw_index + 1] if raw_index + 1 < len(raw_lines) else ""
                next_description = self._is_description_continuation(next_line, section_indent)
                if len(names) == 1 and (description or next_description):
                    type_suffix = f" _{type_name}_" if type_name is not None else ""
                    result.append(f"- `{names[0]}`{type_suffix} - {description}".rstrip())
                    after_parameter = True
                    continuation_indent = None
                    pending_description = not description
                    continue

            param_match = None
            for param_re in self._param_res:
                param_match = param_re.match(line)
                if param_match:
                    if "type" in param_match.groupdict():
                        result.append("- `{param}` _{type}_ - {desc}".format(**param_match.groupdict()))
                    else:
                        result.append("- `{param}` - {desc}".format(**param_match.groupdict()))
                    after_parameter = True
                    continuation_indent = None
                    break

            if param_match:
                continue

            if not line:
                result.append("  ")
                continue

            if after_parameter:
                line_indent = self._get_indentation(raw_line)
                if continuation_indent is None:
                    continuation_indent = line_indent
                relative_indent = max(line_indent - continuation_indent, 0)
                result.append("  " + " " * relative_indent + line)
            else:
                result.append("  " + normalized_line)

        return [line for line in result if line is not None]

    def _process(self, node: docspec.ApiObject) -> None:
        if not node.docstring:
            return

        lines: t.List[str] = []
        current_lines: t.List[str] = []
        markdown_fence: t.Optional[_MarkdownFence] = None
        keyword: t.Optional[str] = None

        def _commit() -> None:
            if keyword:
                generate_sections_markdown(lines, {keyword: self._format_section(keyword, current_lines)})
            else:
                lines.extend(current_lines)
            current_lines.clear()

        for line in node.docstring.content.split("\n"):
            stripped_line = line.strip()
            if markdown_fence is not None:
                current_lines.append(line)
                if _is_markdown_fence_closer(stripped_line, markdown_fence):
                    markdown_fence = None
                continue

            markdown_fence = _get_markdown_fence(stripped_line)
            if markdown_fence is not None:
                current_lines.append(line)
                continue

            if stripped_line in self._keywords_map:
                _commit()
                keyword = self._keywords_map[stripped_line]
                continue

            if keyword is None:
                current_lines.append(stripped_line)
                continue

            current_lines.append(line)

        _commit()
        node.docstring.content = "\n".join(lines)
