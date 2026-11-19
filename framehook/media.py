"""Measure a video file with ffmpeg and ffprobe."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from bisect import bisect_left
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean

from .config import Config
from .models import clamp

BIN = 0.25  # seconds per motion sample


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


@dataclass(frozen=True)
class Frame:
    time: float
    motion: float  # mean luma change from the previous frame, normalised to 30 fps
    scene: float  # ffmpeg scene score, 0-1


@dataclass(frozen=True)
class Span:
    start: float
    end: float

    @property
    def length(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class Picture:
    cuts: list[float]
    shots: list[Span]
    holds: list[Span]
    motion: list[tuple[float, float]]  # (time, motion) every BIN seconds
    energy: list[tuple[float, float]]  # (time, 0-100 pacing energy) every second
    opening_energy: float

    @property
    def average_shot(self) -> float:
        return fmean(s.length for s in self.shots)


def read_frames(path: str | Path, info: MediaInfo) -> list[Frame]:
    """Decode the picture once and return per-frame motion and scene scores."""
    fps = min(info.fps, 30.0)
    chain = [
        # Above 30 fps each frame changes less, so resample to keep numbers comparable.
        *([f"fps={fps:g}"] if info.fps > 30.5 else []),
        "scale=160:-2",
        "format=yuv420p",
        "signalstats",
        "format=rgb24",  # score cuts on colour too, not only on brightness
        "select='gte(scene,0)'",
        "metadata=print:file=-",
    ]
    out = _run(
        "ffmpeg",
        ["-nostdin", "-v", "error", "-i", _input(path), "-map", "0:V:0"]
        + ["-vf", ",".join(chain), "-f", "null", "-"],
    ).stdout

    frames: list[Frame] = []
    time = motion = 0.0
    for line in out.splitlines():
        if line.startswith("frame:"):
            match = re.search(r"pts_time:\s*(-?[\d.]+)", line)
            time = float(match.group(1)) if match else time
        elif line.startswith("lavfi.signalstats.YDIF="):
            motion = float(line.partition("=")[2]) * fps / 30.0
        elif line.startswith("lavfi.scene_score="):
            frames.append(Frame(max(0.0, time), motion, float(line.partition("=")[2])))
    if not frames:
        raise MediaError(f"no frames could be decoded from {Path(path).name}")
    return frames


def find_cuts(frames: list[Frame], cfg: Config) -> list[float]:
    """Find hard cuts by scene score, and jump cuts by a lone spike in frame change.

    A jump cut between two takes of the same framing scores low on scene detection, but one
    frame still changes far more than every frame around it.
    """
    cuts: list[float] = []
    for i, frame in enumerate(frames):
        if i == 0:
            continue
        hard = frame.scene >= cfg.scene_threshold
        jump = False
        if not hard and frame.motion >= cfg.jump_cut_floor:
            around = frames[max(1, i - 5) : i] + frames[i + 1 : i + 6]
            busiest = max((f.motion for f in around), default=0.0)
            jump = bool(around) and frame.motion >= cfg.jump_cut_ratio * busiest
        if (hard or jump) and (not cuts or frame.time - cuts[-1] >= cfg.min_cut_gap):
            cuts.append(round(frame.time, 3))
    return cuts


def shots_from_cuts(cuts: list[float], duration: float) -> list[Span]:
    edges = [0.0, *sorted({c for c in cuts if 0.0 < c < duration}), duration]
    return [Span(a, b) for a, b in zip(edges, edges[1:])]


def _sample_motion(frames: list[Frame], cuts: list[float], duration: float) -> list[float]:
    """Mean motion per BIN, leaving out the cut frames themselves."""
    bins: list[list[float]] = [[] for _ in range(max(1, int(-(-duration // BIN))))]
    cut_times = sorted(cuts)
    for frame in frames[1:]:
        i = bisect_left(cut_times, frame.time - 0.02)
        if i < len(cut_times) and abs(cut_times[i] - frame.time) <= 0.02:
            continue
        bins[min(int(frame.time / BIN), len(bins) - 1)].append(frame.motion)
    out: list[float] = []
    for values in bins:
        out.append(fmean(values) if values else (out[-1] if out else 0.0))
    return out


def find_holds(shots: list[Span], motion: list[float], cfg: Config) -> list[Span]:
    """Find stretches inside a shot where the picture barely moves for too long."""
    holds: list[Span] = []
    for shot in shots:
        if shot.length <= cfg.static_hold_max:
            continue
        run_start: float | None = None
        first = int(shot.start / BIN)
        last = min(int(-(-shot.end // BIN)), len(motion))
        for i in range(first, last + 1):
            still = i < last and motion[i] < cfg.static_motion_max
            if still and run_start is None:
                run_start = max(shot.start, i * BIN)
            elif not still and run_start is not None:
                hold = Span(run_start, min(shot.end, i * BIN))
                if hold.length > cfg.static_hold_max:
                    holds.append(hold)
                run_start = None
    return holds


def energy_at(start: float, end: float, motion: list[float], cuts: list[float]) -> float:
    """Pacing energy (0-100) of a window: movement inside shots plus how often it cuts."""
    first = min(int(start / BIN), len(motion) - 1)
    window = motion[first : max(first + 1, int(-(-end // BIN)))]
    cut_rate = sum(start < c <= end for c in cuts) / max(end - start, 0.5) * 3.0
    return clamp(12.0 * fmean(window) + 20.0 * cut_rate)


def build_picture(
    frames: list[Frame], duration: float, cfg: Config, cuts: list[float] | None = None
) -> Picture:
    """Turn frame measurements into shots, holds and a pacing curve.

    Pass ``cuts`` when the edit points are already known, e.g. from an editing timeline.
    """
    cuts = find_cuts(frames, cfg) if cuts is None else sorted({round(c, 3) for c in cuts})
    shots = shots_from_cuts(cuts, duration)
    motion = _sample_motion(frames, cuts, duration)
    energy = []
    for second in range(max(1, int(-(-duration // 1)))):
        low, high = max(0.0, second - 1.0), min(duration, second + 2.0)
        energy.append((float(second), round(energy_at(low, high, motion, cuts), 1)))
    opening = min(cfg.opening_window, duration)
    return Picture(
        cuts=[s.start for s in shots[1:]],
        shots=shots,
        holds=find_holds(shots, motion, cfg),
        motion=[(round(i * BIN, 2), round(m, 2)) for i, m in enumerate(motion)],
        energy=energy,
        opening_energy=round(energy_at(0.0, opening, motion, cuts), 1),
    )
