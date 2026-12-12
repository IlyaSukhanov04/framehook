// Runs jsx/audit_sequence.jsx in Node against a stand-in for the Premiere object model.
// Usage: node premiere_double.js <path-to-jsx>. Prints one JSON object of results.
"use strict";
const fs = require("fs");
const vm = require("vm");
const TICKS = 254016000000;

const clip = (start, end, extra) => ({ start: { seconds: start }, end: { seconds: end }, ...extra });
const track = (clips, muted) => Object.assign({ isMuted: () => muted }, { clips: { numItems: clips.length, ...clips } });
const tracks = (list) => ({ numTracks: list.length, ...list });

const store = [];
const markers = {
  createMarker(at) {
    const marker = { start: at, end: at, name: "", comments: "", color: 0, setColorByIndex(i) { this.color = i; } };
    store.push(marker);
    store.sort((a, b) => a.start - b.start);
    return marker;
  },
  deleteMarker: (m) => store.splice(store.indexOf(m), 1).length === 1,
  getFirstMarker: () => store[0],
  getNextMarker: (m) => store[store.indexOf(m) + 1],
};
let position = null;
let exported = null;
const files = { "/presets/draft.epr": 10 };
function File(path) {
  this.fsName = path;
  this.exists = path in files;
  this.length = files[path] || 0;
  this.remove = () => delete files[path];
}
const sequence = {
  name: 'Reel "04" \u2014 final',
  end: String(12 * TICKS),
  markers,
  videoTracks: tracks([
    track([clip(0, 3), clip(3, 7.5), clip(7.5, 12)], false),
    track([clip(1, 2), clip(4, 5, { disabled: true }), clip(5, 6, { isAdjustmentLayer: () => true }),
      clip(8, 9, { getMGTComponent: () => ({}) })], false),
    track([clip(10, 11)], true),
  ]),
  audioTracks: tracks([track([clip(0, 4), clip(4.8, 11)], false), track([clip(3, 4.1)], false)]),
  setPlayerPosition: (ticks) => { position = ticks; return true; },
  exportAsMediaDirect: (out, preset, area) => { exported = { out, preset, area }; files[out] = 99; return "No Error"; },
};
const context = { app: { path: "C:\\Premiere\\", project: { activeSequence: sequence } }, File };
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), context);
const run = (code) => JSON.parse(vm.runInContext(code, context));

markers.createMarker(6).name = "Editor note";
const items = [
  { name: "FH DEAD AIR 0.8s", comment: "trim", start: 4, duration: 0.8, color: 1 },
  { name: "FH RE-HOOK NEEDED", comment: "tease", start: 9, duration: 0, color: 4 },
];
const out = { describe: run("framehook.describe()") };
out.first = run(`framehook.dropMarkers(${JSON.stringify(items)})`);
out.second = run(`framehook.dropMarkers(${JSON.stringify(items)})`);
out.markers = store.map(({ name, start, end, color }) => ({ name, start, end, color }));
out.cleared = run("framehook.clearMarkers()");
out.left = store.map((m) => m.name);
run("framehook.goTo(2.5)");
out.position = position;
out.render = run('framehook.renderDraft("/tmp/draft.mp4", "/presets/draft.epr")');
out.exported = exported;
out.badPreset = run('framehook.renderDraft("/tmp/draft.mp4", "/presets/nope.epr")');
context.app.project.activeSequence = null;
out.noSequence = run("framehook.describe()");
console.log(JSON.stringify(out));
