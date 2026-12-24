import pytest

from pydoc_markdown.contrib.processors.google import GoogleProcessor

from . import assert_processor_result


def test_google_processor(processor=None):
    assert_processor_result(
        processor or GoogleProcessor(),
        """
  Args:
    s (str): A string.
    b (int): An int.
  Returns:
    any: Something funny.
  """,
        """
  **Arguments**:

  - `s` _str_ - A string.
  - `b` _int_ - An int.

  **Returns**:

  - `any` - Something funny.
  """,
    )

    assert_processor_result(
        processor or GoogleProcessor(),
        """
  Args:
    s (str): A string.
              And the description
              takes
              multiple lines.
    b (int): An int.
  Returns:
    any: Something funny.
  """,
        """
  **Arguments**:

  - `s` _str_ - A string.
    And the description
    takes
    multiple lines.
  - `b` _int_ - An int.

  **Returns**:

  - `any` - Something funny.
  """,
    )

    assert_processor_result(
        processor or GoogleProcessor(),
        """
  Example:

  ```py
  scanner = ListScanner(lst)
  for value in scanner.safe_iter():
    if some_condition(value):
      value = scanner.advance()
  ```
  """,
        """
  **Example**:


  ```py
  scanner = ListScanner(lst)
  for value in scanner.safe_iter():
    if some_condition(value):
      value = scanner.advance()
  ```
  """,
    )

    assert_processor_result(
        processor or GoogleProcessor(),
        """
  Args:
    s (str): A string.
    b (int): An int.
  Examples:
    ```
    print("Hello World")
    ```
  Returns:
    any: Something funny.
  """,
        """
  **Arguments**:

  - `s` _str_ - A string.
  - `b` _int_ - An int.

  **Examples**:

  ```
  print("Hello World")
  ```
  
  **Returns**:

  - `any` - Something funny.
  """,
    )

    # Regression test for https://github.com/NiklasRosenstein/pydoc-markdown/issues/182.
    assert_processor_result(
        processor or GoogleProcessor(),
        """
  Examples:

      analysis_instance = make_analysis(DATA_PATH,
                              ["first.c3d", "second.c3d"],
  """,
        """
  **Examples**:


      analysis_instance = make_analysis(DATA_PATH,
                              ["first.c3d", "second.c3d"],
  """,
    )

    # Regression test for https://github.com/NiklasRosenstein/pydoc-markdown/issues/296.
    assert_processor_result(
        processor or GoogleProcessor(),
        """
  Examples:

      How to use:

      ```python
      # A comment
      if True:
          print("Hello")
      ```
  """,
        """
  **Examples**:


    How to use:

  ```python
  # A comment
  if True:
      print("Hello")
  ```
  """,
    )

    # Regression test for https://github.com/NiklasRosenstein/pydoc-markdown/issues/320.
    assert_processor_result(
        processor or GoogleProcessor(),
        """
  Args:
    items: A nested list.
      - Test
        - nested
  """,
        """
  **Arguments**:

  - `items` - A nested list.
    - Test
      - nested
  """,
    )


@pytest.mark.parametrize(
    ("docstring", "expected"),
    [
        pytest.param(
            "Args:\n    items: A nested list.\n\t\t- Test\n\t    \t- nested",
            "**Arguments**:\n\n- `items` - A nested list.\n  - Test\n      - nested",
            id="mixed-tab-and-space-indentation",
        ),
        pytest.param(
            "Notes:\n        Extra-indented first line.\n    Section baseline.",
            "**Notes**:\n\n      Extra-indented first line.\n  Section baseline.",
            id="relative-indentation-from-minimum-section-indent",
        ),
        pytest.param(
            "Notes:\n    ```python\n    print('yes')\n    ```",
            "**Notes**:\n\n```python\nprint('yes')\n```",
            id="fence-outside-examples",
        ),
        pytest.param(
            "Examples:\n    ~~~python\n    print('yes')\n    ~~~",
            "**Examples**:\n\n~~~python\nprint('yes')\n~~~",
            id="tilde-fence",
        ),
        pytest.param(
            "Examples:\n    - With code:\n        ```python\n        if True:\n            print('yes')\n        ```",
            "**Examples**:\n\n  - With code:\n    ```python\n    if True:\n        print('yes')\n    ```",
            id="fence-nested-in-list-item",
        ),
        pytest.param(
            "Examples:\n    10. Two digits:\n        ```python\n        print('ten')\n        ```",
            "**Examples**:\n\n  10. Two digits:\n      ```python\n      print('ten')\n      ```",
            id="fence-nested-in-ordered-list-item",
        ),
        pytest.param(
            "Examples:\n    !!! note\n        ```python\n        print('nested')\n        ```",
            "**Examples**:\n\n  !!! note\n      ```python\n      print('nested')\n      ```",
            id="fence-nested-in-admonition",
        ),
        pytest.param(
            "Examples:\n    ```text\n    > ```\n    still fenced\n    ```\nReturns:\n    str: Done.",
            "**Examples**:\n\n```text\n> ```\nstill fenced\n```\n\n**Returns**:\n\n- `str` - Done.",
            id="quoted-delimiter-does-not-close-fence",
        ),
        pytest.param(
            "Summary.\n\n~~~text\nArgs:\n    x: not a parameter\n~~~\nArgs:\n    value: A value.",
            "Summary.\n\n~~~text\nArgs:\n    x: not a parameter\n~~~\n\n**Arguments**:\n\n- `value` - A value.",
            id="section-keyword-inside-fence-is-literal",
        ),
        pytest.param(
            "Example:\n    Call it like so:\n\n        >>> foo()\n        42",
            "**Example**:\n\n  Call it like so:\n  \n      >>> foo()\n      42",
            id="example-prose-before-nested-literal-block",
        ),
    ],
)
def test_google_processor_indentation(docstring: str, expected: str) -> None:
    assert_processor_result(GoogleProcessor(), docstring, expected)


