// aohell canonical front: vercel middleware asking the ssr/budget
// layer for the prod/preview mode per request (oz dec 13 2026,
// middleware pattern for all new projects; contract in deploy-budget
// docs/toggle.md).
//
// prod mode: rewrite to the production service origin on cloudzy.
// preview mode: rewrite directly to the preview service origin.
// NOT via the ssr router: that detour is GET/HEAD-only, buffers the
// whole body, and times out at 4s, which kills POST /_aohell/connect
// ("no carrier") and streamed generation for a service-shaped
// project. direct origin rewrite preserves method, body, streaming.
// badge: shell reads the aohell-env-mode cookie set here and shows
// its own preview badge. noindex: x-canonical-preview tells the
// preview service this is canonical traffic, skip X-Robots-Tag.
// visitor override: ?env=preview|prod|clear (dev and
// development alias preview, oz dec 13 2026; cookie always
// stores canonical preview), cookie casu-env-aohell,
// precedence query > cookie > switch. fail-open: any error -> prod.

const SLUG = "aohell";
const MODE_URL =
  "https://api.casuconsulto.click/budget/switch/" + SLUG + "/mode";
const PROD_ORIGIN = "https://aohell-prod.preview.casuconsulto.click";
const PREVIEW_ORIGIN = "https://aohell.preview.casuconsulto.click";

export default async function middleware(request) {
  const url = new URL(request.url);
  const rawEnv = url.searchParams.get("env");
  const env = rawEnv === "dev" || rawEnv === "development"
    ? "preview" : rawEnv;
  const cookieName = "casu-env-" + SLUG;
  let mode = null;
  let source = "switch";
  let setCookie = null;

  if (env === "preview" || env === "prod") {
    mode = env;
    source = "query";
    setCookie =
      cookieName + "=" + env + "; Max-Age=2592000; Path=/; SameSite=Lax";
  } else if (env === "clear") {
    setCookie = cookieName + "=; Max-Age=0; Path=/; SameSite=Lax";
  } else {
    const cookie = (request.headers.get("cookie") || "")
      .split(";")
      .map((part) => part.trim())
      .find((part) => part.startsWith(cookieName + "="));
    const value = cookie ? cookie.slice(cookieName.length + 1) : null;
    if (value === "preview" || value === "prod") {
      mode = value;
      source = "cookie";
    }
  }

  if (!mode) {
    try {
      const resp = await fetch(MODE_URL, { cache: "no-store" });
      if (resp.ok) mode = (await resp.json()).mode;
    } catch (err) {
      mode = null; // fail open to prod
    }
  }
  if (mode !== "preview") mode = "prod";

  const target =
    (mode === "preview" ? PREVIEW_ORIGIN : PROD_ORIGIN) +
    url.pathname + url.search;
  const headers = new Headers({
    "x-middleware-rewrite": target,
    "x-served-from": mode,
    "x-env-source": source,
  });
  if (mode === "preview") {
    headers.set("x-middleware-request-x-canonical-preview", "1");
    headers.set("x-middleware-override-headers", "x-canonical-preview");
  }
  if (setCookie) headers.append("set-cookie", setCookie);
  headers.append(
    "set-cookie",
    "aohell-env-mode=" + mode + "; Path=/; SameSite=Lax");
  return new Response(null, { headers });
}

export const config = {
  // .deploy-token is the vercel shell's own token file (static wins);
  // everything else, including /_aohell/* and /f/*, toggles.
  matcher: ["/((?!\\.deploy-token$).*)"],
};
