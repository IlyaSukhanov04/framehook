<p align="center"><img src="docs/banner.svg" alt="framehook: catch the drop-off risks before you export" width="100%"></p>

<h1 align="center">framehook</h1>

<p align="center">Audit the hook, pacing and sound of a short-form video before you export it.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-0aac23" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B-338ced" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/FFmpeg-required-e76624" alt="FFmpeg required">
  <img src="https://img.shields.io/badge/Premiere%20Pro-2020%2B-9887ef" alt="Premiere Pro 2020+">
</p>

![framehook demo](docs/demo.gif)

framehook measures a clip with FFmpeg, checks its word-timed transcript against a set of
short-form rules, and lists what to fix and when it happens. You get a score, a timeline you can
scrub, JSON for scripts, and markers in Premiere Pro.

## Features

- **Picture:** cuts, jump cuts, average shot length, still shots over 3 seconds, and visual energy
  in the first 3 seconds.
- **Sound:** silences over 0.30 s, integrated loudness against -14 LUFS, and true peak.
- **Script:** how fast the subject lands, contrast in the hook, sentence length, time to first
  value, re-hooks, speaking pace, reading grade, hedges, and proof.
- **HTML report:** one offline file with a simulated drop-off curve and a timeline. Load your video
  into it to scrub both together. The video never leaves your browser.
- **Premiere panel:** audits the active sequence and puts a coloured marker at each flag.
- **CI gates:** `--min-score` and `--fail-on` set the exit code.

The core has no Python dependencies. It runs locally and uploads nothing.

## Quick start

You need Python 3.9+ and [FFmpeg](https://ffmpeg.org/download.html) on your PATH.

```bash
git clone https://github.com/IlyaSukhanov04/framehook
cd framehook
pip install .
```

### Command line

```bash
# Picture and sound
framehook audit reel.mp4

# Add a transcript for the script checks, and write the report
framehook audit reel.mp4 -t reel.srt --html report.html --json report.json

# Check a script before you record it
framehook script examples/weak.srt

# Fail a build
framehook audit reel.mp4 -t reel.srt --min-score 75 --fail-on high
```

```
  !! 00:02.7  NO CONTRAST PIVOT
       Nothing in the first 8s turns against what the viewer expects. After the opening
       line, add a short turn (but, except, until) and follow it with the claim that surprises.
  !  00:06.8  STATIC HOLD 5.2s
       The picture barely moves for 5.2s. Cut to a new angle or insert, or add a push-in or
       on-screen text before the 3s mark of this shot.
```

Transcripts can be SRT, WebVTT, or JSON with word times (Whisper's format works). Word-level
timing gives the best results. For ordinary captions, framehook spreads each line's words across
its duration.

| Option | What it does |
| --- | --- |
| `-t, --transcript FILE` | Adds the script checks |
| `--text-hook "9 dollar ring light"` | Checks the on-screen text of the first frame |
| `--html FILE`, `--json FILE` | Write reports; `--json -` prints to stdout |
| `--min-score N`, `--fail-on LEVEL` | Exit 1 when the video misses the bar |
| `--config FILE` | Overrides any threshold in [`config.py`](framehook/config.py), as JSON |

Exit codes: `0` passed, `1` missed a gate, `2` could not run.

### Premiere Pro pre-export panel

```bash
pip install ".[bridge]"
framehook serve
```

Copy `premiere-panel/` into Adobe's extensions folder ([steps for Windows and
macOS](premiere-panel/README.md)), restart Premiere, and open **Window > Extensions > framehook**.

**Run pre-export audit** reads the edit points of the active sequence, renders a low-bitrate draft,
audits it, and adds markers: red for high, yellow for medium, cyan for low. Running it again
replaces its own markers and leaves yours alone.

## Retention scoring rubric

The score is a weighted average of eight categories. A category that cannot be measured, such as
loudness in a script-only audit, is left out and the others are reweighted.

