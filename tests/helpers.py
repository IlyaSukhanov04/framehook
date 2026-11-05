"""Build word-timed transcripts for tests."""

from __future__ import annotations

from framehook.transcript import Transcript, Word


def speak(text: str, wps: float = 3.2, start: float = 0.1) -> Transcript:
    """Speak ``text`` at a steady pace. ``[1.5]`` inserts a pause of that many seconds."""
    words, at, step = [], start, 1 / wps
    for token in text.split():
        if token.startswith("[") and token.endswith("]"):
            at += float(token[1:-1])
            continue
        words.append(Word(token, at, at + step * 0.95))
        at += step
    return Transcript.from_words(words)
