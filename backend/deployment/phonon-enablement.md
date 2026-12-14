# Phonon production enablement

This procedure enables the Phonon engine in the existing authenticated
production backend. It is separate from the native-only release in
[macos-release.md](macos-release.md) and requires explicit operator approval
for private, non-commercial use. Do not proceed if the intended use or network
boundary differs.

## Service identity and network boundary

- The backend launchd label remains `com.codeomega.texttospeech`.
- Ollama is managed by its vendor service, `com.ollama.ollama`; configure the
  backend to call it through a loopback URL. Do not register a second
  `ollama serve` listener.
- Keep the legacy custom label
  `com.example.private-speech-studio-phonon` quarantined. If a separate
  first-party launchd service is ever required, its label must start with
  `com.codeomega.` and must be qualified to avoid a duplicate Ollama listener.
- Ollama's API is unauthenticated. Prefer binding it to `127.0.0.1:11434`.
  If it binds to all interfaces, verify that an external trusted network or
  firewall restricts port 11434 before proceeding. The backend setting must
  still use a loopback URL.

## Model and voice qualification

The application requires a protected, explicit approval record for `en-US` and
`de-DE`; `en-GB` is optional for older profiles and is included for UK English.
The record pins each model tag and digest and only exposes its listed voices.
Never infer approval from a model being installed.

The model pins and candidate voices checked on 2026-12-14 were:

| Locale | Ollama model | Digest | Approved voice |
|---|---|---|---|
| `en-US` | `phonon:latest` | `sha256:58f58601e4e83c6d5c06f87ca91071e0a9acfd6d169515fd8eb3da27965b990e` | `default` |
| `en-GB` | `phonon:latest` | `sha256:58f58601e4e83c6d5c06f87ca91071e0a9acfd6d169515fd8eb3da27965b990e` | `Freya` |
| `de-DE` | `phonon:40m-de` | `sha256:024449ea0a54272832611a4c38a16c3b2c8e67752a2e1a2fd0c4350b3561a905` | `default` |

Ollama reported speech capability for both models. Direct loopback
qualification returned valid PCM for the UK voice `Freya` and the German
default voice. The UK voice is listed in the Gradium voice catalog as UK
English; the voice catalog revision embedded by the Ollama models is
`da6c9ec0d47be8df5c87c730a3aa97187f3229c3`. This is model-level
qualification only; complete application qualification is required before
production activation.

The English 31M model and the voice catalog are Apache-2.0. The German 40M
model is CC BY-NC 4.0 and may only be used for non-commercial purposes. Verify
the current model and voice terms and digests before each new approval:

- https://ollama.com/library/phonon
- https://ollama.com/library/phonon:40m-de
- https://docs.ollama.com/capabilities/speech
- https://huggingface.co/gradium/phonon-voices
- https://creativecommons.org/licenses/by-nc/4.0/

## Alternative local `ptts` runtime with Q4K

