from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from app.phonon_catalog import phonon_voice_metadata


@dataclass(frozen=True)
class EngineDescriptor:
    identifier: str
    languages: tuple[str, ...]
    voices_by_language: Mapping[str, tuple[str, ...]]
    voices_by_language_q4: Mapping[str, tuple[str, ...]] | None = None

    def __post_init__(self) -> None:
        if not self.identifier or self.identifier.strip() != self.identifier:
            raise ValueError("engine identifier must be nonempty and trimmed")
        if not self.languages or len(set(self.languages)) != len(self.languages):
            raise ValueError("engine languages must be nonempty and unique")
        if not set(self.voices_by_language).issubset(self.languages):
            raise ValueError("engine voices must belong to a supported language")
        for language, voices in self.voices_by_language.items():
            if len(set(voices)) != len(voices) or any(not voice for voice in voices):
                raise ValueError(f"engine voices for {language} must be nonempty and unique")
        object.__setattr__(
            self,
            "voices_by_language",
            MappingProxyType(
                {language: tuple(voices) for language, voices in self.voices_by_language.items()}
            ),
        )
        if self.voices_by_language_q4 is not None:
            for language, voices in self.voices_by_language_q4.items():
                if language not in self.languages:
                    raise ValueError(
                        f"Q4 voices language {language} not in engine languages"
                    )
                if len(set(voices)) != len(voices) or any(not voice for voice in voices):
                    raise ValueError(
                        f"engine Q4 voices for {language} must be nonempty and unique"
                    )
            object.__setattr__(
                self,
                "voices_by_language_q4",
                MappingProxyType(
                    {language: tuple(voices) for language, voices in self.voices_by_language_q4.items()}
                ),
            )


@dataclass(frozen=True)
class EngineRegistration:
    descriptor: EngineDescriptor
    enabled: Callable[[], bool]
    ready: Callable[[], bool]
    synthesize: Callable[..., Any]
    voice_catalog: Callable[[], Mapping[str, tuple[str, ...]]] | None = None
    q4_voice_catalog: Callable[[], Mapping[str, tuple[str, ...]]] | None = None

    def is_available(self) -> bool:
        return bool(self.enabled() and self.ready())

    def public_info(self, gender: Literal["all", "male", "female"] = "all") -> dict[str, object]:
        available = self.is_available()
        if self.voice_catalog is None:
            voices_by_language = self.descriptor.voices_by_language
            languages = self.descriptor.languages
        else:
            voices_by_language = self.voice_catalog() if available else {}
            languages = tuple(
                language
                for language in self.descriptor.languages
                if language in voices_by_language
            )
        if self.voice_catalog is not None and not languages:
            # A dynamically qualified engine must not advertise availability
            # before its approved voice catalog has been loaded.
            available = False
        q4_voices = {}
        if available:
            q4_catalog = (
                self.q4_voice_catalog()
                if self.q4_voice_catalog is not None
                else self.descriptor.voices_by_language_q4 or {}
            )
            q4_voices = {
                language: list(voices)
                for language, voices in q4_catalog.items()
                if language in languages and voices
            }
        public_voices = {
            language: list(voices)
            for language, voices in voices_by_language.items()
            if language in languages
        }
        metadata: dict[str, dict[str, dict[str, str]]] = {}
        if self.descriptor.identifier == "phonon":
            for language in languages:
                locale_metadata = {}
                for voice in (*voices_by_language.get(language, ()), *q4_voices.get(language, ())):
                    details = phonon_voice_metadata(language, voice)
                    if details is not None:
                        locale_metadata[voice] = details
                if locale_metadata:
                    metadata[language] = locale_metadata
        if gender != "all":
            def matches(language: str, voice: str) -> bool:
                return metadata.get(language, {}).get(voice, {}).get("gender") == gender

            public_voices = {
                language: [voice for voice in voices if matches(language, voice)]
                for language, voices in public_voices.items()
            }
            q4_voices = {
                language: [voice for voice in voices if matches(language, voice)]
                for language, voices in q4_voices.items()
            }
            metadata = {
                language: {voice: details for voice, details in voices.items()
                           if details["gender"] == gender}
                for language, voices in metadata.items()
            }
        info: dict[str, object] = {
            "id": self.descriptor.identifier,
            "available": available,
            "languages": list(languages),
            "voices": public_voices,
            "q4_voices": q4_voices,
        }
        if self.descriptor.identifier == "phonon":
            info["voice_metadata"] = metadata
        return info


class EngineRegistry:
    def __init__(self, engines: Iterable[EngineRegistration]) -> None:
        registered: dict[str, EngineRegistration] = {}
        for engine in engines:
            identifier = engine.descriptor.identifier
            if identifier in registered:
                raise ValueError(f"duplicate speech engine identifier: {identifier}")
            registered[identifier] = engine
        self._engines = MappingProxyType(registered)

    def resolve(self, identifier: str) -> EngineRegistration | None:
        return self._engines.get(identifier)

    def catalog(self, gender: Literal["all", "male", "female"] = "all") -> list[dict[str, object]]:
        return [self._engines[key].public_info(gender) for key in sorted(self._engines)]
