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
- Code blocks -> replaced with short descriptions
- Horizontal rules (---) -> stripped
- Blockquotes (> text) -> text preserved
- Images (![alt](url)) -> alt text preserved, URL stripped
- HTML tags -> stripped
"""

import re
from collections.abc import Callable

from markdown_it import MarkdownIt
from markdown_it.token import Token


_CODE_LANGUAGES = {
    "python": "Python", "py": "Python",
    "javascript": "JavaScript", "js": "JavaScript",
    "typescript": "TypeScript", "ts": "TypeScript",
    "bash": "Shell", "sh": "Shell", "shell": "Shell",
}
_SIMPLE_PRINT = re.compile(
    r"""print[ \t]*\([ \t]*(?:'[^'"\\\r\n]*'|"[^'"\\\r\n]*")[ \t]*\)"""
)
_MAX_MARKDOWN_NESTING = 64


class MarkdownNestingLimitExceeded(ValueError):
    """Markdown nesting exceeds the safe parsing limit."""


def _replace_code_blocks(text: str, replacement: Callable[[Token], str]) -> str:
    """Replace parser-identified source lines, retaining all other source lines."""
    tokens = MarkdownIt("commonmark", {"maxNesting": _MAX_MARKDOWN_NESTING}).parse(text)
    # The parser silently skips container contents when its nesting limit is reached.
    if any(token.nesting == 1 and token.level >= _MAX_MARKDOWN_NESTING - 1 for token in tokens):
        raise MarkdownNestingLimitExceeded
    blocks = (
        token for token in tokens
        if token.type in {"fence", "code_block"} and token.map is not None
    )
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n|$)", text)
    parts: list[str] = []
    previous_end = 0
    for token in blocks:
        assert token.map is not None
        start, end = token.map
        parts.append("".join(lines[previous_end:start]))
        parts.append(replacement(token))
        previous_end = end
    parts.append("".join(lines[previous_end:]))
    return "".join(parts)


def strip_code_blocks(text: str) -> str:
    """Remove code blocks for language detection without changing other lines."""
    return _replace_code_blocks(text, lambda _token: "\n")


def _code_block_summary(token: Token, language: str) -> str:
    info = token.info.split()
    code_language = _CODE_LANGUAGES.get(info[0].casefold()) if info else None
    if language == "de-DE":
        summary = f"{code_language}-Codeblock." if code_language else "Codeblock."
        print_description = "Es ruft print auf."
    else:
        summary = f"{code_language} code block." if code_language else "Code block."
        print_description = "It calls print."
    if code_language == "Python" and _SIMPLE_PRINT.fullmatch(token.content.strip()):
        summary += f" {print_description}"
    return f"\n\n{summary}\n\n"


def markdown_to_plain_text(markdown_text: str, language: str = "en-US") -> str:
    """Convert markdown-formatted text to plain text suitable for TTS.

    Args:
        markdown_text: The markdown-formatted text to convert.
        language: The resolved speech locale used for code descriptions.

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

    text = _replace_code_blocks(
        markdown_text, lambda token: _code_block_summary(token, language)
    )
    text = text.replace("\r\n", "\n").replace("\r", "\n")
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
    text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)*", "\x00PARAGRAPH_BREAK\x00", text)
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


def preprocess_text_for_tts(
    text: str, convert_markdown: bool = True, language: str = "en-US"
) -> str:
    """Preprocess text for TTS synthesis.

    Converts markdown formatting to plain text if requested, then performs
    additional cleanup for TTS compatibility.

    Args:
        text: The input text to preprocess.
        convert_markdown: Whether to convert markdown formatting. If False,
            text is returned as-is (after basic cleaning).
        language: The resolved speech locale used for code descriptions.

    Returns:
        Preprocessed text ready for TTS synthesis.
    """
    if not text:
        return text

    if convert_markdown:
        text = markdown_to_plain_text(text, language=language)

    # Additional TTS-safe cleanup
    # Remove excessive newlines
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Ensure single spaces where appropriate
    text = text.strip()

    return text
