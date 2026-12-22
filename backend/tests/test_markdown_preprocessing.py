"""Tests for markdown preprocessing for TTS."""
import pytest

from app.markdown_preprocessing import (
    MarkdownNestingLimitExceeded,
    markdown_to_plain_text,
    preprocess_text_for_tts,
    strip_code_blocks,
)


class TestMarkdownToPlainText:
    """Tests for markdown_to_plain_text function."""

    def test_heading_single(self):
        """# Hello World -> Hello World"""
        assert markdown_to_plain_text("# Hello World") == "Hello World"

    def test_heading_double(self):
        """## Hello World -> Hello World"""
        assert markdown_to_plain_text("## Hello World") == "Hello World"

    def test_bold(self):
        """**text** -> text"""
        assert markdown_to_plain_text("This is **bold** and *italic*.") == "This is bold and italic."

    def test_italic(self):
        "*text* -> text"""
        assert markdown_to_plain_text("This is *italic* and **bold**.") == "This is italic and bold."

    def test_link(self):
        """[text](url) -> text, URL stripped"""
        result = markdown_to_plain_text("See [example](https://example.com) for details")
        assert result == "See example for details"

    def test_empty_string(self):
        """Empty string returns empty string"""
        assert markdown_to_plain_text("") == ""

    def test_plain_text(self):
        """Plain text preserved as-is"""
        assert markdown_to_plain_text("Just plain text") == "Just plain text"

    def test_table(self):
        """Pipe table converted to plain text"""
        table_md = "| Name | Age |\n|------|-----|\n| Alice | 30 |\n| Bob | 25 |"
        result = markdown_to_plain_text(table_md)
        assert "Alice" in result
        assert "Bob" in result
        assert "Age" in result or "Name" in result

    def test_unordered_list(self):
        """Unordered list items preserved"""
        list_md = "- Item 1\n- Item 2\n- Item 3"
        result = markdown_to_plain_text(list_md)
        assert "Item 1" in result
        assert "Item 2" in result
        assert "Item 3" in result

    def test_ordered_list(self):
        """Ordered list items preserved"""
        list_md = "1. First\n2. Second\n3. Third"
        result = markdown_to_plain_text(list_md)
        assert "First" in result
        assert "Second" in result
        assert "Third" in result

    def test_code_block(self):
        """Code blocks are replaced by a description."""
        code_md = "```\nprint('hello')\n```"
        result = markdown_to_plain_text(code_md)
        assert result == "Code block."

    def test_blockquote(self):
        """Blockquotes preserved"""
        bq = "> Quote line"
        result = markdown_to_plain_text(bq)
        assert "Quote" in result

    def test_horizontal_rule(self):
        """Horizontal rule stripped, content on both sides preserved"""
        hr = "Text before\n---\nText after"
        result = markdown_to_plain_text(hr)
        assert "Text before" in result
        assert "Text after" in result

    def test_image(self):
        """Image alt text preserved, URL stripped"""
        img = "![alt text](https://example.com/image.png)"
        result = markdown_to_plain_text(img)
        assert "alt text" in result

    def test_headings_up_to_seven(self):
        """Headings # through ####### stripped"""
        for level in range(1, 8):
            md = "#" * level + " Title"
            result = markdown_to_plain_text(md)
            assert result == "Title"

    def test_paragraph_breaks_preserved(self):
        """\\n\\n paragraph breaks preserved in preprocessing"""
        text = "First sentence. Second sentence.\n\nThird sentence."
        result = preprocess_text_for_tts(text)
        assert "\n\n" in result, "Paragraph breaks should be preserved for TTS segment pauses"


