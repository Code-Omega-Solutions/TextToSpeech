# Reconstructing local Phonon checkpoints as Q4K GGUF

This runbook documents how to derive ptts-compatible Q4K checkpoints from
Phonon Safetensors shards already present in an Ollama model store. It does not
train a model, download gated weights, or change a production service. Keep the
existing backend active until the staged artifacts pass functional and
subjective quality checks.

## What was verified on 2026-12-15

GlaDOS has explicit local Ollama tags for the English and German models:

| Ollama tag | Local manifest digest | Language | Terms |
|---|---|---|---|
| `phonon:31m-en` | `sha256:6667dd188d2e30e1448b0476ccbd36bdc8802225a848541d5049f450e2a983e0` | English | Apache-2.0 |
| `phonon:40m-de` | `sha256:024449ea0a54272832611a4c38a16c3b2c8e67752a2e1a2fd0c4350b3561a905` | German | CC BY-NC 4.0; non-commercial use only |

Ollama reports these cached models as Safetensors-backed MLX models. Their
tensor layers are not single checkpoint files: `31m-en` has 186 individual
single-tensor Safetensors blobs, and `40m-de` has 223. All inspected tensor
names are unique; their dtypes are BF16 or F32. Both sets include a
`voices.default` tensor. The manifests also contain a Gradium model config and
tokenizer JSON. This makes local reassembly plausible without requesting the
gated German weights from Hugging Face; it does not waive the model's license
or provide access to any uncached gated files.

The public English model's standard `tokenizer.json` is the cached JSON blob
with SHA-256
`691a00068fa7b989f2f3e5ae5daa2d1a5bb319f2d5360deafcfb19a8bb6e7936`.
The English manifest also contains the separate, versioned
`tokenizer.5.0.0.json`; do not select it as `tokenizer.json`. The German
manifest has one tokenizer JSON candidate. The `phonon:latest` tag was not
selected because a mutable tag is less clear than the explicit English tag.

The official Gradium quantizer is in `gradium-ai/xn-ptts` tag `v0.8.5`.
The annotated tag object is
`c00b74c162155e7bdabdb148b44c18016ab0259f`; it points to source commit
`8ca8cb0bb553eea63c2fa5c14646beffa6b67086`. It consumes one complete
Safetensors file and writes GGUF. With `--quant q4k`, it quantizes the
`flow_lm` transformer linear weights and copies the other supported floating
point tensors at their original dtype. The Ollama checkpoint's `voices.default`
and any `voices.<name>` tensors must be extracted from the model weights and
saved as ptts voice files (`default-voice.safetensors` and
`voices/<name>.safetensors`); ptts does not accept them inside the main
checkpoint. The voice files use `speaker_wavs` and the model's `model_ext`
metadata. The GGUF is consumed by ptts; it is not an MLX model. The two
runtimes can produce different latency or audio, so compare actual ptts output
with the current Ollama/MLX output.

Shodan was observed as Apple Silicon with 16 GiB unified memory and about
42 GiB free disk, with `uv` and Cargo available. That is sufficient staging
space for the two source checkpoints and derived artifacts.

## Qualification results

On 2026-12-15, the cached checkpoints were reassembled on Shodan, converted
with the pinned ptts quantizer, and loaded by ptts 0.8.5. The resulting Q4K
artifacts are:

| Language | Size | SHA-256 |
|---|---:|---|
| English `phonon:31m-en` | 75,685,792 bytes | `396e68ce0291908d7ea1914a259cb719d83d861885b82d41b1453c07912d4e03` |
| German `phonon:40m-de` | 81,008,416 bytes | `4d2637e41f68ac1fc1b7ed0b4ca189438306151d6b0607c663926e00dfcb10ef` |

Short Q4K ptts smoke tests generated valid mono, 16-bit, 24 kHz WAV files.
English `default` produced 5.28 seconds of audio in 0.22 seconds; German
`default` produced 5.92 seconds in 0.29 seconds, and German `Annika` produced
6.08 seconds in 0.31 seconds. The synthesis times exclude model loading.
Process peak RSS was approximately 232 MiB for English and 252 MiB for German.
Samples are in
`~/Temp/phonon-q4k-2026-12-15/samples/` on Shodan.

These are functional smoke tests, not subjective quality approval or a
controlled performance comparison with Ollama/MLX. Production, the UI target,
and GlaDOS remain unchanged; no API credential was copied.

## Reassembly and conversion

