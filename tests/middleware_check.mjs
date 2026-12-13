// middleware logic check: stub the switch-mode fetch, assert rewrites,
// headers, and cookie combining. run: node tests/middleware_check.mjs
let switchMode = "preview";
globalThis.fetch = async () => ({
  ok: true,
  json: async () => ({ mode: switchMode }),
});
const { default: middleware } = await import("../middleware.js");
let failures = 0;
const check = (name, ok) => {
  console.log((ok ? "ok" : "FAIL") + " " + name);
  if (!ok) failures++;
};
const req = (url, headers = {}) => new Request(url, { headers });

// switch=preview: direct preview origin, canonical-preview marker,
// badge cookie, served-from headers
let resp = await middleware(req("https://aohell.casuconsulto.click/_aohell/connect"));
check("preview rewrites direct to preview origin",
  resp.headers.get("x-middleware-rewrite") ===
    "https://aohell.preview.casuconsulto.click/_aohell/connect");
check("preview sets x-canonical-preview request header",
  resp.headers.get("x-middleware-request-x-canonical-preview") === "1");
check("preview lists override header for vercel",
  resp.headers.get("x-middleware-override-headers") ===
    "x-canonical-preview");
check("preview x-served-from", resp.headers.get("x-served-from") === "preview");
check("preview badge cookie",
  (resp.headers.get("set-cookie") || "").includes("aohell-env-mode=preview"));

// ?env=prod override: prod origin, both cookies present, no marker
resp = await middleware(req("https://aohell.casuconsulto.click/?env=prod"));
check("env=prod rewrites to prod origin",
  resp.headers.get("x-middleware-rewrite") ===
    "https://aohell-prod.preview.casuconsulto.click/?env=prod");
const cookies = resp.headers.getSetCookie
  ? resp.headers.getSetCookie().join("\n")
  : (resp.headers.get("set-cookie") || "");
check("override cookie kept", cookies.includes("casu-env-aohell=prod"));
check("badge cookie prod alongside override",
  cookies.includes("aohell-env-mode=prod"));
check("prod has no canonical-preview marker",
  resp.headers.get("x-middleware-request-x-canonical-preview") === null);

// cookie beats switch; switch prod is prod; fetch failure fails open
resp = await middleware(req("https://aohell.casuconsulto.click/",
  { cookie: "casu-env-aohell=prod" }));
check("cookie beats preview switch",
  resp.headers.get("x-served-from") === "prod" &&
  resp.headers.get("x-env-source") === "cookie");
switchMode = "prod";
resp = await middleware(req("https://aohell.casuconsulto.click/f/x/1999/"));
check("switch prod rewrites prod origin",
  resp.headers.get("x-middleware-rewrite") ===
    "https://aohell-prod.preview.casuconsulto.click/f/x/1999/");
globalThis.fetch = async () => { throw new Error("down"); };
resp = await middleware(req("https://aohell.casuconsulto.click/"));
check("mode fetch failure fails open to prod",
  resp.headers.get("x-served-from") === "prod");
// dev/development alias preview, cookie stores canonical preview
switchMode = "prod";
globalThis.fetch = async () => ({
  ok: true,
  json: async () => ({ mode: switchMode }),
});
for (const spelling of ["dev", "development"]) {
  resp = await middleware(
    req("https://aohell.casuconsulto.click/?env=" + spelling));
  const cs = resp.headers.getSetCookie
    ? resp.headers.getSetCookie().join("\n")
    : (resp.headers.get("set-cookie") || "");
  check("env=" + spelling + " aliases preview",
    resp.headers.get("x-served-from") === "preview" &&
    cs.includes("casu-env-aohell=preview"));
}
process.exit(failures ? 1 : 0);
