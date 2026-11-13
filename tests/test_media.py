import pytest

from framehook import media

pytestmark = pytest.mark.ffmpeg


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
