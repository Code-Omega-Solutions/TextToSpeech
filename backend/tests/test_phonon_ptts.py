from __future__ import annotations

import hashlib
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.config import PhononApproval
from app.phonon import (
    PhononAudioTooLarge,
    PhononEngine,
    PhononFailure,
    PhononTimeout,
    PhononUnavailable,
)


MODEL_ID = "hf://gradium/phonon-40m-multilingual@6cd789ef4d045ecaaf164e8c49483f90f7346c48"


def ptts_settings(settings_factory, tmp_path, **overrides):
    model_directory = tmp_path / "model"
    model_directory.mkdir()
    weights = model_directory / "model.q4k.gguf"
    weights.write_bytes(b"approved q4k weights")
    weights.chmod(0o644)
    digest = "sha256:" + hashlib.sha256(weights.read_bytes()).hexdigest()
    approval = PhononApproval(
        models_by_language={"en-US": MODEL_ID, "de-DE": MODEL_ID},
        model_digests_by_language={"en-US": digest, "de-DE": digest},
        voices_by_language={"en-US": ("fixture-en",), "de-DE": ("fixture-de",)},
        default_voices_by_language={"en-US": "fixture-en", "de-DE": "fixture-de"},
    )
    values = {
        "phonon_enabled": True,
        "phonon_runtime": "ptts",
        "phonon_server_url": None,
        "phonon_model_path": str(model_directory),
        "phonon_model_id": MODEL_ID,
        "phonon_quant": "q4k",
        "phonon_approval": approval,
    }
    values.update(overrides)
    return settings_factory(**values)


def fake_ptts(tts_class, set_threads=None):
    return SimpleNamespace(TTS=tts_class, set_num_threads=set_threads or (lambda _count: None))


class FakeStream:
    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def __iter__(self):
        return iter(self.chunks)

    def close(self):
        self.closed = True


class FakeTTS:
    def __init__(self, model_path, **kwargs):
        self.model_path = model_path
        self.options = kwargs
        self.streams = []
        self.voices = ["fixture-en", "fixture-de"]

    def stream(self, text, *, voice):
        stream = FakeStream([np.array([-0.5, 0.0, 0.5], dtype=np.float32)])
        self.streams.append((text, voice, stream))
        return stream


def test_ptts_loads_approved_local_q4k_and_streams_pcm(
    monkeypatch, settings_factory, tmp_path
):
    instances = []
    thread_counts = []

    def create_tts(model_path, **kwargs):
        instance = FakeTTS(model_path, **kwargs)
        instances.append(instance)
        return instance

    monkeypatch.setitem(
        sys.modules, "ptts", fake_ptts(create_tts, thread_counts.append)
    )
    engine = PhononEngine(ptts_settings(settings_factory, tmp_path))

    assert engine.is_configured()
    assert engine.voice_catalog(language="ignored") == {}
    assert engine.voice_catalog(language="en-US") == {"en-US": ("fixture-en",)}
    pcm = engine.synthesize_pcm("hello", "en-US", None)

    assert np.frombuffer(pcm, dtype="<i2").tolist() == [-16384, 0, 16384]
    assert instances[0].model_path.endswith("/model")
    assert instances[0].options == {"quant": "q4k", "lang": "en"}
    assert thread_counts == [4]
    assert instances[0].streams[0][0:2] == ("hello", "fixture-en")
    assert instances[0].streams[0][2].closed


def test_ptts_rejects_weights_that_do_not_match_approval(settings_factory, tmp_path):
    settings = ptts_settings(settings_factory, tmp_path)
    weights = Path(settings.phonon_model_path) / "model.q4k.gguf"
    weights.write_bytes(b"changed weights")
    engine = PhononEngine(settings)

    assert not engine.is_configured()
    with pytest.raises(PhononUnavailable):
        engine.synthesize_pcm("hello", "en-US", None)


def test_ptts_rejects_unapproved_voice_without_loading_model(
    monkeypatch, settings_factory, tmp_path
):
    monkeypatch.setitem(sys.modules, "ptts", fake_ptts(FakeTTS))
    engine = PhononEngine(ptts_settings(settings_factory, tmp_path))

    with pytest.raises(PhononUnavailable):
        engine.synthesize_pcm("hello", "en-US", "unapproved")

    assert engine._ptts_models == {}


def test_ptts_rejects_approved_voice_missing_from_local_model(
    monkeypatch, settings_factory, tmp_path
):
    class VoiceLessTTS(FakeTTS):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.voices = []

    monkeypatch.setitem(sys.modules, "ptts", fake_ptts(VoiceLessTTS))
    engine = PhononEngine(ptts_settings(settings_factory, tmp_path))

    with pytest.raises(PhononUnavailable):
        engine.synthesize_pcm("hello", "en-US", "fixture-en")

    assert engine._ptts_models["en"][0].streams == []


def test_ptts_checks_cancellation_while_consuming_stream(
    monkeypatch, settings_factory, tmp_path
):
    cancellation = threading.Event()
    streams = []

    class CancellingTTS(FakeTTS):
        def stream(self, text, *, voice):
            class CancellingStream(FakeStream):
                def __iter__(self):
                    yield np.array([0.0], dtype=np.float32)
                    cancellation.set()
                    yield np.array([0.5], dtype=np.float32)

            stream = CancellingStream([])
            streams.append(stream)
            return stream

    monkeypatch.setitem(sys.modules, "ptts", fake_ptts(CancellingTTS))
    engine = PhononEngine(ptts_settings(settings_factory, tmp_path))

    with pytest.raises(PhononFailure):
        engine.synthesize_pcm(
            "hello", "en-US", None, cancel_event=cancellation
        )

    assert streams[0].closed


def test_ptts_enforces_temporary_audio_limit(monkeypatch, settings_factory, tmp_path):
    monkeypatch.setitem(sys.modules, "ptts", fake_ptts(FakeTTS))
    engine = PhononEngine(
        ptts_settings(settings_factory, tmp_path, max_temp_bytes=48)
    )

    with pytest.raises(PhononAudioTooLarge):
        engine.synthesize_pcm("hello", "en-US", None)


def test_ptts_deadline_is_checked_before_model_load(
    monkeypatch, settings_factory, tmp_path
):
    loaded = []

    def create_tts(*args, **kwargs):
        loaded.append(True)
        return FakeTTS(*args, **kwargs)

    monkeypatch.setitem(sys.modules, "ptts", fake_ptts(create_tts))
    engine = PhononEngine(ptts_settings(settings_factory, tmp_path))

    with pytest.raises(PhononTimeout):
        engine.synthesize_pcm("hello", "en-US", None, deadline=-1.0)

    assert not loaded
