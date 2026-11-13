"""Synthetic clips rendered on the fly. No media is stored in the repository."""

from __future__ import annotations

import shutil
import subprocess

import pytest

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))

# Timeline of the 12 s test clip:
#   0.0-1.0 moving pattern | 1.0-2.0 blue | 2.0-3.0 moving pattern
#   3.0-7.5 frozen olive (a 4.5 s static hold)
#   7.5-9.0 moving pattern | 9.0-10.5 red | 10.5-12.0 moving pattern
# Tone throughout, muted from 4.0 to 4.8 s.
SEGMENTS = [
    ("testsrc2", 1.0),
    ("color=c=blue", 1.0),
    ("testsrc2", 1.0),
    ("color=c=olive", 4.5),
    ("testsrc2", 1.5),
    ("color=c=red", 1.5),
    ("testsrc2", 1.5),
]
CUTS = [1.0, 2.0, 3.0, 7.5, 9.0, 10.5]


def ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-v", "error", "-nostdin", "-y", *args], check=True
    )


@pytest.fixture(scope="session")
def clip(tmp_path_factory):
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg is not installed")
    path = tmp_path_factory.mktemp("media") / "synthetic clip.mp4"
    inputs: list[str] = []
    for source, seconds in SEGMENTS:
        joiner = ":" if "=" in source else "="
        inputs += ["-f", "lavfi", "-i", f"{source}{joiner}s=180x320:r=30:d={seconds}"]
    n = len(SEGMENTS)
    graph = "".join(f"[{i}:v]setsar=1,format=yuv420p[v{i}];" for i in range(n))
    graph += "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v];"
    graph += f"[{n}:a]volume=0.5:enable='not(between(t,4,4.8))',"
    graph += "volume=0:enable='between(t,4,4.8)'[a]"
    ffmpeg(
        *inputs, "-f", "lavfi", "-i", "sine=f=440:r=48000:d=12",
        "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
        "-c:v", "mpeg4", "-q:v", "3", "-c:a", "aac", "-t", "12", str(path),
    )
    return path


@pytest.fixture(scope="session")
def silent_clip(tmp_path_factory):
    """Four seconds of picture with no audio stream."""
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg is not installed")
    path = tmp_path_factory.mktemp("media") / "mute.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=180x320:r=30:d=4", "-c:v", "mpeg4", str(path))
    return path
