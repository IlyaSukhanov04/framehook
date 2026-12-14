/* Panel logic. Runs in CEP with Node enabled; Premiere 2020 ships an older Chromium. */
"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const node = typeof require === "function" ? require : window.cep_node && window.cep_node.require;
  const inPremiere = Boolean(window.__adobe_cep__ && node);
  const VERDICTS = {
    ready: "Ready to export",
    fix_first: "Fix the markers first",
    not_ready: "Not ready to export",
  };
  // Presets that ship with Premiere and keep the sequence's own frame size.
  const PRESETS = ["02 - Match Source - Low bitrate.epr", "01 - Match Source - Medium bitrate.epr"];
  const PRESET_DIR = ["MediaIO", "systempresets", "4E49434B_48323634"];

  const settings = Object.assign(
    { port: 8765, render: true, preset: "", transcript: "" },
    JSON.parse(localStorage.getItem("framehook") || "{}")
  );
  let reportPath = "";

  function save() {
    localStorage.setItem("framehook", JSON.stringify(settings));
  }

  function say(text, isError) {
    $("message").textContent = text;
    $("message").className = isError ? "error" : "";
  }

  // Escape to ASCII so paths and labels in any script survive the trip into ExtendScript.
  function literal(value) {
    return JSON.stringify(value).replace(
      /[\u007f-\uffff]/g,
      (c) => "\\u" + ("0000" + c.charCodeAt(0).toString(16)).slice(-4)
    );
  }

  function host(name, ...args) {
    return new Promise((resolve, reject) => {
      const call = "framehook." + name + "(" + args.map(literal).join(",") + ")";
      window.__adobe_cep__.evalScript(call, (answer) => {
        let result;
        try {
          result = JSON.parse(answer);
        } catch (e) {
          reject(new Error("Premiere did not answer. Close and reopen this panel."));
          return;
        }
        if (result.ok) resolve(result);
        else reject(new Error(result.error));
      });
    });
  }

  function request(method, path, body) {
    return new Promise((resolve, reject) => {
      const data = body ? node("buffer").Buffer.from(JSON.stringify(body), "utf8") : null;
      const call = node("http").request(
        {
          host: "127.0.0.1",
          port: settings.port,
          path,
          method,
          headers: data ? { "Content-Type": "application/json", "Content-Length": data.length } : {},
        },
        (response) => {
          let text = "";
          response.setEncoding("utf8");
          response.on("data", (chunk) => { text += chunk; });
          response.on("end", () => {
            let json;
            try {
              json = JSON.parse(text);
            } catch (e) {
              reject(new Error("Something other than framehook answered on port " + settings.port + "."));
              return;
            }
            if (response.statusCode === 200) resolve(json);
            else reject(new Error(typeof json.detail === "string" ? json.detail : "The bridge rejected the request."));
          });
        }
      );
      call.on("error", () => reject(new Error("The bridge is not running. Start it with: framehook serve")));
      if (data) call.write(data);
      call.end();
    });
  }

  function checkBridge() {
    return request("GET", "/health").then(
      (info) => {
        $("bridge").className = "status up";
        $("bridge").textContent = "Bridge " + info.version + " connected";
      },
      () => {
        $("bridge").className = "status down";
        $("bridge").textContent = "Bridge offline. Run: framehook serve";
      }
    );
  }

  function findPreset(appPath) {
    if (settings.preset) return settings.preset;
    const fs = node("fs");
    const path = node("path");
    for (const base of [appPath, path.join(appPath, "Contents")]) {
      for (const name of PRESETS) {
        const candidate = path.join(base, ...PRESET_DIR, name);
        if (fs.existsSync(candidate)) return candidate;
      }
    }
    throw new Error("No draft preset found. Choose an H.264 preset under Bridge and preset.");
  }

  function draftPath() {
    const path = node("path");
    const folder = path.join(node("os").tmpdir(), "framehook");
    node("fs").mkdirSync(folder, { recursive: true });
    return path.join(folder, "draft-" + Date.now() + ".mp4");
  }

  function show(result) {
    const report = result.report;
    const issues = report.findings.filter((f) => f.severity !== "pass");
    reportPath = result.html_path;
    $("score").textContent = report.score;
    $("verdict").textContent = VERDICTS[report.verdict];
    $("summary").textContent =
      report.issue_counts.high + " high, " + report.issue_counts.medium + " medium, " +
      report.issue_counts.low + " low";
    $("issues").textContent = "";
    for (const f of issues) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      const time = document.createElement("time");
      const label = document.createElement("strong");
      const fix = document.createElement("p");
      button.type = "button";
      button.className = f.severity;
      time.textContent = f.timecode;
      label.textContent = f.label;
      fix.textContent = f.fix;
      button.append(time, label, fix);
      button.addEventListener("click", () => host("goTo", f.start).catch((e) => say(e.message, true)));
      item.append(button);
      $("issues").append(item);
    }
    $("result").hidden = false;
  }

  async function run() {
    let draft = "";
    $("run").disabled = true;
    try {
      await request("GET", "/health"); // fail before a render, not after it
      say("Reading the sequence");
      const timeline = await host("describe");
      if (settings.render) {
        say("Rendering a draft. Premiere will not respond until it finishes.");
        const preset = findPreset(timeline.app_path);
        draft = draftPath();
        await host("renderDraft", draft, preset);
      }
      say("Auditing");
      const result = await request("POST", "/audit", {
        sequence: timeline.sequence,
        media_path: draft || null,
        transcript_path: settings.transcript || null,
        text_hook: $("text-hook").value,
      });
      const placed = await host("dropMarkers", result.markers);
      show(result);
      say(placed.added + (placed.added === 1 ? " marker" : " markers") + " on the timeline");
    } catch (error) {
      say(error.message, true);
    } finally {
      if (draft) node("fs").unlink(draft, () => {});
      $("run").disabled = false;
      checkBridge();
    }
  }

  function pick(title, types) {
    const answer = window.cep.fs.showOpenDialogEx(false, false, title, "", types);
    return (answer.data && answer.data[0]) || "";
  }

  function paintSettings() {
    const name = (file) => file.split(/[\\/]/).pop();
    $("render").checked = settings.render;
    $("port").value = settings.port;
    $("transcript").textContent = settings.transcript ? name(settings.transcript) : "None: script checks are skipped";
    $("transcript").title = settings.transcript;
    $("drop-transcript").hidden = !settings.transcript;
    $("preset").textContent = settings.preset ? name(settings.preset) : "Match Source, low bitrate";
  }

  function change(key, value) {
    settings[key] = value;
    save();
    paintSettings();
  }

  paintSettings();
  if (!inPremiere) {
    $("bridge").textContent = "Open this panel inside Premiere Pro";
    $("run").disabled = true;
    return;
  }
  $("form").addEventListener("submit", (event) => { event.preventDefault(); run(); });
  $("render").addEventListener("change", (event) => change("render", event.target.checked));
  $("port").addEventListener("change", (event) => {
    change("port", Math.min(65535, Math.max(1, Number(event.target.value) || 8765)));
    checkBridge();
  });
  $("pick-transcript").addEventListener("click", () => {
    const file = pick("Choose a transcript", ["srt", "vtt", "json"]);
    if (file) change("transcript", file);
  });
  $("drop-transcript").addEventListener("click", () => change("transcript", ""));
  $("pick-preset").addEventListener("click", () => {
    const file = pick("Choose an export preset", ["epr"]);
    if (file) change("preset", file);
  });
  $("open-report").addEventListener("click", () => {
    window.cep.util.openURLInDefaultBrowser(node("url").pathToFileURL(reportPath).href);
  });
  $("clear").addEventListener("click", () => {
    host("clearMarkers").then((r) => say(r.removed + " markers removed"), (e) => say(e.message, true));
  });
  checkBridge();
  setInterval(checkBridge, 10000);
}());
