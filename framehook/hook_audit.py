"""Audit a word-timed transcript against short-form retention rules."""

from __future__ import annotations

import re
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


# --- Lock-in zone and re-hooks ----------------------------------------------------------


def _lock_in(transcript: Transcript, cfg: Config, report: ScriptReport) -> float | None:
    """The two or three sentences after the hook must promise something or earn trust.

    Returns None when the script ends with the hook, so there is nothing to judge.
    """
    hook = hook_sentences(transcript, cfg)
    zone = transcript.sentences[len(hook) : len(hook) + 3]
    if not zone:
        return None
    text = " ".join(_plain(s.words) for s in zone)
    promise = bool(lex.PROMISE.search(text))
    trust = bool(lex.CREDIBILITY.search(text))
    report.metrics["lock_in"] = {"promise": promise, "credibility": trust}
    start, end = zone[0].start, zone[-1].end
    if promise or trust:
        report.findings.append(
            Finding(
                "lock_in_ok", "LOCK-IN OK", "pass", "structure", start, end,
                "The lines after the hook give "
                + " and ".join(
                    name for name, ok in (("a promise", promise), ("a reason to trust", trust))
                    if ok
                )
                + ".",
            )
        )
        return 100.0 if promise and trust else 80.0
    report.findings.append(
        Finding(
            "weak_lock_in", "WEAK LOCK-IN", "medium", "structure", start, end,
            "The lines straight after the hook neither promise a result nor show why to "
            "trust you.",
            "Say what the viewer will have by the end, or what you did that proves it.",
        )
    )
    return 25.0


def find_rehooks(transcript: Transcript, after: float) -> list[float]:
    """Start times of sentences that reopen curiosity."""
    return [
        s.start
        for s in transcript.sentences
        if s.start >= after and (s.is_question or lex.REHOOK.search(_plain(s.words)))
    ]


def _rehooks(transcript: Transcript, duration: float, cfg: Config, report: ScriptReport) -> float:
    hook_end = hook_sentences(transcript, cfg)[-1].end
    rehooks = find_rehooks(transcript, hook_end)
    report.metrics["rehooks"] = [round(t, 2) for t in rehooks]

    last_needed = duration - cfg.closing_window
    checked = missed = 0
    previous = hook_end
    for at in [*rehooks, float("inf")]:
        # A long gap can miss several beats, so flag each one.
        while min(at, last_needed) - previous > cfg.rehook_gap_max:
            due = previous + cfg.rehook_gap_max
            missed += 1
            checked += 1
            report.findings.append(
                Finding(
                    "rehook_needed", "RE-HOOK NEEDED", "medium", "structure",
                    due, min(due + cfg.rehook_gap_min, at, duration),
                    f"No new reason to keep watching since {timecode(previous)}.",
                    f"Reopen curiosity every {cfg.rehook_gap_min:g}-{cfg.rehook_gap_max:g}s: "
                    "ask the next question, name a catch, or tease the result.",
                    cfg.rehook_gap_max,
                )
            )
            previous = due
        if at < last_needed:
            checked += 1
            previous = at
    if not missed:
        report.findings.append(
            Finding(
                "rehooks_ok", "RE-HOOK CADENCE OK", "pass", "structure", hook_end, duration,
                f"Curiosity reopens at least every {cfg.rehook_gap_max:g}s.",
                value=len(rehooks),
            )
        )
    return 100.0 * (1 - missed / checked) if checked else 100.0


def _structure(
    transcript: Transcript, duration: float, cfg: Config, report: ScriptReport
) -> None:
    lock_in = _lock_in(transcript, cfg, report)
    if duration <= cfg.rehook_min_duration:
        if lock_in is not None:
            report.scores["structure"] = lock_in
        return
    cadence = _rehooks(transcript, duration, cfg, report)
    report.scores["structure"] = cadence if lock_in is None else 0.4 * lock_in + 0.6 * cadence


# --- Delivery: pace and readability -----------------------------------------------------


def syllables(token: str) -> int:
    token = re.sub(r"[^a-z]", "", token.lower())
    if not token:
        return 1
    groups = len(re.findall(r"[aeiouy]+", token))
    if token.endswith("e") and not token.endswith(("le", "ee")) and groups > 1:
        groups -= 1
    return max(1, groups)


