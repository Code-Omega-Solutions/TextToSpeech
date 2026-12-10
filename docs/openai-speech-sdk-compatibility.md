# OpenAI Speech SDK compatibility investigation

**Status:** Source-based proposal; no runtime, endpoint, or deployment behavior changed
**Repository baseline:** `b93cea0209eb0e60f0f0340fa40248501a233de9`
**SDK reference:** `openai/openai-python` commit `5c20f8bd4d071acec2af5d793534944cd8c0b201`
**Reviewed:** 2026-12-10

## Summary and target

Treat compatibility as interoperability with the Python SDK's
`audio.speech.create` request and binary-response contract at the pinned SDK
revision, not parity with every OpenAI API, model, voice, or generated-audio
quality. The current service already uses `POST /v1/audio/speech`, bearer
authentication, and a binary audio response, but its accepted fields and
behavior are a narrower, project-specific contract.

The pinned SDK source says the Speech API models it lists are scheduled to shut
down on **2027-01-06**, and recommends the Realtime API for new integrations.
That API is outside this investigation. Before implementing compatibility,
the project owner should confirm whether the short-lived Speech API contract is
still the intended target or whether a separate Realtime API investigation is
needed. Do not claim full parity until the selected contract is implemented
and verified.

All findings below describe checked-in source and tests, not the live service.
The deployed version, TLS termination, runtime assets, and active settings
were not inspected.

## Compatibility matrix

| Capability | Current repository behavior | Assessment and proposed behavior |
| --- | --- | --- |
| Endpoint | `POST /v1/audio/speech` | **Supported.** Keep this path for SDK clients. |
| Authentication | Bearer token by default; can be disabled by configuration | **Supported conditionally.** Require and test bearer auth in every deployed compatibility configuration. Bearer auth over plain HTTP does not encrypt credentials or audio; verify TLS at the approved deployment boundary. |
| Required `input`, `model`, `voice` | `input` is required; `model` and `voice` are optional and default to project settings | **Partial.** The SDK sends required `model` and `voice`; it can interoperate using explicit local identifiers. Keep current defaults for existing clients. |
| Model identifiers | Request model accepts only `macos-say`, `phonon`, `fish-speech`, and `vibevoice`; the latter two return 503. Active registry advertises `macos-say` and optional `phonon`. | **Project-specific.** SDK parameter types accept strings, but OpenAI's model names do not identify equivalent local models. Keep truthful local engine IDs; do not alias `tts-1` or other vendor IDs as though they had equivalent behavior. |
| Voice identifiers | Voice is a string up to 128 characters. macOS uses installed voice names and falls back to the configured voice when a requested name is unavailable. Phonon requires an approved voice. | **Partial.** The SDK's built-in voice strings can be sent, but availability and meaning are host-specific. Its `{ "id": "..." }` custom-voice object is rejected. If object support is added, accept only an approved local ID; do not imply voice creation or OpenAI voice equivalence. |
| `instructions` | Unknown request fields are forbidden; Phonon receives only model, text, voice, and PCM format. macOS synthesis uses a selected system voice and rate. | **Unsupported.** Add only as an explicit, best-effort feature (design below). Never pass arbitrary instructions as spoken text or claim style fidelity. |
| `response_format` | `mp3` and `wav`; default `mp3`. Responses use `audio/mpeg` or `audio/wav`. | **Partial.** SDK also declares `opus`, `aac`, `flac`, and `pcm`. Add formats only after encoder availability, MIME/container details, resource limits, and platform behavior are verified. |
| `speed` | Default `1.0`, range `0.5`–`2.0`; applied during native synthesis or audio transcoding. | **Partial.** SDK range is `0.25`–`4.0`. Preserve current range unless each backend is qualified across the wider range. |
| `language` | Optional project-specific field; supports `de-DE`, `en-US`, `en-GB` and `de`/`en` aliases, with detection/default behavior when omitted. | **Extension, not a native SDK parameter.** SDK callers can supply it through `extra_body`, but it is not part of `SpeechCreateParams`. Preserve detection and document the extension; do not require it. |
| Input and output limits | HTTP request body is capped at 32 KiB; synthesis also caps speech segments, temporary storage, execution time, and output size. Phonon splits text at a maximum of 4096 characters per segment. | **Partial.** The SDK docs specify a maximum input of 4096 characters. Align/document a deliberate limit rather than assuming the SDK enforces it. Test encoded body size and text limits separately. |
| Streaming | The handler waits for synthesis to complete, then returns the complete audio bytes. No `stream_format` field or SSE event response exists. | **Unsupported as server-side streaming.** SDK `with_streaming_response` only changes how the client reads the HTTP response; it does not make this service generate audio progressively. SDK `stream_format="sse"` or `"audio"` is not currently accepted. |
| Success response | Complete binary audio with content type, inline filename, request ID, backend/fallback headers. | **Compatible for basic binary calls.** Keep audio as the body; custom status information belongs in headers, not an envelope around the audio. |
| In-repository browser client | Sends `input`, `response_format`, and `speed`, with optional `language`, `model`, and `voice`, through `/api/v1/audio/speech`. It consumes a blob for playback/download, parses JSON `detail` errors, and reads backend/fallback headers. The proxy keeps backend credentials out of browser code. | **Existing-client constraint.** Preserve this proxy path, binary body, error detail, and existing headers when compatibility mode is off. |
| Errors | Safe JSON `{"detail":"..."}` responses; observed statuses include 400, 401, 413, 422, 500, 503, and 504. The service does not emit an OpenAI-style error object. | **Partial.** The SDK raises status/connection exceptions and retains the decoded body, but the service-specific error fields are not equivalent. Preserve status codes and existing error bodies by default; only consider a standard error envelope in an opt-in mode and test SDK parsing. |
| Timeouts and retries | Server request timeout defaults to 60 seconds; Phonon has a separate 30-second ceiling. Concurrency is bounded (default 2). Cancellation signals the synthesis worker. | **Different defaults.** The pinned SDK uses a 600-second default timeout and two retries. Test explicit SDK timeout overrides, server timeouts, retry behavior, cancellation, and permit/temp-file cleanup together. |
| TLS and deployment | The app defaults to loopback HTTP; it does not itself configure TLS. | **Unverified.** Confirm the active proxy/listener, certificate validation, bearer-token handling, and network boundary before deployment claims. Do not change a running service as part of this investigation. |

