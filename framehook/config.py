"""Every threshold the auditor uses, in one place.

Override any of them with a JSON file: ``framehook audit clip.mp4 --config my.json``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Config:
    # Picture
    scene_threshold: float = 0.30  # scene score that counts as a hard cut
    jump_cut_ratio: float = 4.0  # frame change vs. its busiest neighbour that counts as a jump cut
    jump_cut_floor: float = 4.0  # minimum luma change for a jump cut (0-255 scale)
    min_cut_gap: float = 0.20  # seconds; closer detections are the same cut
    static_hold_max: float = 3.0  # seconds a near-still picture may last
    static_motion_max: float = 1.0  # luma change per frame at 30 fps that still reads as "still"
    long_shot_max: float = 7.0  # seconds a moving shot may run without a cut
    opening_window: float = 3.0  # seconds judged for opening energy
    opening_energy_min: float = 35.0  # 0-100

    # Sound
    silence_noise_db: float = -35.0
    silence_min: float = 0.30
    target_lufs: float = -14.0
    lufs_tolerance: float = 1.0
    true_peak_max: float = -1.0

    # Script
    topic_deadline: float = 2.0
    hook_window: float = 4.0  # sentences starting before this are "the hook"
    contrast_window: float = 8.0
    value_deadline: float = 4.0
    hook_sentence_words: int = 12
    rehook_min_duration: float = 20.0
    rehook_gap_min: float = 8.0
    rehook_gap_max: float = 14.0
    closing_window: float = 4.0  # no re-hook expected this close to the end
    pace_min: float = 2.8  # words per second
    pace_target: float = 3.2
    pace_max: float = 4.6
    speech_gap_max: float = 0.60
    grade_max: float = 7.0

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"config value {f.name!r} must be a number")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Config:
        if not isinstance(data, dict):
            raise ValueError("config must be a JSON object")
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError(f"unknown config keys: {', '.join(unknown)}")
        return cls(**data)

    @classmethod
    def load(cls, path: str | Path) -> Config:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8-sig")))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
