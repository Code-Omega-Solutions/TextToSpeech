from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
from types import SimpleNamespace
from pathlib import Path

import pytest

from export_ollama import ExportError, export_models


def _write_blob(blobs: Path, contents: bytes) -> dict[str, object]:
    digest = hashlib.sha256(contents).hexdigest()
    (blobs / f"sha256-{digest}").write_bytes(contents)
    return {
        "mediaType": "application/vnd.ollama.image.tensor",
        "digest": f"sha256:{digest}",
        "size": len(contents),
    }


def test_export_stream_contains_only_selected_model_data(tmp_path, monkeypatch):
    manifests = tmp_path / "manifests"
    blobs = tmp_path / "blobs"
    manifests.mkdir()
    blobs.mkdir()
    layer = _write_blob(blobs, b"fixture tensor data")
    (manifests / "31m-en").write_text(
        json.dumps({"layers": [layer]}), encoding="utf-8"
    )
    (manifests / "unused").write_text(json.dumps({"layers": []}), encoding="utf-8")
    archive_stream = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=archive_stream))

    result = export_models(manifests, blobs, ["31m-en"], "-")

    assert result == {"manifests": 1, "blobs": 1}
    with tarfile.open(fileobj=io.BytesIO(archive_stream.getvalue()), mode="r:") as archive:
        assert set(archive.getnames()) == {
            "manifests/31m-en.json",
            f"blobs/{layer['digest'].replace(':', '-', 1)}",
        }
        assert archive.extractfile("blobs/" + layer["digest"].replace(":", "-", 1)).read() == (
            b"fixture tensor data"
        )


def test_export_rejects_blob_digest_mismatch(tmp_path):
    manifests = tmp_path / "manifests"
    blobs = tmp_path / "blobs"
    manifests.mkdir()
    blobs.mkdir()
    layer = _write_blob(blobs, b"original data")
    (blobs / layer["digest"].replace(":", "-", 1)).write_bytes(b"modified data")
    (manifests / "31m-en").write_text(
        json.dumps({"layers": [layer]}), encoding="utf-8"
    )

    with pytest.raises(ExportError, match="digest mismatch"):
        export_models(manifests, blobs, ["31m-en"], "-")
