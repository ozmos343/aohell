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
try {
  window.eval(js);
  check("shell.js executes under jsdom", true);
} catch (e) {
  check("shell.js executes under jsdom: " + e.message, false);
}
check("mute persisted label", window.document.querySelector("#mute").textContent.includes("sound:"));
check("preview badge shown when aohell-env-mode=preview",
  !window.document.querySelector("#envbadge").hidden &&
  window.document.querySelector("#envbadge").textContent === "preview");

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
process.exit(failures ? 1 : 0);