### Runtime and instruction capability

The checked-in default engine is `macos-say`; Phonon is optional and disabled
by default. The repository README says no Phonon model or voice assets are
approved by the repository. The active source integration sends Phonon only
the approved model digest, input text, voice, and `response_format="pcm"`.
Neither that request nor the service interface carries a style, tone, or
accent-control parameter. The macOS path selects a configured/installed voice
and rate; this is not evidence that arbitrary tone or accent instructions can
be honored. No model-quality or live-runtime experiment was performed.

Consequently, no style, emotion, or accent instruction should currently be
advertised as supported. A request can still produce baseline audio, but it
must not be described as having followed unsupported instructions.

## Proposed best-effort instruction behavior

Keep the existing behavior unchanged when `instructions` is absent. When it is
present in a future, explicitly enabled compatibility mode:

1. Use a small deterministic allowlist of instruction forms that map to
   controls already supported by the selected backend. Do not add a model call,
   alter the text to be spoken, or forward arbitrary instruction text to
   Phonon.
2. Initially consider only explicit pace requests, and only where they map
   unambiguously to the existing `speed` control. An illustrative mapping such
   as “speak slower” to a qualified speed below `1.0` is a proposal, not a
   validated mapping. An explicit numeric `speed` takes precedence; conflicting
   pace text is not applied.
3. Do not translate tone/emotion into text changes, and do not infer accent or
   language from vague prose. A future accent mapping may select a reviewed
   local voice only when an exact locale/voice match exists and does not
   conflict with explicit `language` or `voice`. Otherwise leave the default
   selection intact.
4. Ignore unrecognized or unsupported instruction parts and still return
   audio, as proposed in the issue. Distinguish `applied`, `partially_applied`,
   and `unsupported`; never report `applied` merely because the request was
   accepted.
5. For requests containing instructions, disclose that status in a
   non-sensitive response header (for example,
   `X-Speech-Instructions-Status`). Do not echo instructions or input text.
   Keep the response body as audio so existing binary SDK clients remain
   usable. Document that callers needing the header should inspect raw
   response metadata; ordinary SDK calls primarily expose the audio body.