The helper project at `tools/phonon_q4k/` uses `uv` to manage an isolated
Python environment. The exporter streams only selected Ollama manifests and
their referenced `application/vnd.ollama.image.*` blobs. The reassembler
checks blob sizes, one tensor per shard, unique tensor names, the expected
language, and the model's voice tensors and speaker projection. It retains
BF16 tensor types, writes `model.safetensors`, extracts the default voice and
any named voices into ptts-compatible files with the model's `model_ext`
metadata, and writes `config.json` and `tokenizer.json`. Keep the model
directory's `default-voice.safetensors` and optional `voices/` directory next
to the Q4K file; ptts needs them to use the cached voices.

1. Copy the helper files to private temporary directories on GlaDOS and
   Shodan. Do not copy model files into the repository:

   ```sh
   ssh glados.ehrendingen 'mkdir -m 700 -p "$HOME/Temp/phonon-q4k-tool"'
   scp tools/phonon_q4k/pyproject.toml tools/phonon_q4k/uv.lock \
     tools/phonon_q4k/export_ollama.py \
     glados.ehrendingen:~/Temp/phonon-q4k-tool/

   ssh shodan.ehrendingen \
     'mkdir -m 700 -p "$HOME/Temp/phonon-q4k-2026-12-15/tool" "$HOME/Temp/phonon-q4k-2026-12-15/raw" "$HOME/Temp/phonon-q4k-2026-12-15/models"'
   scp tools/phonon_q4k/pyproject.toml tools/phonon_q4k/uv.lock \
     tools/phonon_q4k/reassemble_ollama.py \
     shodan.ehrendingen:~/Temp/phonon-q4k-2026-12-15/tool/
   ```

2. Create isolated environments with `uv` on both systems:

   ```sh
   ssh glados.ehrendingen \
     'cd "$HOME/Temp/phonon-q4k-tool" && ~/.local/bin/uv sync --locked --python 3.12'
   ssh shodan.ehrendingen \
     'cd "$HOME/Temp/phonon-q4k-2026-12-15/tool" && ~/.local/bin/uv sync --locked --python 3.12'
   ```

3. Stream only the explicit model tags to Shodan over SSH. `--quiet` keeps
   tool chatter off the binary tar stream; exporter diagnostics go to stderr.
   The exporter verifies each local blob against its SHA-256 before sending.

   ```sh
   set -o pipefail
   ssh glados.ehrendingen \
     'cd "$HOME/Temp/phonon-q4k-tool" && ~/.local/bin/uv run --quiet python export_ollama.py --manifest-directory "$HOME/.ollama/models/manifests/registry.ollama.ai/library/phonon" --blobs-directory "$HOME/.ollama/models/blobs" --archive - 31m-en 40m-de' |
     ssh shodan.ehrendingen \
       'tar -xf - -C "$HOME/Temp/phonon-q4k-2026-12-15/raw"'
   ```

   The transfer contains model tensors and metadata only; it does not access
   or copy the backend API key. It leaves the original Ollama models untouched.

4. Reassemble each model on Shodan. Use the pinned English tokenizer digest
   because the English manifest contains two tokenizer JSON files; German has
   one candidate and can be selected unambiguously.

   ```sh
   ssh shodan.ehrendingen
   cd "$HOME/Temp/phonon-q4k-2026-12-15/tool"
   uv run python reassemble_ollama.py \
     --manifest "$HOME/Temp/phonon-q4k-2026-12-15/raw/manifests/31m-en.json" \
     --blobs "$HOME/Temp/phonon-q4k-2026-12-15/raw/blobs" \
     --output-directory "$HOME/Temp/phonon-q4k-2026-12-15/models/en" \
     --expected-language en \
     --tokenizer-sha256 691a00068fa7b989f2f3e5ae5daa2d1a5bb319f2d5360deafcfb19a8bb6e7936

   uv run python reassemble_ollama.py \
     --manifest "$HOME/Temp/phonon-q4k-2026-12-15/raw/manifests/40m-de.json" \
     --blobs "$HOME/Temp/phonon-q4k-2026-12-15/raw/blobs" \
     --output-directory "$HOME/Temp/phonon-q4k-2026-12-15/models/de" \
     --expected-language de
   ```