def grade_level(transcript: Transcript) -> float:
    """Flesch-Kincaid grade level."""
    words = transcript.words
    per_sentence = len(words) / len(transcript.sentences)
    per_word = sum(syllables(w.token) for w in words) / len(words)
    return max(0.0, 0.39 * per_sentence + 11.8 * per_word - 15.59)


def find_jargon(words: tuple[Word, ...] | list[Word]) -> list[Word]:
    seen: set[str] = set()
    out = []
    for word in words:
        token = word.token
        if token in seen or token in lex.PLAIN_LONG_WORDS or not token.isalpha():
            continue
        if len(token) >= 9 and syllables(token) >= 4:
            seen.add(token)
            out.append(word)
    return out


def pace_curve(transcript: Transcript, window: float = 5.0) -> list[tuple[float, float]]:
    """Words per second in a sliding window, sampled every second of speech."""
    start, end = transcript.start, transcript.end
    window = min(window, end - start)
    if window <= 0:
        return []
    out, at = [], start
    while at + window <= end + 1e-6:
        count = sum(at <= w.start < at + window for w in transcript.words)
        out.append((round(at + window / 2, 2), round(count / window, 2)))
        at += 1.0
    return out


def _delivery(transcript: Transcript, cfg: Config, report: ScriptReport) -> None:
    span = max(transcript.end - transcript.start, 0.5)
    pace = len(transcript.words) / span
    grade = grade_level(transcript)
    jargon = find_jargon(transcript.words)
    curve = pace_curve(transcript)
    report.metrics.update(
        words_per_second=round(pace, 2),
        grade_level=round(grade, 1),
        jargon=[w.token for w in jargon],
        pace_curve=curve,
    )

    if pace < cfg.pace_min or pace > cfg.pace_max:
        slow = pace < cfg.pace_min
        far = pace < cfg.pace_min * 0.8 or pace > cfg.pace_max * 1.2
        report.findings.append(
            Finding(
                "pace_slow" if slow else "pace_fast",
                f"PACE {'SLOW' if slow else 'FAST'} {pace:.1f} WPS",
                "medium" if far else "low",
                "delivery",
                transcript.start,
                transcript.end,
                f"Speech averages {pace:.2f} words per second "
                f"(aim for {cfg.pace_min:g}-{cfg.pace_target:g} or a little above).",
                "Cut pauses and filler before speeding up the clip."
                if slow
                else "Drop words instead of racing through them.",
                pace,
            )
        )
    else:
        report.findings.append(
            Finding(
                "pace_ok", f"PACE OK {pace:.1f} WPS", "pass", "delivery",
                transcript.start, transcript.end,
                f"Speech averages {pace:.2f} words per second.", value=pace,
            )
        )

    if pace >= cfg.pace_min and curve:
        at, slowest = min(curve, key=lambda p: p[1])
        if slowest < cfg.pace_min * 0.7:
            report.findings.append(
                Finding(
                    "pace_dip", f"PACE DIP {slowest:.1f} WPS", "low", "delivery",
                    at - 2.5, at + 2.5,
                    f"Delivery slows to {slowest:.1f} words per second here.",
                    "Tighten the pauses in this stretch, or cover it with a visual change.",
                    slowest,
                )
            )

    for a, b in zip(transcript.words, transcript.words[1:]):
        gap = b.start - a.end
        if gap > cfg.speech_gap_max:
            report.findings.append(
                Finding(
                    "speech_gap", f"SPEECH GAP {gap:.1f}s", "medium" if gap > 1.2 else "low",
                    "delivery", a.end, b.start,
                    f"Nobody speaks for {gap:.1f}s.",
                    "Close the gap, unless the picture is carrying this moment on purpose.",
                    gap,
                )
            )

    hook_end = hook_sentences(transcript, cfg)[-1].end
    for word in jargon:
        if word.start < hook_end:
            report.findings.append(
                Finding(
                    "hook_jargon", "JARGON IN HOOK", "medium", "delivery", word.start, word.end,
                    f'"{word.token}" may lose viewers in the first seconds.',
                    "Swap it for an everyday word, or tie it to something famous.",
                )
            )
            break
    if grade > cfg.grade_max:
        report.findings.append(
            Finding(
                "hard_to_follow", f"READING GRADE {grade:.0f}",
                "medium" if grade > cfg.grade_max + 3 else "low",
                "delivery", transcript.start, transcript.end,
                f"The script reads at grade {grade:.1f} (aim for {cfg.grade_max:g} or lower).",
                "Use shorter words and one idea per sentence.",
                grade,
            )
        )

    pace_score = (
        ramp(pace, cfg.pace_min * 0.5, cfg.pace_min)
        if pace < cfg.pace_min
        else ramp(pace, cfg.pace_max * 1.5, cfg.pace_max)
    )
    clarity = ramp(grade, cfg.grade_max + 7, cfg.grade_max) - 5 * max(0, len(jargon) - 1)
    report.scores["delivery"] = 0.6 * pace_score + 0.4 * clamp(clarity)


