"""Shared data types: findings, severities and timecodes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SEVERITIES = ("high", "medium", "low", "pass")
CATEGORIES = (
    "hook",
    "speed_to_value",
    "structure",
    "visual_pacing",
    "dead_air",
    "delivery",
    "proof",
    "audio",
)


def timecode(seconds: float) -> str:
    """Format seconds as ``MM:SS.t`` (tenths), e.g. ``00:02.4``."""
    tenths = int(round(max(0.0, seconds) * 10))
    minutes, rest = divmod(tenths, 600)
    return f"{minutes:02d}:{rest // 10:02d}.{rest % 10}"


@dataclass
class Finding:
    """One timestamped result. ``severity="pass"`` marks a check that succeeded."""

    code: str
    label: str
    severity: str
    category: str
    start: float
    end: float
    message: str
    fix: str = ""
    value: float | None = None

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"unknown severity: {self.severity}")
        if self.category not in CATEGORIES:
            raise ValueError(f"unknown category: {self.category}")
        self.start = round(max(0.0, float(self.start)), 3)
        self.end = round(max(self.start, float(self.end)), 3)

    @property
    def is_issue(self) -> bool:
        return self.severity != "pass"

    @property
    def headline(self) -> str:
        return f"{timecode(self.start)} {self.label}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "label": self.label,
            "severity": self.severity,
            "category": self.category,
            "start": self.start,
            "end": self.end,
            "timecode": timecode(self.start),
            "message": self.message,
            "fix": self.fix,
            "value": None if self.value is None else round(float(self.value), 3),
        }


def sort_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (f.start, SEVERITIES.index(f.severity), f.code))


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def ramp(value: float, zero_at: float, full_at: float) -> float:
    """Linear 0-100 score between two anchor values (either direction)."""
    if zero_at == full_at:
        return 100.0 if value >= full_at else 0.0
    return clamp((value - zero_at) / (full_at - zero_at) * 100.0)
