import json
import re

import pytest

from framehook.audit import audit
from framehook.cli import main
from framehook.report import render_html

from .helpers import speak
from .test_cli import STRONG as STRONG_SRT
from .test_hook_audit import STRONG


def embedded(page):
    block = re.search(r'<script type="application/json" id="data">(.*?)</script>', page, re.S)
    return json.loads(block.group(1))


def test_page_embeds_the_whole_report():
    report = json.loads(json.dumps(audit(transcript=speak(STRONG))))
    page = render_html(report)
    assert embedded(page) == report
    assert "__REPORT_JSON__" not in page and "__TITLE__" not in page


def test_page_is_self_contained():
    page = render_html(audit(transcript=speak(STRONG)))
    assert not re.search(r"""(?:src|href)=["'](?:https?:)?//""", page)
    assert "default-src 'none'" in page


def test_hostile_text_cannot_escape_the_data_block():
    words = "Lamps</script><script>alert(1)</script> are cheap. But light matters more."
    report = audit(transcript=speak(words), name='"><img src=x onerror=alert(1)>.srt')
    page = render_html(report)
    assert "alert(1)</script>" not in page and "<img" not in page
    assert "</script>" in embedded(page)["transcript"]["sentences"][0]["text"]


@pytest.mark.ffmpeg
def test_cli_writes_html(clip, tmp_path, capsys):
    out = tmp_path / "r.html"
    assert main(["audit", str(clip), "-t", STRONG_SRT, "--html", str(out)]) == 0
    assert "STATIC HOLD" in out.read_text(encoding="utf-8")
