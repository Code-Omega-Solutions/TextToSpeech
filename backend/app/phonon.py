from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import stat
import time
from pathlib import Path
from threading import Event, Lock
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from app.config import Settings


_PCM_CONTENT_TYPES = {"audio/pcm", "application/octet-stream"}
_PCM_READ_CHUNK_BYTES = 64 * 1024
_INSTALLED_MODELS_MAX_BYTES = 1024 * 1024
_MAX_SEGMENTS = 100
_MODEL_INPUT_CHARACTERS = 4096
_WAV_HEADER_BYTES = 44


class PhononError(Exception):
    """Base class for sanitized Phonon failures."""


class PhononUnavailable(PhononError):
    """Phonon or its approved model/voice is unavailable."""


class PhononTimeout(PhononError):
    """A bounded Phonon request exceeded its deadline."""


class PhononAudioTooLarge(PhononError):
    """Phonon returned more PCM than the configured temporary limit."""


class PhononFailure(PhononError):
    """A Phonon request was cancelled or returned invalid audio."""


class PhononSegmentLimitExceeded(PhononError):
    """An input would require more segments than the service permits."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def split_text(text: str, max_characters: int = _MODEL_INPUT_CHARACTERS) -> list[str]:
    if not text or max_characters < 1:
        raise PhononUnavailable
    segments: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_characters, len(text))
        if end < len(text):
            boundary = next(
                (
                    index
                    for index in range(end - 1, start + max_characters // 2, -1)
                    if text[index].isspace()
                ),
                None,
            )
            if boundary is not None:
                end = boundary + 1
        segments.append(text[start:end])
        if len(segments) > _MAX_SEGMENTS:
            raise PhononSegmentLimitExceeded
        start = end
    return segments


class PhononEngine:
    def __init__(self, settings: Settings, opener=None) -> None:
        self.settings = settings
        self._opener = opener or build_opener(ProxyHandler({}), _NoRedirect()).open
        self._ptts_models: dict[str, tuple[object, Lock]] = {}
        self._ptts_models_lock = Lock()
        self._ptts_weight_digests = self._approved_ptts_weight_digests()

    def is_configured(self) -> bool:
        approval = self.settings.phonon_approval
        if self.settings.phonon_runtime == "ptts":
            return bool(
                self.settings.phonon_enabled
                and approval is not None
                and set(self._ptts_weight_digests) == set(approval.models_by_language)
                and all(
                    approval.models_by_language.get(language)
                    == self.settings.phonon_model_id_for(language)
                    and approval.model_digests_by_language.get(language)
                    == self._ptts_weight_digests.get(language)
                    and approval.voices_by_language.get(language)
                    and approval.default_voices_by_language.get(language)
                    in approval.voices_by_language.get(language, ())
                    for language in ("en-US", "de-DE")
                )
            )
        return bool(
            self.settings.phonon_enabled
            and self.settings.phonon_server_url
            and approval is not None
            and all(
                approval.models_by_language.get(language)
                and approval.model_digests_by_language.get(language)
                and approval.voices_by_language.get(language)
                and approval.default_voices_by_language.get(language)
                in approval.voices_by_language.get(language, ())
                for language in ("en-US", "de-DE")
            )
        )

    def is_available(self, language: str | None = None, deadline: float | None = None) -> bool:
        catalog = self.voice_catalog(deadline, language)
        return bool(catalog) if language is None else language in catalog

    def voice_catalog(
        self,
        deadline: float | None = None,
        language: str | None = None,
        quantization: str | None = None,
    ) -> dict[str, tuple[str, ...]]:
        if not self.is_configured():
            return {}
        approval = self.settings.phonon_approval
        if quantization == "q4k" and not approval.voices_by_language_q4:
            return {}
        if self.settings.phonon_runtime == "ptts":
            if quantization == "q4k":
                candidates = {
                    locale: voices
                    for locale, voices in approval.voices_by_language_q4.items()
                    if (language is None or locale == language)
                    and self.settings.phonon_quant == "q4k"
                    and approval.models_by_language_q4.get(locale)
                    == self.settings.phonon_model_id_for(locale)
                    and approval.model_digests_by_language_q4.get(locale)
                    == self._ptts_weight_digests.get(locale)
                    and locale in self._ptts_weight_digests
                }
            else:
                candidates = {
                    locale: voices
                    for locale, voices in approval.voices_by_language.items()
                    if language is None or locale == language
                }
            result = {}
            for locale, approved_voices in candidates.items():
                model_path = self.settings.phonon_model_path_for(locale)
                if not model_path:
                    continue
                directory = Path(model_path).expanduser()
                voices = tuple(
                    voice for voice in approved_voices
                    if self._ptts_voice_file_exists(directory, voice)
                )
                default_voice = approval.default_voices_by_language.get(locale)
                if voices and (quantization == "q4k" or default_voice in voices):
                    result[locale] = voices
            return result
        try:
            installed = self.installed_model_digests(deadline)
        except PhononUnavailable:
            return {}
        voices = {}
        for locale, tag in approval.models_by_language.items():
            if language is not None and locale != language:
                continue
            digest = approval.model_digests_by_language[locale]
            if installed.get(tag) != digest:
                continue
            try:
                manifest = self._read_json(
                    "/api/show", deadline,
                    {"model": digest.replace("sha256:", "sha256-", 1)},
                )
            except PhononUnavailable:
                continue
            capabilities = manifest.get("capabilities") if isinstance(manifest, dict) else None
            if isinstance(capabilities, list) and "speech" in capabilities:
                voices[locale] = approval.voices_by_language[locale]
        if quantization == "q4k":
            q4_voices = {}
            for locale in voices:
                locale_voices = approval.voices_by_language_q4.get(locale, ())
                q4_tag = approval.models_by_language_q4.get(locale)
                q4_digest = approval.model_digests_by_language_q4.get(locale)
                if (
                    locale_voices
                    and q4_tag
                    and q4_digest
                    and installed.get(q4_tag) == q4_digest
                ):
                    try:
                        manifest = self._read_json(
                            "/api/show", deadline,
                            {"model": q4_digest.replace("sha256:", "sha256-", 1)},
                        )
                    except PhononUnavailable:
                        continue
                    capabilities = manifest.get("capabilities") if isinstance(manifest, dict) else None
                    if isinstance(capabilities, list) and "speech" in capabilities:
                        q4_voices[locale] = locale_voices
            return q4_voices
        return voices

    @staticmethod
    def _ptts_voice_file_exists(directory: Path, voice: str) -> bool:
        if not voice or voice in {".", ".."} or "/" in voice or "\\" in voice:
            return False
        path = (
            directory / "default-voice.safetensors"
            if voice == "default"
            else directory / "voices" / f"{voice}.safetensors"
        )
        try:
            return path.is_file() and path.stat().st_size > 0
        except OSError:
            return False

    def installed_model_digests(self, deadline: float | None = None) -> dict[str, str]:
        version = self._read_json("/api/version", deadline)
        version_string = version.get("version") if isinstance(version, dict) else None
        if not isinstance(version_string, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version_string):
            raise PhononUnavailable
        if tuple(int(part) for part in version_string.split(".")) < (0, 40, 18):
            raise PhononUnavailable
        document = self._read_json("/api/tags", deadline)
        if not isinstance(document, dict) or not isinstance(document.get("models"), list):
            raise PhononUnavailable
        identities: dict[str, str] = {}
        for item in document["models"]:
            if not isinstance(item, dict):
                raise PhononUnavailable
            name, digest = item.get("name"), item.get("digest")
            if not isinstance(name, str) or not name.strip() or not isinstance(digest, str):
                raise PhononUnavailable
            if name in identities:
                raise PhononUnavailable
            identities[name] = "sha256:" + digest.removeprefix("sha256:")
        return identities

    def _read_json(
        self, path: str, deadline: float | None, payload: dict[str, str] | None = None
    ) -> object:
        if not self.settings.phonon_server_url:
            raise PhononUnavailable
        request = Request(
            f"{self.settings.phonon_server_url}{path}",
            data=json.dumps(payload).encode("utf-8") if payload is not None else None,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            method="POST" if payload is not None else "GET",
        )
        timeout = min(3, self.settings.phonon_request_timeout_seconds)
        if deadline is not None:
            timeout = min(timeout, self._remaining(deadline))
        try:
            with self._opener(
                request,
                timeout=timeout,
            ) as response:
                if response.status != 200:
                    raise PhononUnavailable
                if response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                    raise PhononUnavailable
                body = response.read(_INSTALLED_MODELS_MAX_BYTES + 1)
        except HTTPError as exc:
            exc.close()
            raise PhononUnavailable from None
        except (URLError, OSError, ValueError, TimeoutError):
            raise PhononUnavailable from None
        if len(body) > _INSTALLED_MODELS_MAX_BYTES:
            raise PhononUnavailable
        try:
            return json.loads(body)
        except (TypeError, ValueError):
            raise PhononUnavailable from None

    def synthesize_pcm(
        self,
        text: str,
        language: str,
        voice: str | None,
        quantization: str | None = "q4k",
        cancel_event: Event | None = None,
        deadline: float | None = None,
    ) -> bytes:
        if cancel_event is not None and cancel_event.is_set():
            raise PhononFailure
        started = time.monotonic()
        operation_deadline = min(
            deadline or started + self.settings.request_timeout_seconds,
            started + self.settings.phonon_request_timeout_seconds,
        )
        if self.settings.phonon_runtime == "ptts":
            return self._synthesize_ptts(
                text, language, voice, quantization, cancel_event, operation_deadline
            )
        if not self.is_available(language, operation_deadline):
            raise PhononUnavailable
        approval = self.settings.phonon_approval
        # Determine the effective model digest and voices based on quantization tier
        # Priority: Q4 first, fall back to default if Q4 model not available
        q4_digest = approval.model_digests_by_language_q4.get(language)
        default_digest = approval.model_digests_by_language.get(language)
        q4_catalog = (
            self.voice_catalog(operation_deadline, language, "q4k")
            if quantization == "q4k"
            else {}
        )
        q4_voices = q4_catalog.get(language, ())
        default_voices = approval.voices_by_language.get(language, ())
        selected_voice = voice or approval.default_voices_by_language.get(language)

        if quantization == "q4k" and q4_digest and q4_voices:
            digest = q4_digest
            if selected_voice not in q4_voices:
                if selected_voice not in default_voices:
                    raise PhononUnavailable
                digest = default_digest
        else:
            digest = default_digest
            if selected_voice not in default_voices:
                raise PhononUnavailable

        # Validate selected voice is in the appropriate voice set
        if quantization == "q4k" and q4_digest and q4_voices:
            # Q4 was used (or attempted with fallback)
            valid_voices = q4_voices if selected_voice in q4_voices else default_voices
        else:
            valid_voices = default_voices
        if not digest or selected_voice not in valid_voices:
            raise PhononUnavailable
        maximum_pcm_bytes = max(0, self.settings.max_temp_bytes - _WAV_HEADER_BYTES)
        pcm_parts: list[bytes] = []
        total_bytes = 0
        for segment in split_text(text):
            remaining = maximum_pcm_bytes - total_bytes
            if remaining <= 0:
                raise PhononAudioTooLarge
            pcm = self._request_pcm(
                digest.replace("sha256:", "sha256-", 1),
                segment,
                selected_voice,
                remaining,
                cancel_event,
                operation_deadline,
            )
            total_bytes += len(pcm)
            if total_bytes > maximum_pcm_bytes:
                raise PhononAudioTooLarge
            pcm_parts.append(pcm)
        if not total_bytes or total_bytes % 2:
            raise PhononUnavailable
        return b"".join(pcm_parts)

    def _request_pcm(
        self,
        model: str,
        text: str,
        voice: str,
        maximum_bytes: int,
        cancel_event: Event | None,
        deadline: float,
    ) -> bytes:
        if cancel_event is not None and cancel_event.is_set():
            raise PhononFailure
        payload = json.dumps(
            {
                "model": model,
                "input": text,
                "voice": voice,
                "response_format": "pcm",
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        request = Request(
            f"{self.settings.phonon_server_url}/v1/audio/speech",
            data=payload,
            headers={
                "Accept": "audio/pcm",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with self._opener(request, timeout=self._remaining(deadline)) as response:
                if response.status != 200:
                    raise PhononUnavailable
                content_type = response.headers.get("Content-Type", "")
                if content_type.split(";", 1)[0].strip().lower() not in _PCM_CONTENT_TYPES:
                    raise PhononUnavailable
                declared_length = response.headers.get("Content-Length")
                if declared_length is not None:
                    try:
                        if int(declared_length) > maximum_bytes:
                            raise PhononAudioTooLarge
                    except ValueError:
                        raise PhononUnavailable from None
                chunks: list[bytes] = []
                received = 0
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise PhononFailure
                    self._remaining(deadline)
                    chunk = response.read(min(_PCM_READ_CHUNK_BYTES, maximum_bytes - received + 1))
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > maximum_bytes:
                        raise PhononAudioTooLarge
                    chunks.append(chunk)
                if declared_length is not None and received != int(declared_length):
                    raise PhononUnavailable
                pcm = b"".join(chunks)
        except HTTPError as exc:
            exc.close()
            raise PhononUnavailable from None
        except (socket.timeout, TimeoutError):
            raise PhononTimeout from None
        except URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise PhononTimeout from None
            raise PhononUnavailable from None
        except OSError:
            raise PhononUnavailable from None
        if not pcm or len(pcm) % 2:
            raise PhononUnavailable
        return pcm

    def _approved_ptts_weight_digests(self) -> dict[str, str]:
        if (
            self.settings.phonon_runtime != "ptts"
            or self.settings.phonon_quant not in {"q4k", "q8"}
        ):
            return {}
        approval = self.settings.phonon_approval
        if approval is None:
            return {}
        approved_digests: dict[str, str] = {}
        for language, model_id in approval.models_by_language.items():
            model_path = self.settings.phonon_model_path_for(language)
            if (
                not model_path
                or model_id != self.settings.phonon_model_id_for(language)
            ):
                return {}
            model_directory = Path(model_path).expanduser()
            if model_directory.is_symlink() or not model_directory.is_dir():
                return {}
            weights = model_directory / (
                "model.q4k.gguf"
                if self.settings.phonon_quant == "q4k"
                else "model.q8.gguf"
            )
            try:
                details = weights.stat()
                if (
                    weights.is_symlink()
                    or not stat.S_ISREG(details.st_mode)
                    or details.st_size <= 0
                    or os.name != "nt"
                    and details.st_uid != os.geteuid()
                    or os.name != "nt"
                    and details.st_mode & 0o022
                ):
                    return {}
                digest = hashlib.sha256()
                with weights.open("rb") as model_file:
                    for chunk in iter(lambda: model_file.read(1024 * 1024), b""):
                        digest.update(chunk)
                actual_digest = f"sha256:{digest.hexdigest()}"
            except OSError:
                return {}
            if approval.model_digests_by_language.get(language) != actual_digest:
                return {}
            approved_digests[language] = actual_digest
        return approved_digests

    def _synthesize_ptts(
        self,
        text: str,
        language: str,
        voice: str | None,
        quantization: str | None,
        cancel_event: Event | None,
        deadline: float,
    ) -> bytes:
        try:
            import numpy as np
        except ImportError:
            raise PhononUnavailable from None
        self._remaining(deadline)
        if not self.is_available(language, deadline):
            raise PhononUnavailable
        approval = self.settings.phonon_approval
        if approval is None:
            raise PhononUnavailable
        voices = self.voice_catalog(deadline, language).get(language, ())
        if quantization == "q4k":
            voices += self.voice_catalog(deadline, language, "q4k").get(language, ())
        selected_voice = voice or approval.default_voices_by_language.get(language)
        if selected_voice not in voices:
            raise PhononUnavailable
        maximum_pcm_bytes = max(0, self.settings.max_temp_bytes - _WAV_HEADER_BYTES)
        pcm_parts: list[bytes] = []
        total_bytes = 0
        language_code = "de" if language == "de-DE" else "en"
        model_path = self.settings.phonon_model_path_for(language)
        if not model_path:
            raise PhononUnavailable
        model, model_lock = self._get_ptts_model(language_code, model_path)
        if selected_voice not in model.voices:
            raise PhononUnavailable
        for segment in split_text(text):
            if cancel_event is not None and cancel_event.is_set():
                raise PhononFailure
            self._remaining(deadline)
            with model_lock:
                try:
                    with model.stream(segment, voice=selected_voice) as stream:
                        for chunk in stream:
                            if cancel_event is not None and cancel_event.is_set():
                                raise PhononFailure
                            self._remaining(deadline)
                            samples = np.asarray(chunk, dtype=np.float32)
                            if samples.ndim != 1 or not np.isfinite(samples).all():
                                raise PhononFailure
                            pcm = np.rint(np.clip(samples, -1.0, 1.0) * 32767).astype(
                                "<i2"
                            ).tobytes()
                            total_bytes += len(pcm)
                            if total_bytes > maximum_pcm_bytes:
                                raise PhononAudioTooLarge
                            pcm_parts.append(pcm)
                except PhononError:
                    raise
                except (OSError, RuntimeError, ValueError):
                    raise PhononUnavailable from None
        if not total_bytes or total_bytes % 2:
            raise PhononUnavailable
        return b"".join(pcm_parts)

    def _get_ptts_model(self, language: str, model_path: str) -> tuple[object, Lock]:
        with self._ptts_models_lock:
            cached = self._ptts_models.get(language)
            if cached is not None:
                return cached
            try:
                import ptts

                ptts.set_num_threads(self.settings.phonon_threads)
                model = ptts.TTS(
                    str(Path(model_path).expanduser()),
                    quant=self.settings.phonon_quant,
                    lang=language,
                )
            except ImportError:
                raise PhononUnavailable from None
            except (OSError, RuntimeError, ValueError):
                raise PhononUnavailable from None
            cached = (model, Lock())
            self._ptts_models[language] = cached
            return cached

    @staticmethod
    def _remaining(deadline: float) -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PhononTimeout
        return remaining
