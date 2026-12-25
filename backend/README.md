# macOS speech backend

This directory contains the recovered Python backend and its mocked tests.
There are no checked-in virtual environments, credentials, runtime data, or
host-specific launch scripts. Recovery and these setup helpers do not authorize
changing a running service, registering a new one, or publishing a release.
For an explicitly authorized release to the existing macOS deployment, follow
the [macOS backend release procedure](deployment/macos-release.md); deployment
authorization and native qualification remain separate gates.

## Requirements and clean-checkout setup

The speech runtime requires macOS 13 or newer on Apple Silicon or Intel, Python
3.11 or newer, `uv`, the macOS `/usr/bin/say` command, and `ffmpeg` with the
required MP3/WAV encoders on `PATH`. The repository's mocked tests can run on
Linux; they do not qualify the native macOS runtime.

From a fresh checkout, review this guide, then run the dependency-locked setup
and mocked tests from `backend/`:

```sh
uv sync --locked --dev
uv run pytest
```

`uv sync` changes only the project's local Python environment. It does not
install macOS tools, voices, or a service, and does not change an existing
system Python or running application. The setup helper below is an optional,
separate path when an operator wants an isolated managed runtime environment.

## Read-only prerequisite check

The checker reports platform, architecture, tool, voice, configuration,
credential-access, destination, disk, and port diagnostics. It does not install
anything, write configuration, or synthesize speech. Run it from this directory:

```sh
python3 prerequisites.py
python3 prerequisites.py --json
```

Exit status `0` means all required checks passed, `1` means one or more
prerequisites need attention, and `2` means inspection could not complete.
Review each diagnostic and remediation; a successful check is not a native
qualification or release approval.

## Optional isolated setup and recovery

Setup is plan-first. Create the intended parent directory yourself, then ask for
a plan without `--accept`:

```sh
mkdir -p "$HOME/.local/share/texttospeech"
python3 setup.py --destination "$HOME/.local/share/texttospeech/backend-venv"
```

Review the action, destination, blockers, and exact plan ID printed by the
helper. Only if the plan is acceptable, explicitly accept that ID:

```sh
python3 setup.py --destination "$HOME/.local/share/texttospeech/backend-venv" --accept <PLAN_ID>
```

The helper rechecks the plan before it acts and installs only locked Python
dependencies into that dedicated destination. It will not overwrite an existing
destination or modify system Python, install `ffmpeg`, change macOS settings,
create credentials, register services, or start/stop a service. Do not approve a
plan you have not reviewed. A plan-only invocation is check-only; `--json` is
available on either invocation for machine-readable output.

If a plan is blocked, use the named remediation and rerun the checker. Missing
system tools, codecs, or voices require separate operator action through
approved channels; this helper does not install them. If a plan becomes stale,
or a prerequisite changes before acceptance, generate and review a new plan
rather than reusing an old ID. If another setup holds the destination lock, let
it finish and then rerun the plan. A compatible environment matching the current
lockfile is reported as a no-op on rerun.

On an installation failure, artifacts created by that attempt are removed and
the helper reports failure; it does not roll back or remove pre-existing
content. If dependencies installed but post-checks still find an external
prerequisite missing, the environment can remain in place and the result is
reported as incomplete. Review the diagnostics, resolve only the missing
prerequisite, rerun the read-only check, then request a fresh plan. Never point
the helper at a shared or existing environment.

## Credentials and service operation

Bearer authentication is enabled by default. Choose exactly one server-side
credential source:

- Set `TTS_API_KEY` through the process supervisor's protected environment; or
- Set `TTS_API_KEY_FILE` to an existing regular UTF-8 file owned by the service
  user, mode `0600` (no group/other access), containing a nonempty credential
  of at most 4096 bytes and optionally one trailing newline.

Do not set both variables. The backend does not create, display, rotate, or
overwrite credentials. Keep secret values outside the repository and logs. A
missing, empty, unreadable, insecure, symlink, or malformed file prevents use.
The checker reports credential accessibility without printing the secret.
Provisioning and rotation remain operator responsibilities.

