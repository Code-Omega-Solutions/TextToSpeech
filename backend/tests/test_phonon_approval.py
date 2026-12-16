from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from app.config import Settings, load_phonon_approval
from app.services import SpeechService, SynthesisUnavailable
from phonon_test_support import MODEL_DIGESTS


def valid_approval_document():
    def model(tag):
        return {
            "tag": tag,
            "digest": MODEL_DIGESTS[tag],
            "source_url": "https://models.invalid/source",
            "source_revision": "fixture-revision",
            "terms_url": "https://models.invalid/terms",
            "terms_revision": "fixture-terms-revision",
            "terms_status": "approved",
            "license": "fixture-only",
        }

    def voice(identifier):
        return {
            "ids": [identifier],
            "default": identifier,
            "source_url": "https://voices.invalid/source",
            "source_revision": "fixture-voice-revision",
            "terms_url": "https://voices.invalid/terms",
            "terms_revision": "fixture-voice-terms",
            "terms_status": "approved",
        }

    return {
        "status": "approved",
        "intended_use": "private-noncommercial",
        "models": {
            "en-US": model("fixture-model-en"),
            "en-GB": model("fixture-model-en"),
            "de-DE": model("fixture-model-de"),
        },
        "voices": {
            "en-US": voice("fixture-en-voice"),
            "en-GB": voice("fixture-uk-voice"),
            "de-DE": voice("fixture-de-voice"),
        },
    }


def test_approval_loader_accepts_only_complete_operator_reviewed_fixture(tmp_path):
    approval_file = tmp_path / "approval.json"
    approval_file.write_text(json.dumps(valid_approval_document()), encoding="utf-8")
    approval_file.chmod(0o600)

    approval = load_phonon_approval(str(approval_file))

    assert approval is not None
    assert approval.models_by_language["en-US"] == "fixture-model-en"
    assert approval.models_by_language["en-GB"] == "fixture-model-en"
    assert approval.voices_by_language["en-GB"] == ("fixture-uk-voice",)
    assert approval.voices_by_language["de-DE"] == ("fixture-de-voice",)


def test_approval_loader_accepts_q4_models_and_voices(tmp_path):
    document = valid_approval_document()
    document["models_q4"] = {
        "en-US": {
            "tag": "fixture-q4-en",
            "digest": "sha256:" + "d" * 64,
            "source_url": "https://models.invalid/q4-en",
            "source_revision": "fixture-q4-en-revision",
            "terms_url": "https://models.invalid/q4-en/terms",
            "terms_revision": "fixture-q4-en-terms",
            "terms_status": "approved",
            "license": "CC BY-NC 4.0",
        },
        "de-DE": {
            "tag": "fixture-q4-de",
            "digest": "sha256:" + "e" * 64,
            "source_url": "https://models.invalid/q4-de",
            "source_revision": "fixture-q4-de-revision",
            "terms_url": "https://models.invalid/q4-de/terms",
            "terms_revision": "fixture-q4-de-terms",
            "terms_status": "approved",
            "license": "CC BY-NC 4.0",
        },
    }
    document["models_q4"]["en-GB"] = dict(document["models_q4"]["en-US"])
    document["voices_q4"] = {
        "en-US": {
            "ids": ["q4-en-male", "q4-en-female"],
            "default": "q4-en-male",
            "source_url": "https://voices.invalid/q4-en",
            "source_revision": "fixture-q4-en-voice-revision",
            "terms_url": "https://voices.invalid/q4-en/terms",
            "terms_revision": "fixture-q4-en-voice-terms",
            "terms_status": "approved",
        },
        "de-DE": {
            "ids": ["q4-de-male", "q4-de-female"],
            "default": "q4-de-male",
            "source_url": "https://voices.invalid/q4-de",
            "source_revision": "fixture-q4-de-voice-revision",
            "terms_url": "https://voices.invalid/q4-de/terms",
            "terms_revision": "fixture-q4-de-voice-terms",
            "terms_status": "approved",
        },
    }
    document["voices_q4"]["en-GB"] = dict(document["voices_q4"]["en-US"])
    approval_file = tmp_path / "approval.json"
    approval_file.write_text(json.dumps(document), encoding="utf-8")

    approval = load_phonon_approval(str(approval_file))

    assert approval is not None
    assert approval.voices_by_language_q4["en-US"] == (
        "q4-en-male",
        "q4-en-female",
    )
    assert approval.voices_by_language_q4["de-DE"] == (
        "q4-de-male",
        "q4-de-female",
    )
    assert approval.model_digests_by_language_q4["de-DE"] == "sha256:" + "e" * 64
    assert approval.default_voices_by_language_q4["de-DE"] == "q4-de-male"
    assert approval.voices_by_language_q4["en-GB"] == ("q4-en-male", "q4-en-female")


