from __future__ import annotations

import asyncio
import json
import wave
from dataclasses import replace
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services import SynthesisResult, SynthesisUnavailable
from phonon_test_support import (
    FakeOpener,
    FakeResponse,
    MODEL_DIGESTS,
    approved_phonon_profile,
    phonon_settings,
    request_payload,
)


def tiny_pcm_wav(pcm=b"\x00\x00\x01\x00"):
    output = BytesIO()
    with wave.open(output, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(24_000)
        target.writeframes(pcm)
    return output.getvalue()


@pytest.mark.parametrize(
    ("language", "voice", "model"),
    [
        ("en-US", "fixture-en-voice", "fixture-model-en"),
        ("en-GB", "fixture-uk-voice", "fixture-model-en"),
        ("de-DE", "fixture-de-voice", "fixture-model-de"),
    ],
)
def test_public_api_uses_only_approved_language_voice_and_model(
    settings_factory, monkeypatch, language, voice, model
):
    settings = phonon_settings(settings_factory)
    app = create_app(settings)
    opener = FakeOpener([FakeResponse(b"\x00\x00\x01\x00")])
    app.state.speech_service.phonon_engine._opener = opener
    complete_wav = tiny_pcm_wav()

    def transcode(wav_audio, speed, response_format, cancel_event, *, actual_backend, deadline=None):
        assert wav_audio.startswith(b"RIFF")
        assert speed == 1
        assert response_format == "wav"
        assert actual_backend == "phonon"
        return SynthesisResult(
            complete_wav,
            "audio/wav",
            "speech.wav",
            actual_backend=actual_backend,
        )

    monkeypatch.setattr(app.state.speech_service, "_transcode_wav", transcode)
    response = TestClient(app).post(
        "/v1/audio/speech",
        json={
            "input": "A complete fixture request.",
            "model": "phonon",
            "language": language,
            "voice": voice,
            "response_format": "wav",
        },
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )

    assert response.status_code == 200
    assert response.content == complete_wav
    assert response.headers["x-speech-backend"] == "phonon"
    assert response.headers["x-speech-fallback"] == "false"
    payload = request_payload(opener.calls[0][0])
    assert payload["model"] == MODEL_DIGESTS[model].replace("sha256:", "sha256-", 1)
    assert payload["voice"] == voice


def test_default_phonon_backend_handles_uk_english(settings_factory, monkeypatch):
    settings = phonon_settings(settings_factory, default_backend="phonon")
    app = create_app(settings)
    opener = FakeOpener([FakeResponse(b"\x00\x00")])
    app.state.speech_service.phonon_engine._opener = opener
    monkeypatch.setattr(
        app.state.speech_service,
        "_transcode_wav",
        lambda *_args, **_kwargs: SynthesisResult(
            b"audio", "audio/wav", "speech.wav", actual_backend="phonon"
        ),
    )

    response = TestClient(app).post(
        "/v1/audio/speech",
        json={"input": "A UK English request.", "language": "en-GB"},
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )

    assert response.status_code == 200
    assert response.headers["x-speech-backend"] == "phonon"
    assert request_payload(opener.calls[-1][0])["voice"] == "fixture-uk-voice"


def test_unapproved_voice_is_unavailable_without_endpoint_call(settings_factory):
    settings = phonon_settings(settings_factory)
    app = create_app(settings)
    opener = FakeOpener()
    app.state.speech_service.phonon_engine._opener = opener

    response = TestClient(app).post(
        "/v1/audio/speech",
        json={
            "input": "hello",
            "model": "phonon",
            "language": "en-US",
            "voice": "unreviewed-fixture-voice",
        },
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )

    assert response.status_code == 503
    assert opener.calls == []


def test_q4_synthesis_uses_q4_digest_and_preserves_existing_default(settings_factory, monkeypatch):
    base = approved_phonon_profile()
    q4_digest = "sha256:" + "d" * 64
    approval = replace(
        base,
        voices_by_language_q4={
            "en-US": ("q4-en-male", "q4-en-female"),
            "en-GB": ("q4-en-male", "q4-en-female"),
            "de-DE": ("q4-de-male", "q4-de-female"),
        },
        model_digests_by_language_q4={
            "en-US": q4_digest,
            "en-GB": q4_digest,
            "de-DE": q4_digest,
        },
        models_by_language_q4={
            "en-US": "fixture-q4-en",
            "en-GB": "fixture-q4-en",
            "de-DE": "fixture-q4-de",
        },
        default_voices_by_language_q4={
            "en-US": "q4-en-male",
            "en-GB": "q4-en-male",
            "de-DE": "q4-de-male",
        },
    )
    settings = phonon_settings(settings_factory, phonon_approval=approval)
    app = create_app(settings)
    tags = FakeResponse(
        json.dumps({
            "models": [
                {"name": "fixture-model-en", "digest": "a" * 64},
                {"name": "fixture-model-de", "digest": "b" * 64},
                {"name": "fixture-q4-en", "digest": "d" * 64},
                {"name": "fixture-q4-de", "digest": "d" * 64},
            ]
        }).encode(),
        content_type="application/json",
    )
    opener = FakeOpener([FakeResponse(b"\x00\x00"), FakeResponse(b"\x00\x00")], tags=tags)
    app.state.speech_service.phonon_engine._opener = opener
    monkeypatch.setattr(
        app.state.speech_service,
        "_transcode_wav",
        lambda *_args, **_kwargs: SynthesisResult(
            b"audio", "audio/wav", "speech.wav", actual_backend="phonon"
        ),
    )

    response = TestClient(app).post(
        "/v1/audio/speech",
        json={
            "input": "hello", "model": "phonon", "language": "en-GB",
            "voice": "q4-en-male",
        },
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )

    assert response.status_code == 200
    payload = request_payload(opener.calls[-1][0])
    assert payload["model"] == "sha256-" + "d" * 64
    assert payload["voice"] == "q4-en-male"

    response = TestClient(app).post(
        "/v1/audio/speech",
        json={"input": "hello", "model": "phonon", "language": "en-GB"},
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )
    assert response.status_code == 200
    payload = request_payload(opener.calls[-1][0])
    assert payload["model"] == "sha256-" + "a" * 64
    assert payload["voice"] == "fixture-uk-voice"


def test_invalid_q4_voice_rejected_and_missing_q4_model_falls_back(
    settings_factory, monkeypatch
):
    base = approved_phonon_profile()
    approval = replace(
        base,
        voices_by_language_q4={"en-US": ("q4-en-male",)},
        model_digests_by_language_q4={
            "en-US": "sha256:" + "d" * 64,
        },
        models_by_language_q4={"en-US": "fixture-q4-en"},
        default_voices_by_language_q4={"en-US": "q4-en-male"},
    )
    settings = phonon_settings(settings_factory, phonon_approval=approval)
    app = create_app(settings)
    opener = FakeOpener([FakeResponse(b"\x00\x00")])
    app.state.speech_service.phonon_engine._opener = opener
    monkeypatch.setattr(
        app.state.speech_service,
        "_transcode_wav",
        lambda *_args, **_kwargs: SynthesisResult(
            b"audio", "audio/wav", "speech.wav", actual_backend="phonon"
        ),
    )

    invalid_voice = TestClient(app).post(
        "/v1/audio/speech",
        json={
            "input": "hello",
            "model": "phonon",
            "language": "en-US",
            "voice": "not-a-q4-voice",
        },
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )
    unavailable_q4_voice = TestClient(app).post(
        "/v1/audio/speech",
        json={
            "input": "hello",
            "model": "phonon",
            "language": "en-US",
            "voice": "q4-en-male",
        },
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )
    missing_q4_model = TestClient(app).post(
        "/v1/audio/speech",
        json={
            "input": "hello",
            "model": "phonon",
            "language": "en-US",
            "voice": "fixture-en-voice",
        },
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )

    assert invalid_voice.status_code == 503
    assert unavailable_q4_voice.status_code == 503
    assert missing_q4_model.status_code == 200
    assert len(opener.calls) == 1
    assert request_payload(opener.calls[0][0])["model"] == "sha256-" + "a" * 64


def test_openai_sdk_sends_q4_voice_to_phonon(settings_factory, monkeypatch):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    approval = replace(
        approved_phonon_profile(),
        models_by_language_q4={"de-DE": "fixture-q4-de"},
        model_digests_by_language_q4={"de-DE": "sha256:" + "d" * 64},
        voices_by_language_q4={"de-DE": ("fixture-de-q4",)},
    )
    settings = phonon_settings(settings_factory, phonon_approval=approval)
    app = create_app(settings)
    models = [
        {"name": name, "digest": digest.removeprefix("sha256:")}
        for name, digest in MODEL_DIGESTS.items()
    ] + [{"name": "fixture-q4-de", "digest": "d" * 64}]
    opener = FakeOpener(
        [FakeResponse(b"\x00\x00")],
        tags=FakeResponse(json.dumps({"models": models}).encode(), content_type="application/json"),
    )
    app.state.speech_service.phonon_engine._opener = opener
    wav = tiny_pcm_wav()
    monkeypatch.setattr(
        app.state.speech_service,
        "_transcode_wav",
        lambda *_args, **_kwargs: SynthesisResult(
            wav, "audio/wav", "speech.wav", actual_backend="phonon"
        ),
    )

    async def request():
        http_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        )
        async with openai.AsyncOpenAI(
            api_key=settings.api_key, base_url="http://testserver/v1", http_client=http_client
        ) as client:
            response = await client.audio.speech.create(
                model="phonon",
                voice="fixture-de-q4",
                input="Hallo",
                response_format="wav",
                extra_body={"language": "de-DE"},
            )
            return response.content

    assert asyncio.run(request()) == wav
    payload = request_payload(opener.calls[0][0])
    assert payload["voice"] == "fixture-de-q4"
    assert payload["model"] == "sha256-" + "d" * 64


