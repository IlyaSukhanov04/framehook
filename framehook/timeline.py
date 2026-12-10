"""Audit an editing timeline from its edit points, before anything is rendered."""

from __future__ import annotations

from typing import Any

from .audit import assemble
from .config import Config
from .hook_audit import audit_script, audit_text_hook
from .media import Span, shots_from_cuts
from .models import Finding, clamp
from .scoring import gap_score, shot_score
from .transcript import Transcript

# Premiere sequence marker colours, by index.
MARKER_COLORS = {"high": 1, "medium": 4, "low": 7}  # red, yellow, cyan


def audit_timeline(
    name: str,
    duration: float,
    cuts: list[float],
    audio_gaps: list[tuple[float, float]],
    transcript: Transcript | None = None,
    cfg: Config | None = None,
    text_hook: str | None = None,
) -> dict[str, Any]:
    """Check shot lengths and empty audio using edit points alone.

    Movement inside a shot and loudness need a rendered draft, so those stay unmeasured.
    """
    cfg = cfg or Config()
    if duration <= 0:
        raise ValueError("the sequence is empty")
    shots = shots_from_cuts(cuts, duration)
    findings: list[Finding] = []
    for shot in shots:
        if shot.length > cfg.static_hold_max:
            findings.append(
                Finding(
                    "long_hold",
                    f"LONG HOLD {shot.length:.1f}s",
                    "medium" if shot.length > cfg.long_shot_max else "low",
                    "visual_pacing",
                    shot.start,
                    shot.end,
                    f"No edit for {shot.length:.1f}s.",
                    "Check that the picture moves here. If it does not, cut away or add a push-in.",
                    shot.length,
                )
            )

    gaps = [Span(max(0.0, a), min(b, duration)) for a, b in audio_gaps]
    gaps = [g for g in gaps if g.length >= cfg.silence_min]
    for gap in gaps:
        findings.append(
            Finding(
                "dead_air",
                f"DEAD AIR {gap.length:.1f}s",
                "high" if gap.length > 1.0 else "medium",
                "dead_air",
                gap.start,
                gap.end,
                f"No audio clip for {gap.length:.2f}s.",
                "Close the gap or cover it with sound.",
                gap.length,
            )
        )

    silent = sum(g.length for g in gaps)
    long_shots = sum(f.code == "long_hold" for f in findings)
    scores = {
        "visual_pacing": clamp(shot_score(shots, [], cfg) - 6 * long_shots),
        "dead_air": gap_score(findings, silent, duration),
    }
    script = None
    if transcript is not None:
        script = audit_script(transcript, cfg, duration, text_hook)
        findings += script.findings
        scores.update(script.scores)
    elif text_hook:
        findings += audit_text_hook(text_hook, cfg)
    return assemble(
        mode="timeline",
        name=name,
        duration=duration,
        findings=findings,
        scores=scores,
        cfg=cfg,
        script=script,
        transcript=transcript,
        cuts=[s.start for s in shots[1:]],
    )


def to_markers(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn issues into sequence markers. Passed checks do not get one."""
    duration = report["source"]["duration"]
    markers = []
    for f in report["findings"]:
        if f["severity"] == "pass" or f["start"] > duration:
            continue
        end = min(f["end"], duration)
        # A finding about the whole video is a note at one point, not a bar over the timeline.
        length = 0.0 if end - f["start"] > duration / 2 else end - f["start"]
        markers.append(
            {
                "name": f"FH {f['label']}",
                "comment": " ".join(filter(None, (f["message"], f["fix"]))),
                "start": f["start"],
                "duration": round(length, 3),
                "color": MARKER_COLORS[f["severity"]],
            }
        )
    return markers
