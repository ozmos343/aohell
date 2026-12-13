"""aohell slice 0+1 tests: fake model, ephemeral http server, temp db.

run: python3 -m unittest discover -s tests -v
"""

import hashlib
import json
import os
import random
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["AOHELL_FAKE_MODEL"] = "1"

from aohell import eras, generate, seed as seedmod, urls  # noqa: E402
from aohell.generate import FakeModel  # noqa: E402
from aohell.service import App, make_server, rewrite_links  # noqa: E402


class TestUrls(unittest.TestCase):
    def test_normalize_path(self):
        self.assertEqual(urls.normalize_path("/a//b/../c/"), "/a/c")
        self.assertEqual(urls.normalize_path("/a/index.html"), "/a")
        self.assertEqual(urls.normalize_path("/"), "/")
        self.assertEqual(urls.normalize_path("relative"), "/relative")

    def test_normalize_query_sorts_and_strips_internal(self):
        self.assertEqual(urls.normalize_query("b=2&a=1&_a=click"), "a=1&b=2")
        self.assertEqual(urls.normalize_query("page=2"), "page=2")

    def test_artifact_identity_includes_era(self):
        a = urls.artifact_key("fork1", "1999", "/about/")
        b = urls.artifact_key("fork1", "1997", "/about")
        self.assertNotEqual(a, b)
        self.assertEqual(a, urls.artifact_key("fork1", "1999", "/about"))

    def test_content_types(self):
        self.assertEqual(urls.content_type_for("/x.js"), "text/javascript")
        self.assertEqual(urls.content_type_for("/api/cart", "application/json"),
                         "application/json")
        self.assertEqual(urls.content_type_for("/sitemap.xml"),
                         "application/xml")
        self.assertEqual(urls.content_type_for("/logo.png"), "image/svg+xml")


class TestEras(unittest.TestCase):
    def test_adjacent_only(self):
        self.assertEqual(eras.adjacent("1999"), ("1997", "2003"))
        self.assertEqual(eras.adjacent("1997"), (None, "1999"))

    def test_leak_direction_asymmetric(self):
        rng = random.Random(42)
        older = newer = 0
        for _ in range(4000):
            leaked = eras.decide_leak("1999", depth=10, rng=rng)
            if leaked == "1997":
                older += 1
            elif leaked == "2003":
                newer += 1
        self.assertGreater(older, newer * 3)  # ~85/15
        self.assertGreater(newer, 0)          # reverse happens, rarely

    def test_no_leak_at_seed_depth(self):
        rng = random.Random(1)
        self.assertIsNone(eras.decide_leak("1999", depth=0, rng=rng))


class TestSeedSafety(unittest.TestCase):
    def test_ssrf_refused(self):
        for bad in ("http://127.0.0.1/admin", "http://10.0.0.5/",
                    "http://169.254.169.254/latest/meta-data/",
                    "http://[::1]/", "ftp://example.com/",
                    "https://user:pass@example.com/"):
            with self.assertRaises(seedmod.SeedError, msg=bad):
                seedmod.validate_seed_url(bad)

    def test_rewrite_strips_danger_and_pulls_links_in(self):
        html = ('<html><head><script>alert(1)</script></head><body>'
                '<a href="/about">about</a>'
                '<a href="https://other.example/x">ext</a>'
                '<form action="https://evil.example/steal">'
                '<input type="password" name="pw">'
                '<input type="text" name="q"></form></body></html>')
        out = seedmod.rewrite_seed(html, "https://example.com/",
                                   "/f/fork1/1999")
        self.assertNotIn("alert(1)", out)
        self.assertNotIn("password", out)
        self.assertIn("/f/fork1/1999/about", out)
        self.assertIn("/f/fork1/1999/_ext/other.example/x", out)
        self.assertNotIn("https://evil.example", out)
        self.assertIn("/f/fork1/1999/_ext/evil.example/steal", out)

    def test_clean_source_removes_bulk_keeps_meaning(self):
        html = ('<html><head><title>t</title><meta name="x" content="y">'
                '<script src="/app.js">var secret=1;</script></head>'
                '<body class="home"><svg class="logo"><path d="M0 0"/></svg>'
                '<p>hello <a href="/zones">zones</a></p></body></html>')
        cleaned = seedmod.clean_source(html)
        self.assertIn('class="home"', cleaned)
        self.assertIn('<script src="/app.js"></script>', cleaned)
        self.assertNotIn("var secret", cleaned)
        self.assertIn("[svg]", cleaned)
        self.assertIn("hello", cleaned)

    def test_sanitize_generated(self):
        out = seedmod.sanitize_generated(
            '<input type="password"><form action="https://evil.example/x">')
        self.assertNotIn("password", out)
        self.assertNotIn("evil.example", out)


