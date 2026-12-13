// shell dom check under jsdom (no layout engine: this proves structure
// and script execution, not pixels — oz's iphone is the pixel proof).
// run: NODE_PATH=~/workspace/jsdom-test/node_modules node tests/shell_check.mjs
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { JSDOM } = require(process.env.JSDOM_PATH ||
  (process.env.HOME + "/workspace/jsdom-test/node_modules/jsdom"));

const html = readFileSync(new URL("../aohell/static/index.html", import.meta.url), "utf8");
const js = readFileSync(new URL("../aohell/static/shell.js", import.meta.url), "utf8");
const css = readFileSync(new URL("../aohell/static/shell.css", import.meta.url), "utf8");
const dom = new JSDOM(html, { url: "https://aohell.casuconsulto.click/", runScripts: "outside-only", pretendToBeVisual: true });
const { window } = dom;
let failures = 0;
const check = (name, ok) => { console.log((ok ? "ok" : "FAIL") + " " + name); if (!ok) failures++; };

check("title lowercase aohell", window.document.title.startsWith("aohell"));
check("no autocomplete=off", !html.includes('autocomplete="off"'));
check("og image 1200x630 declared", html.includes('og:image:width" content="1200"'));
check("locked eras disabled", window.document.querySelector('option[value="2026"]').disabled);
check("1999 home selected", window.document.querySelector("#era").value === "1999");
check("viewport meta for phone width", !!window.document.querySelector('meta[name="viewport"]'));
check("connect input present", !!window.document.querySelector("#target"));
check("preview badge present hidden by default",
  !!window.document.querySelector("#envbadge") &&
  window.document.querySelector("#envbadge").hidden);
window.document.cookie = "aohell-env-mode=preview; Path=/";

// stub webaudio (jsdom has none): records contexts, gains, oscillators
// so the modem-synth path can be asserted — created/resumed on gesture,
// master gain level, tone/hiss levels, mute suppression. oz's ears on
// the iphone are still the real proof.
const audioContexts = [];
class StubParam {
  constructor(v = 0) { this.value = v; this.events = []; }
  setValueAtTime(v, t) { this.value = v; this.events.push(["set", v, t]); }
  linearRampToValueAtTime(v, t) { this.value = v; this.events.push(["lin", v, t]); }
  exponentialRampToValueAtTime(v, t) { this.value = v; this.events.push(["exp", v, t]); }
  cancelScheduledValues() {}
}
class StubNode {
  constructor() { this.connections = []; }
  connect(n) { this.connections.push(n); }
}
class StubAudioContext {
  constructor() {
    this.state = "suspended"; this.currentTime = 0;
    this.sampleRate = 44100; this.destination = new StubNode();
    this.gains = []; this.oscillators = []; this.resumeCalls = 0;
    this.bufferSources = []; this.filters = [];
    audioContexts.push(this);
  }
  resume() { this.resumeCalls++; this.state = "running"; return Promise.resolve(); }
  createGain() {
    const n = new StubNode(); n.gain = new StubParam(1);
    this.gains.push(n); return n;
  }
  createOscillator() {
    const n = new StubNode(); n.frequency = new StubParam(440);
    n.type = "sine"; n.started = 0; n.startAt = null;
    n.start = (t) => { n.started++; n.startAt = t; }; n.stop = () => {};
    this.oscillators.push(n); return n;
  }
  createDynamicsCompressor() {
    const n = new StubNode();
    for (const k of ["threshold", "knee", "ratio", "attack", "release"])
      n[k] = new StubParam(0);
    return n;
  }
  createBiquadFilter() {
    const n = new StubNode(); n.type = "";
    n.frequency = new StubParam(0); n.Q = new StubParam(0);
    this.filters.push(n); return n;
  }
  createBuffer(ch, len) { return { getChannelData: () => new Float32Array(len) }; }
  createBufferSource() {
    const n = new StubNode(); n.buffer = null; n.loop = false;
    n.started = 0; n.startAt = null;
    n.start = (t) => { n.started++; n.startAt = t; }; n.stop = () => {};
    this.bufferSources.push(n); return n;
  }
}
window.AudioContext = StubAudioContext;
window.fetch = () => new Promise(() => {});  // connect never resolves
try {
  window.eval(js);
  check("shell.js executes under jsdom", true);
} catch (e) {
  check("shell.js executes under jsdom: " + e.message, false);
}
check("mute persisted label", window.document.querySelector("#mute").textContent.includes("sound:"));
check("preview badge shown when aohell-env-mode=preview",
  !window.document.querySelector("#envbadge").hidden &&
  window.document.querySelector("#envbadge").textContent === "(under development)");

// narrow-layout rules (dec 13 iphone clipping: chrome wider than the
// viewport). jsdom has no layout engine, so these assert the rules
// that keep min-content from widening the shell exist; oz's iphone
// is the pixel proof.
check("shell capped at viewport width",
  /#shell \{[^}]*max-width: 100vw/.test(css) &&
  /overflow-x: hidden/.test(css));
