from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import ml_dtypes  # Registers bfloat16 with NumPy for Safetensors loading.
from safetensors import safe_open
from safetensors.numpy import save_file


_TENSOR_MEDIA_TYPE = "application/vnd.ollama.image.tensor"
_JSON_MEDIA_TYPE = "application/vnd.ollama.image.json"
_DIGEST_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")


class ConversionError(ValueError):
    pass


def _read_blob(layer: dict[str, Any], blobs_directory: Path) -> bytes:
    digest = layer.get("digest")
    size = layer.get("size")
    if not isinstance(digest, str) or _DIGEST_PATTERN.fullmatch(digest) is None:
        raise ConversionError("manifest layer has an invalid blob digest")
    if not isinstance(size, int) or size <= 0:
        raise ConversionError("manifest layer has an invalid blob size")

    blob = blobs_directory / digest.replace(":", "-", 1)
    if blob.is_symlink() or not blob.is_file():
        raise ConversionError(f"manifest blob is missing or is a symlink: {blob.name}")
    try:
        contents = blob.read_bytes()
    except OSError as exc:
        raise ConversionError(f"cannot read manifest blob {blob.name}") from exc
    if len(contents) != size:
        raise ConversionError(f"manifest blob size mismatch: {blob.name}")
    return contents


def _json_layer(layer: dict[str, Any], blobs_directory: Path) -> tuple[bytes, dict[str, Any]]:
    contents = _read_blob(layer, blobs_directory)
    try:
        document = json.loads(contents)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ConversionError("manifest JSON layer is not valid UTF-8 JSON") from exc
    if not isinstance(document, dict):
        raise ConversionError("manifest JSON layer must contain a JSON object")
    return contents, document


def _load_model_tensors(
    layers: list[dict[str, Any]], blobs_directory: Path
) -> tuple[dict[str, Any], dict[str, Any]]:
    tensors: dict[str, Any] = {}
    for layer in layers:
        digest = layer.get("digest")
        if not isinstance(digest, str) or _DIGEST_PATTERN.fullmatch(digest) is None:
            raise ConversionError("tensor layer has an invalid blob digest")
        if not isinstance(layer.get("size"), int) or layer["size"] <= 0:
            raise ConversionError("tensor layer has an invalid blob size")
        blob = blobs_directory / digest.replace(":", "-", 1)
        if blob.is_symlink() or not blob.is_file() or blob.stat().st_size != layer["size"]:
            raise ConversionError(f"tensor blob is missing or has an invalid size: {blob.name}")
        try:
            with safe_open(blob, framework="numpy", device="cpu") as shard:
                names = list(shard.keys())
                if len(names) != 1:
                    raise ConversionError(
                        f"expected one tensor per Ollama shard, found {len(names)}"
                    )
                name = names[0]
                if name in tensors:
                    raise ConversionError(f"duplicate tensor name in model shards: {name}")
                tensors[name] = shard.get_tensor(name)
        except (OSError, ValueError) as exc:
            if isinstance(exc, ConversionError):
                raise
            raise ConversionError(f"cannot read Safetensors shard {blob.name}") from exc
    if not tensors:
        raise ConversionError("manifest contains no tensor layers")
    voice_tensors = {
        name.removeprefix("voices."): tensors.pop(name)
        for name in tuple(tensors)
        if name.startswith("voices.")
    }
    if "default" not in voice_tensors:
        raise ConversionError("model shards do not contain the default voice tensor")
    for name, voice_tensor in voice_tensors.items():
        if (
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", name) is None
            or voice_tensor.ndim not in {2, 3}
            or (voice_tensor.ndim == 3 and voice_tensor.shape[0] != 1)
        ):
            raise ConversionError(f"voice tensor is not compatible with ptts: {name}")
    if (
        "flow_lm.condition_provider.conditioners.speaker_wavs.output_proj.weight"
        not in tensors
    ):
        raise ConversionError("model does not contain the ptts speaker-latent projection")
    return tensors, voice_tensors


