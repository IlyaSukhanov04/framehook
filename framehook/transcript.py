"""Load word-timed transcripts from SRT, WebVTT or JSON and split them into sentences."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_CUE_TIME = re.compile(
    r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
)
_TAG = re.compile(r"<[^>]*>|\{\\[^}]*\}")
_ENDS_SENTENCE = re.compile(r"[.?!\u2026][\"'\u201d\u2019)\]]*$")
_ABBREVIATIONS = {"mr.", "mrs.", "ms.", "dr.", "vs.", "e.g.", "i.e.", "etc.", "st.", "no."}


class TranscriptError(ValueError):
    """The transcript file could not be understood."""


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float

    @property
    def token(self) -> str:
        """Lowercase word without surrounding punctuation."""
        text = self.text.lower().replace("\u2019", "'")
        return re.sub(r"^[^\w$%]+|[^\w$%]+$", "", text)


@dataclass(frozen=True)
class Sentence:
    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def start(self) -> float:
        return self.words[0].start

    @property
    def end(self) -> float:
        return self.words[-1].end

    @property
    def is_question(self) -> bool:
        return "?" in self.words[-1].text

    def __len__(self) -> int:
        return len(self.words)


@dataclass(frozen=True)
class Transcript:
    words: tuple[Word, ...]
    sentences: tuple[Sentence, ...]

    @classmethod
    def from_words(cls, words: list[Word]) -> Transcript:
        words = sorted((w for w in words if w.token), key=lambda w: (w.start, w.end))
        if not words:
            raise TranscriptError("transcript contains no words")
        return cls(tuple(words), tuple(_split_sentences(words)))

    @property
    def start(self) -> float:
        return self.words[0].start

    @property
    def end(self) -> float:
        return max(w.end for w in self.words)

    def to_dict(self) -> dict[str, Any]:
        return {
            "word_count": len(self.words),
            "sentences": [
                {"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text}
                for s in self.sentences
            ],
        }


def _split_sentences(words: list[Word]) -> list[Sentence]:
    punctuated = any(_is_sentence_end(w.text) for w in words[:-1])
    # Auto-captions often have no punctuation: fall back to pauses and a length cap.
    pause = 1.0 if punctuated else 0.35
    sentences: list[Sentence] = []
    current: list[Word] = []
    for i, word in enumerate(words):
        current.append(word)
        last = i == len(words) - 1
        gap = 0.0 if last else words[i + 1].start - word.end
        too_long = not punctuated and len(current) >= 14
        if last or _is_sentence_end(word.text) or gap >= pause or too_long:
            sentences.append(Sentence(tuple(current)))
            current = []
    return sentences


def _is_sentence_end(text: str) -> bool:
    return bool(_ENDS_SENTENCE.search(text)) and text.lower() not in _ABBREVIATIONS


def _spread(text: str, start: float, end: float) -> list[Word]:
    """Share a cue's duration between its words by length.

    A word-by-word SRT has one word per cue, so its timings pass through untouched.
    """
    tokens = html.unescape(_TAG.sub("", text)).split()
    if not tokens:
        return []
    end = max(end, start)
    weights = [len(t) + 1 for t in tokens]
    scale = (end - start) / sum(weights)
    out, at = [], start
    for token, weight in zip(tokens, weights):
        out.append(Word(token, at, at + weight * scale))
        at += weight * scale
    return out


def parse_captions(text: str) -> Transcript:
    """Parse SRT or WebVTT text."""
    words: list[Word] = []
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    for block in re.split(r"\n[ \t]*\n", text):
        lines = block.strip().split("\n")
        for i, line in enumerate(lines):
            match = _CUE_TIME.search(line)
            if match:
                g = match.groups()
                words += _spread(" ".join(lines[i + 1 :]), _seconds(g[:4]), _seconds(g[4:]))
                break
    if not words:
        raise TranscriptError("no caption cues found (expected SRT or WebVTT)")
    return Transcript.from_words(words)


def _seconds(parts: tuple[str | None, ...]) -> float:
    hours, minutes, seconds, fraction = parts
    return (
        int(hours or 0) * 3600
        + int(minutes or 0) * 60
        + int(seconds or 0)
        + int((fraction or "0").ljust(3, "0")) / 1000
    )


def parse_json(data: Any) -> Transcript:
    """Parse word-timed JSON.

    Accepts a list of ``{"word", "start", "end"}``, an object with a ``words`` list, or
    Whisper-style ``segments`` with or without per-segment ``words``.
    """
    words: list[Word] = []
    try:
        if isinstance(data, dict) and "segments" in data:
            for segment in data["segments"]:
                if segment.get("words"):
                    words += _json_words(segment["words"])
                else:
                    words += _spread(
                        segment["text"], float(segment["start"]), float(segment["end"])
                    )
        elif isinstance(data, dict) and "words" in data:
            words = _json_words(data["words"])
        elif isinstance(data, list):
            words = _json_words(data)
        else:
            raise TranscriptError("JSON transcript needs a 'words' or 'segments' list")
    except (KeyError, TypeError, AttributeError) as exc:
        raise TranscriptError(f"malformed JSON transcript: {exc!r}") from exc
    return Transcript.from_words(words)


def _json_words(items: list[dict[str, Any]]) -> list[Word]:
    out: list[Word] = []
    for item in items:
        text = str(item["word"] if "word" in item else item["text"]).strip()
        # Some aligners leave numerals untimed; pin those to the previous word.
        start = float(item.get("start", out[-1].end if out else 0.0))
        end = float(item.get("end", start))
        out += _spread(text, start, end)
    return out


def load_transcript(path: str | Path) -> Transcript:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        try:
            return parse_json(json.loads(text))
        except json.JSONDecodeError as exc:
            raise TranscriptError(f"{path.name} is not valid JSON: {exc}") from exc
    return parse_captions(text)
