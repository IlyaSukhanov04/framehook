import pytest

from framehook import media
from framehook.config import Config
from framehook.media import Frame, Span

from .conftest import CUTS

pytestmark = pytest.mark.ffmpeg
CFG = Config()


def test_probe_reads_the_clip(clip):
    info = media.probe(clip)
    assert info.duration == pytest.approx(12, abs=0.1)
    assert (info.width, info.height) == (180, 320)
    assert info.is_vertical and info.has_audio
    assert info.fps == pytest.approx(30, abs=0.1)


def test_probe_without_audio(silent_clip):
    assert not media.probe(silent_clip).has_audio


def test_probe_errors(tmp_path):
    with pytest.raises(media.MediaError, match="no such file"):
        media.probe(tmp_path / "missing.mp4")
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video")
    with pytest.raises(media.MediaError, match="ffprobe failed"):
        media.probe(junk)


def test_missing_binary_is_explained(monkeypatch, clip):
    monkeypatch.setattr(media.shutil, "which", lambda name: None)
    monkeypatch.delenv("FRAMEHOOK_FFPROBE", raising=False)
    with pytest.raises(media.MediaError, match="Install FFmpeg"):
        media.probe(clip)


def test_real_clip_cuts_and_holds(clip):
    info = media.probe(clip)
    picture = media.build_picture(media.read_frames(clip, info), info.duration, CFG)
    assert picture.cuts == pytest.approx(CUTS, abs=0.07)
    assert picture.average_shot == pytest.approx(12 / 7, abs=0.05)
    assert len(picture.holds) == 1
    hold = picture.holds[0]
    assert hold.start == pytest.approx(3.0, abs=0.1)
    assert hold.end == pytest.approx(7.5, abs=0.1)
    assert picture.opening_energy > CFG.opening_energy_min
    energy = dict(picture.energy)
    assert energy[1.0] > energy[5.0]
    assert energy[5.0] == 0


def _frames(motions, scenes=None, fps=30):
    scenes = scenes or {}
    return [Frame(i / fps, m, scenes.get(i, 0.0)) for i, m in enumerate(motions)]


def test_jump_cut_is_a_lone_spike():
    motions = [1.0] * 60
    motions[30] = 9.0
    assert media.find_cuts(_frames(motions), CFG) == [1.0]


def test_low_frame_rate_animation_is_not_a_run_of_jump_cuts():
    motions = [8.0 if i % 3 == 0 else 0.0 for i in range(90)]
    assert media.find_cuts(_frames(motions), CFG) == []


def test_double_detection_collapses_to_one_cut():
    frames = _frames([1.0] * 60, scenes={30: 0.9, 32: 0.8})
    assert media.find_cuts(frames, CFG) == [1.0]


def test_known_cuts_replace_detection():
    picture = media.build_picture(_frames([2.0] * 120), 4.0, CFG, cuts=[2.0, 1.0, 1.0, 9.0])
    assert picture.cuts == [1.0, 2.0]


def test_moving_long_shot_is_not_a_hold():
    motion = [2.0] * 40
    assert media.find_holds([Span(0, 10)], motion, CFG) == []
    motion[8:24] = [0.1] * 16  # 2.0-6.0 s goes still
    assert media.find_holds([Span(0, 10)], motion, CFG) == [Span(2.0, 6.0)]
