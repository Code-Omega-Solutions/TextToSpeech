from __future__ import annotations

import hashlib
import json
from pathlib import Path

import ml_dtypes
import numpy as np
import pytest
from safetensors import safe_open
from safetensors.numpy import save_file

from reassemble_ollama import ConversionError, reassemble


def _write_blob(blobs: Path, contents: bytes) -> dict[str, object]:
    digest = hashlib.sha256(contents).hexdigest()
    (blobs / f"sha256-{digest}").write_bytes(contents)
    return {
        "digest": f"sha256:{digest}",
        "size": len(contents),
    }


def _fixture_model(tmp_path: Path, *, multiple_tokenizers: bool = False):
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    layers = []

    tensor_paths = []
    for name in (
        "voices.default",
        "voices.Annika",
        "flow_lm.transformer.layers.0.linear1.weight",
        "flow_lm.condition_provider.conditioners.speaker_wavs.output_proj.weight",
    ):
        path = tmp_path / f"{name.replace('.', '_')}.safetensors"
        values = (
            np.array([[[1.0, 2.0], [3.0, 4.0]]], dtype=np.float32)
            if name.startswith("voices.")
            else np.array([1.0, 2.0], dtype=np.float32)
        )
        save_file({name: values}, str(path))
        tensor_paths.append(path)
    for path in tensor_paths:
        layer = _write_blob(blobs, path.read_bytes())
        layer["mediaType"] = "application/vnd.ollama.image.tensor"
        layers.append(layer)

    config = json.dumps(
        {
            "model_type": "gradium_phonon_tts",
            "languages": ["en"],
            "embeddings_ext": ["test-model@1"],
            "weights_name": "model.safetensors",
        }
    ).encode()
    layer = _write_blob(blobs, config)
    layer["mediaType"] = "application/vnd.ollama.image.json"
    layers.append(layer)

    tokenizer_documents = [
        {
            "added_tokens": [],
            "model": {"type": "BPE"},
            "pre_tokenizer": {"type": "Whitespace"},
            "post_processor": {"type": "TemplateProcessing"},
        }
    ]
    if multiple_tokenizers:
        tokenizer_documents.append(
            {
                "added_tokens": [{"id": 0, "content": "other"}],
                "model": {"type": "BPE"},
                "pre_tokenizer": {"type": "Whitespace"},
                "post_processor": {"type": "TemplateProcessing"},
            }
        )
    tokenizer_hashes = []
    for document in tokenizer_documents:
        contents = json.dumps(document).encode()
        tokenizer_hashes.append(hashlib.sha256(contents).hexdigest())
        layer = _write_blob(blobs, contents)
        layer["mediaType"] = "application/vnd.ollama.image.json"
        layers.append(layer)

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"layers": layers}), encoding="utf-8")
    return manifest, blobs, tokenizer_hashes


def test_reassembles_single_tensor_shards_and_selects_tokenizer(tmp_path):
    manifest, blobs, tokenizer_hashes = _fixture_model(
        tmp_path, multiple_tokenizers=True
    )
    output = tmp_path / "out"

    result = reassemble(
        manifest,
        blobs,
        output,
        expected_language="en",
        tokenizer_sha256=tokenizer_hashes[1],
    )

    assert result["languages"] == ["en"]
    assert result["tensor_count"] == 2
    assert result["tokenizer_sha256"] == tokenizer_hashes[1]
    assert (output / "config.json").is_file()
    assert (output / "tokenizer.json").read_bytes() == json.dumps(
        {
            "added_tokens": [{"id": 0, "content": "other"}],
            "model": {"type": "BPE"},
            "pre_tokenizer": {"type": "Whitespace"},
            "post_processor": {"type": "TemplateProcessing"},
        }
    ).encode()
    assert (output / "model.safetensors").is_file()
    with safe_open(
        output / "model.safetensors", framework="numpy", device="cpu"
    ) as model:
        assert not any(name.startswith("voices.") for name in model.keys())
    with safe_open(
        output / "default-voice.safetensors", framework="numpy", device="cpu"
    ) as voice:
        assert voice.keys() == ["speaker_wavs"]
        assert voice.metadata() == {"model_ext": "test-model@1"}
    with safe_open(
        output / "voices" / "Annika.safetensors",
        framework="numpy",
        device="cpu",
    ) as voice:
        assert voice.keys() == ["speaker_wavs"]
        assert voice.metadata() == {"model_ext": "test-model@1"}
    assert (output.stat().st_mode & 0o777) == 0o700