Examples (illustrative until tested):

| Request | Proposed result |
| --- | --- |
| `instructions="speak slower"`, no explicit `speed` | Apply only if the selected backend's deterministic pace mapping has been qualified; return `applied`. |
| `instructions="speak slowly in a warm tone"` | Apply a qualified pace mapping only; leave tone unchanged and return `partially_applied`. |
| `instructions="sound cheerful with a French accent"` with no reviewed matching voice | Generate baseline audio and return `unsupported`; do not change the spoken words or claim the requested style. |
| Explicit `speed=1.2` plus `instructions="speak slower"` | Keep the explicit speed, ignore the conflicting pace request, and report partial/unsupported status accurately. |

Main risks are false-positive parsing, contradictory controls, users mistaking
best effort for guaranteed fidelity, changing output quality with post-process
speed control, and future SDK changes. Keep parsing bounded and deterministic,
avoid logging instruction text, and require audio review in both English and
German before enabling any mapping.

## Backward compatibility and rollout

Prefer a **default-off compatibility setting** on the existing SDK path, rather
than changing the current request model globally. The SDK fixes the endpoint
suffix to `/audio/speech`; a configuration-gated mode lets an operator opt in
without changing the URL. With the mode off, preserve strict unknown-field
rejection, existing defaults, local engine/voice identifiers, error bodies,
fallback behavior, and response format. Existing Open WebUI configuration and
any other current callers should require no changes.

Do not silently map OpenAI model names to local engines or claim that a local
voice is equivalent to an OpenAI voice. Treat `GET /v1/audio/engines` as a
project-specific discovery extension. Record a sanitized request/response
baseline for existing clients before changing any contract. Roll out only
after SDK and existing-client tests pass against the same approved deployment
configuration; production installation, TLS, credentials, and activation
require separate approval.

## Validation plan

Use the real Python SDK at the pinned revision against a local test server or
mocked HTTP transport first; do not call OpenAI's hosted service. Record the
SDK package/revision and test both synchronous and asynchronous clients.

- Run ordinary `audio.speech.create` calls with an explicit local model and
  voice, and assert the SDK receives complete MP3/WAV bytes and the expected
  content type. Also exercise `with_raw_response` to inspect request IDs and
  any compatibility-status header.
- Test accepted and unsupported `instructions`, including pace, tone, accent,
  conflicting explicit speed/voice/language, empty strings, and long inputs.
  Assert audio is still returned for unsupported instructions in best-effort
  mode and that neither instructions nor input text appear in logs/errors.
- Cover English and German on every engine that is actually enabled and
  approved; cover `en-GB` only when its configured voice is available. Compare
  language detection and explicit-language behavior with existing clients.
- Test each supported output format, actual MIME/container bytes, default
  format, and rejection of unsupported formats. Do not mark Opus/AAC/FLAC/PCM
  supported until the necessary encoder/runtime is verified.
- Exercise `stream_format="sse"` and `"audio"` plus SDK
  `with_streaming_response`. Verify unsupported protocol streaming is rejected
  clearly until implemented; separately confirm that client-side response
  streaming is not mistaken for progressive synthesis.
- Verify auth and error behavior: missing/wrong bearer token, invalid schema,
  request body over 32 KiB, segment/input boundaries, output-size boundary,
  unavailable engine/voice, capacity exhaustion, timeout, and internal
  failure. Assert status, safe body, request ID, and SDK exception type/body.
- Test timeout overrides, disconnect/cancellation during synthesis, and a
  subsequent successful request. Confirm worker termination, semaphore
  release, and temporary-file cleanup. Repeat native macOS tests because
  mocked tests do not qualify installed voices or audio encoders.
- Run the current Open WebUI integration and any in-repository clients against
  a test instance; compare their request shapes and playback with the baseline.
  Before any production test, separately verify the deployed version, TLS
  boundary, approved credentials, and rollback procedure.
- Keep the frontend contract covered by
  `frontend/tests/e2e/engine-discovery.spec.js` and
  `frontend/tests/e2e/speech.spec.js`: verify legacy discovery fallback,
  optional request fields, error-detail display, engine/fallback headers,
  playback, and download through the `/api` proxy.