class TestGeneration(unittest.TestCase):
    def test_context_assembly(self):
        system, user = generate.build_prompt(
            era_id="1999", path="/about/team.html", query="",
            content_type="text/html", anchor="meet the team",
            parent_cleaned='<body class="home">acme corp, est 1998</body>',
            parent_title="acme home",
            ancestors=[("acme home", "", "/")],
            seed_title="acme", seed_excerpt="acme seed excerpt",
            seed_host="acme.example", keyword=None, depth=1)
        self.assertIn("meet the team", user)
        self.assertIn("acme corp, est 1998", user)
        self.assertIn("1999", system)
        self.assertIn("never include password", system)

    def test_prompt_v2_era_direction(self):
        # oz dec 13: pages came out clean white modern minimal with a
        # table; prompt v2 carries concrete visual/typographic era
        # direction, specificity demand, anti-modern list, and drops
        # the blanket lowercase-headings instruction.
        for era_id in ("1997", "1999", "2003"):
            system, user = generate.build_prompt(
                era_id=era_id, path="/zones/music.html", query="",
                content_type="text/html", anchor="music zone",
                parent_cleaned="", parent_title="",
                ancestors=[], seed_title="seed", seed_excerpt="",
                seed_host="example.com", keyword=None, depth=1)
            era = eras.get(era_id)
            self.assertIn(era.visual, system)
            self.assertIn(era.typography, system)
            self.assertIn(era.anti, system)
            self.assertIn(era.furniture, user)
            self.assertIn("specificity is mandatory", system)
            self.assertIn("oddly specific", system)
            self.assertNotIn("lowercase typography in titles", system)
            self.assertIn("period casing", system)
            self.assertIn("inline in the document itself", user)
            self.assertIn("bare white page", user)
            self.assertIn("vary the furniture", user)
        self.assertEqual(eras.ERA_SPEC_VERSION, 2)

    def test_validate_and_repair(self):
        class BrokenThenFixed(FakeModel):
            def __init__(self):
                self.calls = 0

            def stream(self, system, user, max_tokens):
                self.calls += 1
                if self.calls == 1:
                    yield "{not json"
                else:
                    yield '{"ok": true}'
        text, repairs = generate.generate_buffered(
            BrokenThenFixed(), "s", "u", "application/json")
        self.assertEqual(json.loads(text), {"ok": True})
        self.assertEqual(repairs, 1)

    def test_incomplete_reason_and_repair_close(self):
        self.assertIsNone(generate.incomplete_reason(
            "text/html", "<html><body>x</body></html>"))
        self.assertIn("cut mid-page", generate.incomplete_reason(
            "text/html", "<html><body><table><tr><td>half"))
        self.assertIn("cut mid-rule", generate.incomplete_reason(
            "text/css", "body{color:red} #footer{border-top"))
        self.assertIsNone(generate.incomplete_reason(
            "text/css", "body{color:red}\n"))
        self.assertIn("cut mid-document", generate.incomplete_reason(
            "application/xml", "<urlset><url><loc>/</loc>"))
        self.assertIsNone(generate.incomplete_reason(
            "text/plain", "no terminator needed"))
        closed = generate.repair_close(
            "text/html", "<html><body>half")
        self.assertTrue(closed.rstrip().endswith("</html>"))
        self.assertTrue(generate.repair_close(
            "text/css", "a{b:c").rstrip().endswith("}"))

    def test_buffered_still_invalid_never_canonizes(self):
        class AlwaysBad(FakeModel):
            def stream(self, system, user, max_tokens):
                yield "{not json, cut"
        with self.assertRaises(generate.GenerationError):
            generate.generate_buffered(
                AlwaysBad(), "s", "u", "application/json")

    def test_rewrite_links(self):
        out = rewrite_links(
            '<a href="/zones/">z</a><img src="https://cdn.example/i.png">'
            '<a href="/f/fork1/1999/already">a</a>', "fork1", "1999")
        self.assertIn("/f/fork1/1999/zones/", out)
        self.assertIn("/f/fork1/1999/_ext/cdn.example/i.png", out)
        self.assertIn("/f/fork1/1999/already", out)


class ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.app = App(os.path.join(cls.tmp, "test.db"), model=FakeModel())
        cls.server = make_server("127.0.0.1", 0, cls.app)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def req(self, path, method="GET", body=None, headers=None):
        data = None
        hdrs = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode() \
                if isinstance(body, dict) else body
            hdrs.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data,
            headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(request, timeout=15) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def connect_keyword(self, keyword="zones"):
        status, _, body = self.req("/_aohell/connect", "POST",
                                   {"target": keyword, "era": "1999"})
        self.assertEqual(status, 200)
        return json.loads(body)


class TestService(ServerCase):
    def test_shell_og_and_no_autocomplete_off(self):
        status, _, body = self.req("/")
        html = body.decode()
        self.assertEqual(status, 200)
        self.assertIn('property="og:image"', html)
        self.assertIn("1200", html)
        self.assertNotIn('autocomplete="off"', html)
        self.assertIn("<title>aohell", html)

    def test_noindex_direct_preview_but_not_canonical_preview(self):
        fork = self.connect_keyword("noindex-check")
        url = fork["url"]
        _, h_direct, _ = self.req(url)
        self.assertEqual(h_direct.get("X-Robots-Tag"), "noindex")
        _, h_canon, _ = self.req(url, headers={"x-canonical-preview": "1"})
        self.assertNotIn("X-Robots-Tag", h_canon)

    def test_shell_has_preview_badge(self):
        _, _, body = self.req("/")
        self.assertIn('id="envbadge"', body.decode())
        _, _, js = self.req("/_aohell/shell.js")
        self.assertIn("aohell-env-mode", js.decode())
        # oz dec 13 2026: badge fixed bottom-right, out of flow
        _, _, css = self.req("/_aohell/shell.css")
        css = css.decode()
        badge = css[css.find("#envbadge"):]
        badge = badge[:badge.find("}")]
        self.assertIn("position: fixed", badge)
        self.assertIn("right: max(10px, env(safe-area-inset-right))", badge)
        self.assertIn("bottom: max(10px, env(safe-area-inset-bottom))", badge)

    def test_keyword_fork_and_canon_revisit_identical(self):
        fork = self.connect_keyword()
        url = fork["url"]
        s1, h1, b1 = self.req(url)
        s2, h2, b2 = self.req(url)
        self.assertEqual((s1, s2), (200, 200))
        self.assertEqual(hashlib.sha256(b1).hexdigest(),
                         hashlib.sha256(b2).hexdigest())
        self.assertEqual(h2.get("X-Aohell-Canon"), "hit")
        self.assertIn("connect-src", h1.get("Content-Security-Policy", ""))
        self.assertIn("bridge.js", b1.decode())

    def test_generated_asset_types(self):
        fork = self.connect_keyword("assets")
        base = f"/f/{fork['fork']}/1999"
        for path, ctype in (("/js/cart.js", "text/javascript"),
                            ("/api/cart.json", "application/json"),
                            ("/style.css", "text/css"),
                            ("/sitemap.xml", "application/xml"),
                            ("/robots.txt", "text/plain"),
                            ("/logo.svg", "image/svg+xml")):
            status, headers, body = self.req(base + path)
            self.assertEqual(status, 200, path)
            self.assertIn(ctype, headers.get("Content-Type", ""), path)
            self.assertTrue(body.strip(), path)
        _, _, js = self.req(base + "/js/cart.js")
        self.assertIn(b"counter", js)
        _, _, raw = self.req(base + "/api/cart.json")
        json.loads(raw)

    def test_era_is_identity(self):
        fork = self.connect_keyword("eras")
        # assets never leak, so era identity is deterministic here;
        # html pages may leak to an adjacent era by design
        _, h99, _ = self.req(f"/f/{fork['fork']}/1999/style.css")
        _, h97, _ = self.req(f"/f/{fork['fork']}/1997/style.css")
        self.assertEqual(h99.get("X-Aohell-Era"), "1999")
        self.assertEqual(h97.get("X-Aohell-Era"), "1997")

    def test_root_absolute_asset_via_referer(self):
        fork = self.connect_keyword("referer")
        page = f"/f/{fork['fork']}/1999/"
        self.req(page)
        status, headers, _ = self.req(
            "/js/app.js", headers={"Referer": f"http://x{page}"})
        self.assertEqual(status, 200)
        self.assertIn("text/javascript", headers.get("Content-Type", ""))

    def test_post_guestbook_persists_submission(self):
        fork = self.connect_keyword("guestbook")
        url = f"/f/{fork['fork']}/1999/guestbook.html"
        status, _, _ = self.req(
            url, "POST", b"name=oz&message=hello+aohell",
            {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(status, 200)
        subs = self.app.store.recent_submissions(fork["fork"],
                                                 "/guestbook.html")
        self.assertTrue(any("hello aohell" in s for s in subs))

    def test_concurrent_dedupe_one_generation(self):
        fork = self.connect_keyword("dedupe")
        url = f"/f/{fork['fork']}/1999/deep/page.html"
        results = []
        threads = [threading.Thread(
            target=lambda: results.append(self.req(url)[0]))
            for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results, [200] * 6)
        count = self.app.store.fork_artifact_count(fork["fork"])
        self.assertEqual(count, 1)

    def test_truncated_stream_retries_and_canonizes_complete(self):
        # groq cut mid-page: leader sees the partial (repair-closed),
        # canon holds only the complete retry, revisit is that canon
        class TruncateOnce(FakeModel):
            def __init__(self):
                self.calls = 0

            def stream(self, system, user, max_tokens):
                self.calls += 1
                if self.calls == 1:
                    yield ("<html><head><title>half</title></head>"
                           "<body><table><tr><td>cut off mid-row")
                    return
                yield from super().stream(system, user, max_tokens)
        model = TruncateOnce()
        self.app.model = model
        try:
            fork = self.connect_keyword("trunc-retry")
            url = f"/f/{fork['fork']}/1999/deep/page.html"
            s1, _, b1 = self.req(url)
            self.assertEqual(s1, 200)
            self.assertIn(b"cut off mid-row", b1)
            self.assertTrue(b1.rstrip().endswith(b"</html>"))
            self.assertEqual(model.calls, 2)
            self.assertEqual(
                self.app.store.fork_artifact_count(fork["fork"]), 1)
            s2, h2, b2 = self.req(url)
            self.assertEqual(s2, 200)
            self.assertEqual(h2.get("X-Aohell-Canon"), "hit")
            self.assertIn(b"dreamed by the fake model", b2)
            self.assertNotIn(b"cut off mid-row", b2)
            s3, _, b3 = self.req(url)
            self.assertEqual(b2, b3)  # complete canon byte-identical
        finally:
            self.app.model = FakeModel()

    def test_midstream_error_and_css_truncation_retry(self):
        class CutOnce(FakeModel):
            def __init__(self):
                self.calls = 0

            def stream(self, system, user, max_tokens):
                self.calls += 1
                if self.calls == 1:
                    yield "body{background:#000080} #x{color:"
                    raise generate.GenerationError(
                        "model stream cut mid-generation: IncompleteRead")
                yield from super().stream(system, user, max_tokens)
        model = CutOnce()
        self.app.model = model
        try:
            fork = self.connect_keyword("css-cut")
            url = f"/f/{fork['fork']}/1999/style.css"
            s1, _, b1 = self.req(url)
            self.assertEqual(s1, 200)
            self.assertTrue(b1.rstrip().endswith(b"}"))  # repair-close
            s2, h2, b2 = self.req(url)
            self.assertEqual(h2.get("X-Aohell-Canon"), "hit")
            self.assertIn(b"font-family:serif", b2)  # complete retry
            self.assertNotIn(b"#x{color:", b2)
        finally:
            self.app.model = FakeModel()

    def test_always_truncated_canonizes_nothing(self):
        class AlwaysCut(FakeModel):
            def __init__(self):
                self.calls = 0

            def stream(self, system, user, max_tokens):
                self.calls += 1
                yield "<html><head><title>x</title></head><body>half"
        model = AlwaysCut()
        self.app.model = model
        try:
            fork = self.connect_keyword("always-cut")
            url = f"/f/{fork['fork']}/1999/page.html"
            s1, _, _ = self.req(url)
            self.assertEqual(s1, 200)  # partial served, repair-closed
            self.assertEqual(
                self.app.store.fork_artifact_count(fork["fork"]), 0)
            calls = model.calls
            s2, h2, _ = self.req(url)  # next visit regenerates
            self.assertEqual(s2, 200)
            self.assertNotEqual(h2.get("X-Aohell-Canon"), "hit")
            self.assertGreater(model.calls, calls)
            self.assertEqual(
                self.app.store.fork_artifact_count(fork["fork"]), 0)
        finally:
            self.app.model = FakeModel()

    def test_unknown_fork_404(self):
        status, _, _ = self.req("/f/nope123456/1999/")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
