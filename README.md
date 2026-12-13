# aohell

a dial-up browser for a web that does not exist. hallucination as a service.

give it a url. the first page is real. every request after that — pages,
scripts, stylesheets, api responses, sitemaps, favicons, midi files,
whatever gets asked for — is invented by an llm, stored as an artifact at
that path, and served identically forever after. the site grows by being
browsed. nobody writes it, it accretes.

multiple eras, from 1994 grey-background documents to futures that have not
happened, with older eras mostly leaking into newer ones and the future only
rarely splintering through. modem handshake included. slow is the texture.

rng's older brother. inspired by Hypnospace Outlaw.

status: spec v0, no implementation yet. see [SPEC.md](SPEC.md).

## slice 0+1 (built)

seed fetch with ssrf guard, catch-all llm generation (html/js/css/json/
xml/txt/svg) streamed progressively and canonized per fork+era+path,
1997/1999/2003 eras with asymmetric leaks, dial-up shell with synthesized
modem sound, middleware prod/preview toggle on the canonical subdomain.
see [docs/architecture.md](docs/architecture.md). tests:
`python3 -m unittest discover -s tests` and `node tests/shell_check.mjs`.
