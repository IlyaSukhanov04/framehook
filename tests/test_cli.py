import json
from pathlib import Path

import pytest

import framehook
from framehook.cli import main

ROOT = Path(__file__).parent.parent
STRONG = str(ROOT / "examples" / "strong.srt")
WEAK = str(ROOT / "examples" / "weak.srt")
SCHEMA = Path(framehook.__file__).parent / "schema" / "report.schema.json"


def test_script_text_output(capsys):
    assert main(["script", STRONG]) == 0
    out = capsys.readouterr().out
    assert "READY" in out and "HOOK CONTRAST OK" in out
    assert "\033[" not in out


def test_json_to_stdout_is_clean_json(capsys):
    assert main(["script", WEAK, "--json", "-"]) == 0
    report = json.loads(capsys.readouterr().out)
    codes = {f["code"] for f in report["findings"]}
    assert {"slow_topic", "no_contrast", "rehook_needed", "no_proof", "hedge"} <= codes
    assert report["score"] < 60


def test_gates_set_the_exit_code(capsys):
    assert main(["script", STRONG, "--min-score", "80", "--fail-on", "high"]) == 0
    assert main(["script", WEAK, "--min-score", "80"]) == 1
    assert "is below 80" in capsys.readouterr().err
    assert main(["script", WEAK, "--fail-on", "high"]) == 1


def test_errors_are_one_line(capsys, tmp_path):
    assert main(["audit", str(tmp_path / "none.mp4")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("framehook: error: no such file") and err.count("\n") == 1
    assert main(["script", str(tmp_path / "none.srt")]) == 2


def test_bad_min_score_is_a_usage_error():
    with pytest.raises(SystemExit) as exc:
        main(["script", STRONG, "--min-score", "400"])
    assert exc.value.code == 2


def test_config_file(capsys, tmp_path):
    path = tmp_path / "c.json"
    path.write_text('{"rehook_min_duration": 999}', encoding="utf-8")
    main(["script", WEAK, "--config", str(path), "--json", "-"])
    report = json.loads(capsys.readouterr().out)
    assert "rehook_needed" not in {f["code"] for f in report["findings"]}


@pytest.mark.ffmpeg
def test_audit_video_writes_json_that_matches_the_schema(clip, tmp_path, capsys):
    out = tmp_path / "deep" / "r.json"
    assert main(["audit", str(clip), "-t", STRONG, "--json", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert set(report) == set(schema["required"])
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(report, schema)


def test_script_report_matches_the_schema(capsys):
    jsonschema = pytest.importorskip("jsonschema")
    main(["script", WEAK, "--json", "-"])
    report = json.loads(capsys.readouterr().out)
    jsonschema.validate(report, json.loads(SCHEMA.read_text(encoding="utf-8")))