def test_reassembles_bfloat16_tensor_shards(tmp_path):
    manifest, blobs, tokenizer_hashes = _fixture_model(tmp_path)
    document = json.loads(manifest.read_text(encoding="utf-8"))
    tensor_layer = next(
        layer
        for layer in document["layers"]
        if layer["mediaType"] == "application/vnd.ollama.image.tensor"
    )
    old_blob = blobs / tensor_layer["digest"].replace(":", "-", 1)
    old_blob.unlink()
    shard_path = tmp_path / "bfloat16.safetensors"
    save_file(
        {
            "voices.default": np.array(
                [[[1.0, 2.0], [3.0, 4.0]]], dtype=ml_dtypes.bfloat16
            )
        },
        str(shard_path),
    )
    replacement = _write_blob(blobs, shard_path.read_bytes())
    replacement["mediaType"] = "application/vnd.ollama.image.tensor"
    document["layers"][document["layers"].index(tensor_layer)] = replacement
    manifest.write_text(json.dumps(document), encoding="utf-8")
    output = tmp_path / "out"

    reassemble(
        manifest,
        blobs,
        output,
        expected_language="en",
        tokenizer_sha256=tokenizer_hashes[0],
    )

    with safe_open(
        output / "default-voice.safetensors", framework="numpy", device="cpu"
    ) as voice:
        assert voice.get_tensor("speaker_wavs").dtype == np.dtype(ml_dtypes.bfloat16)


def test_multiple_tokenizers_require_explicit_selection(tmp_path):
    manifest, blobs, _ = _fixture_model(tmp_path, multiple_tokenizers=True)

    with pytest.raises(ConversionError, match="multiple tokenizer"):
        reassemble(manifest, blobs, tmp_path / "out", expected_language="en")


def test_missing_default_voice_tensor_is_rejected(tmp_path):
    manifest, blobs, _ = _fixture_model(tmp_path)
    document = json.loads(manifest.read_text(encoding="utf-8"))
    tensor_layer = next(
        layer
        for layer in document["layers"]
        if layer["mediaType"] == "application/vnd.ollama.image.tensor"
    )
    blob = blobs / tensor_layer["digest"].replace(":", "-", 1)
    path = tmp_path / "without-voice.safetensors"
    save_file(
        {"flow_lm.transformer.layers.1.linear1.weight": np.array([1.0])},
        str(path),
    )
    blob.unlink()
    replacement = _write_blob(blobs, path.read_bytes())
    replacement["mediaType"] = "application/vnd.ollama.image.tensor"
    document["layers"][document["layers"].index(tensor_layer)] = replacement
    manifest.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(ConversionError, match="default voice"):
        reassemble(manifest, blobs, tmp_path / "out", expected_language="en")


def test_missing_speaker_projection_is_rejected(tmp_path):
    manifest, blobs, _ = _fixture_model(tmp_path)
    document = json.loads(manifest.read_text(encoding="utf-8"))
    tensor_layers = [
        layer
        for layer in document["layers"]
        if layer["mediaType"] == "application/vnd.ollama.image.tensor"
    ]
    projection_layer = tensor_layers[-1]
    blob = blobs / projection_layer["digest"].replace(":", "-", 1)
    blob.unlink()
    replacement_path = tmp_path / "without-projection.safetensors"
    save_file(
        {"flow_lm.unrelated.weight": np.array([1.0, 2.0], dtype=np.float32)},
        str(replacement_path),
    )
    replacement = _write_blob(blobs, replacement_path.read_bytes())
    replacement["mediaType"] = "application/vnd.ollama.image.tensor"
    document["layers"][document["layers"].index(projection_layer)] = replacement
    manifest.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(ConversionError, match="speaker-latent projection"):
        reassemble(manifest, blobs, tmp_path / "out", expected_language="en")


def test_nonempty_output_directory_is_never_overwritten(tmp_path):
    manifest, blobs, tokenizer_hashes = _fixture_model(tmp_path)
    output = tmp_path / "out"
    output.mkdir()
    sentinel = output / "keep.txt"
    sentinel.write_text("untouched", encoding="utf-8")

    with pytest.raises(ConversionError, match="new or empty"):
        reassemble(
            manifest,
            blobs,
            output,
            expected_language="en",
            tokenizer_sha256=tokenizer_hashes[0],
        )

    assert sentinel.read_text(encoding="utf-8") == "untouched"
