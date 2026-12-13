# aohell architecture — slice 0+1

## shape

```
aohell.casuconsulto.click (vercel, middleware.js)
  middleware asks api.casuconsulto.click/budget/switch/aohell/mode
  prod mode    -> rewrite to aohell-prod.preview.casuconsulto.click
                  (cloudzy service :8078, /srv/projects/aohell)
  preview mode -> rewrite directly to aohell.preview.casuconsulto.click
                  (cloudzy service :8079, /srv/projects/aohell-preview)
```

preview rewrites direct to the origin, not via the ssr router: the
router detour is GET/HEAD-only, buffers the whole body, and times out
at 4s, which killed POST `/_aohell/connect` (the shell's "no carrier")
and streamed generation. direct rewrite preserves method, body, and
streaming. the preview badge is the shell's own, shown when the
middleware-set `aohell-env-mode=preview` cookie is present; canonical
preview traffic carries `x-canonical-preview` so the preview service
skips its `X-Robots-Tag: noindex` (direct preview-host visits keep
noindex).

the middleware pattern is the standing shape for new projects (oz,
2026-12-13): one switch, one flip command
(`deploy-budget/driver/switch.py flip aohell preview|prod --reason ...`),
one ledger. visitor override `?env=preview|prod|clear` + cookie
`casu-env-aohell`, `x-served-from` / `x-env-source` headers, fail-open to
prod. contract: deploy-budget `docs/toggle.md`.

prod and preview are separate service instances with separate sqlite
canon, so preview dreams never pollute production canon and vice versa.
both are memory-capped (160m) on the 1gb cloudzy box.

## service

python stdlib only. threaded http server, sqlite (wal) artifact store.

- `aohell/eras.py` — declarative era registry (1997/1999/2003 live,
  rest of the ladder locked), leak decision (adjacent only, ~85% older
  into newer, ~15% reverse, probability rises with depth).
- `aohell/urls.py` — artifact identity: fork + era + normalized
  path/query. internal params (`_a` anchor hint) are context, not identity.
- `aohell/seed.py` — ssrf-guarded seed fetch, cleaned source, seed link
  rewriting, generated-html sanitizer (no credential fields, ever).
- `aohell/generate.py` — context assembly (parent cleaned source,
  ancestor path + anchors, seed excerpt, era spec, anchor contract),
  groq streaming client, deterministic fake model for tests,
  validation/repair for js/json/svg.
- `aohell/service.py` — routes, streaming with on-the-fly link rewriting,
  baud throttling per fork, in-flight dedupe, cost/abuse caps, csp.
- `aohell/static/` — the shell (real) and bridge (real). the web inside
  the iframe is hallucinated and sandboxed (`allow-scripts allow-forms`,
  opaque origin).

html/css/txt/xml stream live from the model, first byte before generation
completes. js/json/svg generate-validate-repair first, then stream out:
a syntax error is dead in a boring way. canon bytes equal served bytes
(bridge injection is deterministic on serve).

completion integrity (dec 13, 2026): under groq load a stream could cut
mid-page (429/503 mid-stream, dropped connection, `finish_reason=length`
on dense prompt-v2 pages) and the truncation canonized permanently.
now a generation is complete only if the groq terminal `[DONE]` arrives
with a non-length finish reason *and* the artifact carries its
structural terminator (`</html>`, balanced css braces, closing xml/svg
root; plain text relies on the stream signals alone). on incomplete,
the leader keeps the partial it already saw, deterministically
repair-closed so it renders, and generation retries once — buffered,
1.5x token budget, "previous attempt was cut off" note, 3s backoff
unless it was a length truncation. only a complete retry canonizes;
followers and revisits get that canon, byte-identical thereafter. if
the retry also fails, nothing canonizes and the next visit regenerates
(followers get the in-fiction 503). buffered types that stay
invalid/incomplete after repairs raise instead of canonizing their
best effort. a client disconnect mid-serve no longer truncates canon
either: the model stream drains to completion before canonizing.
pre-fix truncated artifacts already in preview canon (10 found dec 13:
7 html, 2 css, 1 xml; prod clean) stay — canon is canon, no migration.

## prompt v2 + era spec version (dec 13, 2026)

oz's critique: generated pages came out clean white modern minimal
with a table, every page converging on guestbook+forum+zones, and the
modem was a static hiss that "doesn't tell anything."

prompt v2: era registry entries now carry concrete `visual`
(palette/layout/density), `typography` (period fonts + casing),
`furniture` (era-plausible, chosen per site — vary it, guestbook only
where plausible), and `anti` (explicit anti-modern list) fields, fed
verbatim into the prompt. specificity is mandatory (named people,
era dates, prices, counts, one or two oddly specific details);
period casing inside the fiction (the blanket lowercase-headings
instruction is gone; shell/site copy stays lowercase); styling inline
in the document so first paint is in-fiction; dense multi-screen
pages (html token cap 1800 -> 2600, baud paces delivery).

`ERA_SPEC_VERSION` bumped 1 -> 2. canon keying is unchanged
(fork + era + normalized path/query); the version is stored per
artifact as provenance. existing canon is untouched and revisits
byte-identical — a fork can hold v1 and v2 pages side by side, which
is fine: canon is history, not a stylesheet. a/b samples (old vs new
prompt, same targets, preview forks) live in `samples/prompt-v2/`.

modem: the hiss bed is gone. connect plays a recreated v.34/v.90
handshake sequence (~7.9s): dial tone, dtmf 555-0147, ringback,
2100hz answer tone with phase reversals, v.8 chirps, line probing
steps, training warble, scrambled-data bursts with filter sweeps,
settle, silence. status line narrates phases. during loads the
bridge reports dom growth and the shell fires short data bursts when
bytes move; long generations get an occasional retrain warble; idle
is silence.

## model route

groq streaming chat completions, `openai/gpt-oss-20b` by default
(`AOHELL_MODEL` overrides), key from `GROQ_API_KEY` in the service
environment file only — never in git, never printed. `AOHELL_FAKE_MODEL=1`
selects the deterministic fake for tests/offline. `AOHELL_GENERATION=off`
is the kill switch.

## caps

per-ip generations/hour (`AOHELL_GEN_PER_IP_HOUR`, 120), global per day
(`AOHELL_GEN_PER_DAY`, 2000), artifacts per fork
(`AOHELL_ARTIFACTS_PER_FORK`, 500). every click is an llm call; caps are
the difference between a toy and a billing incident.

## known seams for later slices

binary-via-generator (image extensions currently generate svg),
gamification tables (`wallet`, `unlocks` exist, unused), full era ladder,
prefetch, service workers, raw-vs-cleaned context experiment (cleaned is
the default; both forms stored).