The backend defaults to `127.0.0.1:8000`. For the private Open WebUI R&D setup,
`TTS_HOST=0.0.0.0` binds the service to all interfaces. This exposes port 8000
to every network that can route to the host. Bearer authentication does not
encrypt HTTP traffic; restrict access with a trusted private network or
firewall, and do not expose this listener to untrusted networks. Health
(`/healthz`) is distinct from readiness (`/readyz`), which verifies runtime
dependencies and required voices. The speech endpoint is
`POST /v1/audio/speech`. The API enforces a 32 KiB encoded-request limit while
reading the body and has no fixed 5,000-unit text limit. It also applies bounded
concurrency, timeout, output, and per-request temporary-storage limits.

Requests containing only Markdown markers, such as `*` or `---`, return 100 ms
of silent audio in the requested format. Their `X-Speech-Backend` header is
`silence`; normal speech still uses the selected engine. The selected engine
must be enabled, but its runtime and requested voice are not used for silence.
Empty or whitespace-only input remains invalid.

CommonMark fenced and indented code blocks, including those in lists and
blockquotes, are replaced with a short English or German spoken description.
Recognized fence labels identify Python, JavaScript, TypeScript, or shell;
other labels and indented blocks receive a generic description. A simple Python
`print` call is identified structurally; other code is not semantically
summarized. Code is never executed or sent to a summarization service.
An unclosed fence extends to the end of its containing block, and indented
prose may be treated as code under CommonMark rules. Inline code retains its
existing handling. Inputs exceeding the Markdown nesting limit are rejected
with HTTP 422 rather than risking incomplete code-block detection.

When no language is specified, short inputs use `TTS_DEFAULT_LANGUAGE`; longer
inputs use language detection after code blocks are removed. A code-only input
uses the default language and speaks its code-block description. An unsupported
detection falls back to `en-US`.
Explicit supported languages bypass detection; unsupported explicit languages
remain invalid.

For Open WebUI's OpenAI-compatible TTS engine, select `macos-say` or an enabled
`phonon` engine in the existing model field. Open WebUI does not send a language
field. Detection runs when text has at least
`TTS_MIN_DETECTION_CHARS` alphabetic characters (default `20`); shorter text
uses `TTS_DEFAULT_LANGUAGE` (default `en-US`). An authenticated
`GET /v1/audio/engines` response lists configured engines, supported languages,
and public voice identifiers for clients that support discovery.

German (`de-DE`) and US English (`en-US`) voices are required. Defaults are
`Anna (Deutsch (Deutschland))` and `Samantha`; British English (`en-GB`,
default voice `Daniel`) is optional. Verify the host inventory with
`/usr/bin/say -v '?'` and `python3 prerequisites.py`. If a required voice is
unavailable, install or select it through macOS voice settings, or set the
corresponding `TTS_VOICE_DE_DE`, `TTS_VOICE_EN_US`, or `TTS_VOICE_EN_GB` value
to an installed voice. Rerun the checker; an optional voice missing does not
block readiness.

`service/com.example.texttospeech.plist` is a review-only per-user launchd
example. It contains placeholders for the operator's own paths, references a
protected credential file, binds to loopback, and does not start at load. Review
and adapt it only after native qualification and deployment approval. The
repository does not register or activate it. Do not use this sample to alter a
running service.

For removal, first stop only a service that you deliberately registered, using
the service manager and identity you chose. Then remove only the dedicated
managed environment and private configuration/data you created for this
instance. Preserve shared environments, source files, credentials that are
still in use, system packages, and unrelated services. Setup does not remove
those resources.

## Phonon speech option

The serving application defaults to native `macos-say`. Phonon is optional and
disabled by default. No model or voice assets or identifiers are approved by
this repository, and the checked-in deployment template does not configure a
Phonon endpoint. Do not enable Phonon or use assets until their exact identity,
provenance, applicable terms, intended-use permission, target compatibility,
and trusted service path have been reviewed.

When explicitly enabled with reviewed local configuration, Phonon uses a
configured runtime and approved model/voice record. The default runtime,
`TTS_PHONON_RUNTIME=ollama`, uses a loopback Ollama speech endpoint. Each
English and German model record must include a `digest` field containing the
reviewed model's lowercase `sha256:`-prefixed 64-digit digest. The service
compares it with installed Ollama model metadata before discovery or synthesis.
The adapter requires Ollama 0.40.18 or newer and submits speech using the
digest-addressed local manifest rather than a mutable tag. An older or
incompatible service is unavailable; digest-addressed model manifests must
already be present in its local store.

