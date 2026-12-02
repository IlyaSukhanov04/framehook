"""Run an audit end to end and build the report dictionary."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import __version__
from .config import Config
from .hook_audit import ScriptReport, audit_script, audit_text_hook
from .media import MediaReport, analyze_media, media_findings
from .models import Finding, sort_findings
from .scoring import TITLES, WEIGHTS, media_scores, overall, simulate_dropoff, verdict
from .transcript import Transcript

SCHEMA_VERSION = "1.0"


def merge_findings(findings: list[Finding]) -> list[Finding]:
    """Sort findings, dropping speech gaps already reported as dead air."""
    silent = [f for f in findings if f.code in ("dead_air", "dead_tail")]
    kept = [
        f
        for f in findings
        if f.code != "speech_gap"
        or not any(s.start < f.end and s.end > f.start for s in silent)
    ]
    return sort_findings(kept)


def media_metrics(media: MediaReport) -> dict[str, Any]:
    picture, sound = media.picture, media.sound
    minutes = media.info.duration / 60
    return {
        "cut_count": len(picture.cuts),
        "cuts_per_minute": round(len(picture.cuts) / minutes, 1),
        "average_shot": round(picture.average_shot, 2),
        "longest_shot": round(max(s.length for s in picture.shots), 2),
        "static_holds": len(picture.holds),
        "opening_energy": picture.opening_energy,
        "silence_count": len(sound.silences) if sound else None,
        "silence_seconds": round(sum(s.length for s in sound.silences), 2) if sound else None,
        "lufs": sound.lufs if sound else None,
        "loudness_range": sound.loudness_range if sound else None,
        "true_peak": sound.true_peak if sound else None,
    }


def assemble(
    *,
    mode: str,
    name: str,
    duration: float,
    findings: list[Finding],
    scores: dict[str, float],
    cfg: Config,
    media: MediaReport | None = None,
    script: ScriptReport | None = None,
    transcript: Transcript | None = None,
    cuts: list[float] | None = None,
) -> dict[str, Any]:
    """Build the JSON-ready report shared by the CLI, the HTML page and the bridge."""
    findings = merge_findings(findings)
    score = round(overall(scores))
    risk, retention = simulate_dropoff(findings, duration)
    picture = media.picture if media else None
    sound = media.sound if media else None
    issues = [f for f in findings if f.is_issue]
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "framehook", "version": __version__},
        "source": {
            "mode": mode,
            "name": name,
            "duration": round(duration, 3),
            "width": media.info.width if media else None,
            "height": media.info.height if media else None,
            "fps": round(media.info.fps, 3) if media else None,
        },
        "score": score,
        "verdict": verdict(score),
        "issue_counts": {
            level: sum(f.severity == level for f in issues) for level in ("high", "medium", "low")
        },
        "categories": [
            {
                "id": key,
                "title": TITLES[key],
                "weight": weight,
                "score": round(scores[key]) if key in scores else None,
            }
            for key, weight in WEIGHTS.items()
        ],
        "findings": [f.to_dict() for f in findings],
        "metrics": {
            "media": media_metrics(media) if media else None,
            "script": script.metrics if script else None,
        },
        "timeline": {
            "risk": risk,
            "retention": retention,
            "cuts": picture.cuts if picture else list(cuts or []),
            "motion": picture.motion if picture else [],
            "energy": picture.energy if picture else [],
            "loudness": sound.curve if sound else [],
        },
        "transcript": transcript.to_dict() if transcript else None,
        "config": cfg.to_dict(),
    }


def audit(
    media_path: str | Path | None = None,
    transcript: Transcript | None = None,
    cfg: Config | None = None,
    text_hook: str | None = None,
    cuts: list[float] | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """Audit a video, a transcript, or both together."""
    cfg = cfg or Config()
    if media_path is None and transcript is None:
        raise ValueError("give a video, a transcript, or both")

    findings: list[Finding] = []
    scores: dict[str, float] = {}
    media = script = None
    duration = 0.0
    if media_path is not None:
        media = analyze_media(media_path, cfg, cuts)
        duration = media.info.duration
        findings += media_findings(media, cfg)
        scores.update(media_scores(media, findings, cfg))
    if transcript is not None:
        if media and transcript.start >= duration:
            raise ValueError("the transcript starts after the video ends; is it the right file?")
        script = audit_script(transcript, cfg, duration or None, text_hook)
        duration = duration or transcript.end
        findings += script.findings
        scores.update(script.scores)
    elif text_hook is not None:
        findings += audit_text_hook(text_hook, cfg)

    return assemble(
        mode="full" if media and script else "media" if media else "script",
        name=name or (Path(media_path).name if media_path else "transcript"),
        duration=duration,
        findings=findings,
        scores=scores,
        cfg=cfg,
        media=media,
        script=script,
        transcript=transcript,
    )
