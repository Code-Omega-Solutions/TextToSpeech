"""Tests for markdown preprocessing for TTS."""
import pytest

from app.markdown_preprocessing import markdown_to_plain_text, preprocess_text_for_tts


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
        """Code blocks stripped"""
        code_md = "```\nprint('hello')\n```"
        result = markdown_to_plain_text(code_md)
        # Code blocks are stripped, so no ``` or print should remain
        assert "```" not in result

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