@pytest.mark.parametrize("extra_section", ["models_q4", "voices_q4"])
def test_approval_loader_rejects_unpaired_q4_locales(tmp_path, extra_section):
    document = valid_approval_document()
    document["models_q4"] = {}
    document["voices_q4"] = {}
    document[extra_section]["en-GB"] = {}
    approval_file = tmp_path / "approval.json"
    approval_file.write_text(json.dumps(document), encoding="utf-8")

    assert load_phonon_approval(str(approval_file)) is None


def test_approval_loader_accepts_existing_us_english_and_german_profile(tmp_path):
    document = valid_approval_document()
    document["models"].pop("en-GB")
    document["voices"].pop("en-GB")
    approval_file = tmp_path / "approval.json"
    approval_file.write_text(json.dumps(document), encoding="utf-8")
    approval_file.chmod(0o600)

    assert load_phonon_approval(str(approval_file)) is not None


def test_approval_loader_rejects_non_object_document(tmp_path):
    approval_file = tmp_path / "approval.json"
    approval_file.write_text("[]", encoding="utf-8")
    approval_file.chmod(0o600)

    assert load_phonon_approval(str(approval_file)) is None


@pytest.mark.parametrize(
    "change",
    [
        lambda document: document.update(status="draft"),
        lambda document: document.update(intended_use="commercial"),
        lambda document: document.pop("models"),
        lambda document: document["models"]["de-DE"].update(terms_status="unreviewed"),
        lambda document: document["models"]["en-US"].pop("digest"),
        lambda document: document["models"]["de-DE"].update(digest="sha256:invalid"),
        lambda document: document["voices"]["en-US"].update(ids=[]),
        lambda document: document["voices"]["de-DE"].update(default="not-listed"),
    ],
)
def test_incomplete_or_unapproved_record_is_fail_closed(tmp_path, change):
    document = valid_approval_document()
    change(document)
    approval_file = tmp_path / "approval.json"
    approval_file.write_text(json.dumps(document), encoding="utf-8")

    assert load_phonon_approval(str(approval_file)) is None


@pytest.mark.skipif(
    __import__("os").name == "nt",
    reason="This runner does not grant the Windows symlink privilege",
)
def test_approval_symlink_is_not_accepted(tmp_path):
    target = tmp_path / "approval.json"
    target.write_text(json.dumps(valid_approval_document()), encoding="utf-8")
    target.chmod(0o600)
    link = tmp_path / "approval-link.json"
    link.symlink_to(target)

    assert load_phonon_approval(str(link)) is None


def test_no_approval_never_attempts_endpoint_or_enables_engine(settings_factory):
    settings = settings_factory(
        phonon_enabled=True,
        phonon_server_url="http://127.0.0.1:11434",
        phonon_approval=None,
    )
    service = SpeechService(settings)
    calls = []
    service.phonon_engine._opener = lambda *_args, **_kwargs: calls.append(True)

    info = next(
        entry for entry in service.engine_registry.catalog() if entry["id"] == "phonon"
    )
    assert info == {
        "id": "phonon",
        "available": False,
        "languages": [],
        "voices": {},
        "q4_voices": {},
        "voice_metadata": {},
    }
    with pytest.raises(SynthesisUnavailable):
        service.synthesize_reserved("hello", "en-US", 1, "wav", backend="phonon")
    assert calls == []


@pytest.mark.parametrize(
    "url",
    [
        "http://192.0.2.10:11434",
        "http://example.invalid",
        "http://127.0.0.1:11434/path",
        "http://user:pass@127.0.0.1:11434",
        "http://127.0.0.1:11434?token=secret",
    ],
)
def test_unsafe_phonon_endpoint_forms_are_rejected(monkeypatch, url):
    monkeypatch.setenv("TTS_API_KEY", "unit-test-api-key")
    monkeypatch.setenv("TTS_PHONON_SERVER_URL", url)

    with pytest.raises(ValidationError):
        Settings.from_env()