The backend can run Gradium's official `ptts` Python runtime in-process. This
mode does not call Ollama or expose a separate inference server. The currently
reviewed multilingual candidate is the gated
[`gradium/phonon-40m-multilingual`](https://huggingface.co/gradium/phonon-40m-multilingual)
repository at revision
`6cd789ef4d045ecaaf164e8c49483f90f7346c48`; its `model.q4k.gguf` artifact is
the Q4K candidate. It is CC BY-NC 4.0, so use remains restricted to private,
non-commercial evaluation. Confirm Hugging Face account access and review the
current license and repository contents before downloading. The GGUF artifact
is not an MLX model; this integration uses the official `ptts` runtime rather
than attempting a manual conversion.

1. Use `uv sync --locked` in the release's `backend/` directory to create the
   isolated environment. Download the required model/config/tokenizer files
   for the exact revision into a dedicated model directory outside the
   repository. Do not copy a Hugging Face token into the release or approval
   file.
2. Verify the Q4K file is named `model.q4k.gguf`, is a regular non-symlink file,
   is owned by the service user, and is not group/world writable. Compute its
   lowercase SHA-256 digest and verify it against the pinned revision's
   artifact metadata.
3. Create the protected approval JSON with both `en-US` and `de-DE` model
   records using the exact tag
   `hf://gradium/phonon-40m-multilingual@6cd789ef4d045ecaaf164e8c49483f90f7346c48`,
   the verified `sha256:` digest of `model.q4k.gguf`, the license and complete
   provenance, plus only independently qualified public voice identifiers.
   The record remains private, owned by the service user, mode `0600`.
4. Configure the staged backend with
   `TTS_PHONON_RUNTIME=ptts`, `TTS_PHONON_MODEL_PATH` set to the absolute model
   directory, the pinned `TTS_PHONON_MODEL_ID`, `TTS_PHONON_QUANT=q4k`,
   `TTS_PHONON_THREADS=4`, `TTS_PHONON_APPROVAL_FILE` set to the protected
   approval file, and `TTS_PHONON_ENABLED=true`. Leave
   `TTS_PHONON_SERVER_URL` unset. Preserve authentication, the current
   host/port, and all unrelated service settings.
5. Before production activation, verify readiness, unauthenticated rejection,
   authenticated engine/voice discovery, and bounded authenticated WAV/MP3
   synthesis in German and English. Compare output quality and latency for the
   intended use cases; do not treat successful model loading as quality
   qualification. Keep any existing production backend active until these
   checks pass.

For a separate local English `phonon:31m-en` and German `phonon:40m-de`
checkpoint pair, use
[phonon-q4k-local-reconstruction.md](phonon-q4k-local-reconstruction.md).
Those models require per-language paths and pinned model IDs. The German
checkpoint is CC BY-NC 4.0 and remains restricted to non-commercial use.

## Enable

1. Confirm the deployment is private and non-commercial, the external network
   boundary is trusted, the configured Ollama endpoint is loopback, and the
   exact approved model digests and voices match `/api/tags` and `/api/show`.
   Do not pull or replace model tags during activation.
2. Create a per-user approval JSON file outside the repository. Set its
   ownership to the service user, mode `0600`, and store no credentials in it.
   Include `status: approved`, `intended_use: private-noncommercial`, exact
   model tags and `sha256:` digests, license and provenance fields, and only
   the voices selected by the operator. The loader rejects symlinks,
   group/world-writable files, incomplete provenance, unpinned digests, and
   unsupported locale keys.
3. Use a staged backend release and per-release Python environment following
   `macos-release.md`. Run the repository tests and live Phonon qualification
   against the staged app before changing production. Do not include an API
   key in command arguments or logs.
4. Back up the current production plist with mode `0600`. Atomically update
   only its non-secret settings to set `TTS_DEFAULT_BACKEND=phonon`,
   `TTS_PHONON_ENABLED=true`, `TTS_PHONON_SERVER_URL=http://127.0.0.1:11434`,
   and `TTS_PHONON_APPROVAL_FILE` to the protected approval file. Preserve
   authentication, the credential-file setting, the current host/port, and
   all unrelated service settings. Keep the existing backend label
   `com.codeomega.texttospeech`.
5. Restart only the existing backend launchd label. Use the listener PID and
   release working-directory checks in `macos-release.md`; do not compare
   `ps`'s executable text with the venv `bin/python` symlink path. Verify
   `/healthz` and `/readyz` succeed, unauthenticated speech is rejected, and
   authenticated WAV synthesis succeeds for `en-US`, `en-GB`, and `de-DE`.
   Confirm the response reports Phonon with no fallback and that `en-GB` uses
   the approved UK voice. Unsupported languages continue to fail rather than
   silently falling back. General English detection still resolves to
   `en-US`; clients must explicitly request `en-GB` for UK English.

## Rollback

On any failed check, restore the backed-up production plist atomically with
`TTS_DEFAULT_BACKEND=macos-say` and `TTS_PHONON_ENABLED=false`, remove the
Phonon endpoint and approval-file settings, and restart only
`com.codeomega.texttospeech`. Verify `/readyz` and authenticated native
synthesis. Do not stop or rename the vendor-managed Ollama service, restore
the legacy custom Phonon launch agent, delete models, or delete the protected
approval file without separate authorization.

The current implementation exposes one approved UK voice only. The broader
selectable UK/German speaker catalog and gender filtering remain scoped to
issue #20 and are not part of this enablement.
