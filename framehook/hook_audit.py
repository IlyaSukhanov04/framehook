"""Audit a word-timed transcript against short-form retention rules."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import fmean

from . import lexicon as lex
from .config import Config
from .models import Finding, clamp, ramp, timecode
from .transcript import Sentence, Transcript, Word


@dataclass
class ScriptReport:
    """Scores are 0-100 and only present for checks that apply to this script."""

    scores: dict[str, float] = field(default_factory=dict)
    metrics: dict[str, object] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)


def _plain(words: tuple[Word, ...] | list[Word]) -> str:
    return " ".join(w.token for w in words)


def _word_at(words: tuple[Word, ...] | list[Word], char_index: int) -> Word:
    """The word that covers a character position in ``_plain(words)``."""
    at = 0
    for word in words:
        at += len(word.token) + 1
        if char_index < at:
            return word
    return words[-1]


def _stem(token: str) -> str:
    token = token.replace("'s", "")
    for suffix in ("ing", "ers", "ies", "ed", "es", "er", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            return token[: -len(suffix)]
    return token


def _is_content(word: Word) -> bool:
    token = word.token
    if token in lex.STOPWORDS:
        return False
    return len(token) > 2 or any(c.isdigit() for c in token) or word.text.isupper()


def hook_sentences(transcript: Transcript, cfg: Config) -> list[Sentence]:
    """The opening lines: up to four sentences that start inside the hook window."""
    limit = transcript.start + cfg.hook_window
    return [s for i, s in enumerate(transcript.sentences) if i == 0 or s.start < limit][:4]


# --- Hook structure ---------------------------------------------------------------------


def _topic(transcript: Transcript, cfg: Config, report: ScriptReport) -> float:
    words = transcript.words
    text = _plain(words)
    preamble_end = lex.PREAMBLES.match(text).end()
    greeting = bool(lex.GREETING.match(text))
    after = [w for w in words if w.start >= _word_at(words, preamble_end).start]
    named = next((w for w in after if _is_content(w)), None)
    onset = named.start if named else transcript.end

    # A hook that names the real subject uses words the rest of the script comes back to.
    hook = hook_sentences(transcript, cfg)
    hook_end = hook[-1].end
    opening = {_stem(w.token) for s in hook for w in s.words if _is_content(w)}
    body = {_stem(w.token) for w in words if w.start >= hook_end and _is_content(w)}
    anchored = not body or bool(opening & body)

    late = onset > cfg.topic_deadline
    if greeting or late:
        report.findings.append(
            Finding(
                "slow_topic",
                "TOPIC DELAYED",
                "high" if late else "medium",
                "hook",
                0.0,
                onset,
                f"The subject arrives at {timecode(onset)}"
                + (" after a greeting or setup line." if greeting else "."),
                "Delete everything before the subject. The first spoken words should say what "
                "this is about.",
                onset,
            )
        )
    elif not anchored:
        report.findings.append(
            Finding(
                "topic_mismatch", "HOOK OFF TOPIC", "low", "hook", 0.0, hook_end,
                "No key word from the hook comes up again in the body.",
                "Name the actual subject in the hook, using the word the body uses.",
            )
        )
    else:
        report.findings.append(
            Finding(
                "topic_ok", "TOPIC CLEAR", "pass", "hook", onset, named.end,
                f'The subject lands at {timecode(onset)} ("{named.token}").', value=onset,
            )
        )
    report.metrics["topic_onset"] = round(onset, 2)
    score = 100.0 if not late else ramp(onset, cfg.topic_deadline * 2.5, cfg.topic_deadline)
    return clamp(score - (30 if greeting else 0) - (0 if anchored else 25))


def find_contrast(transcript: Transcript, cfg: Config) -> tuple[str, Word | None]:
    """Return ``("stated" | "implied" | "none", pivot word)`` for the opening."""
    limit = transcript.start + cfg.contrast_window
    words = [w for w in transcript.words if w.start < limit]
    for i, word in enumerate(words):
        # A pivot needs something to turn away from, so the very first word cannot be one.
        if i > 0 and word.token in lex.CONTRAST_WORDS:
            return "stated", word
    text = _plain(words)
    if match := lex.IMPLIED_CONTRAST.search(text):
        return "implied", _word_at(words, match.start())
    tokens = {w.token: w for w in reversed(words)}
    for left, right in lex.OPPOSITES:
        if left in tokens and right in tokens:
            return "implied", max(tokens[left], tokens[right], key=lambda w: w.start)
    return "none", None


def _contrast(transcript: Transcript, cfg: Config, report: ScriptReport) -> float:
    kind, pivot = find_contrast(transcript, cfg)
    report.metrics["contrast"] = kind
    if pivot is None:
        at = hook_sentences(transcript, cfg)[0].end
        report.findings.append(
            Finding(
                "no_contrast",
                "NO CONTRAST PIVOT",
                "high",
                "hook",
                at,
                max(at, min(transcript.end, transcript.start + cfg.contrast_window)),
                f"Nothing in the first {cfg.contrast_window:g}s turns against what the viewer "
                "expects.",
                "After the opening line, add a short turn (but, except, until) and follow it "
                "with the claim that surprises.",
            )
        )
        return 0.0

    report.metrics["contrast_at"] = round(pivot.start, 2)
    following = [w for w in transcript.words if w.start > pivot.start]
    if kind == "stated" and len(following) < 3:
        report.findings.append(
            Finding(
                "no_snapback", "PIVOT WITHOUT PAYOFF", "medium", "hook", pivot.start, pivot.end,
                f'"{pivot.token}" turns the hook, but no claim follows it.',
                "Finish the turn: say what is true instead of what the viewer assumed.",
            )
        )
        return 50.0
    report.findings.append(
        Finding(
            "contrast_ok", "HOOK CONTRAST OK", "pass", "hook", pivot.start, pivot.end,
            f'{kind.capitalize()} contrast at {timecode(pivot.start)} ("{pivot.token}").',
        )
    )
    return 100.0 if kind == "stated" else 85.0


def _rhythm(transcript: Transcript, cfg: Config, report: ScriptReport) -> float:
    hook = hook_sentences(transcript, cfg)
    body = transcript.sentences[len(hook) :]
    hook_mean = fmean(len(s) for s in hook)
    report.metrics["hook_words_per_sentence"] = round(hook_mean, 1)
    score = ramp(hook_mean, cfg.hook_sentence_words * 2, cfg.hook_sentence_words * 0.8)

    longest = max(hook, key=len)
    if len(longest) > cfg.hook_sentence_words:
        report.findings.append(
            Finding(
                "long_hook_line",
                f"HOOK LINE TOO LONG {len(longest)}w",
                "medium" if len(longest) > cfg.hook_sentence_words * 1.5 else "low",
                "hook",
                longest.start,
                longest.end,
                f"A hook sentence has {len(longest)} words (limit {cfg.hook_sentence_words}).",
                "Split it into two or three short lines. Save longer sentences for the body.",
                len(longest),
            )
        )
    else:
        report.findings.append(
            Finding(
                "hook_rhythm_ok", "HOOK LINES SHORT", "pass", "hook", hook[0].start, hook[-1].end,
                f"Hook sentences average {hook_mean:.1f} words.", value=hook_mean,
            )
        )

    if len(body) >= 5:
        body_mean = fmean(len(s) for s in body)
        report.metrics["body_words_per_sentence"] = round(body_mean, 1)
        choppy = sum(len(s) <= 4 for s in body) / len(body)
        if choppy > 0.35:
            score -= 20
            report.findings.append(
                Finding(
                    "choppy_body", "CHOPPY BODY", "low", "delivery", body[0].start, body[-1].end,
                    f"{choppy:.0%} of body sentences have four words or fewer.",
                    "Join fragments into full sentences after the hook, so the explanation "
                    "flows.",
                    choppy,
                )
            )
    return clamp(score)


def _hook_structure(transcript: Transcript, cfg: Config, report: ScriptReport) -> None:
    topic = _topic(transcript, cfg, report)
    contrast = _contrast(transcript, cfg, report)
    rhythm = _rhythm(transcript, cfg, report)
    report.metrics["hook_parts"] = {
        "topic": round(topic), "contrast": round(contrast), "rhythm": round(rhythm)
    }
    report.scores["hook"] = 0.4 * topic + 0.4 * contrast + 0.2 * rhythm


# --- Speed to value ---------------------------------------------------------------------


def find_value(transcript: Transcript) -> tuple[str, Word] | None:
    """The first moment the viewer gets a number, outcome, instruction, reason or demo."""
    text = _plain(transcript.words)
    hits = []
    for kind, pattern in lex.VALUE_CUES:
        if match := pattern.search(text):
            hits.append((match.start(), kind))
    if not hits:
        return None
    index, kind = min(hits)
    return kind, _word_at(transcript.words, index)


def _speed_to_value(transcript: Transcript, cfg: Config, report: ScriptReport) -> None:
    found = find_value(transcript)
    if found is None:
        report.scores["speed_to_value"] = 0.0
        report.findings.append(
            Finding(
                "no_value", "NO CLEAR PAYOFF", "high", "speed_to_value",
                cfg.value_deadline, max(cfg.value_deadline, transcript.end),
                "No number, outcome, instruction, reason or demo was found.",
                "Give the viewer one concrete thing they can use, early.",
            )
        )
        return
    kind, word = found
    report.metrics["value_at"] = round(word.start, 2)
    report.metrics["value_kind"] = kind
    late = word.start > cfg.value_deadline
    report.scores["speed_to_value"] = (
        ramp(word.start, cfg.value_deadline * 2.5, cfg.value_deadline) if late else 100.0
    )
    report.findings.append(
        Finding(
            "late_value" if late else "value_ok",
            "VALUE PAST THE FUSE" if late else "VALUE ON TIME",
            ("high" if word.start > cfg.value_deadline * 1.75 else "medium") if late else "pass",
            "speed_to_value",
            cfg.value_deadline if late else word.start,
            word.start if late else word.end,
            f'First {kind} cue lands at {timecode(word.start)} ("{word.token}"); '
            f"the limit is {cfg.value_deadline:g}s.",
            "Move your strongest result or first instruction up, and cut the setup before it."
            if late
            else "",
            word.start,
        )
    )


def audit_script(transcript: Transcript, cfg: Config | None = None) -> ScriptReport:
    """Run every script check."""
    cfg = cfg or Config()
    report = ScriptReport()
    _hook_structure(transcript, cfg, report)
    _speed_to_value(transcript, cfg, report)
    return report
