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
from .models import Finding, clamp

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


@dataclass(frozen=True)
class Sound:
    silences: list[Span]
    lufs: float | None  # None when there is nothing above the loudness gate
    loudness_range: float
    true_peak: float | None
    curve: list[tuple[float, float]]  # (time, momentary LUFS)


def read_sound(path: str | Path, info: MediaInfo, cfg: Config) -> Sound | None:
    """Measure silences, integrated loudness and true peak in one pass."""
    if not info.has_audio:
        return None
    filters = (
        f"silencedetect=noise={cfg.silence_noise_db:g}dB:d={cfg.silence_min:g},"
        "ebur128=peak=true"
    )
    log = _run(
        "ffmpeg",
        ["-nostdin", "-nostats", "-i", _input(path), "-map", "0:a:0", "-af", filters]
        + ["-f", "null", "-"],
    ).stderr
    return parse_sound_log(log, info.duration)


def parse_sound_log(log: str, duration: float) -> Sound:
    silences: list[Span] = []
    opened: float | None = None
    curve: list[tuple[float, float]] = []
    for line in log.splitlines():
        if match := re.search(r"silence_start:\s*(-?[\d.]+)", line):
            opened = max(0.0, float(match.group(1)))
        elif match := re.search(r"silence_end:\s*([\d.]+)", line):
            if opened is not None:
                silences.append(Span(opened, min(float(match.group(1)), duration)))
            opened = None
        elif match := re.search(r"\bt:\s*([\d.]+)\s.*?\bM:\s*(-?[\d.]+|-?inf|nan)", line):
            level = match.group(2)
            value = float(level) if level[-1].isdigit() else -70.0
            curve.append((round(float(match.group(1)), 2), round(max(value, -70.0), 1)))
    if opened is not None:
        silences.append(Span(opened, duration))

    _, _, summary = log.rpartition("Summary:")

    def read(pattern: str) -> float | None:
        match = re.search(pattern, summary)
        return float(match.group(1)) if match else None

    lufs = read(r"\bI:\s*(-?[\d.]+)\s*LUFS")
    return Sound(
        silences=[s for s in silences if s.length > 0],
        lufs=None if lufs is None or lufs <= -69.9 else lufs,
        loudness_range=read(r"\bLRA:\s*(-?[\d.]+)\s*LU\b") or 0.0,
        true_peak=read(r"\bPeak:\s*(-?[\d.]+)\s*dBFS"),
        curve=curve,
    )


@dataclass(frozen=True)
class MediaReport:
    info: MediaInfo
    picture: Picture
    sound: Sound | None


def analyze_media(
    path: str | Path, cfg: Config | None = None, cuts: list[float] | None = None
) -> MediaReport:
    """Run every picture and sound measurement on a file."""
    cfg = cfg or Config()
    info = probe(path)
    picture = build_picture(read_frames(path, info), info.duration, cfg, cuts)
    return MediaReport(info, picture, read_sound(path, info, cfg))


def picture_findings(picture: Picture, cfg: Config) -> list[Finding]:
    out: list[Finding] = []
    for hold in picture.holds:
        out.append(
            Finding(
                "static_hold",
                f"STATIC HOLD {hold.length:.1f}s",
                "high" if hold.length > 2 * cfg.static_hold_max or hold.start < 3 else "medium",
                "visual_pacing",
                hold.start,
                hold.end,
                f"The picture barely moves for {hold.length:.1f}s.",
                "Cut to a new angle or insert, or add a push-in or on-screen text before "
                f"the {cfg.static_hold_max:g}s mark of this shot.",
                hold.length,
            )
        )
    for shot in picture.shots:
        held = any(h.start < shot.end and h.end > shot.start for h in picture.holds)
        if shot.length > cfg.long_shot_max and not held:
            out.append(
                Finding(
                    "long_shot",
                    f"LONG SHOT {shot.length:.1f}s",
                    "low",
                    "visual_pacing",
                    shot.start,
                    shot.end,
                    f"One shot runs {shot.length:.1f}s without a cut.",
                    "It moves, so it may be earning its length. If not, split it with a cutaway.",
                    shot.length,
                )
            )

    end = min(cfg.opening_window, picture.shots[-1].end)
    weak = picture.opening_energy < cfg.opening_energy_min
    out.append(
        Finding(
            "flat_opening" if weak else "opening_energy_ok",
            "FLAT OPENING" if weak else "OPENING ENERGY OK",
            ("high" if picture.opening_energy < cfg.opening_energy_min / 2 else "medium")
            if weak
            else "pass",
            "visual_pacing",
            0.0,
            end,
            f"Opening visual energy is {picture.opening_energy:.0f}/100 "
            f"(minimum {cfg.opening_energy_min:.0f}).",
            "Open on the most telling visual, already in motion, and change the picture once "
            "before the three-second mark."
            if weak
            else "",
            picture.opening_energy,
        )
    )
    return out