5. Build and run the official quantizer from its immutable release tag on
   Shodan. Run the models sequentially to avoid unnecessary concurrent memory
   pressure. Do not use `--no-mimi-encoder`; the complete checkpoint is kept.

   ```sh
   stage="$HOME/Temp/phonon-q4k-2026-12-15"
   mkdir -m 700 -p "$stage/samples"
   git clone --branch v0.8.5 --depth 1 \
     https://github.com/gradium-ai/xn-ptts.git "$stage/xn-ptts"
   test "$(git -C "$stage/xn-ptts" rev-parse 'refs/tags/v0.8.5^{tag}')" = \
     c00b74c162155e7bdabdb148b44c18016ab0259f
   test "$(git -C "$stage/xn-ptts" rev-parse HEAD)" = \
     8ca8cb0bb553eea63c2fa5c14646beffa6b67086
   cd "$stage/xn-ptts"
   cargo run --release --locked -p ptts --example quantize -- \
     "$stage/models/en/model.safetensors" \
     "$stage/models/en/model.q4k.gguf" --quant q4k
   cargo run --release --locked -p ptts --example quantize -- \
     "$stage/models/de/model.safetensors" \
     "$stage/models/de/model.q4k.gguf" --quant q4k
   shasum -a 256 "$stage/models/en/model.q4k.gguf" \
     "$stage/models/de/model.q4k.gguf"
   ```

   Keep both SHA-256 results. They are the per-language weight digests used by
   the protected backend approval record. The converter's output is not proof
   of acceptable quality or permission to serve it.

## ptts and backend qualification

Before any service/UI cutover:

1. In a `uv`-managed environment with the backend dependencies, use the ptts
   Python API to generate short samples sequentially, so only one model is
   resident at a time:

   ```python
   from pathlib import Path
   import gc
   import wave

   import numpy as np
   import ptts

   stage = Path.home() / "Temp/phonon-q4k-2026-12-15"
   samples = {
       "en": "The quick brown fox jumps over the lazy dog. Please read this short sentence clearly.",
       "de": "Franz jagt im komplett verwahrlosten Taxi quer durch Bayern. Bitte lies diesen Satz klar und natürlich.",
   }
   for language, text in samples.items():
       model_dir = stage / "models" / language
       model = ptts.TTS(str(model_dir), quant="q4k", lang=language)
       audio = np.concatenate(
           [np.asarray(chunk, dtype=np.float32) for chunk in model.stream(text, voice="default")]
       )
       pcm = np.rint(np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
       with wave.open(str(stage / "samples" / f"{language}.wav"), "wb") as wav:
           wav.setnchannels(1)
           wav.setsampwidth(2)
           wav.setframerate(model.sample_rate)
           wav.writeframes(pcm)
       del model, audio
       gc.collect()
   ```

   Verify the WAVs are non-empty, then listen to them on the target use cases.
   Compare pronunciation, intelligibility, latency, and memory use with the
   existing Ollama/MLX service. The English and German checkpoints are separate
   models and each speaks only its configured language.
2. Create an owner-only approval record outside the repository. Pin
   `en-US` to
   `ollama://registry.ollama.ai/library/phonon:31m-en@sha256:6667dd188d2e30e1448b0476ccbd36bdc8802225a848541d5049f450e2a983e0`
   and `de-DE` to
   `ollama://registry.ollama.ai/library/phonon:40m-de@sha256:024449ea0a54272832611a4c38a16c3b2c8e67752a2e1a2fd0c4350b3561a905`.
   Put each converted GGUF's SHA-256 in that locale's `digest`; keep
   provenance, license, and voice approvals accurate. The German model may
   only be enabled for approved non-commercial use.
3. Configure the staged backend with
   `TTS_PHONON_RUNTIME=ptts`, `TTS_PHONON_QUANT=q4k`,
   `TTS_PHONON_MODEL_PATH_EN_US`/`TTS_PHONON_MODEL_ID_EN_US`,
   `TTS_PHONON_MODEL_PATH_DE_DE`/`TTS_PHONON_MODEL_ID_DE_DE`, and the protected
   `TTS_PHONON_APPROVAL_FILE`. `en-GB` resolves to the English model. Leave
   `TTS_PHONON_SERVER_URL` unset. Do not put an API key in command arguments
   or logs.
4. Run the backend regression suite and staged authenticated checks for
   readiness, unauthenticated rejection, voice discovery, and bounded WAV/MP3
   synthesis in both languages. Keep GlaDOS and the current UI target
   unchanged until the owner has reviewed the audio and all checks pass.

The source cache, reassembled Safetensors files, and generated WAV samples are
temporary qualification artifacts. Preserve them while debugging; clean only
the exact staging directory after the operator accepts the Q4K output. Never
delete the original Ollama models or their Ollama service as part of this
procedure.
