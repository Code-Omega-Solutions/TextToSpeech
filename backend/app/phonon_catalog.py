from __future__ import annotations

# The 26 voices requested in issue #31, from the pinned Gradium catalog.
_VOICES = {
    "en-GB": {
        "female": (
            ("Maeve", "6PWnV0Nq4wu7RVBT"),
            ("Freya", "GgfEkEJtxZR7gnpy"),
            ("Pippa", "uem82D50GRv2Dwma"),
            ("Elodie-Rose", "y9bQqIDnyxwqK01t"),
            ("Imogen", "gDT1nz7Ie36ZhL-C"),
            ("Lottie", "m9MxpY6IUGXtWp76"),
            ("Bryony", "gfP44RlHwr2kEwk7"),
        ),
        "male": (
            ("Alfie", "X6NceqF285Gr04gb"),
            ("Hugh", "YyKcxPG7iIgS3jsK"),
            ("Edwin", "zUCxzrOrugTSis03"),
            ("Spencer", "JOW0vchyswkQUMDS"),
            ("Toby", "dME3IWyZBvmh1n1q"),
            ("Teddy", "Zn7g6NxLqXlJb7Qi"),
        ),
    },
    "de-DE": {
        "female": (
            ("Nele", "2A2fFf8SkDEJ8nzx"),
            ("Jette", "4Mn9VfG2wsLLEzi5"),
            ("Annika", "p6Uutkyi3j2iNAUu"),
            ("Jule", "MxhgvuHuUER7qjmL"),
            ("Lotta", "MOrDPn052KUlnKXk"),
            ("Josefine", "yadpmqsHVrYC0NJp"),
            ("Svea", "Adoh4wA9tp5QXJi9"),
        ),
        "male": (
            ("Anton", "3ZKKapPOvuWFcw9f"),
            ("Mirko", "Xn9xDzqSSr4xGTNg"),
            ("Mats", "Kf5m22mROozoMWj3"),
            ("Henrik", "yyS1KYWs6mXoEw7D"),
            ("Leon", "20zdyYrQPzKlCwkk"),
            ("Mika", "R3uU1GTAZJotUhUs"),
        ),
    },
}


def phonon_voice_metadata(language: str, voice: str) -> dict[str, str] | None:
    for gender, entries in _VOICES.get(language, {}).items():
        for name, source_id in entries:
            if voice == source_id or voice.casefold() == name.casefold():
                return {"name": name, "gender": gender, "source_id": source_id}
    return None