def sound_findings(sound: Sound | None, duration: float, cfg: Config) -> list[Finding]:
    if sound is None or sound.lufs is None:
        return [
            Finding(
                "no_audio",
                "NO AUDIO",
                "high",
                "audio",
                0.0,
                duration,
                "There is no audible sound.",
                "Check the audio track is enabled and included in the export.",
            )
        ]

    out: list[Finding] = []
    for gap in sound.silences:
        length = gap.length
        severity = "high" if length > 1.0 else "medium" if length > 0.5 else "low"
        if gap.start < cfg.hook_window and severity == "low":
            severity = "medium"  # a pause costs more while viewers are still deciding
        tail = gap.end >= duration - 0.05
        out.append(
            Finding(
                "dead_tail" if tail else "dead_air",
                f"DEAD {'TAIL' if tail else 'AIR'} {length:.1f}s",
                severity,
                "dead_air",
                gap.start,
                gap.end,
                f"{length:.2f}s of silence below {cfg.silence_noise_db:g} dB.",
                "Trim the tail so the video ends, or loops, on the last word."
                if tail
                else "Ripple-delete the gap, or cover it with a sound that belongs there.",
                length,
            )
        )
    if not sound.silences:
        out.append(
            Finding(
                "dead_air_ok", "NO DEAD AIR", "pass", "dead_air", 0.0, duration,
                f"No silence longer than {cfg.silence_min:g}s.",
            )
        )

    miss = sound.lufs - cfg.target_lufs
    if abs(miss) <= cfg.lufs_tolerance:
        out.append(
            Finding(
                "loudness_ok", f"{sound.lufs:.1f} LUFS PASS", "pass", "audio", 0.0, duration,
                f"Integrated loudness is within {cfg.lufs_tolerance:g} LU of the target.",
                value=sound.lufs,
            )
        )
    else:
        word = "QUIET" if miss < 0 else "LOUD"
        out.append(
            Finding(
                f"too_{word.lower()}",
                f"TOO {word} {sound.lufs:.1f} LUFS",
                "low" if abs(miss) <= 2 else "medium" if abs(miss) <= 6 else "high",
                "audio",
                0.0,
                duration,
                f"Integrated loudness is {abs(miss):.1f} LU "
                f"{'below' if miss < 0 else 'above'} the {cfg.target_lufs:g} LUFS target.",
                f"Change the master gain by {-miss:+.1f} dB, with a limiter at "
                f"{cfg.true_peak_max:g} dBTP.",
                sound.lufs,
            )
        )
    if sound.true_peak is not None and sound.true_peak > cfg.true_peak_max:
        out.append(
            Finding(
                "true_peak",
                f"TRUE PEAK {sound.true_peak:+.1f} dBTP",
                "medium" if sound.true_peak > 0 else "low",
                "audio",
                0.0,
                duration,
                f"True peak is above {cfg.true_peak_max:g} dBTP, so platform re-encoding "
                "can distort it.",
                f"Put a true-peak limiter on the master at {cfg.true_peak_max:g} dBTP.",
                sound.true_peak,
            )
        )
    return out


def media_findings(report: MediaReport, cfg: Config) -> list[Finding]:
    return picture_findings(report.picture, cfg) + sound_findings(
        report.sound, report.info.duration, cfg
    )