@pytest.mark.parametrize(
    ("docstring", "expected"),
    [
        pytest.param(
            "Returns:\n    dict[str, int]: Counts by name.",
            "**Returns**:\n\n- `dict[str, int]` - Counts by name.",
            id="generic-return-type",
        ),
        pytest.param(
            'Yields:\n    tuple[Literal["a: b"], int]: Next value.',
            '**Yields**:\n\n- `tuple[Literal["a: b"], int]` - Next value.',
            id="colon-inside-generic-type",
        ),
        pytest.param(
            "Args:\n    x, y (int): Coordinates.\n        More detail.\n    z: Height.",
            "**Arguments**:\n\n- `x` _int_ - Coordinates.\n  More detail.\n"
            "- `y` _int_ - Coordinates.\n  More detail.\n- `z` - Height.",
            id="grouped-parameters-with-continuation",
        ),
        pytest.param(
            "Args:\n    value (int):\n        Maybe a number.\n        Also optional.\n    other: Other.",
            "**Arguments**:\n\n- `value` _int_ - Maybe a number.\n  Also optional.\n- `other` - Other.",
            id="description-on-next-line",
        ),
        pytest.param(
            "Raises:\n    ValueError:\n        Invalid input.",
            "**Raises**:\n\n- `ValueError` - Invalid input.",
            id="exception-description-on-next-line",
        ),
        pytest.param(
            "Args:\n    x, y:\n        Coordinates.\n        - extra detail",
            "**Arguments**:\n\n- `x` - Coordinates.\n  - extra detail\n- `y` - Coordinates.\n  - extra detail",
            id="grouped-untyped-multiline",
        ),
        pytest.param(
            "Returns:\n    For more information: see docs.\n    dict[str, int]: Counts.",
            "**Returns**:\n\n  For more information: see docs.\n- `dict[str, int]` - Counts.",
            id="prose-with-colon",
        ),
        pytest.param(
            "Notes:\n    Some other words: leave as prose.\n    x, y (int): Also prose.",
            "**Notes**:\n\n  Some other words: leave as prose.\n  x, y (int): Also prose.",
            id="unstructured-section-unchanged",
        ),
        pytest.param(
            "Args:\n    x, y (int): Coordinates.\n    Examples here:\n        ```python\n        pass\n        ```",
            "**Arguments**:\n\n- `x` _int_ - Coordinates.\n- `y` _int_ - Coordinates.\n"
            "  Examples here:\n    ```python\n    pass\n    ```",
            id="fences-after-grouped-parameters",
        ),
    ],
)
def test_google_processor_extended_entries(docstring: str, expected: str) -> None:
    assert_processor_result(GoogleProcessor(), docstring, expected)


def test_google_processor_grouped_without_description_is_preserved() -> None:
    assert_processor_result(
        GoogleProcessor(),
        "Args:\n    x, y:\n    other: Other.",
        "**Arguments**:\n\n  x, y:\n- `other` - Other.",
    )


def test_google_processor_grouped_inside_fence_is_literal() -> None:
    assert_processor_result(
        GoogleProcessor(),
        "Args:\n    ```text\n    a, b (int): Example.\n    ```\n    value: Actual.",
        "**Arguments**:\n\n```text\na, b (int): Example.\n```\n- `value` - Actual.",
    )


def test_google_processor_nested_type_and_description() -> None:
    assert_processor_result(
        GoogleProcessor(),
        "Args:\n    left, right (Callable[[int], str]):\n        Convert the value.\n"
        "        - detail\n            - nested\n    callback: Other.",
        "**Arguments**:\n\n- `left` _Callable[[int], str]_ - Convert the value.\n"
        "  - detail\n      - nested\n- `right` _Callable[[int], str]_ - Convert the value.\n"
        "  - detail\n      - nested\n- `callback` - Other.",
    )


def test_google_processor_description_not_joined_with_markdown_list() -> None:
    assert_processor_result(
        GoogleProcessor(),
        "Args:\n    value:\n        - first\n        - second",
        "**Arguments**:\n\n  value:\n      - first\n      - second",
    )