Existing focused evidence is in `backend/tests/test_models.py`,
`backend/tests/test_api.py`, `backend/tests/test_speech_contract.py`, and
`backend/tests/test_phonon_api.py`. These tests are mocked/source-level evidence,
not proof of live SDK or deployment compatibility.

## Estimate and open decisions

Rough implementation estimate after the target is confirmed:

- **2–4 engineering days** for an opt-in subset: SDK request/response contract
  tests, bounded instruction parser for explicitly supported controls, status
  headers, and compatibility documentation.
- **Additional 1–3 days per output-format/error-contract expansion**, after
  codec availability and backward-compatibility decisions are settled.
- **Progressive server-side streaming, OpenAI model/voice parity, and custom
  voice creation are separate work**; the current runtime evidence is
  insufficient to estimate them or claim they are achievable.
- Native macOS audio review and deployment qualification need separate
  environment access and approvals; they are not included in the estimates.

Resolve before implementation:

1. Is the target still the pinned Speech API contract given its announced
   2027-01-06 model shutdown, or should a separate Realtime API proposal take
   priority?
2. Which engine and exact local voice/model assets are approved for deployment?
   Current repository documentation does not approve Phonon assets.
3. Should compatibility mode be per deployment or per request, and which
   existing clients must remain on the current strict contract?
4. Which exact pace phrases and mappings, if any, are acceptable? Who reviews
   and qualifies English/German audio?
5. Are extra status headers sufficient disclosure for clients, or is another
   documented client-facing mechanism required?
6. Which additional formats and streaming modes are required, and what are the
   exact output/event contract and resource budgets?
7. What production TLS/proxy configuration and rollback process will be used?

## References

- [TextToSpeech request model at baseline](https://github.com/Code-Omega-Solutions/TextToSpeech/blob/b93cea0209eb0e60f0f0340fa40248501a233de9/backend/app/models.py)
- [TextToSpeech API routes at baseline](https://github.com/Code-Omega-Solutions/TextToSpeech/blob/b93cea0209eb0e60f0f0340fa40248501a233de9/backend/app/routers.py)
- [TextToSpeech app/request boundaries at baseline](https://github.com/Code-Omega-Solutions/TextToSpeech/blob/b93cea0209eb0e60f0f0340fa40248501a233de9/backend/app/main.py)
- [TextToSpeech service and engines at baseline](https://github.com/Code-Omega-Solutions/TextToSpeech/blob/b93cea0209eb0e60f0f0340fa40248501a233de9/backend/app/services.py)
- [TextToSpeech Phonon adapter at baseline](https://github.com/Code-Omega-Solutions/TextToSpeech/blob/b93cea0209eb0e60f0f0340fa40248501a233de9/backend/app/phonon.py)
- [TextToSpeech configuration at baseline](https://github.com/Code-Omega-Solutions/TextToSpeech/blob/b93cea0209eb0e60f0f0340fa40248501a233de9/backend/app/config.py)
- [TextToSpeech backend README at baseline](https://github.com/Code-Omega-Solutions/TextToSpeech/blob/b93cea0209eb0e60f0f0340fa40248501a233de9/backend/README.md)
- [TextToSpeech browser speech client at baseline](https://github.com/Code-Omega-Solutions/TextToSpeech/blob/b93cea0209eb0e60f0f0340fa40248501a233de9/frontend/app.js)
- [TextToSpeech browser contract tests at baseline](https://github.com/Code-Omega-Solutions/TextToSpeech/tree/b93cea0209eb0e60f0f0340fa40248501a233de9/frontend/tests/e2e)
- [OpenAI Python SDK speech request parameters](https://github.com/openai/openai-python/blob/5c20f8bd4d071acec2af5d793534944cd8c0b201/src/openai/types/audio/speech_create_params.py)
- [OpenAI Python SDK speech resource](https://github.com/openai/openai-python/blob/5c20f8bd4d071acec2af5d793534944cd8c0b201/src/openai/resources/audio/speech.py)
- [OpenAI Python SDK timeout and retry defaults](https://github.com/openai/openai-python/blob/5c20f8bd4d071acec2af5d793534944cd8c0b201/src/openai/_constants.py)
- [OpenAI Python SDK error handling](https://github.com/openai/openai-python/blob/5c20f8bd4d071acec2af5d793534944cd8c0b201/src/openai/_exceptions.py)