# --- Application vs. generic lecture ----------------------------------------------------


def _proof(transcript: Transcript, cfg: Config, report: ScriptReport) -> None:
    text = _plain(transcript.words)
    proof = list(lex.PROOF.finditer(text))
    hedges = list(lex.HEDGES.finditer(text))
    per_hundred = len(hedges) / len(transcript.words) * 100
    report.metrics["proof_cues"] = [m.group(0) for m in proof]
    report.metrics["hedges"] = [m.group(0) for m in hedges]

    if proof:
        word = _word_at(transcript.words, proof[0].start())
        report.findings.append(
            Finding(
                "proof_ok", "PROOF ON SCREEN", "pass", "proof", word.start, word.end,
                f"{len(proof)} demo or first-hand cue(s), first at {timecode(word.start)}.",
                value=len(proof),
            )
        )
    else:
        report.findings.append(
            Finding(
                "no_proof", "NO PROOF MOMENT", "medium", "proof",
                hook_sentences(transcript, cfg)[-1].end, transcript.end,
                "The script explains, but never shows or does the thing.",
                "Add one moment where you run it, compare before and after, or show your own "
                "result.",
            )
        )
    for match in hedges[:8]:
        word = _word_at(transcript.words, match.start())
        early = word.start < transcript.start + cfg.contrast_window
        report.findings.append(
            Finding(
                "hedge", f'HEDGE "{match.group(0).upper()}"', "medium" if early else "low",
                "proof", word.start, word.end,
                f'"{match.group(0)}" weakens the claim.',
                "Cut the word, or replace it with a specific number.",
            )
        )
    wanted = 1 if len(transcript.words) < 60 else 2
    score = 40 + 60 * min(1.0, len(proof) / wanted)
    report.scores["proof"] = clamp(score - 12 * per_hundred)


# --- On-screen text hook ----------------------------------------------------------------


def audit_text_hook(text: str, cfg: Config | None = None) -> list[Finding]:
    """Check the first-frame text: three to five specific words, no filler."""
    cfg = cfg or Config()
    words = text.split()
    problems = []
    if not 3 <= len(words) <= 5:
        problems.append(f"it has {len(words)} words (use 3-5)")
    filler = sorted({w.lower().strip(".,!?") for w in words} & lex.TEXT_HOOK_FILLER)
    if filler:
        problems.append(f"it spends space on filler ({', '.join(filler)})")
    if re.search(r"[.,;:!?](?:\s|$)", text):
        problems.append("it has punctuation that adds nothing")
    if problems:
        return [
            Finding(
                "text_hook", "TEXT HOOK WEAK", "medium" if len(problems) > 1 else "low", "hook",
                0.0, cfg.opening_window,
                f"On-screen text needs work: {'; '.join(problems)}.",
                "Name the subject plus one specific result, in three to five words.",
                len(words),
            )
        ]
    return [
        Finding(
            "text_hook_ok", "TEXT HOOK OK", "pass", "hook", 0.0, cfg.opening_window,
            f'"{text}" is short enough to read at a glance.', value=len(words),
        )
    ]


def audit_script(
    transcript: Transcript,
    cfg: Config | None = None,
    duration: float | None = None,
    text_hook: str | None = None,
) -> ScriptReport:
    """Run every script check. ``duration`` is the video length if it is known."""
    cfg = cfg or Config()
    duration = max(duration or 0.0, transcript.end)
    report = ScriptReport()
    _hook_structure(transcript, cfg, report)
    _speed_to_value(transcript, cfg, report)
    _structure(transcript, duration, cfg, report)
    _delivery(transcript, cfg, report)
    _proof(transcript, cfg, report)
    if text_hook is not None:
        found = audit_text_hook(text_hook, cfg)
        report.findings += found
        cost = {"pass": 0, "low": 5, "medium": 15}[found[0].severity]
        report.scores["hook"] = clamp(report.scores["hook"] - cost)
    return report
