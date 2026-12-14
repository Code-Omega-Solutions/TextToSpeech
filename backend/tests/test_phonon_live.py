from __future__ import annotations

import os

import pytest

from app.config import Settings
from app.phonon import PhononEngine


pytestmark = pytest.mark.skipif(
    os.environ.get("TTS_PHONON_LIVE_QUALIFICATION") != "1",
    reason="explicit live qualification opt-in is required",
)


def test_live_approved_languages_use_only_preapproved_installed_models(monkeypatch):
    settings = Settings.from_env()
    if not settings.phonon_enabled or settings.phonon_approval is None:
        pytest.skip("Phonon is not explicitly enabled with a reviewed approval record")
    if not settings.phonon_server_url:
        pytest.skip("No explicitly configured local endpoint")
    engine = PhononEngine(settings)
    assert engine.is_available(), (
        "approved model identities must match installed metadata; this test never pulls assets"
    )
    for language, voice in settings.phonon_approval.default_voices_by_language.items():
        pcm = engine.synthesize_pcm(
            "This is a short approved live qualification sample.",
            language,
            voice,
        )
        assert pcm
