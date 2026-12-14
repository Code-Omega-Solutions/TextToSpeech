from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import tarfile
from pathlib import Path
from typing import Any


_DIGEST_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")
_TAG_PATTERN = re.compile(r"[a-z0-9-]+")
_OLLAMA_LAYER_PREFIX = "application/vnd.ollama.image."


class ExportError(ValueError):
    pass


def _validate_blob(layer: dict[str, Any], blobs_directory: Path) -> Path:
    digest = layer.get("digest")
    size = layer.get("size")
    if not isinstance(digest, str) or _DIGEST_PATTERN.fullmatch(digest) is None:
        raise ExportError("manifest layer has an invalid blob digest")
    if not isinstance(size, int) or size <= 0:
        raise ExportError("manifest layer has an invalid blob size")

    blob = blobs_directory / digest.replace(":", "-", 1)
    if blob.is_symlink() or not blob.is_file() or blob.stat().st_size != size:
        raise ExportError(f"manifest blob is missing or has an invalid size: {blob.name}")
    sha256 = hashlib.sha256()
    try:
        with blob.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                sha256.update(chunk)
    except OSError as exc:
        raise ExportError(f"cannot read manifest blob {blob.name}") from exc
    if f"sha256:{sha256.hexdigest()}" != digest:
        raise ExportError(f"manifest blob digest mismatch: {blob.name}")
    return blob


def export_models(
    manifest_directory: Path,
    blobs_directory: Path,
    tags: list[str],
    archive_path: str,
) -> dict[str, int]:
    members: dict[str, Path] = {}
    manifests: dict[str, bytes] = {}
    for tag in tags:
        if _TAG_PATTERN.fullmatch(tag) is None:
            raise ExportError(f"invalid Ollama model tag: {tag}")
        manifest_path = manifest_directory / tag
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise ExportError(f"Ollama manifest is missing or is a symlink: {tag}")
        try:
            contents = manifest_path.read_bytes()
            manifest = json.loads(contents)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ExportError(f"cannot read Ollama manifest: {tag}") from exc
        layers = manifest.get("layers") if isinstance(manifest, dict) else None
        if not isinstance(layers, list):
            raise ExportError(f"Ollama manifest has no layer list: {tag}")
        manifests[f"manifests/{tag}.json"] = contents
        for layer in layers:
            if not isinstance(layer, dict):
                raise ExportError(f"Ollama manifest has a malformed layer: {tag}")
            media_type = layer.get("mediaType")
            if not isinstance(media_type, str) or not media_type.startswith(
                _OLLAMA_LAYER_PREFIX
            ):
                continue
            digest = layer.get("digest")
            blob = _validate_blob(layer, blobs_directory)
            arcname = f"blobs/{digest.replace(':', '-', 1)}"
            previous = members.get(arcname)
            if previous is not None and previous != blob:
                raise ExportError("different source files map to the same blob digest")
            members[arcname] = blob

    if archive_path != "-":
        raise ExportError("archive output must be '-' so model data can be streamed safely")
    archive = tarfile.open(fileobj=sys.stdout.buffer, mode="w|")
    try:
        for name, contents in sorted(manifests.items()):
            info = tarfile.TarInfo(name)
            info.size = len(contents)
            info.mode = 0o600
            archive.addfile(info, io.BytesIO(contents))
        for name, path in sorted(members.items()):
            info = archive.gettarinfo(str(path), arcname=name)
            info.mode = 0o600
            with path.open("rb") as source:
                archive.addfile(info, source)
    finally:
        archive.close()
    return {"manifests": len(manifests), "blobs": len(members)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Stream selected local Ollama model manifests and blobs as a tar archive."
    )
    parser.add_argument("--manifest-directory", type=Path, required=True)
    parser.add_argument("--blobs-directory", type=Path, required=True)
    parser.add_argument("--archive", required=True, choices=("-",))
    parser.add_argument("tags", nargs="+")
    args = parser.parse_args(argv)
    try:
        result = export_models(
            args.manifest_directory,
            args.blobs_directory,
            args.tags,
            args.archive,
        )
    except (ExportError, OSError) as exc:
        print(f"model export failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
