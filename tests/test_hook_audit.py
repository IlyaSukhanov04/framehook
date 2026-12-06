import pytest

from framehook.config import Config
from framehook.hook_audit import (
    audit_script,
    audit_text_hook,
    find_contrast,
    find_jargon,
    find_value,
    hook_sentences,
    syllables,
)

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


@pytest.mark.parametrize("text, kind", [
    ("The oven was off by 22 degrees.", "number"),
    ("The oven took nine minutes.", "number"),
    ("Everything changed in 2024 for ovens.", None),
    ("Ovens drift because metal bends.", "reason"),
])
def test_value_cues(text, kind):
    found = find_value(speak(text))
    assert (found[0] if found else None) == kind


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


FLAT = "Lamps shape every face with depth and tone. "


def test_missing_rehooks_are_flagged_one_by_one():
    transcript = speak(STRONG + FLAT * 16)  # about 54 s with no re-hook after the opening
    report = audit_script(transcript)
    flags = [f for f in report.findings if f.code == "rehook_needed"]
    assert len(flags) == 3
    gaps = [b.start - a.start for a, b in zip(flags, flags[1:])]
    assert gaps == [pytest.approx(14)] * 2
    assert report.scores["structure"] < 60


def test_regular_rehooks_pass():
    block = FLAT * 2 + "Here's the catch nobody mentions. "
    report = audit_script(speak(STRONG + block * 4))
    found = codes(report)
    assert "rehooks_ok" in found and "rehook_needed" not in found


def test_short_videos_do_not_need_rehooks():
    found = codes(audit_script(speak(STRONG + FLAT * 2)))
    assert "rehook_needed" not in found and "rehooks_ok" not in found


def test_lock_in_zone():
    hook = "Bad light ruins faces. But good light is cheap. Lamps prove it every time today. "
    good = audit_script(speak(hook + "I tested four lamps for this. You'll get the list."))
    bad = audit_script(speak(hook + "Light matters to people. Rooms have light inside them."))
    assert good.metrics["lock_in"] == {"promise": True, "credibility": True}
    assert "weak_lock_in" in codes(bad)
    assert good.scores["structure"] > bad.scores["structure"]


@pytest.mark.parametrize("wps, code", [(1.8, "pace_slow"), (3.2, "pace_ok"), (6.0, "pace_fast")])
def test_pace(wps, code):
    report = audit_script(speak(STRONG, wps=wps))
    assert code in codes(report)
    assert report.metrics["words_per_second"] == pytest.approx(wps, abs=0.1)


def test_speech_gap_and_local_dip():
    text = FLAT * 3 + "[2.5] " + FLAT * 6
    found = codes(audit_script(speak(text, wps=3.6)))
    assert found["speech_gap"].value == pytest.approx(2.5, abs=0.05)
    assert found["speech_gap"].severity == "medium"
    assert "pace_dip" in found


def test_jargon_and_grade():
    text = "Photogrammetry methodologies necessitate considerable computational infrastructure."
    report = audit_script(speak(text))
    found = codes(report)
    assert "hook_jargon" in found and "hard_to_follow" in found
    assert report.metrics["grade_level"] > 12
    assert find_jargon(speak("actually definitely lamps").words) == []


@pytest.mark.parametrize("word, count", [("lamp", 1), ("cable", 2), ("make", 1), ("editing", 3)])
def test_syllables(word, count):
    assert syllables(word) == count


def test_proof_against_hedged_lecture():
    demo = audit_script(speak(STRONG))
    lecture = audit_script(
        speak("Lighting is basically kind of important. Maybe lamps help people, I think. " * 2)
    )
    assert "proof_ok" in codes(demo) and "no_proof" in codes(lecture)
    assert sum(f.code == "hedge" for f in lecture.findings) == 8
    assert codes(demo)["proof_ok"].category == "proof"
    assert demo.scores["proof"] > 80 > 20 > lecture.scores["proof"]


@pytest.mark.parametrize("text, code, severity", [
    ("9 dollar ring light", "text_hook_ok", "pass"),
    ("Lighting", "text_hook", "low"),
    ("This is just the very best way to light, ever!", "text_hook", "medium"),
])
def test_text_hook(text, code, severity):
    [finding] = audit_text_hook(text)
    assert (finding.code, finding.severity) == (code, severity)


def test_tiny_script_does_not_crash():
    assert audit_script(speak("Lamps.")).scores
