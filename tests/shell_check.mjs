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
process.exit(failures ? 1 : 0);
