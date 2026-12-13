"""aohell http service: shell, connect api, catch-all generation.

stdlib only, threaded, sqlite canon. html/css/txt/xml stream live from
the model with link rewriting on the fly; js/json/svg are generated,
validated, repaired, then streamed out (a syntax error is dead in a
boring way). baud throttles the stream per fork. in-flight dedupe means
ten simultaneous asks for one artifact make one llm call.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import random
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

from . import eras, generate, seed as seedmod, urls
from .store import Artifact, Store, prompt_hash

STATIC = Path(__file__).parent / "static"
BUFFERED_TYPES = {"text/javascript", "application/json", "image/svg+xml"}
BRIDGE_TAG = '<script src="/_aohell/bridge.js"></script>'


class Caps:
    """cost/abuse caps: per-ip generations/hour, global per day."""

    def __init__(self):
        self.lock = threading.Lock()
        self.by_ip: dict[str, list[float]] = {}
        self.day_count = 0
        self.day_stamp = time.strftime("%Y-%m-%d")
        self.per_ip_hour = int(os.environ.get("AOHELL_GEN_PER_IP_HOUR", "120"))
        self.per_day = int(os.environ.get("AOHELL_GEN_PER_DAY", "2000"))
        self.per_fork = int(os.environ.get("AOHELL_ARTIFACTS_PER_FORK", "500"))

    def allow(self, ip: str) -> bool:
        now = time.time()
        with self.lock:
            today = time.strftime("%Y-%m-%d")
            if today != self.day_stamp:
                self.day_stamp, self.day_count = today, 0
            if self.day_count >= self.per_day:
                return False
            hits = [t for t in self.by_ip.get(ip, []) if now - t < 3600]
            if len(hits) >= self.per_ip_hour:
                self.by_ip[ip] = hits
                return False
            hits.append(now)
            self.by_ip[ip] = hits
            self.day_count += 1
            return True


class App:
    """application state shared across handler threads."""

    def __init__(self, db_path: str, model=None):
        self.store = Store(db_path)
        self.model = model  # lazy from env when None
        self.caps = Caps()
        self.inflight: dict[str, list] = {}  # key -> [event, result_key]
        self.inflight_lock = threading.Lock()
        # asset stampede vs provider rate limits: two dreams at a time
        self.gen_semaphore = threading.Semaphore(2)
        self.env_name = os.environ.get("AOHELL_ENV", "preview")
        self.generation_off = os.environ.get("AOHELL_GENERATION") == "off"

    def get_model(self):
        if self.model is None:
            self.model = generate.model_from_env()
        return self.model


def csp_header(host: str) -> str:
    origin = f"https://{host} http://{host}"
    return (f"default-src 'self' {origin} data: blob:; "
            f"script-src 'self' {origin} 'unsafe-inline'; "
            f"style-src 'self' {origin} 'unsafe-inline'; "
            f"img-src 'self' {origin} data:; "
            f"connect-src 'self' {origin}; "
            f"font-src 'self' {origin} data:; "
            f"form-action 'self' {origin}; "
            "frame-ancestors 'self'; base-uri 'self'; object-src 'none'")


_LINK_RE = re.compile(
    r'((?:href|src|action)\s*=\s*["\'])(https?://([^/"\']+)(/[^"\']*)?|/[^"\']*)',
    re.I)


def rewrite_links(text: str, fork: str, era: str) -> str:
    """pull generated links into the fork; external becomes /_ext/."""
    prefix = f"/f/{fork}/{era}"

    def sub(m: re.Match) -> str:
        head, url, host, path = m.group(1), m.group(2), m.group(3), m.group(4)
        if url.startswith(prefix + "/") or url.startswith("/_aohell/"):
            return m.group(0)
        if host:
            return f"{head}{prefix}/_ext/{host}{path or '/'}"
        return f"{head}{prefix}{url}"

    return _LINK_RE.sub(sub, text)


class LinkStream:
    """streaming link rewriter with a holdback tail for split tags."""

    HOLDBACK = 160

    def __init__(self, fork: str, era: str):
        self.fork, self.era = fork, era
        self.pending = ""

    def feed(self, chunk: str) -> str:
        self.pending += chunk
        if len(self.pending) <= self.HOLDBACK:
            return ""
        cut = len(self.pending) - self.HOLDBACK
        # do not cut inside a tag if we can help it
        lt = self.pending.rfind("<", 0, cut)
        gt = self.pending.rfind(">", 0, cut)
        if lt > gt:
            cut = lt
        out, self.pending = self.pending[:cut], self.pending[cut:]
        return rewrite_links(out, self.fork, self.era)

    def flush(self) -> str:
        out = rewrite_links(self.pending, self.fork, self.era)
        self.pending = ""
        return out


def inject_bridge(html: str) -> str:
    """deterministic bridge injection on serve (canon bytes stay raw)."""
    m = re.search(r"<head[^>]*>", html, re.I)
    if m:
        return html[:m.end()] + BRIDGE_TAG + html[m.end():]
    return BRIDGE_TAG + html


class Handler(BaseHTTPRequestHandler):
    server_version = "aohell/0.1"
    protocol_version = "HTTP/1.1"

    # -- plumbing ------------------------------------------------------
    @property
    def app(self) -> App:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # quiet; journal gets errors only
        pass

    def _send(self, status: int, body: bytes, content_type: str,
              extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj: dict) -> None:
        self._send(status, json.dumps(obj).encode(), "application/json",
                   {"Cache-Control": "no-store"})

    def _artifact_headers(self, era: str, canon: str) -> dict:
        host = self.headers.get("Host", "localhost")
        headers = {
            "Content-Security-Policy": csp_header(host),
            "X-Aohell-Era": era,
            "X-Aohell-Canon": canon,
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "no-store",
        }
        # canonical serving preview (middleware sets x-canonical-preview)
        # must not carry noindex; direct preview-host visits keep it
        if (self.app.env_name != "prod"
                and self.headers.get("x-canonical-preview") != "1"):
            headers["X-Robots-Tag"] = "noindex"
        return headers

    # -- routing -------------------------------------------------------
    def do_GET(self):
        self._route()

    def do_HEAD(self):
        self._route()

    def do_POST(self):
        self._route()

    def _route(self):
        parsed = urlparse(self.path)
        path, query = parsed.path, parsed.query
        try:
            if path == "/" and self.command in ("GET", "HEAD"):
                return self._static("index.html", "text/html; charset=utf-8")
            if path.startswith("/_aohell/"):
                return self._aohell(path, query)
            if path == "/health":
                return self._json(200, {"ok": True, "env": self.app.env_name,
                                        "service": "aohell"})
            if path == "/.deploy-token":
                return self._deploy_token()
            fork_url = urls.parse_fork_url(path)
            if fork_url:
                fork, era, site_path = fork_url
                return self._artifact(fork, era, site_path, query)
            # root-absolute asset/api request from inside a fork page:
            # the referer names the fork, the path is the artifact
            ref = urls.parse_fork_url(urlparse(
                self.headers.get("Referer", "")).path)
            if ref:
                fork, era, _ = ref
                return self._artifact(fork, era, path, query)
            if path == "/favicon.ico":
                return self._static("favicon.svg", "image/svg+xml")
            return self._send(404, b"aohell: no such channel\n",
                              "text/plain; charset=utf-8")
        except BrokenPipeError:
            pass
        except Exception as e:  # in-fiction, never a stack trace
            try:
                self._send(503, ("this page is temporarily unavailable, "
                                 "please try your request again later\n"
                                 ).encode(),
                           "text/plain; charset=utf-8")
            except Exception:
                pass
            print(f"aohell error: {type(e).__name__}: {e}", flush=True)

    def _static(self, name: str, content_type: str):
        file = STATIC / name
        if not file.is_file():
            return self._send(404, b"not found\n", "text/plain")
        self._send(200, file.read_bytes(), content_type,
                   {"Cache-Control": "no-cache"})

    def _deploy_token(self):
        token_file = Path(os.environ.get(
            "AOHELL_TOKEN_FILE",
            str(Path.cwd() / ".deploy-token")))
        if token_file.is_file():
            return self._send(200, token_file.read_bytes(),
                              "text/plain; charset=utf-8",
                              {"Cache-Control": "no-store"})
        return self._send(404, b"no token\n", "text/plain")

    def _aohell(self, path: str, query: str):
        name = path[len("/_aohell/"):]
        if name == "connect" and self.command == "POST":
            return self._connect()
        if name == "baud" and self.command == "POST":
            body = self._read_json()
            fork, baud = body.get("fork", ""), int(body.get("baud", 56000))
            if self.app.store.get_fork(fork):
                self.app.store.set_baud(fork, baud)
            return self._json(200, {"ok": True})
        if name in ("shell.css", "shell.js", "bridge.js"):
            ctype = "text/css" if name.endswith(".css") else "text/javascript"
            return self._static(name, ctype)
        if name == "og-image.png":
            return self._static(name, "image/png")
        if name == "eras":
            return self._json(200, {"eras": [
                {"id": e.id, "label": e.label, "unlocked": e.unlocked}
                for e in eras.ERAS]})
        return self._send(404, b"aohell: no such channel\n", "text/plain")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(min(length, 65536)) if length else b"{}"
        try:
            return json.loads(raw or b"{}")
        except Exception:
            return {}

    # -- connect -------------------------------------------------------
    def _connect(self):
        body = self._read_json()
        target = str(body.get("target", "")).strip()[:500]
        era = str(body.get("era", eras.HOME_ERA))
        if not eras.is_unlocked(era):
            era = eras.HOME_ERA
        if not target:
            return self._json(400, {"error": "enter a url or a keyword."})
        is_url = ("." in target and " " not in target) or "://" in target
        store = self.app.store
        if not is_url:
            fork = store.create_fork(None, None, target, "", keyword=target)
            return self._json(200, {
                "fork": fork, "era": era, "keyword": target,
                "url": urls.fork_url(fork, era, "/")})
        try:
            final_url, html = seedmod.fetch_seed(target)
        except seedmod.SeedError as e:
            return self._json(502, {"error": str(e)})
        host = urlparse(final_url).hostname or ""
        title = seedmod.extract_title(html)
        cleaned = seedmod.clean_source(html)
        fork = store.create_fork(final_url, host, title, cleaned)
        seed_path = urls.normalize_path(urlparse(final_url).path or "/")
        rewritten = seedmod.rewrite_seed(
            html, final_url, f"/f/{fork}/{era}")
        key = urls.artifact_key(fork, era, seed_path)
        store.put_artifact(Artifact(
            key=key, fork=fork, era=era, path=seed_path, query="",
            content_type="text/html", status=200,
            body=rewritten.encode(), cleaned=cleaned, title=title,
            parent_key=None, anchor="", depth=0, leak_from=None,
            model="seed", views=0), era_spec_version=eras.ERA_SPEC_VERSION)
        return self._json(200, {
            "fork": fork, "era": era, "title": title,
            "url": urls.fork_url(fork, era, seed_path)})

    # -- artifacts -----------------------------------------------------
    def _artifact(self, fork: str, era: str, site_path: str, query: str):
        store = self.app.store
        fork_row = store.get_fork(fork)
        if not fork_row:
            return self._send(404, b"aohell: that connection has expired\n",
                              "text/plain; charset=utf-8")
        if not eras.is_unlocked(era):
            era = eras.HOME_ERA
        anchor = ""
        post_fields = None
        if self.command == "POST":
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(length, 65536)) if length else b""
            post_fields = dict(parse_qsl(raw.decode("utf-8", "replace")))
            post_fields = {k: v[:500] for k, v in post_fields.items()
                           if "pass" not in k.lower()}
            store.add_submission(fork, era, urls.normalize_path(site_path),
                                 json.dumps(post_fields))
            digest = hashlib.sha256(raw).hexdigest()[:12]
            query = (query + "&" if query else "") + f"_post={digest}"
        else:
            anchor = dict(parse_qsl(query)).get("_a", "")[:200]

        path = urls.normalize_path(site_path)
        q = urls.normalize_query(query)
        key = urls.artifact_key(fork, era, path, q)
        art = store.get_artifact(key, count_view=True)
        if art:
            return self._serve_artifact(art, canon="hit")

        # in-flight dedupe: followers wait for the leader's canon
        with self.app.inflight_lock:
            slot = self.app.inflight.get(key)
            leader = slot is None
            if leader:
                slot = [threading.Event(), None]
                self.app.inflight[key] = slot
        if not leader:
            slot[0].wait(timeout=180)
            art = store.get_artifact(slot[1] or key, count_view=True)
            if art:
                if art.key != key:  # leader leaked to an adjacent era
                    return self._redirect(urls.fork_url(
                        art.fork, art.era, art.path, art.query))
                return self._serve_artifact(art, canon="joined")
            return self._send(503, b"this page is temporarily unavailable, "
                              b"please try your request again later\n",
                              "text/plain; charset=utf-8")
        try:
            with self.app.gen_semaphore:
                return self._generate(fork_row, fork, era, path, q, key,
                                      anchor, post_fields, slot)
        finally:
            with self.app.inflight_lock:
                self.app.inflight.pop(key, None)
            slot[0].set()

    def _serve_artifact(self, art: Artifact, canon: str):
        body = art.body
        if art.content_type == "text/html":
            body = inject_bridge(body.decode("utf-8", "replace")).encode()
        headers = self._artifact_headers(art.era, canon)
        if art.leak_from:
            headers["X-Aohell-Leak-From"] = art.leak_from
        self._send(art.status, body,
                   art.content_type + ("; charset=utf-8"
                                       if art.content_type.startswith("text/")
                                       else ""), headers)

    def _parent_context(self, fork: str, era: str):
        """parent artifact from the referer, else the seed artifact."""
        store = self.app.store
        ref = urls.parse_fork_url(urlparse(
            self.headers.get("Referer", "")).path)
        if ref and ref[0] == fork:
            key = urls.artifact_key(fork, ref[1], ref[2])
            art = store.get_artifact(key)
            if art:
                return art
        return None

    def _generate(self, fork_row: dict, fork: str, era: str, path: str,
                  query: str, key: str, anchor: str, post_fields,
                  slot: list | None = None):
        store = self.app.store
        if self.app.generation_off:
            return self._send(503, b"aohell is resting its modem. "
                              b"try again later.\n",
                              "text/plain; charset=utf-8")
        if store.fork_artifact_count(fork) >= self.app.caps.per_fork:
            return self._send(503, b"this connection has dreamed enough "
                              b"for now.\n", "text/plain; charset=utf-8")
        ip = self.client_address[0]
        if not self.app.caps.allow(ip):
            return self._send(429, b"all circuits are busy. "
                              b"please try your call again later.\n",
                              "text/plain; charset=utf-8")

        content_type = urls.content_type_for(
            path, self.headers.get("Accept", ""))
        parent = self._parent_context(fork, era)
        depth = (parent.depth + 1) if parent else 1

        # era leak: html pages only, adjacent, asymmetric direction.
        # deterministic per artifact so retries agree with themselves.
        leak_from = None
        gen_era = era
        if content_type == "text/html" and post_fields is None:
            rng = random.Random(key)
            leaked = eras.decide_leak(era, depth, rng)
            if leaked:
                leak_key = urls.artifact_key(fork, leaked, path, query)
                if store.get_artifact(leak_key):
                    return self._redirect(
                        urls.fork_url(fork, leaked, path, query))
                gen_era, leak_from = leaked, era
                key = leak_key
                if slot is not None:
                    slot[1] = key

        ancestors = []
        if parent:
            chain = store.ancestors(parent.key)
            ancestors = [(a.title, a.anchor, a.path)
                         for a in reversed(chain)]
        submissions = store.recent_submissions(fork, path) \
            if post_fields is not None else None
        system, user = generate.build_prompt(
            era_id=gen_era, path=path, query=query,
            content_type=content_type, anchor=anchor,
            parent_cleaned=parent.cleaned if parent else "",
            parent_title=parent.title if parent else "",
            ancestors=ancestors,
            seed_title=fork_row.get("seed_title") or "",
            seed_excerpt=fork_row.get("seed_excerpt") or "",
            seed_host=fork_row.get("seed_host"),
            keyword=fork_row.get("keyword"), depth=depth,
            post_fields=post_fields, submissions=submissions)
        model = self.app.get_model()
        baud = int(fork_row.get("baud") or 56000)
        repairs = 0

        if content_type in BUFFERED_TYPES:
            text, repairs = generate.generate_buffered(
                model, system, user, content_type)
            body = text.encode()
            self._canonize(key, fork, gen_era, path, query, content_type,
                           body, parent, anchor, depth, leak_from,
                           model, system + user, repairs)
            return self._stream_out(body, content_type, gen_era,
                                    "leak" if leak_from else "miss", baud)

        # streaming types: first byte before generation completes.
        # peek the first non-empty chunk before committing to a 200,
        # so an empty hallucination never canonizes.
        chunk_iter = model.stream(
            system, user, generate.MAX_TOKENS.get(content_type, 1200))
        first_chunks: list[str] = []
        for chunk in chunk_iter:
            first_chunks.append(chunk)
            if chunk.strip():
                break
        if not "".join(first_chunks).strip():
            raise generate.GenerationError("model returned empty output")

        headers = self._artifact_headers(
            gen_era, "leak" if leak_from else "miss")
        if leak_from:
            headers["X-Aohell-Leak-From"] = leak_from
        self.send_response(200)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Transfer-Encoding", "chunked")
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()

        linker = LinkStream(fork, gen_era)
        collected: list[str] = []
        # buffer only until the head tag lands so bridge injection is
        # deterministic: first serve and canon revisit are byte-identical
        head_buffer = ""
        bridge_done = content_type != "text/html"
        sent = 0
        started = time.time()
        stream_error = None
        client_gone = False

        def emit(out: str):
            nonlocal sent, client_gone
            if not out or client_gone:
                return
            try:
                sent += self._write_chunk(out.encode(), baud,
                                          sent, started)
            except (BrokenPipeError, ConnectionResetError):
                # client left mid-serve: keep draining the model
                # stream so a complete generation can still canonize
                client_gone = True

        try:
            for chunk in itertools.chain(first_chunks, chunk_iter):
                collected.append(chunk)
                out = seedmod.sanitize_generated(linker.feed(chunk))
                if not bridge_done:
                    head_buffer += out
                    if re.search(r"<head[^>]*>", head_buffer, re.I) \
                            or len(head_buffer) > 4096:
                        out = inject_bridge(head_buffer)
                        head_buffer = ""
                        bridge_done = True
                    else:
                        continue
                emit(out)
        except generate.GenerationError as e:
            # mid-stream cut (429/503, dropped connection, length
            # truncation): what streamed is served, never canonized
            stream_error = str(e)
        tail = seedmod.sanitize_generated(linker.flush())
        if not bridge_done:
            tail = inject_bridge(head_buffer + tail)
        emit(tail)

        text = "".join(collected)
        if content_type == "text/html":
            text = seedmod.sanitize_generated(text)
        reason = stream_error or generate.incomplete_reason(
            content_type, text)
        if reason:
            # completion integrity: retry generation once, buffered,
            # and canonize only a complete retry. the leader already
            # saw the partial stream (repair-closed below so it
            # renders); followers and revisits get the complete
            # canon. if the retry also fails, nothing canonizes and
            # the next visit regenerates from scratch.
            print(f"aohell incomplete generation {path}: {reason}; "
                  "retrying once", flush=True)
            if "length" not in reason:
                time.sleep(3)  # rate-limit manners before redialing
            retry_user = user + (
                "\n\nyour previous attempt was cut off before it "
                f"finished ({reason}). generate the complete resource "
                "again, slightly more concise, and make sure it ends "
                "with its proper closing structure.")
            try:
                retry_text = "".join(model.stream(
                    system, retry_user,
                    int(generate.MAX_TOKENS.get(content_type, 1200)
                        * 1.5)))
                if content_type == "text/html":
                    retry_text = seedmod.sanitize_generated(retry_text)
                retry_reason = generate.incomplete_reason(
                    content_type, retry_text)
            except generate.GenerationError as e:
                retry_text, retry_reason = "", str(e)
            # close the served partial deterministically
            served = generate.repair_close(content_type, text)
            if served != text:
                emit(rewrite_links(served[len(text):], fork, gen_era))
            if not client_gone:
                try:
                    self.wfile.write(b"0\r\n\r\n")
                except (BrokenPipeError, ConnectionResetError):
                    pass
            if retry_reason:
                print(f"aohell retry also incomplete {path}: "
                      f"{retry_reason}; not canonizing", flush=True)
                return
            text, repairs = retry_text, repairs + 1
        elif not client_gone:
            try:
                self.wfile.write(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
        # canon bytes are the link-rewritten form, minus bridge injection,
        # so a revisit serves byte-identical content
        canon = rewrite_links(text, fork, gen_era).encode()
        self._canonize(key, fork, gen_era, path, query, content_type,
                       canon, parent, anchor, depth, leak_from, model,
                       system + user, repairs)

    def _redirect(self, location: str):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("X-Aohell-Canon", "leak")
        self.end_headers()

    def _write_chunk(self, data: bytes, baud: int, sent: int,
                     started: float) -> int:
        """write one http chunk, throttled to the fork's baud rate."""
        if baud and baud < 1500000:
            budget = (time.time() - started) * (baud / 8)
            if sent + len(data) > budget:
                time.sleep(min((sent + len(data) - budget) / (baud / 8), 5))
        self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
        self.wfile.flush()
        return len(data)

    def _stream_out(self, body: bytes, content_type: str, era: str,
                    canon: str, baud: int):
        headers = self._artifact_headers(era, canon)
        self.send_response(200)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Transfer-Encoding", "chunked")
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        sent, started = 0, time.time()
        try:
            for i in range(0, len(body), 1024):
                sent += self._write_chunk(body[i:i + 1024], baud,
                                          sent, started)
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _canonize(self, key, fork, era, path, query, content_type, body,
                  parent, anchor, depth, leak_from, model, prompt,
                  repairs):
        text = body.decode("utf-8", "replace")
        cleaned = seedmod.clean_source(text) \
            if content_type == "text/html" else text[:12000]
        title = seedmod.extract_title(text) \
            if content_type == "text/html" else ""
        self.app.store.put_artifact(Artifact(
            key=key, fork=fork, era=era, path=path, query=query,
            content_type=content_type, status=200, body=body,
            cleaned=cleaned, title=title,
            parent_key=parent.key if parent else None,
            anchor=anchor, depth=depth, leak_from=leak_from,
            model=f"{model.name}:{model.model}", views=0),
            prompt_hash=prompt_hash(prompt), repairs=repairs,
            era_spec_version=eras.ERA_SPEC_VERSION)


def make_server(host: str, port: int, app: App) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), Handler)
    server.app = app  # type: ignore[attr-defined]
    server.daemon_threads = True
    return server


def main() -> None:
    """entry point: env-configured, localhost behind caddy."""
    port = int(os.environ.get("AOHELL_PORT", "8078"))
    db = os.environ.get("AOHELL_DB", "data/aohell.db")
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    app = App(db)
    server = make_server("127.0.0.1", port, app)
    print(f"aohell {app.env_name} listening on 127.0.0.1:{port}",
          flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