check("chrome/status/viewport can shrink below min-content",
  /#chrome, #statusbar, #viewport \{ min-width: 0/.test(css));
check("connect input shrinks, button stays whole",
  /#target \{[^}]*min-width: 0/.test(css) &&
  /#connect \{ flex: 0 0 auto; \}/.test(css));
check("toolbar selects shrink below longest option",
  /#toolbar select \{ min-width: 0/.test(css) &&
  /#toolbar \.era-ctl \{ flex: 1 1 150px; \}/.test(css) &&
  /#toolbar \.baud-ctl \{ flex: 1 1 110px; \}/.test(css));
check("era/baud labels carry ctl classes",
  !!window.document.querySelector("label.era-ctl #era") &&
  !!window.document.querySelector("label.baud-ctl #baud"));
check("address truncates with ellipsis inside viewport",
  /#address \{[^}]*text-overflow: ellipsis/.test(css));
check("status truncates, bytes/timer stay whole",
  /#status \{[^}]*text-overflow: ellipsis/.test(css) &&
  /#bytes, #timer \{ flex: 0 0 auto; white-space: nowrap; \}/.test(css));
check("phone titlebar is one nowrap row",
  /@media \(max-width: 560px\) \{[\s\S]*#titlebar \{ flex-wrap: nowrap/.test(css));
check("phone touch targets at least 44px tall",
  /#toolbar > button \{[^}]*min-height: 44px/.test(css) &&
  /#toolbar \.ctl select \{[^}]*min-height: 44px/.test(css));
check("connstate shortens on narrow screens",
  js.includes('window.innerWidth <= 560') && js.includes('"k bps"'));

// modem synth path (dec 13 iphone: sound on, no noises — gains were
// 0.03-0.05, inaudible on a phone speaker; resume only handled
// "suspended", not ios "interrupted").
check("no audiocontext before first gesture", audioContexts.length === 0);
window.dispatchEvent(new window.Event("pointerdown"));
check("first gesture creates + resumes audiocontext",
  audioContexts.length === 1 && audioContexts[0].resumeCalls >= 1 &&
  audioContexts[0].state === "running");
const actx = audioContexts[0];
const master = actx.gains[0];
check("master gain is phone-audible (0.9)", master.gain.value === 0.9);
actx.state = "interrupted";
const resumesBefore = actx.resumeCalls;
window.dispatchEvent(new window.Event("click"));
check("interrupted context resumes on next gesture",
  actx.resumeCalls > resumesBefore && actx.state === "running");
window.document.querySelector("#target").value = "example.com";
window.document.querySelector("#connectbar")
  .dispatchEvent(new window.Event("submit", { cancelable: true }));
check("submit schedules handshake tones", actx.oscillators.length >= 40 &&
  actx.oscillators.every((o) => o.started === 1));
const toneLevels = actx.gains.slice(1)
  .flatMap((g) => g.gain.events.filter((e) => e[0] === "exp").map((e) => e[1]));
check("tone gains clearly audible (max >= 0.13)",
  Math.max(...toneLevels) >= 0.13);
// handshake as a phased sequence (oz dec 13: static hiss tells
// nothing). assert the phases exist at their times/frequencies and
// that no constant hiss bed is held: noise comes only as bursts.
const freqAt = (f, t0, t1) => actx.oscillators.some((o) =>
  o.frequency.events.some((e) => e[0] === "set" && e[1] === f) &&
  o.startAt >= t0 && o.startAt <= t1);
check("dial tone 350+440 at 0s", freqAt(350, 0, 0.1) && freqAt(440, 0, 0.1));
check("dtmf digits 0.78-1.8s", freqAt(770, 0.7, 1.9) && freqAt(941, 0.7, 1.9));
check("ringback 440+480 ~1.95s", freqAt(480, 1.9, 2.1));
check("answer tone 2100 ~3.1s", freqAt(2100, 3.0, 3.2));
check("v.8 chirps ~4.2s", freqAt(1375, 4.1, 4.8) && freqAt(2002, 4.1, 4.8));
check("line probing steps ~4.85s", freqAt(3600, 5.2, 5.6));
check("training warble ~5.55s", freqAt(2250, 5.5, 6.5));
const lastTone = Math.max(...actx.oscillators.map((o) => o.startAt));
check("handshake ends ~7.9s then quiet", lastTone > 7.4 && lastTone < 8.2);
check("noise only as scheduled bursts, no hiss bed",
  actx.bufferSources.length >= 3 &&
  actx.bufferSources.every((b) => b.started === 1 && b.startAt >= 6.4) &&
  actx.filters.every((f) => f.type === "bandpass"));
check("status narrates handshake phases",
  ["dial tone", "ringing", "answer tone", "negotiating", "training"]
    .every((t) => js.includes(t)));
window.document.querySelector("#mute").click();
check("mute ramps master to 0 and persists",
  master.gain.events.some((e) => e[0] === "lin" && e[1] === 0) &&
  window.localStorage.getItem("aohell-muted") === "1" &&
  window.document.querySelector("#mute").textContent === "sound: off");
const oscBefore = actx.oscillators.length;
window.document.querySelector("#connectbar")
  .dispatchEvent(new window.Event("submit", { cancelable: true }));
check("muted submit schedules no tones", actx.oscillators.length === oscBefore);
window.document.querySelector("#mute").click();
check("unmute ramps master back to 0.9",
  master.gain.value === 0.9 &&
  window.localStorage.getItem("aohell-muted") === "0");
process.exit(failures ? 1 : 0);