| Category | Weight | What earns full marks |
| --- | ---: | --- |
| Hook structure | 25 | The subject is named within 2 s, something turns against expectation within 8 s, and hook sentences stay at 12 words or fewer |
| Speed to value | 15 | A number, outcome, instruction, reason or demo lands within 4 s |
| Lock-in and re-hooks | 15 | The lines after the hook promise a result and show why to trust you. Over 20 s, curiosity reopens at least every 14 s |
| Visual pacing | 15 | The first 3 s move, shots average 3 s or less, and nothing sits still for longer than 3 s |
| Dead air | 10 | No silence of 0.30 s or more |
| Pace and clarity | 8 | 2.8 to 4.6 words per second, at reading grade 7 or lower |
| Proof over lecture | 7 | You show or do the thing, and do not hedge |
| Audio loudness | 5 | Within 1 LU of -14 LUFS, with true peak at or below -1 dBTP |

**80 and up** is ready, **60 to 79** means fix the flags first, and **below 60** is not ready.

### Why these rules

- **Lean, turn, snap.** A hook first makes the viewer lean toward a familiar idea, then turns
  ("but", "until", "except"), then lands a claim they did not expect. The turn can be implied:
  "Your camera is not the problem" counts.
- **Four-second fuse.** Viewers decide early. Setup that delays the first useful thing costs more
  than any later mistake.
- **Short lines, then longer ones.** Clipped sentences suit the hook. A body made of fragments is
  tiring, so framehook flags that too.
- **Show it.** A script that runs the test on camera beats one that lists facts about it.

### Workflow

1. **Before recording:** run `framehook script` and fix the hook on paper, where it is cheap.
2. **After the rough cut:** run `framehook audit` and work through the red flags.
3. **Before export:** run the Premiere panel, step through its markers, then clear them.

### Limits

- The drop-off curve is **simulated** from the findings. It ranks problems against each other and
  does not predict views.
- Script checks are English word patterns. They miss irony, and some flags will be wrong for your
  video.
- Silence detection measures the mix, so a music bed can hide a pause. With a transcript, framehook
  also flags gaps between words.
- A very slow push-in can read as a static hold. Raise or lower `static_motion_max` to suit your
  footage.

## JSON schema for agents and CI

`--json` writes the whole report. Match on `code`, which is stable; `label` is display text.

```json
{
  "schema_version": "1.0",
  "score": 31,
  "verdict": "not_ready",
  "issue_counts": { "high": 5, "medium": 8, "low": 8 },
  "categories": [{ "id": "hook", "title": "Hook structure", "weight": 25, "score": 10 }],
  "findings": [
    {
      "code": "static_hold",
      "label": "STATIC HOLD 5.2s",
      "severity": "medium",
      "category": "visual_pacing",
      "start": 6.8,
      "end": 12.0,
      "timecode": "00:06.8",
      "message": "The picture barely moves for 5.2s.",
      "fix": "Cut to a new angle or insert, or add a push-in or on-screen text before the 3s mark of this shot.",
      "value": 5.2
    }
  ]
}
```

It also holds `metrics`, `timeline` (risk, energy, motion, loudness, cuts), `transcript` and the
`config` used. Passed checks appear in `findings` with severity `pass`. The full schema is in
[`report.schema.json`](framehook/schema/report.schema.json).

```bash
# Every high-severity fix, as one line each
framehook audit reel.mp4 -t reel.srt --json - \
  | jq -r '.findings[] | select(.severity == "high") | "\(.timecode) \(.label): \(.fix)"'
```

## Testing

```bash
pip install -e ".[dev]"
python -m pytest
```

The tests render their own clips with FFmpeg at known cut, freeze and silence times, then check
that the audit finds them. The Premiere script runs in Node against a stand-in for Premiere's
object model. No media files are stored in the repository. `python scripts/make_demo_gif.py`
redraws the demo.

## License

[MIT](LICENSE) © 2026 Ilya Sukhanov