def reassemble(
    manifest_path: Path,
    blobs_directory: Path,
    output_directory: Path,
    expected_language: str,
    tokenizer_sha256: str | None = None,
) -> dict[str, Any]:
    if output_directory.is_symlink():
        raise ConversionError("output directory must not be a symlink")
    if output_directory.exists():
        if not output_directory.is_dir() or any(output_directory.iterdir()):
            raise ConversionError("output directory must be new or empty")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ConversionError("cannot read the Ollama model manifest") from exc
    layers = manifest.get("layers") if isinstance(manifest, dict) else None
    if not isinstance(layers, list):
        raise ConversionError("Ollama manifest does not contain a layer list")

    tensor_layers = [
        layer
        for layer in layers
        if isinstance(layer, dict) and layer.get("mediaType") == _TENSOR_MEDIA_TYPE
    ]
    json_layers = [
        layer
        for layer in layers
        if isinstance(layer, dict) and layer.get("mediaType") == _JSON_MEDIA_TYPE
    ]
    config_candidates: list[tuple[bytes, dict[str, Any]]] = []
    tokenizer_candidates: list[tuple[str, bytes]] = []
    for layer in json_layers:
        contents, document = _json_layer(layer, blobs_directory)
        if document.get("model_type") == "gradium_phonon_tts":
            config_candidates.append((contents, document))
        if all(
            key in document
            for key in ("added_tokens", "model", "pre_tokenizer", "post_processor")
        ):
            tokenizer_candidates.append(
                (hashlib.sha256(contents).hexdigest(), contents)
            )
    if len(config_candidates) != 1:
        raise ConversionError("expected exactly one Gradium Phonon model config")
    if not tokenizer_candidates:
        raise ConversionError("manifest does not include a tokenizer JSON layer")

    if tokenizer_sha256 is not None:
        if _DIGEST_PATTERN.fullmatch(f"sha256:{tokenizer_sha256}") is None:
            raise ConversionError("tokenizer hash must be 64 lowercase hexadecimal characters")
        selected = [
            item for item in tokenizer_candidates if item[0] == tokenizer_sha256
        ]
    elif len(tokenizer_candidates) == 1:
        selected = tokenizer_candidates
    else:
        hashes = ", ".join(sorted(digest for digest, _ in tokenizer_candidates))
        raise ConversionError(
            "manifest has multiple tokenizer JSON files; pass --tokenizer-sha256 "
            f"to select one: {hashes}"
        )
    if len(selected) != 1:
        raise ConversionError("selected tokenizer hash is not present in the manifest")

    config_contents, config = config_candidates[0]
    languages = config.get("languages")
    if languages != [expected_language]:
        raise ConversionError(
            f"model language mismatch: expected {expected_language}, found {languages}"
        )
    embedding_extensions = config.get("embeddings_ext")
    if (
        not isinstance(embedding_extensions, list)
        or len(embedding_extensions) != 1
        or not isinstance(embedding_extensions[0], str)
        or not embedding_extensions[0].strip()
    ):
        raise ConversionError("model config must declare exactly one embedding extension")
    tensors, voices = _load_model_tensors(tensor_layers, blobs_directory)

    output_directory.parent.mkdir(parents=True, exist_ok=True)
    if output_directory.exists():
        output_directory.rmdir()
    temporary_directory = Path(
        tempfile.mkdtemp(prefix=f".{output_directory.name}.tmp-", dir=output_directory.parent)
    )
    try:
        weights_path = temporary_directory / "model.safetensors"
        save_file(tensors, str(weights_path))
        voice_path = temporary_directory / "default-voice.safetensors"
        save_file(
            {"speaker_wavs": voices.pop("default")},
            str(voice_path),
            metadata={"model_ext": embedding_extensions[0]},
        )
        if voices:
            voices_directory = temporary_directory / "voices"
            voices_directory.mkdir()
            for name, voice_tensor in voices.items():
                save_file(
                    {"speaker_wavs": voice_tensor},
                    str(voices_directory / f"{name}.safetensors"),
                    metadata={"model_ext": embedding_extensions[0]},
                )
        (temporary_directory / "config.json").write_bytes(config_contents)
        (temporary_directory / "tokenizer.json").write_bytes(selected[0][1])
        for path in temporary_directory.rglob("*"):
            path.chmod(0o700 if path.is_dir() else 0o600)
        temporary_directory.chmod(0o700)
        with safe_open(weights_path, framework="numpy", device="cpu") as checkpoint:
            if set(checkpoint.keys()) != set(tensors):
                raise ConversionError("reassembled Safetensors key check failed")
        with safe_open(voice_path, framework="numpy", device="cpu") as voice:
            if voice.keys() != ["speaker_wavs"] or voice.metadata() != {
                "model_ext": embedding_extensions[0]
            }:
                raise ConversionError("reassembled default voice check failed")
        os.replace(temporary_directory, output_directory)
    except Exception:
        shutil.rmtree(temporary_directory, ignore_errors=True)
        raise

    return {
        "languages": languages,
        "tensor_count": len(tensors),
        "tokenizer_sha256": selected[0][0],
        "output_directory": str(output_directory),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reassemble Ollama Phonon Safetensors shards for ptts quantization."
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--blobs", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument("--expected-language", choices=("en", "de"), required=True)
    parser.add_argument(
        "--tokenizer-sha256",
        help="required when the manifest contains more than one tokenizer JSON",
    )
    args = parser.parse_args(argv)
    try:
        result = reassemble(
            args.manifest,
            args.blobs,
            args.output_directory,
            args.expected_language,
            args.tokenizer_sha256,
        )
    except (ConversionError, OSError) as exc:
        print(f"conversion preparation failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
