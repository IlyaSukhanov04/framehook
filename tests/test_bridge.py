from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from framehook.bridge import create_app  # noqa: E402
from framehook.timeline import audit_timeline, to_markers  # noqa: E402

from .test_cli import WEAK  # noqa: E402

SEQUENCE = {
    "name": "Reel 04 / final",
    "duration": 20.0,
    "cuts": [2.0, 4.0, 12.5, 14.0, 16.0, 18.0],
    "audio_gaps": [[9.0, 9.6], [14.0, 14.1]],
}


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(report_dir=tmp_path), base_url="http://127.0.0.1:8765")


def test_health(client):
    assert client.get("/health").json()["name"] == "framehook"


def test_web_pages_and_rebound_hosts_are_refused(client):
    assert client.get("/health", headers={"origin": "null"}).status_code == 403
    assert client.get("/health", headers={"origin": "http://evil.test"}).status_code == 403
    assert client.get("/health", headers={"host": "evil.test:8765"}).status_code == 403


def test_edit_point_audit_returns_markers_and_a_page(client):
    body = client.post("/audit", json={"sequence": SEQUENCE}).json()
    assert body["report"]["source"]["mode"] == "timeline"
    markers = {m["name"]: m for m in body["markers"]}
    hold = markers["FH LONG HOLD 8.5s"]
    assert (hold["start"], hold["duration"], hold["color"]) == (4.0, 8.5, 4)
    assert markers["FH DEAD AIR 0.6s"]["start"] == 9.0
    assert len(markers) == 2
    page = Path(body["html_path"])
    assert page.name.startswith("Reel-04-final-") and page.exists()


def test_transcript_adds_script_markers(client):
    payload = {"sequence": {**SEQUENCE, "duration": 50}, "transcript_path": WEAK}
    names = {m["name"] for m in client.post("/audit", json=payload).json()["markers"]}
    assert {"FH NO CONTRAST PIVOT", "FH RE-HOOK NEEDED"} <= names


@pytest.mark.ffmpeg
def test_rendered_draft_uses_the_timeline_cuts(client, clip):
    sequence = {**SEQUENCE, "duration": 12, "cuts": [3.0, 7.5]}
    payload = {"sequence": sequence, "media_path": str(clip)}
    body = client.post("/audit", json=payload).json()
    assert body["report"]["source"]["mode"] == "media"
    assert body["report"]["timeline"]["cuts"] == [3.0, 7.5]
    assert any(m["name"] == "FH STATIC HOLD 4.5s" for m in body["markers"])


def test_bad_input_is_a_readable_error(client):
    missing = client.post("/audit", json={"sequence": SEQUENCE, "media_path": "/no/file.mp4"})
    assert missing.status_code == 422 and "no such file" in missing.json()["detail"]
    empty = {"sequence": {**SEQUENCE, "duration": 0}}
    assert client.post("/audit", json=empty).status_code == 422


def test_whole_video_findings_become_point_markers():
    report = audit_timeline("x", 10, [], [])
    [marker] = to_markers(report)
    assert marker["start"] == 0 and marker["duration"] == 0
