import os

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_api_key_is_required(monkeypatch):
    monkeypatch.setenv("TTS_AUTH_ENABLED", "true")
    monkeypatch.delenv("TTS_API_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings.from_env()


def test_auth_can_be_disabled_explicitly_without_an_api_key(monkeypatch):
    monkeypatch.setenv("TTS_AUTH_ENABLED", "false")
    monkeypatch.delenv("TTS_API_KEY", raising=False)
    assert Settings.from_env().auth_enabled is False


def test_auth_is_enabled_by_default(settings):
    assert settings.auth_enabled is True


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TTS_API_KEY", "   "),
        ("TTS_PORT", "0"),
        ("TTS_PORT", "65536"),
        ("TTS_BASE_RATE_WPM", "59"),
        ("TTS_MAX_CONCURRENT_SYNTHESIS", "9"),
        ("TTS_REQUEST_TIMEOUT_SECONDS", "181"),
        ("TTS_MAX_OUTPUT_BYTES", "1024"),
        ("TTS_DEFAULT_LANGUAGE", "fr"),
        ("TTS_MIN_DETECTION_CHARS", "1001"),
        ("TTS_PHONON_THREADS", "0"),
        ("TTS_PHONON_THREADS", "17"),
    ],
)
def test_invalid_environment_settings_are_rejected(monkeypatch, name, value):
    monkeypatch.setenv("TTS_API_KEY", "unit-test-api-key")
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings.from_env()


def test_defaults_and_environment_values(settings):
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.voice_de_de == "Anna (Deutsch (Deutschland))"
    assert settings.voice_en_us == "Samantha"
    assert settings.voice_en_gb == "Daniel"
    assert settings.max_output_bytes == 26_214_400
    assert settings.default_backend == "macos-say"
    assert settings.vibevoice_enabled is False
    assert settings.vibevoice_qualified is False
    assert settings.vibevoice_research_only is False
    assert settings.vibevoice_worker_peak_memory_bytes is None
    assert settings.higher_priority_memory_reserve_bytes is None
    assert settings.phonon_enabled is False
    assert settings.phonon_runtime == "ollama"
    assert settings.phonon_server_url is None
    assert settings.phonon_model_path is None
    assert settings.phonon_model_id is None
    assert settings.phonon_model_path_en_us is None
    assert settings.phonon_model_id_en_us is None
    assert settings.phonon_model_path_de_de is None
    assert settings.phonon_model_id_de_de is None
    assert settings.phonon_threads == 4
    assert settings.phonon_approval is None


def test_ptts_requires_pinned_local_model_configuration(monkeypatch):
    monkeypatch.setenv("TTS_API_KEY", "unit-test-api-key")
    monkeypatch.setenv("TTS_PHONON_ENABLED", "true")
    monkeypatch.setenv("TTS_PHONON_RUNTIME", "ptts")
    with pytest.raises(ValidationError, match="TTS_PHONON_MODEL_PATH"):
        Settings.from_env()


def test_ptts_model_id_must_pin_a_gradium_revision(monkeypatch, tmp_path):
    monkeypatch.setenv("TTS_API_KEY", "unit-test-api-key")
    monkeypatch.setenv("TTS_PHONON_ENABLED", "true")
    monkeypatch.setenv("TTS_PHONON_RUNTIME", "ptts")
    monkeypatch.setenv("TTS_PHONON_MODEL_PATH", str(tmp_path))
    monkeypatch.setenv("TTS_PHONON_MODEL_ID", "gradium/phonon-40m-multilingual")
    with pytest.raises(ValidationError, match="pin an approved model"):
        Settings.from_env()


def test_ptts_accepts_per_language_pinned_model_directories(monkeypatch, tmp_path):
    monkeypatch.setenv("TTS_API_KEY", "unit-test-api-key")
    monkeypatch.setenv("TTS_PHONON_ENABLED", "true")
    monkeypatch.setenv("TTS_PHONON_RUNTIME", "ptts")
    monkeypatch.setenv(
        "TTS_PHONON_MODEL_PATH_EN_US", str(tmp_path / "english")
    )
    monkeypatch.setenv(
        "TTS_PHONON_MODEL_ID_EN_US",
        "ollama://registry.ollama.ai/library/phonon:31m-en@sha256:"
        + "1" * 64,
    )
    monkeypatch.setenv(
        "TTS_PHONON_MODEL_PATH_DE_DE", str(tmp_path / "german")
    )
    monkeypatch.setenv(
        "TTS_PHONON_MODEL_ID_DE_DE",
        "ollama://registry.ollama.ai/library/phonon:40m-de@sha256:"
        + "2" * 64,
    )

    settings = Settings.from_env()

    assert settings.phonon_model_path_for("en-US") == str(tmp_path / "english")
    assert settings.phonon_model_path_for("en-GB") == str(tmp_path / "english")
    assert settings.phonon_model_path_for("de-DE") == str(tmp_path / "german")
    assert settings.phonon_model_id_for("en-US").endswith("1" * 64)
    assert settings.phonon_model_id_for("de-DE").endswith("2" * 64)
    assert settings.phonon_model_path_for("fr-FR") is None


