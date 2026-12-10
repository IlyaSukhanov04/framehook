"""Command line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .audit import audit
from .config import Config
from .media import MediaError
from .report import write_html
from .transcript import load_transcript

EXIT_OK, EXIT_GATE, EXIT_ERROR = 0, 1, 2
_MARK = {"high": "!!", "medium": "! ", "low": "- ", "pass": "ok"}
_COLOR = {"high": "31", "medium": "33", "low": "36", "pass": "32"}
_LEVEL = ("low", "medium", "high")


def format_text(report: dict[str, Any], color: bool = False) -> str:
    """Render a report for the terminal."""

    def paint(text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if color else text

    source, score = report["source"], report["score"]
    verdict = {"ready": "READY", "fix_first": "FIX FIRST", "not_ready": "NOT READY"}
    tone = {"ready": "32", "fix_first": "33", "not_ready": "31"}[report["verdict"]]
    lines = [
        f"{source['name']}  {source['duration']:.1f}s  ({source['mode']} audit)",
        paint(f"Retention readiness  {score}/100  {verdict[report['verdict']]}", tone),
        "",
    ]
    for category in report["categories"]:
        value = category["score"]
        bar = "-" * 20 if value is None else ("#" * round(value / 5)).ljust(20, ".")
        shown = " n/a" if value is None else f"{value:4d}"
        lines.append(f"  {category['title']:<22}{bar} {shown}")
    lines.append("")
    for f in report["findings"]:
        mark = paint(_MARK[f["severity"]], _COLOR[f["severity"]])
        lines.append(f"  {mark} {f['timecode']}  {f['label']}")
        if f["severity"] != "pass":
            lines.append(f"       {f['message']} {f['fix']}".rstrip())
    return "\n".join(lines)


def _write(path: str, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))


def _gate(report: dict[str, Any], min_score: int | None, fail_on: str | None) -> list[str]:
    """Reasons this report should fail a CI run."""
    reasons = []
    if min_score is not None and report["score"] < min_score:
        reasons.append(f"score {report['score']} is below {min_score}")
    if fail_on:
        levels = _LEVEL[_LEVEL.index(fail_on) :]
        count = sum(report["issue_counts"][level] for level in levels)
        if count:
            reasons.append(f"{count} finding(s) at {fail_on} severity or worse")
    return reasons


def _score(text: str) -> int:
    value = int(text)
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError("must be between 0 and 100")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="framehook",
        description="Audit a short-form video for hook, pacing and retention problems.",
    )
    parser.add_argument("--version", action="version", version=f"framehook {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--text-hook", metavar="TEXT", help="on-screen text of the first frame")
    shared.add_argument("--config", metavar="FILE", help="JSON file that overrides thresholds")
    shared.add_argument("--json", metavar="FILE", help='write the JSON report ("-" for stdout)')
    shared.add_argument("--html", metavar="FILE", help="write the interactive HTML report")
    shared.add_argument("--min-score", type=_score, metavar="N", help="exit 1 below this score")
    shared.add_argument(
        "--fail-on", choices=_LEVEL, help="exit 1 if any finding is this severe or worse"
    )

    video = commands.add_parser("audit", parents=[shared], help="audit a video file")
    video.add_argument("video")
    video.add_argument("-t", "--transcript", metavar="FILE", help="SRT, VTT or word-timed JSON")

    script = commands.add_parser("script", parents=[shared], help="audit a transcript only")
    script.add_argument("transcript")

    serve = commands.add_parser("serve", help="run the local bridge for the Premiere panel")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--config", metavar="FILE", help="JSON file that overrides thresholds")
    return parser


def _serve_command(args: argparse.Namespace) -> int:
    try:
        from .bridge import serve
    except ImportError:
        print(
            'framehook: error: the bridge needs extra packages: pip install "framehook[bridge]"',
            file=sys.stderr,
        )
        return EXIT_ERROR
    print(f"framehook bridge on http://127.0.0.1:{args.port}  (Ctrl+C to stop)", flush=True)
    serve(args.port, Config.load(args.config) if args.config else None)
    return EXIT_OK


def _audit_command(args: argparse.Namespace) -> int:
    cfg = Config.load(args.config) if args.config else Config()
    transcript = load_transcript(args.transcript) if args.transcript else None
    video = getattr(args, "video", None)
    report = audit(
        video,
        transcript,
        cfg,
        text_hook=args.text_hook,
        name=Path(video or args.transcript).name,
    )

    as_json = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
    if args.json == "-":
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        print(format_text(report, color=sys.stdout.isatty()))
        if args.json:
            _write(args.json, as_json + "\n")
            print(f"\nJSON report: {args.json}")
    if args.html:
        write_html(report, args.html)
        print(f"HTML report: {args.html}", file=sys.stderr if args.json == "-" else sys.stdout)

    reasons = _gate(report, args.min_score, args.fail_on)
    for reason in reasons:
        print(f"framehook: failed: {reason}", file=sys.stderr)
    return EXIT_GATE if reasons else EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _serve_command(args) if args.command == "serve" else _audit_command(args)
    except (MediaError, ValueError, OSError) as exc:
        print(f"framehook: error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
