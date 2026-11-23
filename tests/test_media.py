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


def test_full_audit_of_the_real_clip(clip):
    report = media.analyze_media(clip)
    sound = report.sound
    assert len(sound.silences) == 1
    assert sound.silences[0].start == pytest.approx(4.0, abs=0.08)
    assert sound.silences[0].length == pytest.approx(0.8, abs=0.1)
    assert -40 < sound.lufs < -10
    assert sound.true_peak < 0
    assert len(sound.curve) > 100

    found = {f.code: f for f in media.media_findings(report, CFG)}
    assert found["static_hold"].label == "STATIC HOLD 4.5s"
    assert found["dead_air"].headline.startswith("00:04.0 DEAD AIR 0.8s")
    assert found["opening_energy_ok"].severity == "pass"
    assert "too_quiet" in found


def test_louder_target_flips_the_loudness_verdict(clip):
    lufs = media.analyze_media(clip).sound.lufs
    cfg = Config(target_lufs=lufs)
    codes = {f.code for f in media.media_findings(media.analyze_media(clip, cfg), cfg)}
    assert "loudness_ok" in codes


def test_clip_without_audio_is_flagged(silent_clip):
    report = media.analyze_media(silent_clip)
    assert report.sound is None
    assert "no_audio" in {f.code for f in media.media_findings(report, CFG)}


def test_silence_that_runs_to_the_end_is_closed():
    log = """[silencedetect @ 0] silence_start: 4.5
[Parsed_ebur128_1 @ 0] t: 0.1 TARGET:-23 LUFS    M:   nan S:-120.7  I: -70.0 LUFS
[Parsed_ebur128_1 @ 0] Summary:
    I:         -14.2 LUFS
    LRA:         3.1 LU
    Peak:       -0.4 dBFS
"""
    sound = media.parse_sound_log(log, 6.0)
    assert sound.silences == [Span(4.5, 6.0)]
    assert sound.curve == [(0.1, -70.0)]
    codes = {f.code for f in media.sound_findings(sound, 6.0, CFG)}
    assert codes == {"dead_tail", "loudness_ok", "true_peak"}


def test_digital_silence_counts_as_no_audio():
    log = "Summary:\n I: -70.0 LUFS\n LRA: 0.0 LU\n Peak: -inf dBFS"
    sound = media.parse_sound_log(log, 5.0)
    assert sound.lufs is None and sound.true_peak is None
    assert [f.code for f in media.sound_findings(sound, 5.0, CFG)] == ["no_audio"]
