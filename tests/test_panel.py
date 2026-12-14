"""Check the Premiere panel without Premiere: manifest, ES3 rules and jsx behaviour."""

import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

PANEL = Path(__file__).parent.parent / "premiere-panel"
JSX = PANEL / "jsx" / "audit_sequence.jsx"
DOUBLE = Path(__file__).parent / "premiere_double.js"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_manifest_targets_premiere_and_points_at_the_script():
    root = ET.parse(PANEL / "CSXS" / "manifest.xml").getroot()
    assert root.find(".//Host").get("Name") == "PPRO"
    listed = root.find("ExtensionList/Extension").get("Id")
    assert root.find("DispatchInfoList/Extension").get("Id") == listed
    assert (PANEL / root.findtext(".//ScriptPath")).is_file()


def test_jsx_is_es3():
    code = re.sub(r"/\*.*?\*/", "", JSX.read_text(encoding="utf-8"), flags=re.S)
    code = re.sub(r'"(?:\\.|[^"\\])*"', '""', code)
    for banned in (r"\b(?:let|const|class)\s", r"=>", r"`", r"\bJSON\.", r"\.forEach\(",
                   r"\.map\(", r"\.trim\(", r",\s*[}\]]"):
        assert not re.search(banned, code), banned
    assert JSX.read_bytes().isascii()


@pytest.fixture(scope="module")
def session():
    done = subprocess.run(
        ["node", str(DOUBLE), str(JSX)], capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@needs_node
def test_describe_reads_the_timeline(session):
    assert session["describe"]["ok"]
    sequence = session["describe"]["sequence"]
    assert sequence["name"] == 'Reel "04" \u2014 final'
    assert sequence["duration"] == 12
    # Disabled clips, titles, adjustment layers and muted tracks are not edit points.
    assert sequence["cuts"] == [1, 2, 3, 7.5]
    assert sequence["audio_gaps"] == [[4.1, 4.8], [11, 12]]


@needs_node
def test_markers_replace_only_their_own(session):
    assert session["first"] == {"added": 2, "removed": 0, "ok": True}
    assert session["second"] == {"added": 2, "removed": 2, "ok": True}
    assert session["markers"] == [
        {"name": "FH DEAD AIR 0.8s", "start": 4, "end": 4.8, "color": 1},
        {"name": "Editor note", "start": 6, "end": 6, "color": 0},
        {"name": "FH RE-HOOK NEEDED", "start": 9, "end": 9, "color": 4},
    ]
    assert session["cleared"]["removed"] == 2
    assert session["left"] == ["Editor note"]


@needs_node
def test_render_seek_and_errors(session):
    assert session["position"] == "635040000000"
    assert session["render"] == {"path": "/tmp/draft.mp4", "ok": True}
    assert session["exported"]["area"] == 0
    assert "preset not found" in session["badPreset"]["error"]
    assert session["noSequence"] == {"ok": False, "error": "Open a sequence in the timeline first."}


def test_every_element_the_script_uses_exists():
    page = (PANEL / "index.html").read_text(encoding="utf-8")
    script = (PANEL / "js" / "panel.js").read_text(encoding="utf-8")
    ids = set(re.findall(r'\$\("([\w-]+)"\)', script))
    assert ids and ids <= set(re.findall(r'id="([\w-]+)"', page))
    for asset in re.findall(r'(?:src|href)="([^"]+)"', page):
        assert (PANEL / asset).is_file()


def test_panel_calls_only_functions_the_jsx_exports():
    script = (PANEL / "js" / "panel.js").read_text(encoding="utf-8")
    exported = JSX.read_text(encoding="utf-8").rsplit("return {", 1)[1]
    for name in set(re.findall(r'host\("(\w+)"', script)):
        assert f"{name}: {name}" in exported
