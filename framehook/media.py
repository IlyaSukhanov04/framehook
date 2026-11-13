"""Measure a video file with ffmpeg and ffprobe."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


class MediaError(RuntimeError):
    """ffmpeg is missing or could not read the file."""


@dataclass(frozen=True)
class MediaInfo:
    path: str
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool

    @property
    def is_vertical(self) -> bool:
        return self.height > self.width


def _binary(name: str) -> str:
    """Resolve ffmpeg/ffprobe. FRAMEHOOK_FFMPEG / FRAMEHOOK_FFPROBE override PATH."""
    found = os.environ.get(f"FRAMEHOOK_{name.upper()}") or shutil.which(name)
    if not found:
        raise MediaError(f"{name} not found. Install FFmpeg and make sure it is on your PATH.")
    return found


def _run(name: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    command = [_binary(name), "-hide_banner", *args]
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise MediaError(f"could not start {name}: {exc}") from exc
    if result.returncode != 0:
        tail = "\n".join(result.stderr.strip().splitlines()[-3:])
        raise MediaError(f"{name} failed: {tail}")
    return result


def _input(path: str | Path) -> str:
    # The file: prefix stops names such as "-y.mp4" or "a:b.mp4" being read as options/protocols.
    return f"file:{path}"


def _ratio(text: str | None) -> float:
    match = re.fullmatch(r"(\d+)(?:/(\d+))?", text or "")
    if not match:
        return 0.0
    bottom = int(match.group(2) or 1)
    return int(match.group(1)) / bottom if bottom else 0.0


def probe(path: str | Path) -> MediaInfo:
    """Read duration, displayed frame size, frame rate and whether there is sound."""
    if not Path(path).is_file():
        raise MediaError(f"no such file: {path}")
    out = _run(
        "ffprobe",
        ["-v", "error", "-show_format", "-show_streams", "-of", "json", _input(path)],
    )
    data = json.loads(out.stdout)
    streams = data.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if video is None:
        raise MediaError(f"no video stream in {Path(path).name}")

    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0)
    if duration <= 0:
        raise MediaError(f"could not read the duration of {Path(path).name}")

    width, height = int(video["width"]), int(video["height"])
    rotation = next(
        (s["rotation"] for s in video.get("side_data_list", []) if "rotation" in s), 0
    )
    if abs(int(rotation)) % 180 == 90:  # phones store portrait video as rotated landscape
        width, height = height, width

    return MediaInfo(
        path=str(path),
        duration=duration,
        width=width,
        height=height,
        fps=_ratio(video.get("avg_frame_rate")) or _ratio(video.get("r_frame_rate")) or 30.0,
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
    )