@pytest.mark.parametrize("gender", ["all", "female", "male"])
def test_named_q4_voices_are_discovered_and_filtered_by_catalog_metadata(settings_factory, gender):
    expected = {
        "en-GB": {
            "female": ("Maeve", "Freya", "Pippa", "Elodie-Rose", "Imogen", "Lottie", "Bryony"),
            "male": ("Alfie", "Hugh", "Edwin", "Spencer", "Toby", "Teddy"),
        },
        "de-DE": {
            "female": ("Nele", "Jette", "Annika", "Jule", "Lotta", "Josefine", "Svea"),
            "male": ("Anton", "Mirko", "Mats", "Henrik", "Leon", "Mika"),
        },
    }
    q4_digest = "sha256:" + "d" * 64
    approval = replace(
        approved_phonon_profile(),
        models_by_language_q4={"en-GB": "fixture-q4-en", "de-DE": "fixture-q4-de"},
        model_digests_by_language_q4={"en-GB": q4_digest, "de-DE": q4_digest},
        voices_by_language_q4={
            language: groups["female"] + groups["male"] + ("unknown-voice",)
            for language, groups in expected.items()
        },
    )
    settings = phonon_settings(settings_factory, phonon_approval=approval)
    app = create_app(settings)
    models = [
        {"name": name, "digest": digest.removeprefix("sha256:")}
        for name, digest in MODEL_DIGESTS.items()
    ] + [
        {"name": "fixture-q4-en", "digest": "d" * 64},
        {"name": "fixture-q4-de", "digest": "d" * 64},
    ]
    app.state.speech_service.phonon_engine._opener = FakeOpener(
        tags=FakeResponse(json.dumps({"models": models}).encode(), content_type="application/json")
    )
    client = TestClient(app)
    response = client.get(
        "/v1/audio/engines",
        params={"gender": gender},
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )
    assert response.status_code == 200
    phonon = next(engine for engine in response.json()["engines"] if engine["id"] == "phonon")
    for locale, groups in expected.items():
        expected_voices = (
            groups["female"] + groups["male"] + ("unknown-voice",)
            if gender == "all" else groups[gender]
        )
        assert phonon["q4_voices"][locale] == list(expected_voices)
        metadata = phonon["voice_metadata"][locale]
        assert "unknown-voice" not in metadata
        for category, names in groups.items():
            for name in names:
                if gender in ("all", category):
                    assert metadata[name]["name"] == name
                    assert metadata[name]["gender"] == category
                    assert metadata[name]["source_id"]
                else:
                    assert name not in metadata
    assert client.get(
        "/v1/audio/engines?gender=invalid",
        headers={"Authorization": f"Bearer {settings.api_key}"},
    ).status_code == 422


