# framehook panel for Premiere Pro

A CEP panel that audits the active sequence and puts a coloured marker at every flagged moment.
Works with Premiere Pro 2020 (14.0) and later.

## Install

1. Install the bridge: `pip install ".[bridge]"` from the repository root.
2. Copy or link this folder into Adobe's extensions folder as `com.framehook.panel`:

   | System | Folder |
   | --- | --- |
   | Windows | `%APPDATA%\Adobe\CEP\extensions\` |
   | macOS | `~/Library/Application Support/Adobe/CEP/extensions/` |

3. The panel is unsigned, so allow unsigned extensions once. Use the CSXS number your Premiere
   version runs (2025 uses 12; 2022 to 2024 use 11). Setting both is harmless.

   ```
   # Windows
   reg add HKCU\Software\Adobe\CSXS.12 /v PlayerDebugMode /t REG_SZ /d 1

   # macOS
   defaults write com.adobe.CSXS.12 PlayerDebugMode 1
   ```

4. Restart Premiere Pro and open **Window > Extensions > framehook**.

## Use

1. Run `framehook serve` in a terminal and leave it open.
2. Open the sequence you are about to export.
3. Optional: choose an SRT, VTT or word-timed JSON transcript, and type the first-frame text.
4. Press **Run pre-export audit**.

Markers start with `FH`. Red is high, yellow is medium, cyan is low. Running again replaces the
old `FH` markers and never touches your own. **Clear markers** removes them before you export.

With **Render a draft first** on, Premiere exports a low-bitrate draft to your temp folder and the
panel deletes it after the audit. With it off, the audit takes a moment but only sees edit points
and empty audio.

## How it fits together

```
panel.js  --evalScript-->  audit_sequence.jsx   reads edit points, renders, places markers
panel.js  --HTTP-------->  framehook serve      runs FFmpeg and the script checks
```

The bridge listens on 127.0.0.1 and refuses requests that come from web pages.
