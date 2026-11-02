import json

import pytest

from framehook.config import Config
from framehook.models import Finding, ramp, sort_findings, timecode


@pytest.mark.parametrize(
    "seconds, expected",
    [(0, "00:00.0"), (2.4, "00:02.4"), (59.96, "01:00.0"), (71.25, "01:11.2"), (-1, "00:00.0")],
)
def test_timecode(seconds, expected):
    assert timecode(seconds) == expected


def _finding(**kw):
    base = dict(
        code="dead_air", label="DEAD AIR", severity="low", category="dead_air",
        start=2.41, end=2.9, message="gap",
    )
    base.update(kw)
    return Finding(**base)


def test_finding_headline_and_dict():
    f = _finding(value=0.49)
    assert f.headline == "00:02.4 DEAD AIR"
    assert f.to_dict()["timecode"] == "00:02.4"
    assert f.is_issue and not _finding(severity="pass").is_issue


def test_finding_rejects_unknown_enums_and_fixes_range():
    with pytest.raises(ValueError):
        _finding(severity="fatal")
    with pytest.raises(ValueError):
        _finding(category="vibes")
    assert _finding(start=5, end=1).end == 5


def test_sort_puts_worst_first_at_same_time():
    out = sort_findings([_finding(severity="low"), _finding(severity="high"), _finding(start=0)])
    assert [f.severity for f in out] == ["low", "high", "low"]


def test_ramp_works_both_ways():
    assert ramp(3, 2, 4) == 50
    assert ramp(3, 4, 2) == 50
    assert ramp(9, 4, 2) == 0


def test_config_file_overrides_and_validation(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"silence_min": 0.5}), encoding="utf-8")
    assert Config.load(path).silence_min == 0.5
    with pytest.raises(ValueError, match="unknown config keys: nope"):
        Config.from_dict({"nope": 1})
    with pytest.raises(ValueError, match="must be a number"):
        Config.from_dict({"silence_min": "0.5"})
