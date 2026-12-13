// aohell canonical front: vercel middleware asking the ssr/budget
// layer for the prod/preview mode per request (oz dec 13 2026,
// middleware pattern for all new projects; contract in deploy-budget
// docs/toggle.md).
//
// prod mode: rewrite to the production service origin on cloudzy.
// preview mode: detour to the ssr router, which fetches the preview
// origin, injects the badge, strips noindex, fails open to prod.
// visitor override: ?env=preview|prod|clear, cookie casu-env-aohell,
// precedence query > cookie > switch. fail-open: any error -> prod.

const SLUG = "aohell";
const MODE_URL =
  "https://api.casuconsulto.click/budget/switch/" + SLUG + "/mode";
const ROUTER = "https://api.casuconsulto.click/ssr/" + SLUG;
const PROD_ORIGIN = "https://aohell-prod.preview.casuconsulto.click";

export default async function middleware(request) {
  const url = new URL(request.url);
  const env = url.searchParams.get("env");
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
    (mode === "preview" ? ROUTER : PROD_ORIGIN) + url.pathname + url.search;
  const headers = {
    "x-middleware-rewrite": target,
    "x-served-from": mode,
    "x-env-source": source,
  };
  if (setCookie) headers["set-cookie"] = setCookie;
  return new Response(null, { headers });
}

export const config = {
  // .deploy-token is the vercel shell's own token file (static wins);
  // everything else, including /_aohell/* and /f/*, toggles.
  matcher: ["/((?!\\.deploy-token$).*)"],
};