def test_phonon_can_be_enabled_without_implicit_model_or_voice_approval(monkeypatch):
    monkeypatch.setenv("TTS_API_KEY", "unit-test-api-key")
    monkeypatch.setenv("TTS_PHONON_ENABLED", "true")
    monkeypatch.setenv("TTS_PHONON_SERVER_URL", "http://127.0.0.1:11434")
    monkeypatch.delenv("TTS_PHONON_APPROVAL_FILE", raising=False)

    settings = Settings.from_env()

    assert settings.phonon_enabled is True
    assert settings.phonon_approval is None


def test_phonon_cannot_be_selected_as_default_without_explicit_enable(monkeypatch):
    monkeypatch.setenv("TTS_API_KEY", "unit-test-api-key")
    monkeypatch.setenv("TTS_DEFAULT_BACKEND", "phonon")
    monkeypatch.setenv("TTS_PHONON_ENABLED", "false")

    with pytest.raises(ValidationError):
        Settings.from_env()


def test_all_interface_host_binding_is_configurable(monkeypatch):
    monkeypatch.setenv("TTS_HOST", "0.0.0.0")
    monkeypatch.setenv("TTS_API_KEY", "unit-test-api-key")
    assert Settings.from_env().host == "0.0.0.0"


def test_vibevoice_requires_explicit_measured_memory_budgets(monkeypatch):
    monkeypatch.setenv("TTS_VIBEVOICE_ENABLED", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_RESEARCH_ONLY", "true")
    monkeypatch.delenv("TTS_VIBEVOICE_WORKER_PEAK_MEMORY_BYTES", raising=False)
    monkeypatch.delenv("TTS_HIGHER_PRIORITY_MEMORY_RESERVE_BYTES", raising=False)
    with pytest.raises(ValidationError):
        Settings.from_env()


def test_vibevoice_requires_explicit_research_only_authorization(monkeypatch):
    monkeypatch.setenv("TTS_VIBEVOICE_ENABLED", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_QUALIFIED", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_WORKER_PEAK_MEMORY_BYTES", "8589934592")
    monkeypatch.setenv("TTS_HIGHER_PRIORITY_MEMORY_RESERVE_BYTES", "4294967296")
    monkeypatch.delenv("TTS_VIBEVOICE_RESEARCH_ONLY", raising=False)
    with pytest.raises(ValidationError, match="research-only"):
        Settings.from_env()


def test_vibevoice_can_be_enabled_with_explicit_memory_budgets(monkeypatch):
    monkeypatch.setenv("TTS_VIBEVOICE_ENABLED", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_QUALIFIED", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_RESEARCH_ONLY", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_WORKER_PEAK_MEMORY_BYTES", "8589934592")
    monkeypatch.setenv("TTS_HIGHER_PRIORITY_MEMORY_RESERVE_BYTES", "4294967296")
    settings = Settings.from_env()
    assert settings.vibevoice_enabled is True
    assert settings.vibevoice_research_only is True
    assert settings.vibevoice_qualified is True
    assert settings.vibevoice_worker_peak_memory_bytes == 8_589_934_592
    assert settings.higher_priority_memory_reserve_bytes == 4_294_967_296


@pytest.mark.parametrize("backend", ["", "other", "VibeVoice", "vibevoice"])
def test_invalid_default_backend_is_rejected(monkeypatch, backend):
    monkeypatch.setenv("TTS_DEFAULT_BACKEND", backend)
    with pytest.raises(ValidationError):
        Settings.from_env()


def test_vibevoice_cannot_be_selected_as_serving_default(monkeypatch):
    monkeypatch.setenv("TTS_DEFAULT_BACKEND", "vibevoice")
    monkeypatch.setenv("TTS_VIBEVOICE_ENABLED", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_RESEARCH_ONLY", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_QUALIFIED", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_WORKER_PEAK_MEMORY_BYTES", "8589934592")
    monkeypatch.setenv("TTS_HIGHER_PRIORITY_MEMORY_RESERVE_BYTES", "4294967296")
    with pytest.raises(ValidationError):
        Settings.from_env()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TTS_VIBEVOICE_WORKER_TIMEOUT_SECONDS", "0"),
        ("TTS_VIBEVOICE_WORKER_TIMEOUT_SECONDS", "181"),
        ("TTS_VIBEVOICE_WORKER_PEAK_MEMORY_BYTES", "0"),
        ("TTS_HIGHER_PRIORITY_MEMORY_RESERVE_BYTES", "-1"),
    ],
)
def test_invalid_vibevoice_limits_are_rejected(monkeypatch, name, value):
    monkeypatch.setenv("TTS_VIBEVOICE_ENABLED", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_QUALIFIED", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_RESEARCH_ONLY", "true")
    monkeypatch.setenv("TTS_VIBEVOICE_WORKER_PEAK_MEMORY_BYTES", "8589934592")
    monkeypatch.setenv("TTS_HIGHER_PRIORITY_MEMORY_RESERVE_BYTES", "4294967296")
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings.from_env()


def test_protected_credential_file_is_used(monkeypatch, tmp_path):
    credential = tmp_path / "credential"
    credential.write_text("test-file-key\n", encoding="utf-8")
    credential.chmod(0o600)
    monkeypatch.delenv("TTS_API_KEY", raising=False)
    monkeypatch.setenv("TTS_API_KEY_FILE", str(credential))
    assert Settings.from_env().api_key == "test-file-key"


def test_credential_sources_must_not_conflict(monkeypatch, tmp_path):
    credential = tmp_path / "credential"
    credential.write_text("file-key", encoding="utf-8")
    credential.chmod(0o600)
    monkeypatch.setenv("TTS_API_KEY", "environment-key")
    monkeypatch.setenv("TTS_API_KEY_FILE", str(credential))
    with pytest.raises(ValueError):
        Settings.from_env()


@pytest.mark.parametrize("mode", [0o640, 0o644, 0o666])
@pytest.mark.skipif(
    os.name == "nt",
    reason="Windows ACLs do not expose POSIX permission bits to pathlib.chmod",
)
def test_credential_file_requires_private_permissions(monkeypatch, tmp_path, mode):
    credential = tmp_path / "credential"
    credential.write_text("file-key", encoding="utf-8")
    credential.chmod(mode)
    monkeypatch.delenv("TTS_API_KEY", raising=False)
    monkeypatch.setenv("TTS_API_KEY_FILE", str(credential))
    with pytest.raises(ValueError):
        Settings.from_env()


@pytest.mark.parametrize("contents", ["", "  \n"])
def test_empty_credential_file_is_rejected(monkeypatch, tmp_path, contents):
    credential = tmp_path / "credential"
    credential.write_text(contents, encoding="utf-8")
    credential.chmod(0o600)
    monkeypatch.delenv("TTS_API_KEY", raising=False)
    monkeypatch.setenv("TTS_API_KEY_FILE", str(credential))
    with pytest.raises(ValueError):
        Settings.from_env()


def test_missing_credential_file_is_rejected(monkeypatch, tmp_path):
    monkeypatch.delenv("TTS_API_KEY", raising=False)
    monkeypatch.setenv("TTS_API_KEY_FILE", str(tmp_path / "missing"))
    with pytest.raises(ValueError):
        Settings.from_env()


@pytest.mark.skipif(
    os.name == "nt",
    reason="This runner does not grant the Windows symlink privilege",
)
def test_credential_symlink_is_rejected(monkeypatch, tmp_path):
    credential = tmp_path / "credential"
    credential.write_text("file-key", encoding="utf-8")
    credential.chmod(0o600)
    link = tmp_path / "link"
    link.symlink_to(credential)
    monkeypatch.delenv("TTS_API_KEY", raising=False)
    monkeypatch.setenv("TTS_API_KEY_FILE", str(link))
    with pytest.raises(ValueError):
        Settings.from_env()


def test_invalid_settings_do_not_include_credential_in_error(monkeypatch):
    monkeypatch.setenv("TTS_API_KEY", "synthetic-secret-marker")
    monkeypatch.setenv("TTS_PORT", "invalid")
    with pytest.raises(ValueError) as exc:
        Settings.from_env()
    assert "synthetic-secret-marker" not in str(exc.value)


@pytest.mark.parametrize("value", ["0", "-1", "invalid"])
def test_temporary_disk_budget_must_be_positive(monkeypatch, value):
    monkeypatch.setenv("TTS_MAX_TEMP_BYTES", value)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_default_temporary_disk_budget(settings):
    assert settings.max_temp_bytes == 256 * 1024 * 1024
