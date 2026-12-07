"""Combine checks into one readiness score and a simulated drop-off curve."""

from __future__ import annotations

from math import exp
from statistics import fmean

from .config import Config
from .media import MediaReport, Span
from .models import Finding, clamp, ramp

WEIGHTS = {
    "hook": 25,
    "speed_to_value": 15,
    "structure": 15,
    "visual_pacing": 15,
    "dead_air": 10,
    "delivery": 8,
    "proof": 7,
    "audio": 5,
}
TITLES = {
    "hook": "Hook structure",
    "speed_to_value": "Speed to value",
    "structure": "Lock-in and re-hooks",
    "visual_pacing": "Visual pacing",
    "dead_air": "Dead air",
    "delivery": "Pace and clarity",
    "proof": "Proof over lecture",
    "audio": "Audio loudness",
}
_PENALTY = {"high": 20, "medium": 10, "low": 4, "pass": 0}
_HAZARD = {"high": 0.06, "medium": 0.03, "low": 0.01, "pass": 0.0}


def shot_score(shots: list[Span], holds: list[Span], cfg: Config) -> float:
    """Score shot length and still time (0-100)."""
    duration = shots[-1].end - shots[0].start
    held = sum(h.length for h in holds) / duration
    length = ramp(fmean(s.length for s in shots), cfg.static_hold_max * 3, cfg.static_hold_max)
    still = clamp(100 - 15 * len(holds) - 150 * held)
    return 0.4 * length + 0.6 * still


def gap_score(findings: list[Finding], silent: float, duration: float) -> float:
    penalty = sum(_PENALTY[f.severity] for f in findings if f.category == "dead_air")
    return clamp(100 - penalty - 300 * silent / duration)


def media_scores(report: MediaReport, findings: list[Finding], cfg: Config) -> dict[str, float]:
    picture, sound, duration = report.picture, report.sound, report.info.duration
    opening = ramp(picture.opening_energy, 0, cfg.opening_energy_min)
    scores = {
        "visual_pacing": 0.35 * opening + 0.65 * shot_score(picture.shots, picture.holds, cfg)
    }
    if sound is None or sound.lufs is None:
        scores["audio"] = 0.0
        return scores
    scores["dead_air"] = gap_score(findings, sum(s.length for s in sound.silences), duration)
    miss = max(0.0, abs(sound.lufs - cfg.target_lufs) - cfg.lufs_tolerance)
    clipped = sound.true_peak is not None and sound.true_peak > cfg.true_peak_max
    scores["audio"] = clamp(ramp(miss, 9, 0) - (15 if clipped else 0))
    return scores


def overall(scores: dict[str, float]) -> float:
    """Weighted mean of the categories that could be measured."""
    weight = sum(WEIGHTS[name] for name in scores)
    if not weight:
        raise ValueError("nothing was scored")
    return sum(WEIGHTS[name] * value for name, value in scores.items()) / weight


def verdict(score: float) -> str:
    if score >= 80:
        return "ready"
    return "fix_first" if score >= 60 else "not_ready"


def simulate_dropoff(
    findings: list[Finding], duration: float
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Return ``(risk, retention)`` curves, both 0-100.

    This is a simulation, not a forecast. Every video starts with a baseline chance of losing
    a viewer that falls as they settle in. Each finding raises that chance while it lasts and
    for a moment after it. The worst active finding counts in full and the rest at a quarter,
    because a viewer only leaves once.
    """
    step = max(0.5, duration / 240)
    issues = [f for f in findings if f.is_issue]
    risk, retention = [], []
    watching = 1.0
    for i in range(int(duration / step + 1e-9) + 1):
        t = i * step
        active = [0.0]
        for f in issues:
            if t < f.start:
                continue
            broad = f.end - f.start > max(0.5 * duration, 3.0)
            weight = _HAZARD[f.severity] * (0.15 if broad else 1.0)
            active.append(weight * (1.0 if t <= f.end else exp(-(t - f.end) / 1.2)))
        hazard = 0.006 + 0.06 * exp(-t / 2.0) + 0.75 * max(active) + 0.25 * sum(active)
        risk.append((round(t, 2), round(100 * (1 - exp(-10 * hazard)), 1)))
        retention.append((round(t, 2), round(100 * watching, 1)))
        watching *= exp(-hazard * step)
    return risk, retention
