---
goal: Exclude code blocks from speech and provide conservative local summaries
version: 1.0
date_created: 2026-12-22
status: 'Planned'
tags: [feature, speech, markdown]
---

# Introduction

![Status: Planned](https://img.shields.io/badge/status-Planned-blue)

Detect Markdown code blocks before language detection and synthesis. Replace each block with a short, localized description when Markdown conversion is enabled, without sending code to a speech engine or an external summarization service.

## 1. Requirements & Constraints

- **REQ-001**: Detect CommonMark fenced and indented code blocks, including nested list and blockquote blocks, using `markdown-it-py` CommonMark tokens and their source line maps. Unclosed fences extend to the end of their containing block as defined by the parser.
- **REQ-002**: Replace each detected block in source order with exactly one summary paragraph; never include the block's source, raw fence info string, or identifiers in the summary.
- **REQ-003**: Recognize the first whitespace-delimited fence info word case-insensitively using this allowlist: `python` and `py` map to `Python`; `javascript` and `js` to `JavaScript`; `typescript` and `ts` to `TypeScript`; `bash`, `sh`, and `shell` to `shell`; all others, including indented blocks and missing info, are unknown.
- **REQ-004**: For a Python block whose entire trimmed body matches a single `print` call with one single- or double-quoted string literal containing no quotes, backslashes, or newlines, add the fixed structural description `It calls print.` or `Es ruft print auf.`; otherwise make no claim about behavior. Never execute or evaluate code.
- **REQ-005**: For `en-US` and `en-GB`, use `Python code block.`, `JavaScript code block.`, `TypeScript code block.`, `Shell code block.`, or `Code block.` as appropriate; for `de-DE`, use `Python-Codeblock.`, `JavaScript-Codeblock.`, `TypeScript-Codeblock.`, `Shell-Codeblock.`, or `Codeblock.` Append the appropriate REQ-004 sentence separated by one space when applicable.
- **REQ-006**: Auto-detect spoken language from the original input with code-block source removed, not from code or generated summaries; preserve explicit language selection and the existing short-input fallback. A code-only request uses the configured default language when no language was supplied.
- **REQ-007**: Preserve existing non-code Markdown transformation, inline-code behavior, API request and audio response contracts, and the behavior of `preprocess_text_for_tts(..., convert_markdown=False)`. A code-only request must produce the generic or language-specific summary rather than empty speech.
- **SEC-001**: Process code in memory only; do not execute it, send it to a new service, or include it in new logs, errors, or summaries.
- **CON-001**: This plan changes backend processing only; do not add frontend controls, an LLM, or a new API field.
- **CON-002**: Maintain the existing 32 KiB encoded-request limit, synthesis timeout, backend selection, and output limits; code-block parsing must be linear in the input plus parser overhead.
- **GUD-001**: Use the existing backend pytest fixtures and mocked engine boundaries; tests must not require macOS, model downloads, or an external service.
- **PAT-001**: Keep preprocessing centralized in `backend/app/markdown_preprocessing.py` and apply it in `SpeechService.synthesize_reserved` before engine dispatch.

## 2. Implementation Steps

### Implementation Phase 1

| Goal | Description |
|------|-------------|
| GOAL-001 | Identify and replace supported code blocks safely while preserving existing Markdown behavior. |

| Task | Description | Completed | Date |
|------|-------------|-----------|------|
| TASK-001 | Add `markdown-it-py>=3,<5` to `backend/pyproject.toml` project dependencies and regenerate `backend/uv.lock` with `uv lock` from `backend`. Confirm the resolved version supports Python 3.11 and `MarkdownIt("commonmark")` token maps. | | |
| TASK-002 | In `backend/app/markdown_preprocessing.py`, add an internal source-line span extractor using `MarkdownIt("commonmark").parse(text)` and tokens of type `fence` or `code_block`. Use each token's zero-based, end-exclusive `map`, `info`, and `content`; retain block order and preserve untouched source lines and original line endings outside replaced spans. Replace whole source-line spans, with blank-line boundaries around replacements, so neighboring prose cannot join the summary. Do not copy token content or info into output except through the REQ-003 allowlist. Depends on TASK-001. | | |
| TASK-003 | In `backend/app/markdown_preprocessing.py`, add a helper that replaces each span with REQ-005 text and applies REQ-004 only using a full-match bounded regular expression over `token.content.strip()`; match `print`, optional horizontal whitespace, parentheses, optional horizontal whitespace, and one quoted literal with the restrictions in REQ-004, with no trailing statement or comment. Map `shell` to the display label `Shell`. Extend `markdown_to_plain_text` and `preprocess_text_for_tts` with an optional `language` argument defaulting to `en-US`, and invoke block replacement before the existing inline-code and other Markdown substitutions. Retain `convert_markdown=False` semantics. Depends on TASK-002. | | |
| TASK-004 | Add focused cases in `backend/tests/test_markdown_preprocessing.py` for backtick and tilde fences of varying lengths, indentation, nested list and blockquote blocks, adjacent blocks and prose, unknown and malicious info strings, unclosed fences, CRLF, and code-only input. Assert exact REQ-005 summaries, removal of unique code markers, correct source order, and unchanged prose and inline-code behavior. Cover the positive and negative REQ-004 patterns and both language families. Depends on TASK-003. | | |

**Completion criteria:** TEST-001 and TEST-002 pass; no detected block body or unrecognized info string occurs in generated speech text.

### Implementation Phase 2

| Goal | Description |
|------|-------------|
| GOAL-002 | Use prose-only language detection and deliver localized summaries consistently to both engines. |

| Task | Description | Completed | Date |
|------|-------------|-----------|------|
| TASK-005 | Add a public `strip_code_blocks(text: str) -> str` in `backend/app/markdown_preprocessing.py` using the TASK-002 extractor, replacing each source span with a newline and preserving other source text. In `backend/app/routers.py`, after authentication and backend availability checks, call `resolve_language` with `payload.model_copy(update={"input": strip_code_blocks(payload.input)})`; continue passing the original `payload.input` to the service. This copy is for language detection only and must not revalidate the intentionally empty code-only input. Depends on TASK-002. | | |
| TASK-006 | In `backend/app/services.py`, change `SpeechService.synthesize_reserved` to call `preprocess_text_for_tts(text, language=language)` before dispatch. Preserve all remaining arguments and existing engine/fallback flow; direct service calls must receive the same preprocessing as HTTP calls. Depends on TASK-003. | | |
| TASK-007 | Extend `backend/tests/test_language.py`, `backend/tests/test_api.py`, and `backend/tests/test_services.py` with TEST-003 and TEST-004. Exercise the real service preprocessing using fake engine boundaries, not a mock of `synthesize_reserved`; verify explicit language, prose-only auto-detection, configured default for code-only requests, and text passed to both `macos-say` and `phonon` dispatch paths. Depends on TASK-005 and TASK-006. | | |
| TASK-008 | Update `backend/README.md` near the speech endpoint and language-detection documentation to describe supported CommonMark block types, localized fixed summaries, limited Python print-call recognition, code-only behavior, and the fact that no code is executed or sent to a summarizer. Do not imply arbitrary semantic summarization. Depends on TASK-005 and TASK-006. | | |
| TASK-009 | From `backend`, run `uv run pytest tests/test_markdown_preprocessing.py tests/test_language.py tests/test_api.py tests/test_services.py tests/test_speech_contract.py`. Resolve regressions caused by these changes; report any unrelated baseline or platform failures explicitly. Depends on TASK-004, TASK-007, and TASK-008. | | |

**Completion criteria:** TEST-003 and TEST-004 pass and the targeted command in TASK-009 succeeds.

## 3. Alternatives

- **ALT-001**: Extend the existing triple-backtick regular expression; rejected because it cannot reliably handle variable-length fences, tildes, nested containers, indented blocks, and unclosed fences.
- **ALT-002**: Send code to an LLM for a general semantic summary; rejected because it adds a service, privacy exposure, nondeterministic claims, and operating dependencies. Fixed local descriptions avoid inventing behavior.

## 4. Dependencies

- **DEP-001**: `markdown-it-py>=3,<5` and its locked transitive dependencies, added by TASK-001.
- **DEP-002**: Existing Python 3.11+, `uv`, pytest, FastAPI, and backend test fixtures.

## 5. Files

- **FILE-001**: `backend/pyproject.toml` and `backend/uv.lock` — parser dependency and reproducible resolution.
- **FILE-002**: `backend/app/markdown_preprocessing.py` — block detection, stripping, localized summaries, and existing Markdown pipeline.
- **FILE-003**: `backend/app/routers.py` — prose-only input for language selection.
- **FILE-004**: `backend/app/services.py` — pass resolved language into preprocessing.
- **FILE-005**: `backend/tests/test_markdown_preprocessing.py`, `backend/tests/test_language.py`, `backend/tests/test_api.py`, and `backend/tests/test_services.py` — focused coverage.
- **FILE-006**: `backend/README.md` — documented behavior and limitations.

## 6. Testing

- **TEST-001**: Parser and replacement cases specified by TASK-004 assert exact output, no code marker or untrusted info string, order and prose preservation, and both locale families.
- **TEST-002**: Existing preprocessing tests and explicit `convert_markdown=False` and non-code regression cases preserve the prior contract.
- **TEST-003**: HTTP tests assert explicit language remains authoritative; a classifier spy receives surrounding prose without code; code-only auto-detection selects `settings.default_language` without invoking the classifier. Assert code-only requests reach synthesis with a nonempty localized summary.
- **TEST-004**: Service tests capture the text received at mocked macOS and Phonon dispatch boundaries, assert exact localized replacement and absence of code, and cover direct `synthesize` or `synthesize_reserved` calls. Existing speech-contract tests continue to pass.

## 7. Risks & Assumptions

- **RISK-001**: CommonMark treats an unclosed fence as extending to the end of its container and may treat indented prose as code; those parser semantics are intentional and must be documented and tested.
- **RISK-002**: Structural descriptions are deliberately narrow and do not infer general code behavior; code may be omitted with only a language or generic label.
- **RISK-003**: Source-line span replacement within a nested container can remove the container marker on the opening line; tests must demonstrate that surrounding prose remains in order and no block source leaks.
- **ASSUMPTION-001**: The repository's supported speech locales remain `de-DE`, `en-US`, and `en-GB`; the default argument exists for existing direct preprocessing callers.
- **ASSUMPTION-002**: Code represented outside CommonMark code blocks, such as unfenced inline source or raw HTML code elements, is outside this change; existing inline-code handling remains unchanged.

## 8. Related Specifications / Further Reading

- [Backend speech service documentation](../backend/README.md)
- [CommonMark specification: fenced code blocks](https://spec.commonmark.org/0.31.2/#fenced-code-blocks)
- [CommonMark specification: indented code blocks](https://spec.commonmark.org/0.31.2/#indented-code-blocks)
- [markdown-it-py documentation](https://markdown-it-py.readthedocs.io/)
