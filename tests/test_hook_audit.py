import pytest

from framehook.config import Config
from framehook.hook_audit import audit_script, find_contrast, find_value, hook_sentences

from .helpers import speak

CFG = Config()

STRONG = (
    "This ring light costs 9 dollars. But the light isn't why it works. "
    "The angle is. You can copy the angle with any lamp you already own. "
    "I tested the same clip with three lamps and the ring light came last. "
)
WEAK = (
    "Hey guys welcome back to my channel. In this video I wanted to talk about some things "
    "that have been on my mind regarding lighting and the general approach people have been "
    "taking lately in their home setups and studios."
)


def codes(report):
    return {f.code: f for f in report.findings}


def test_strong_hook_passes_every_hook_check():
    report = audit_script(speak(STRONG))
    found = codes(report)
    assert {"topic_ok", "contrast_ok", "hook_rhythm_ok", "value_ok"} <= set(found)
    assert report.metrics["contrast"] == "stated"
    assert report.scores["hook"] > 85
    assert report.scores["speed_to_value"] == 100


def test_weak_hook_is_flagged():
    report = audit_script(speak(WEAK))
    found = codes(report)
    assert {"slow_topic", "no_contrast", "long_hook_line"} <= set(found)
    assert found["slow_topic"].severity == "high"
    assert found["no_contrast"].label == "NO CONTRAST PIVOT"
    assert report.scores["hook"] < 30


@pytest.mark.parametrize("text, kind, token", [
    ("Everyone buys a better camera, but light matters more than glass.", "stated", "but"),
    ("It ran fine until the second export failed on us.", "stated", "until"),
    ("Your camera is not the problem here at all.", "implied", "not"),
    ("My old setup took hours and this takes minutes flat.", "implied", "minutes"),
    ("Lighting shapes a face and gives it depth.", "none", None),
    ("But lighting shapes a face and gives it depth.", "none", None),
])
def test_contrast_kinds(text, kind, token):
    found, pivot = find_contrast(speak(text), CFG)
    assert found == kind
    assert (pivot.token if pivot else None) == token


def test_contrast_after_the_window_does_not_count():
    late = "Lighting shapes a face and gives it depth. " * 5 + "But glass wins here."
    assert find_contrast(speak(late), CFG)[0] == "none"


def test_pivot_with_nothing_after_it():
    assert "no_snapback" in codes(audit_script(speak("Great light helps faces but")))


def test_late_value_is_timed():
    filler = "Lamps lamps lamps lamps lamps lamps. " * 4
    transcript = speak(filler + "Use a white sheet.", wps=4)
    kind, word = find_value(transcript)
    assert (kind, word.token) == ("instruction", "use")
    finding = codes(audit_script(transcript))["late_value"]
    assert finding.start == 4.0
    assert finding.end == pytest.approx(6.1, abs=0.05)
    assert finding.severity == "medium"


def test_script_with_no_value_at_all():
    report = audit_script(speak("Lamps are lamps and lamps remain lamps."))
    assert "no_value" in codes(report)
    assert report.scores["speed_to_value"] == 0


def test_hook_off_topic():
    text = "My dog hates mornings. But strong coffee helps him wake. "
    text += "Lamps shape faces with depth. " * 4
    assert "topic_mismatch" in codes(audit_script(speak(text, wps=2.4)))


def test_hook_sentences_stop_at_the_window():
    transcript = speak("One two three. " * 10, wps=3)
    assert len(hook_sentences(transcript, CFG)) == 4
    assert len(hook_sentences(speak("word " * 40 + "end."), CFG)) == 1
