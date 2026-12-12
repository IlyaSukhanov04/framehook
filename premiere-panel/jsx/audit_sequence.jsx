/*
 * Premiere Pro side of the framehook panel.
 *
 * ExtendScript is ES3: no JSON object, no let/const, no Array.forEach. Every public function
 * returns a JSON string shaped {"ok": true, ...} or {"ok": false, "error": "..."}.
 */
var framehook = (function () {
    var TICKS_PER_SECOND = 254016000000;
    var MARKER_PREFIX = "FH ";
    var ENCODE_ENTIRE = 0;

    function quote(text) {
        var out = "", i, code;
        text = String(text);
        for (i = 0; i < text.length; i++) {
            code = text.charCodeAt(i);
            if (code === 34 || code === 92) {
                out += "\\" + text.charAt(i);
            } else if (code < 32 || code > 126) {
                out += "\\u" + ("0000" + code.toString(16)).slice(-4);
            } else {
                out += text.charAt(i);
            }
        }
        return "\"" + out + "\"";
    }

    function toJson(value) {
        var parts = [], key, i;
        if (value === null || value === undefined) {
            return "null";
        }
        if (typeof value === "number") {
            return isFinite(value) ? String(value) : "null";
        }
        if (typeof value === "boolean") {
            return String(value);
        }
        if (typeof value === "string") {
            return quote(value);
        }
        if (value instanceof Array) {
            for (i = 0; i < value.length; i++) {
                parts.push(toJson(value[i]));
            }
            return "[" + parts.join(",") + "]";
        }
        for (key in value) {
            if (value.hasOwnProperty(key)) {
                parts.push(quote(key) + ":" + toJson(value[key]));
            }
        }
        return "{" + parts.join(",") + "}";
    }

    /* Run fn on the active sequence and always answer with JSON, even when Premiere throws. */
    function withSequence(fn) {
        var result;
        try {
            if (!app.project || !app.project.activeSequence) {
                return toJson({ ok: false, error: "Open a sequence in the timeline first." });
            }
            result = fn(app.project.activeSequence);
            result.ok = true;
            return toJson(result);
        } catch (e) {
            return toJson({ ok: false, error: e.message || String(e) });
        }
    }

    function round3(seconds) {
        return Math.round(seconds * 1000) / 1000;
    }

    function isMuted(track) {
        return typeof track.isMuted === "function" && track.isMuted() ? true : false;
    }

    /* Titles and adjustment layers start and stop without changing the shot underneath. */
    function isOverlay(clip) {
        try {
            if (typeof clip.isAdjustmentLayer === "function" && clip.isAdjustmentLayer()) {
                return true;
            }
            if (typeof clip.getMGTComponent === "function" && clip.getMGTComponent()) {
                return true;
            }
        } catch (e) {
            return false;
        }
        return false;
    }

    /* Collect [start, end] of every enabled clip on every unmuted track. */
    function spans(tracks, skipOverlays) {
        var out = [], t, c, clip;
        for (t = 0; t < tracks.numTracks; t++) {
            if (isMuted(tracks[t])) {
                continue;
            }
            for (c = 0; c < tracks[t].clips.numItems; c++) {
                clip = tracks[t].clips[c];
                if (clip.disabled === true || (skipOverlays && isOverlay(clip))) {
                    continue;
                }
                out.push([Number(clip.start.seconds), Number(clip.end.seconds)]);
            }
        }
        out.sort(function (a, b) {
            return a[0] - b[0];
        });
        return out;
    }

    /* Edit points strictly inside the sequence, with near-duplicates merged. */
    function editPoints(clips, duration) {
        var times = [], out = [], i;
        for (i = 0; i < clips.length; i++) {
            times.push(clips[i][0], clips[i][1]);
        }
        times.sort(function (a, b) {
            return a - b;
        });
        for (i = 0; i < times.length; i++) {
            if (times[i] <= 0.02 || times[i] >= duration - 0.02) {
                continue;
            }
            if (!out.length || times[i] - out[out.length - 1] > 0.02) {
                out.push(round3(times[i]));
            }
        }
        return out;
    }

    /* Stretches no audio clip covers. */
    function gaps(clips, duration) {
        var out = [], reached = 0, i;
        if (!clips.length) {
            return out;
        }
        for (i = 0; i < clips.length; i++) {
            if (clips[i][0] - reached > 0.02) {
                out.push([round3(reached), round3(clips[i][0])]);
            }
            reached = Math.max(reached, clips[i][1]);
        }
        if (duration - reached > 0.02) {
            out.push([round3(reached), round3(duration)]);
        }
        return out;
    }

    function describe() {
        return withSequence(function (sequence) {
            var duration = Number(sequence.end) / TICKS_PER_SECOND;
            return {
                app_path: String(app.path),
                sequence: {
                    name: String(sequence.name),
                    duration: round3(duration),
                    cuts: editPoints(spans(sequence.videoTracks, true), duration),
                    audio_gaps: gaps(spans(sequence.audioTracks, false), duration)
                }
            };
        });
    }

    /* Render the whole sequence to a draft file. Premiere is busy until this returns. */
    function renderDraft(outputPath, presetPath) {
        return withSequence(function (sequence) {
            var preset = new File(presetPath), output = new File(outputPath);
            if (!preset.exists) {
                throw new Error("Export preset not found: " + presetPath);
            }
            if (output.exists) {
                output.remove();
            }
            sequence.exportAsMediaDirect(output.fsName, preset.fsName, ENCODE_ENTIRE);
            /* The return value differs between versions, so trust the file instead. */
            output = new File(outputPath);
            if (!output.exists || output.length === 0) {
                throw new Error("Premiere did not write the draft render.");
            }
            return { path: output.fsName };
        });
    }

    /* Remove only markers this panel made. The editor's own markers stay. */
    function removeOwnMarkers(markers) {
        var own = [], marker = markers.getFirstMarker(), i;
        while (marker) {
            if (String(marker.name).indexOf(MARKER_PREFIX) === 0) {
                own.push(marker);
            }
            marker = markers.getNextMarker(marker);
        }
        for (i = 0; i < own.length; i++) {
            markers.deleteMarker(own[i]);
        }
        return own.length;
    }

    function setColor(marker, index) {
        try {
            marker.setColorByIndex(index);
        } catch (e) {
            marker.setColorByIndex(index, 0);
        }
    }

    function dropMarkers(items) {
        return withSequence(function (sequence) {
            var removed = removeOwnMarkers(sequence.markers), i, marker;
            for (i = 0; i < items.length; i++) {
                marker = sequence.markers.createMarker(items[i].start);
                marker.name = items[i].name;
                marker.comments = items[i].comment;
                if (items[i].duration > 0) {
                    marker.end = items[i].start + items[i].duration;
                }
                setColor(marker, items[i].color);
            }
            return { added: items.length, removed: removed };
        });
    }

    function clearMarkers() {
        return withSequence(function (sequence) {
            return { removed: removeOwnMarkers(sequence.markers) };
        });
    }

    function goTo(seconds) {
        return withSequence(function (sequence) {
            sequence.setPlayerPosition(String(Math.round(seconds * TICKS_PER_SECOND)));
            return {};
        });
    }

    return {
        describe: describe,
        renderDraft: renderDraft,
        dropMarkers: dropMarkers,
        clearMarkers: clearMarkers,
        goTo: goTo
    };
}());