def test_catalog_metadata_accepts_exact_source_id_but_not_other_locale():
    from app.phonon_catalog import phonon_voice_metadata

    assert phonon_voice_metadata("en-GB", "6PWnV0Nq4wu7RVBT") == {
        "name": "Maeve", "gender": "female", "source_id": "6PWnV0Nq4wu7RVBT"
    }
    assert phonon_voice_metadata("de-DE", "6PWnV0Nq4wu7RVBT") is None
    assert phonon_voice_metadata("en-GB", "6pWnV0Nq4wu7RVBT") is None


def test_speech_uses_approved_digest_if_tag_changes_after_discovery(
    settings_factory, monkeypatch
):
    settings = phonon_settings(settings_factory)
    app = create_app(settings)
    opener = FakeOpener([FakeResponse(b"\x00\x00")])
    tag_digest = "a" * 64

    def changing_service(request, *, timeout):
        nonlocal tag_digest
        response = opener(request, timeout=timeout)
        if request.full_url.endswith("/api/tags"):
            tag_digest = "c" * 64
        if request.full_url.endswith("/v1/audio/speech"):
            model = request_payload(request)["model"]
            used_digest = tag_digest if model == "fixture-model-en" else model.removeprefix("sha256-")
            assert used_digest == "a" * 64
        return response

    app.state.speech_service.phonon_engine._opener = changing_service
    monkeypatch.setattr(
        app.state.speech_service,
        "_transcode_wav",
        lambda *_args, **_kwargs: SynthesisResult(
            b"audio", "audio/wav", "speech.wav", actual_backend="phonon"
        ),
    )
    response = TestClient(app).post(
        "/v1/audio/speech",
        json={"input": "hello", "model": "phonon", "language": "en-US"},
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )
    assert response.status_code == 200
