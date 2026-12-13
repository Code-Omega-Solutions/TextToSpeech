"""Markdown preprocessing for Text-to-Speech input text.

Converts markdown-formatted text to plain text suitable for TTS engines
that cannot handle markdown formatting (URLs, tables, bold, italic, etc.).

Supported markdown features conversion:
- Headings (# through #######) -> stripped, content preserved
- Bold (**text** or __text__) -> text preserved
- Italic (*text* or _text_) -> text preserved
- Links [text](url) -> text preserved, URL stripped (or kept as plain text)
- Tables -> converted to plain text rows
- Lists (* item, - item) -> items preserved
- Code blocks -> stripped (or preserved as preformatted text)
- Horizontal rules (---) -> stripped
- Blockquotes (> text) -> text preserved
- Images (![alt](url)) -> alt text preserved, URL stripped
- HTML tags -> stripped
"""

import re
from typing import Optional


def markdown_to_plain_text(markdown_text: str) -> str:
    """Convert markdown-formatted text to plain text suitable for TTS.

    Args:
        markdown_text: The markdown-formatted text to convert.

    Returns:
        Plain text with markdown formatting removed, readable content preserved.

    Examples:
        >>> markdown_to_plain_text("# Hello World")
        'Hello World'
        >>> markdown_to_plain_text("This is **bold** and *italic*.")
        'This is bold and italic.'
        >>> markdown_to_plain_text("See [example](https://example.com) for details")
        'See example for details'
    """
    if not markdown_text:
        return markdown_text

    text = markdown_text

    # Remove code blocks (``` ... ```)
    text = re.sub(r"```[\s\S]*?```", "", text)
    # Remove inline code (`text`)
    text = re.sub(r"`[^`]+`", "", text)

    # Process tables: convert pipe tables to plain text
    # Don't remove table rows prematurely - let _convert_table_to_text handle them
    text = re.sub(r"^>[\s]?", "", text, flags=re.MULTILINE)
    text = re.sub(r"^>[\s\S]*$\n?", "", text, flags=re.MULTILINE)

    # Process horizontal rules (---, ***, ___)
    text = re.sub(r"^[-\s*_]{3,}$", "", text, flags=re.MULTILINE)

    # Process headings (#, ##, ###, etc.) - strip hashes, keep content
    text = re.sub(r"^(#{1,7})\s?", "", text, flags=re.MULTILINE)

    # Process bold (**text** or __text__)
    text = re.sub(r"\*\*([^\*]+)\*\*", r"\1", text)
    text = re.sub(r"__([^_]+)__", r"\1", text)

    # Process italic (*text* or _text_) - be careful not to double-convert bold
    text = re.sub(r"(?<!\*)\*([^\*]+?)\*(?!\*)", r"\1", text)
    text = re.sub(r"(?<!_)_([^_]+)_(?!_)", r"\1", text)

    # Process links [text](url) -> keep text, strip URL
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)

    # Process images ![alt](url) -> keep alt text, strip URL
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)

    # Process tables: handle | Header | Header | and | Cell | Cell |
    # Simple approach: convert pipe tables to plain text
    text = _convert_table_to_text(text)

    # Process unordered list markers (* or - at start of line)
    text = re.sub(r"^[-*]\s+", "", text, flags=re.MULTILINE)

    # Process ordered list markers (1., 2., etc. at start of line)
    text = re.sub(r"^\d+\.\s+", "", text, flags=re.MULTILINE)

    # Remove any remaining HTML tags
    text = re.sub(r"<[^>]+>", "", text)

    # Clean up multiple whitespaces, but preserve paragraph breaks (\n\n)
    # First replace \n\n with a placeholder, then collapse other whitespace, then restore
    text = re.sub(r"\n\n", "\x00PARAGRAPH_BREAK\x00", text)
    text = re.sub(r"\s+", " ", text)
    text = text.replace("\x00PARAGRAPH_BREAK\x00", "\n\n")

    # Strip leading/trailing whitespace
    text = text.strip()

    return text


def _convert_table_to_text(text: str) -> str:
    """Convert pipe-delimited tables to plain text representation.

    Args:
        text: Text potentially containing pipe tables.

    Returns:
        Text with table content converted to plain text format.
    """
    # Match pipe table patterns: | Header | Header | and | Cell | Cell |
    lines = text.split("\n")
    result_lines = []
    in_table = False
    table_rows = []

    for line in lines:
        # Check if line looks like a table row (starts and ends with |)
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            in_table = True
            table_rows.append(stripped)
        else:
            if in_table and table_rows:
                # Convert table to plain text
                plain_rows = _table_rows_to_plain(table_rows)
                result_lines.extend(plain_rows)
                in_table = False
                table_rows = []
            result_lines.append(line)

    # Handle tables at end of text
    if in_table and table_rows:
        plain_rows = _table_rows_to_plain(table_rows)
        result_lines.extend(plain_rows)

    return "\n".join(result_lines)


def _table_rows_to_plain(rows: list[str]) -> list[str]:
    """Convert table rows to plain text lines.

    Args:
        rows: List of pipe-delimited table rows.

    Returns:
        List of plain text lines from the table.
    """
    if not rows:
        return []

    # Parse the header row
    header_cells = [cell.strip() for cell in rows[0].split("|") if cell.strip()]
    # Parse separator row (skip -|-|- patterns)
    data_rows = []

    for row in rows[2:] if len(rows) > 2 else []:
        cells = [cell.strip() for cell in row.split("|") if cell.strip()]
        if cells and len(cells) == len(header_cells):
            data_rows.append(cells)

    if not data_rows and header_cells:
        # Just return header if no data
        return [" ".join(header_cells)]

    # Build plain text representation
    plain_lines = []
    if header_cells:
        plain_lines.append(" ".join(header_cells))

    for cells in data_rows:
        plain_lines.append(" ".join(cells))

    return plain_lines


def preprocess_text_for_tts(text: str, convert_markdown: bool = True) -> str:
    """Preprocess text for TTS synthesis.

    Converts markdown formatting to plain text if requested, then performs
    additional cleanup for TTS compatibility.

    Args:
        text: The input text to preprocess.
        convert_markdown: Whether to convert markdown formatting. If False,
            text is returned as-is (after basic cleaning).

    Returns:
        Preprocessed text ready for TTS synthesis.
    """
    if not text:
        return text

    if convert_markdown:
        text = markdown_to_plain_text(text)

    # Additional TTS-safe cleanup
    # Remove excessive newlines
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Ensure single spaces where appropriate
    text = text.strip()

    return text
