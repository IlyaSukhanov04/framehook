"""Render the self-contained HTML report."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

_TEMPLATE = Path(__file__).parent / "templates" / "report.html"


def render_html(report: dict[str, Any]) -> str:
    """Return one HTML page with the report embedded. It loads nothing from the network."""
    data = json.dumps(report, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    # A transcript can contain "</script>"; escape so it cannot close the data block.
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    title = html.escape(f"{report['source']['name']}: {report['score']}/100 retention audit")
    page = _TEMPLATE.read_text(encoding="utf-8")
    return page.replace("__TITLE__", title, 1).replace("__REPORT_JSON__", data, 1)


def write_html(report: dict[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(render_html(report).encode("utf-8"))
    return target