class TestPreprocessTextForTTS:
    """Tests for preprocess_text_for_tts function."""

    def test_empty_string(self):
        """Empty string returned as-is"""
        assert preprocess_text_for_tts("") == ""

    def test_plain_text(self):
        """Plain text passed through with basic cleanup"""
        result = preprocess_text_for_tts("Just plain text")
        assert result == "Just plain text"

    def test_markdown_conversion(self):
        """Markdown is converted to plain text"""
        text = "# Title\n\nThis is **bold** and *italic*.\n\n[Link](https://example.com)"
        result = preprocess_text_for_tts(text)
        assert "Title" in result
        assert "bold" in result
        assert "italic" in result
        assert "Link" in result

    def test_paragraph_breaks_preserved(self):
        """Paragraph breaks preserved in preprocessing"""
        text = "First sentence. Second sentence.\n\nThird sentence."
        result = preprocess_text_for_tts(text)
        assert "\n\n" in result

    def test_mixed_content(self):
        """Mixed markdown and plain text"""
        text = '# Title\n\nSome **bold** text.\n\n- List item\n- Another item'
        result = preprocess_text_for_tts(text)
        assert "Title" in result
        assert "bold" in result
        assert "List item" in result or "item" in result


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("```py\nprint('secret_marker')\n```", "Python code block. It calls print."),
        ('~~~PYTHON extra\nprint("secret_marker")\n~~~', "Python code block. It calls print."),
        ("````js\nsecret_marker\n```\nmore_secret\n````", "JavaScript code block."),
        ("~~~ts\nsecret_marker\n~~~", "TypeScript code block."),
        ("```sh\nsecret_marker\n```", "Shell code block."),
        ("```shell\nsecret_marker\n```", "Shell code block."),
        ("```bash\nsecret_marker\n```", "Shell code block."),
        ("```javascript\nsecret_marker\n```", "JavaScript code block."),
        ("```typescript\nsecret_marker\n```", "TypeScript code block."),
        ("```unknown_secret\nsecret_marker\n```", "Code block."),
        ("    secret_marker\n", "Code block."),
        ("```python\nsecret_marker", "Python code block."),
        ("```js\r\nsecret_marker\r\n```\r\n", "JavaScript code block."),
    ],
)
def test_code_blocks_are_replaced_without_disclosing_source(source, expected):
    result = markdown_to_plain_text(source)
    assert result == expected
    assert "secret" not in result


@pytest.mark.parametrize(
    ("body", "description"),
    [
        ("print('hello')", " It calls print."),
        ('print \t( "hello" )', " It calls print."),
        ("print('')", " It calls print."),
        ("print('hello'); danger()", ""),
        ("print('hello') # comment", ""),
        ("print(variable)", ""),
        ("print('a\\nb')", ""),
        ("""print("don't")""", ""),
        ("print('one')\nprint('two')", ""),
    ],
)
def test_python_print_description_is_narrow(body, description):
    result = markdown_to_plain_text(f"```python\n{body}\n```")
    assert result == "Python code block." + description


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en-US", "Python code block. It calls print."),
        ("en-GB", "Python code block. It calls print."),
        ("de-DE", "Python-Codeblock. Es ruft print auf."),
    ],
)
def test_localized_summary(language, expected):
    assert preprocess_text_for_tts("```python\nprint('secret')\n```", language=language) == expected


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("js", "JavaScript-Codeblock."),
        ("ts", "TypeScript-Codeblock."),
        ("sh", "Shell-Codeblock."),
        ("unknown", "Codeblock."),
    ],
)
def test_german_code_labels(label, expected):
    assert markdown_to_plain_text(f"```{label}\nsecret_marker\n```", "de-DE") == expected


def test_nested_and_adjacent_blocks_preserve_prose_order():
    source = (
        "> Before quote\n>\n> ```js\n> secret_one\n> ```\n>\n> After quote\n\n"
        "- Before list\n\n  ~~~py\n  print('secret_two')\n  ~~~\n\n  After list\n\n"
        "```ts\nsecret_three\n```\n```shell\nsecret_four\n```\nEnd"
    )
    result = markdown_to_plain_text(source)
    parts = [
        "Before quote", "JavaScript code block.", "After quote", "Before list",
        "Python code block. It calls print.", "After list", "TypeScript code block.",
        "Shell code block.", "End",
    ]
    assert "secret" not in result
    positions = [result.index(part) for part in parts]
    assert positions == sorted(positions)


def test_strip_code_blocks_retains_non_code_line_endings_and_unicode():
    source = "Before\u2028prose\r\n```js\r\nsecret\r\n```\r\nAfter\r\n"
    assert strip_code_blocks(source) == "Before\u2028prose\r\n\nAfter\r\n"


def test_conversion_disabled_preserves_code():
    text = "  ```python\nprint('secret')\n```  "
    assert preprocess_text_for_tts(text, convert_markdown=False) == text.strip()


def test_inline_code_behavior_is_unchanged():
    assert markdown_to_plain_text("Before `secret` after") == "Before after"


def test_deeply_nested_code_is_detected_or_rejected_without_leaking():
    def nested(count):
        prefix = "> " * count
        return f"{prefix}```py\n{prefix}secret_marker\n{prefix}```\n"

    assert "secret_marker" not in strip_code_blocks(nested(30))
    with pytest.raises(MarkdownNestingLimitExceeded):
        strip_code_blocks(nested(64))
    with pytest.raises(MarkdownNestingLimitExceeded):
        markdown_to_plain_text(nested(64))
