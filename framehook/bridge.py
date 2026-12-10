"""Local HTTP bridge between the Premiere panel and the auditor.

It binds to 127.0.0.1 only. The panel calls it from Node, which sends no Origin header, so any
request that has one came from a web page and is refused. The Host check stops DNS rebinding.
"""

import re
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import __version__
from .audit import audit
from .config import Config
from .media import MediaError
from .report import write_html
from .timeline import audit_timeline, to_markers
from .transcript import load_transcript

DEFAULT_PORT = 8765
_LOCAL_HOST = re.compile(r"^(?:127\.0\.0\.1|localhost)(?::\d+)?$")


class SequenceInfo(BaseModel):
    name: str = "Sequence"
    duration: float = Field(gt=0)
    cuts: list[float] = []
    audio_gaps: list[tuple[float, float]] = []


class AuditRequest(BaseModel):
    sequence: SequenceInfo
    media_path: Optional[str] = None  # a rendered draft; without it only edit points are checked
    transcript_path: Optional[str] = None
    text_hook: Optional[str] = None


def create_app(cfg: Optional[Config] = None, report_dir: Optional[Path] = None) -> FastAPI:
    cfg = cfg or Config()
    reports = report_dir or Path(tempfile.gettempdir()) / "framehook"
    app = FastAPI(title="framehook bridge", version=__version__, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if "origin" in request.headers or not _LOCAL_HOST.match(request.headers.get("host", "")):
            return JSONResponse({"detail": "local panel requests only"}, status_code=403)
        return await call_next(request)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"name": "framehook", "version": __version__}

    # A plain function runs in a worker thread, so a long ffmpeg pass does not block /health.
    @app.post("/audit")
    def run_audit(body: AuditRequest) -> dict[str, Any]:
        sequence = body.sequence
        text_hook = (body.text_hook or "").strip() or None
        try:
            transcript = load_transcript(body.transcript_path) if body.transcript_path else None
            if body.media_path:
                report = audit(
                    body.media_path,
                    transcript,
                    cfg,
                    text_hook=text_hook,
                    cuts=sequence.cuts or None,
                    name=sequence.name,
                )
            else:
                report = audit_timeline(
                    sequence.name,
                    sequence.duration,
                    sequence.cuts,
                    sequence.audio_gaps,
                    transcript,
                    cfg,
                    text_hook,
                )
        except (MediaError, ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        slug = re.sub(r"[^\w-]+", "-", sequence.name).strip("-")[:60] or "sequence"
        page = write_html(report, reports / f"{slug}-{int(time.time())}.html")
        return {"report": report, "markers": to_markers(report), "html_path": str(page)}

    return app


def serve(port: int = DEFAULT_PORT, cfg: Optional[Config] = None) -> None:
    import uvicorn

    uvicorn.run(create_app(cfg), host="127.0.0.1", port=port, log_level="warning")