Optional `models_q4` and `voices_q4` approval sections must name the same
locales already present in the ordinary approval record. Q4 discovery checks
the approved model identity and speech capability; an unavailable Q4 model
does not authorize its voices. When no voice is supplied, the original
approved default remains in use. A specifically selected voice unavailable
in either eligible catalog returns 503.

For the 26 issue-31 UK and German voices, optional `voice_metadata` in engine
discovery supplies a display name, gender and source catalog ID. Metadata is
from the [Gradium voice catalog](https://huggingface.co/gradium/phonon-voices)
at revision `48cc4f312168a83651a71485b58640f09ad4bc36`; it describes the
catalog entry, not verification of the bytes behind a locally named voice.
It never approves or installs voices. `GET /v1/audio/engines?gender=male`
or `?gender=female` returns only voices with known matching metadata; omitted
or `all` leaves the catalog unchanged. Unknown genders are excluded from
filtered results.

The optional `TTS_PHONON_RUNTIME=ptts` mode runs the official `ptts` Python
runtime in-process instead of calling Ollama. For one checkpoint shared by
English and German, set an absolute `TTS_PHONON_MODEL_PATH` and a pinned
`TTS_PHONON_MODEL_ID`. For separate checkpoints, set
`TTS_PHONON_MODEL_PATH_EN_US`/`TTS_PHONON_MODEL_ID_EN_US` and
`TTS_PHONON_MODEL_PATH_DE_DE`/`TTS_PHONON_MODEL_ID_DE_DE`; `en-GB` uses the
English checkpoint. Model IDs may pin an exact Hugging Face revision or an
Ollama registry manifest digest. Set `TTS_PHONON_QUANT=q4k` or `q8`; do not
set `TTS_PHONON_SERVER_URL` in this mode. `TTS_PHONON_THREADS` bounds the
runtime's CPU thread count (default `4`). Each approval record's language
model ID must match its configured model, and its digest must match that
language's local quantized weight file. The runtime rejects symlinked or
group/world-writable weights and checks their SHA-256 before engine discovery.
Q4-specific voice approvals apply only when the configured PTTS model ID and
Q4K weight digest match the Q4 approval record. PTTS discovery also requires
the approved voice's nonempty local embedding file; presence alone does not
validate its contents. Ollama does not provide equivalent voice inventory
verification here, so its approved voices may still fail at synthesis.

The repository includes a local Ollama-Safetensors reassembly helper; use the
official ptts quantizer from its pinned source tag to produce Q4K GGUF. The
GGUF is not an MLX model. See
[the detailed local conversion guide](deployment/phonon-q4k-local-reconstruction.md)
for the verified GlaDOS cache layout, checks, and qualification steps. Keep
gated-model credentials and model assets outside the repository. Review the
exact checkpoint license and intended use before enabling either runtime.

Existing approval records without these digests become unavailable after an
upgrade. An operator must independently verify each installed identity against
the reviewed asset, then update the private approval record before enabling
Phonon again. A digest alone does not establish permission to use an asset.
Requests remain authenticated at the backend. Input segmentation, response
bytes, and time are bounded; complete PCM output is converted through the
existing WAV/FFmpeg path for the requested format and speed. Missing or
unavailable Phonon prerequisites return a safe 503 without fallback. A retired
`fish-speech` selection also returns 503 without falling back to Phonon or the
configured default.

Authenticated `GET /v1/audio/engines` reports configured public engine
identifiers, availability, supported locales, and public voice identifiers
without exposing credentials or private runtime paths. `/readyz` checks only
the native macOS baseline; it does not require Fish or Phonon assets or
services. The Fish runtime, managed process, and launcher have been removed.

## Historical Fish engine and fallback notes

> **Historical only:** The following Fish settings and behavior describe the
> retired prototype. Fish is not a supported runtime option; do not use these
> instructions to configure or operate this checkout. The record is retained
> for audit history. See the Phonon boundary above and the historical Fish
> feature materials for context.

The serving prototype defaults to `macos-say`. `fish-speech` is an optional
separately managed engine and remains disabled unless an operator configures
`TTS_FISH_ENABLED=true`, a loopback-only `TTS_FISH_SERVER_URL`, exact artifact
approval, and all four qualified German/English male/female reference voices.
Fish reuses the protected `TTS_API_KEY`/`TTS_API_KEY_FILE` bearer credential by
default, so the prototype does not require a second user-managed secret. An explicit
`TTS_FISH_API_KEY` or `TTS_FISH_API_KEY_FILE` remains available for a separately
authorized internal deployment. `TTS_FISH_REQUEST_TIMEOUT_SECONDS` bounds
upstream requests. Do not configure Fish to call an unreviewed remote host.

The adapter sends bounded MessagePack requests to the configured Fish service
and accepts validated WAV audio. The existing encoder handles MP3 output and
speed conversion. For a selected reference it requests Fish's in-memory
conditioning cache. The cache lasts only for the worker's lifetime; restarting
or unloading the worker clears it, and changed references require a restart.
Fish weights, codecs, runtime packages, and voices are not
bundled or downloaded by the speech API. Select and install an exact candidate
only after its checkpoint-specific terms, voice provenance, target capacity,
and permitted use have been reviewed. Private use does not waive these checks.

`GET /v1/audio/engines` is authenticated and read-only. It reports configured
engine identifiers, availability, supported English/German locales, and public
voice identifiers; it never exposes credentials or private runtime paths. The
repository speech interface discovers these choices through its same-origin
server-side proxy. By default an unavailable engine returns 503 rather than silently
substituting another engine. Legacy `model=vibevoice` requests also return 503;
the serving application does not create or start the old VibeVoice worker.
`/readyz` remains based on the macOS baseline and reports optional Fish status
separately. Historical private VibeVoice evaluation materials are not a serving
backend or deployment authorization.

The prototype has been designed for parallel deployment. Review a separate
install plan and port before adding a service. Do not stop or reconfigure an
existing healthy speech service as part of this prototype.

### Opt-in headroom-first native fallback

When `TTS_DEFAULT_BACKEND=fish-speech` and reference approval is enabled,
requests without a voice use the approved `de-female` or `en-female` profile
for `de-DE` or `en-US`, respectively. Explicit voice choices still take
precedence. With native fallback enabled, an unavailable profile or a locale
unsupported by Fish (such as `en-GB`) can use `say`.

`TTS_FISH_OPPORTUNISTIC=true` changes valid neural selections to best effort.
If Fish is disabled, busy, resource-denied, unavailable, or times out within
its attempt budget, native `say` uses the resolved language and its configured
default voice. The neural voice preference is ignored. This also applies to
valid legacy `vibevoice` selections, without reviving that worker. Invalid
input, authentication failures, cancellation and output-size errors still fail.
Native failure is not disguised as success.

Responses identify actual `X-Speech-Backend` and `X-Speech-Fallback`; safe reason
codes are logged without speech text or private runtime details. Both attempts
share the overall request deadline, with up to 10 seconds (half the total for
short limits) reserved for native synthesis. This is not a guarantee of speech
success if the native prerequisites or overall host capacity are unavailable.

With Fish disabled the flag works without a model installation. With Fish
enabled it additionally requires a reviewed `TTS_FISH_WORKER_COMMAND`: a JSON
argv list whose executable is an absolute POSIX path, and the launcher must
require an approval manifest with an exact clean source-checkout revision/tree,
every model file, every codec file, the tracked runtime entrypoint hash, the
fixed loopback serving contract, and exact terms before exec. Clean means no
tracked, untracked, or ignored source files; runtime files cannot be supplied
from an ignored or dirty checkout. The approval manifest is also rejected when
it is group- or world-writable on POSIX. There is deliberately no
bundled approved manifest. Do not put credentials in argv. A private operator
launcher must use pre-reviewed local artifacts, the configured authenticated
loopback MessagePack/WAV interface, and must not daemonize or move model
processes out of its process group. An MLX OpenAI-compatible server is not
automatically compatible. Do not point the managed policy at an independently
running service: an already listening origin or uncertain connection probe
denies worker launch.

The manifest's `runtime` object is an exact binding, not descriptive metadata:
it records the `tools/api_server.py` SHA-256, `tts` mode, loopback host, one
worker, MPS device, half precision, offline mode, maximum text length, decoder
configuration, and decoder-relative path. The launcher compares every value
with its fixed argv and environment before starting the process.
The approved reference root is separate from the clean Fish source checkout.
The launcher revalidates its four WAV/`.lab` pairs and runs Fish with that root
as its working directory, while the pinned source checkout is supplied through
`PYTHONPATH`; this preserves Fish's relative reference lookup without adding
private reference files to the source tree.

| Setting | Default | Meaning |
| --- | --- | --- |
| `TTS_FISH_OPPORTUNISTIC` | `false` | Explicit opt-in; strict behavior otherwise unchanged |
| `TTS_FISH_ARTIFACT_MANIFEST` | unset | Operator-only exact source/artifact/terms manifest path |
| `TTS_FISH_REFERENCE_MANIFEST` | unset | Operator-only four-way WAV/transcript/dataset-terms manifest path |
| `TTS_FISH_REFERENCE_ROOT` | unset | Private reference-data root containing exact `references/<id>` files; separate from the clean Fish source checkout |
| `TTS_FISH_ARTIFACTS_APPROVED` | `false` | Exact approval manifest gate; keep false until terms and hashes are reviewed |
| `TTS_FISH_REFERENCES_APPROVED` | `false` | Four-way dataset-terms reference gate; keep false until WAV/transcript hashes and permission basis are complete |
| `TTS_FISH_GERMAN_MALE_ONLY` | `false` | Expose and default to `de-male` for German Fish requests; reject explicit `de-female` requests without altering the approved manifest or English voices |
| `TTS_FISH_WORKER_COMMAND` | unset | Operator-only local argv; no shell expansion |
| `TTS_FISH_WORKER_PEAK_MEMORY_BYTES` | `17179869184` | 16 GiB monitored process-group RSS budget |
| `TTS_FISH_STARTUP_MEMORY_BYTES` | unset | Cold-start allowance added to reserve; defaults to full worker budget. A positive override no greater than the worker budget permits more aggressive startup without changing runtime limits |
| `TTS_FISH_MEMORY_RESERVE_BYTES` | `12884901888` | 12 GiB available-memory reserve while loaded |
| `TTS_FISH_IDLE_TIMEOUT_SECONDS` | `30` | Unload idle worker |
| `TTS_FISH_COOLDOWN_SECONDS` | `30` | Delay restart after unload/failure |

Cold start requires reserve plus the whole worker budget. Only one neural
attempt runs; at least two total synthesis permits are required so a waiting
neural request cannot consume all native admission. The worker starts lazily at
nice level 19 in a separately owned process session. The monitor polls every
0.25 seconds between probes, including while loading and idle, and fails closed
on unreadable measurements. It stops only the process group it created on
pressure, cancellation, timeout, idle expiry or application shutdown. Unverified
termination logs an error and disables neural restart. Discovery and readiness
never launch the worker and native baseline readiness remains independent.

These are sampled safety controls, not OS-enforced physical/GPU memory limits:
macOS available memory uses free/inactive/speculative pages; summed process-group
RSS can double-count shared pages and may omit Metal allocations. Probes have
their own finite timeouts, so eviction is not instantaneous. Exact native
unified-memory behavior, model footprint, load time and speech quality must be
qualified before enablement. Offline model environment flags prevent supported
libraries' automatic fetching, but a reviewed launcher must itself prohibit
downloads; this is not network sandboxing.

The implemented policy remains distinct from pending model, reference, and
native deployment gates.

For documentation-only distribution and local asset preparation, see
[Prepare private Fish voice references](voice-preparation.md). The optional
private companion repository contains sanitized documentation/source metadata
and explicitly authorized non-sensitive checkpoint backups with provenance,
license and hash records, not voice datasets, recordings, transcripts,
credentials or approvals.
Private GitHub visibility is not permission to re-host data or clearance to
share generated voice-conditioned audio.

## Qualification and release gates

Mocked Linux checks validate code paths and fixtures only. They are not evidence
of native macOS qualification, voice availability on a target host, operational
readiness, deployment authorization, or release approval. Native qualification
must be performed and reviewed on the supported macOS environment without
claiming success from mocks.

The root [proposed custom attribution license](../LICENSE) applies only to
project-owned material. Its use, rights to recovered source, third-party
notices, and release history require separate legal, ownership, and source-rights
review. A clean dependency audit does not clear recovered source or the
separately published frontend image. The custom license is not an OSI-approved
standard license; its presence does not authorize release. Review the reachable
history before release; legal approval, rights to recovered materials, native
qualification, and deployment/release authorization remain separate gates.
See the [third-party notices](../THIRD_PARTY_NOTICES.md) and
[source offer](../SOURCE_OFFER.md) for the distribution inventory and source
fulfillment requirements.
