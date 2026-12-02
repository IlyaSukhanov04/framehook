import json

import pytest

from framehook.audit import audit, merge_findings
from framehook.models import CATEGORIES, Finding
from framehook.scoring import TITLES, WEIGHTS, overall, simulate_dropoff, verdict

from .helpers import speak
from .test_hook_audit import STRONG, WEAK


def finding(code="x", severity="high", start=4.0, end=5.0, category="dead_air"):
    return Finding(code, code.upper(), severity, category, start, end, "m")


def test_weights_cover_every_category():
    assert set(WEIGHTS) == set(TITLES) == set(CATEGORIES)
    assert sum(WEIGHTS.values()) == 100


def test_overall_ignores_unmeasured_categories():
    assert overall({"hook": 100, "audio": 100}) == 100
    assert overall({"hook": 100, "speed_to_value": 0}) == pytest.approx(62.5)
    with pytest.raises(ValueError):
        overall({})


@pytest.mark.parametrize("score, word", [(80, "ready"), (79, "fix_first"), (59, "not_ready")])
def test_verdict(score, word):
    assert verdict(score) == word


def test_simulation_reacts_to_findings():
    clean_risk, clean = simulate_dropoff([], 20)
    risk, kept = simulate_dropoff([finding()], 20)
    assert clean[0][1] == kept[0][1] == 100
    assert all(a[1] >= b[1] for a, b in zip(kept, kept[1:]))
    assert dict(risk)[4.5] > dict(clean_risk)[4.5]
    assert dict(risk)[3.0] == dict(clean_risk)[3.0]
    assert kept[-1][1] < clean[-1][1]
    assert simulate_dropoff([finding(severity="pass")], 20)[1] == clean


def test_speech_gap_is_dropped_when_dead_air_covers_it():
    gap = finding("speech_gap", start=4.2, end=4.9, category="delivery")
    other = finding("speech_gap", start=9, end=10, category="delivery")
    merged = merge_findings([gap, other, finding("dead_air")])
    assert [(f.code, f.start) for f in merged] == [("dead_air", 4.0), ("speech_gap", 9.0)]


def test_strong_script_beats_weak_script():
    strong, weak = (audit(transcript=speak(t)) for t in (STRONG, WEAK))
    assert strong["score"] >= 80 and strong["verdict"] == "ready"
    assert weak["score"] < 60 and weak["verdict"] == "not_ready"
    assert strong["source"]["mode"] == "script"
    assert {c["id"] for c in strong["categories"] if c["score"] is None} == {
        "visual_pacing", "dead_air", "audio",
    }


def test_hook_only_script_is_not_scored_on_structure():
    report = audit(transcript=speak(WEAK))
    assert next(c for c in report["categories"] if c["id"] == "structure")["score"] is None


def test_weak_text_hook_costs_points():
    plain = audit(transcript=speak(STRONG))
    weak = audit(transcript=speak(STRONG), text_hook="This is just the best, ever!")
    assert weak["score"] < plain["score"]


def test_audit_needs_some_input():
    with pytest.raises(ValueError):
        audit()


@pytest.mark.ffmpeg
def test_full_audit_of_clip_and_script(clip):
    report = audit(clip, speak(STRONG, wps=3.4), text_hook="9 dollar ring light")
    assert report["source"]["mode"] == "full"
    assert all(c["score"] is not None for c in report["categories"])
    codes = {f["code"] for f in report["findings"]}
    assert {"static_hold", "dead_air", "contrast_ok", "text_hook_ok"} <= codes
    assert report["timeline"]["cuts"] and report["timeline"]["loudness"]
    json.dumps(report, allow_nan=False)


@pytest.mark.ffmpeg
def test_transcript_from_another_video_is_rejected(clip):
    with pytest.raises(ValueError, match="right file"):
        audit(clip, speak("Hello there friend.", start=60))
