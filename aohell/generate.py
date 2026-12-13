"""generation: context assembly, model clients, validation/repair.

the request itself is the prompt. context, in weight order: previous /
requesting page cleaned source, ancestor path with anchor text, seed
excerpt, era spec, and the anchor contract. real route is groq streaming
chat completions (verified from the service host); a deterministic fake
model backs tests and offline dev. keys come from the environment only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from collections.abc import Iterator

from . import eras

MAX_TOKENS = {
    "text/html": 2600,  # prompt v2 demands dense pages; baud paces it
    "text/javascript": 1600,
    "text/css": 1200,
    "application/json": 900,
    "application/xml": 1200,
    "application/rss+xml": 1200,
    "text/plain": 900,
    "image/svg+xml": 900,
}


class GenerationError(Exception):
    """generation failed; caller serves the in-fiction unavailable page."""


def build_prompt(*, era_id: str, path: str, query: str, content_type: str,
                 anchor: str, parent_cleaned: str, parent_title: str,
                 ancestors: list[tuple[str, str]], seed_title: str,
                 seed_excerpt: str, seed_host: str | None,
                 keyword: str | None, depth: int,
                 post_fields: dict | None = None,
                 submissions: list[str] | None = None) -> tuple[str, str]:
    """assemble (system, user) prompts for one artifact generation."""
    era = eras.get(era_id)
    system = (
        "you are aohell, a dial-up internet service from an alternate "
        f"{era.year}. you generate the exact bytes of one requested web "
        "resource inside a hallucinated website. output only the resource "
        "bytes: no markdown fences, no explanation, no preamble, no meta "
        "commentary about being generated or hallucinated. "
        f"era style: {era.style}. "
        f"visual direction (follow it concretely): {era.visual}. "
        f"typography: {era.typography}. use period casing in the fiction "
        "itself — headings, titles, and link text cased the way a real "
        f"{era.year} page cased them, not modern lowercase minimalism. "
        f"technology: {era.tech}. voice: {era.voice}. "
        f"never: {era.anti}. "
        "specificity is mandatory: invent concrete facts and commit to "
        "them — named people or handles, towns, dates inside the era, "
        "prices, counts, file sizes, version numbers — plus one or two "
        "oddly specific details nobody would put in a template (a "
        "maintenance window, a staff member's hobby, a rule about "
        "something trivial). generic filler is failure. "
        "never include password fields or credential forms. never link to "
        "real external sites; same-site links use absolute paths like "
        "/about/team.html. the page must advance the content, never restate "
        "the previous page with a changed heading, and never contradict "
        "facts (names, prices, dates) established in the context. the "
        "context pages are ground truth for names and facts, not a style "
        "template to copy — if the previous page was sparse or plain, "
        "this one still gets the full era treatment."
    )
    lines = []
    if keyword:
        lines.append(f"the user dialed in with the keyword: {keyword}")
    if seed_host:
        lines.append(f"this hallucinated site grew from the real site "
                     f"{seed_host} (seed page title: {seed_title or '?'})")
    if ancestors:
        trail = " -> ".join(
            f"{t or p} (clicked: {a})" if a else (t or p)
            for t, a, p in ancestors)
        lines.append(f"navigation path so far: {trail}")
    if parent_cleaned:
        lines.append(
            "previous/requesting page cleaned source (local ground truth "
            f"for names, tone, classes, link habits):\n{parent_cleaned}")
    if seed_excerpt and seed_excerpt != parent_cleaned:
        lines.append(f"seed page excerpt (the anchor):\n{seed_excerpt[:1500]}")
    if submissions:
        lines.append("existing guestbook/submission entries, newest first:\n"
                     + "\n".join(submissions[:10]))
    if post_fields:
        lines.append("the user just submitted this form: "
                     + json.dumps(post_fields)[:1500])
    target = path + (f"?{query}" if query else "")
    contract = (f'the link that promised this resource said: "{anchor}"'
                if anchor else
                "this resource was requested directly by the browser")
    lines.append(
        f"generate the resource at {target} with content type "
        f"{content_type}, depth {depth} from the seed. {contract}. "
        "that promise is a contract: this must be the thing it promised.")
    if content_type == "text/html":
        lines.append(
            "complete html document, dense and lived-in: several screens "
            "of real content, not a stub. include a <title> in period "
            "casing. style it inline in the document itself (bgcolor / "
            "<font> / table attributes and a small <style> block as the "
            "era allows) so the first paint is already in-fiction; an "
            "external stylesheet/script reference is optional and only "
            "if the era would, never required for the page to look "
            "right. layout and palette follow the era visual direction "
            "exactly — a bare white page with one table is wrong. "
            "include navigation links to plausible sibling/child pages "
            "of this site (absolute paths, period link text), a link "
            "back toward the home page, and era furniture that fits "
            f"THIS site specifically, chosen from: {era.furniture}. "
            "vary the furniture — do not put a guestbook and counter on "
            "every page; a corporate sign-in page and a fan page wear "
            "different clothes. include a footer with period copyright "
            f"year ({era.year}), a 'last updated' date inside the era, "
            "and a contact email address on this site's domain where "
            "plausible. fill lists and tables with many specific "
            "entries, not three placeholders.")
    elif content_type == "text/javascript":
        lines.append(
            "javascript that works against the requesting page's dom ids "
            "and classes. it may fetch same-site /api/... paths. no "
            "external requests, no eval of remote code, no credential "
            "handling. must parse cleanly.")
    elif content_type == "application/json":
        lines.append("valid json only, schema matching what the requesting "
                     "script would expect to read.")
    elif content_type == "image/svg+xml":
        lines.append("a complete standalone svg image, era-appropriate, "
                     "viewBox set, no external references, no scripts.")
    elif content_type in ("application/xml", "application/rss+xml"):
        lines.append("valid xml. if this is a sitemap, invent the url "
                     "universe of this site as absolute paths.")
    return system, "\n\n".join(lines)


# ----------------------------------------------------------------------
# model clients: iterator of text chunks
# ----------------------------------------------------------------------

class GroqModel:
    """groq streaming chat completions. key from environment only."""

    name = "groq"

    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model

    def stream(self, system: str, user: str,
               max_tokens: int) -> Iterator[str]:
        import time as _time
        import urllib.error
        body = json.dumps({
            "model": self.model, "stream": True,
            "max_tokens": max_tokens, "temperature": 0.9,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }).encode()
        resp = None
        for attempt in range(4):
            req = urllib.request.Request(
                "https://api.groq.com/openai/v1/chat/completions", data=body,
                headers={"Authorization": f"Bearer {self.api_key}",
                         "Content-Type": "application/json",
                         "User-Agent": "Mozilla/5.0 (aohell)"})
            try:
                resp = urllib.request.urlopen(req, timeout=90)
                break
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503) and attempt < 3:
                    _time.sleep((3, 8, 20)[attempt])
                    continue
                raise GenerationError(f"model http {e.code}")
            except Exception as e:
                raise GenerationError(
                    f"model unreachable: {type(e).__name__}")
        # stream integrity: a generation is complete only if the
        # terminal [DONE] arrives and finish_reason is not "length".
        # mid-stream http errors / dropped connections raise, so the
        # caller never canonizes a truncation as final.
        saw_done = False
        finish_reason = None
        try:
            with resp:
                for raw in resp:
                    if not raw.startswith(b"data:"):
                        continue
                    payload = raw[5:].strip()
                    if payload == b"[DONE]":
                        saw_done = True
                        break
                    try:
                        choice = json.loads(payload)["choices"][0]
                    except Exception:
                        continue
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
                    text = choice.get("delta", {}).get("content") or ""
                    if text:
                        yield text
        except GenerationError:
            raise
        except Exception as e:
            raise GenerationError(
                f"model stream cut mid-generation: {type(e).__name__}")
        if finish_reason == "length":
            raise GenerationError(
                "model stream truncated: finish_reason=length")
        if not saw_done:
            raise GenerationError(
                "model stream ended without terminal marker")


class FakeModel:
    """deterministic fake for tests/offline. clearly labeled in provenance."""

    name = "fake"
    model = "fake-1"

    def stream(self, system: str, user: str,
               max_tokens: int) -> Iterator[str]:
        target = "page"
        m = re.search(r"generate the resource at (\S+)", user)
        if m:
            target = m.group(1)
        ctype = "text/html"
        m = re.search(r"content type ([\w/+.-]+)", user)
        if m:
            ctype = m.group(1)
        if ctype == "application/json":
            body = json.dumps({"aohell": True, "path": target,
                               "items": [{"name": "fake entry"}]})
        elif ctype == "text/javascript":
            body = ("// aohell fake script for " + target + "\n"
                    "document.addEventListener('DOMContentLoaded',"
                    "function(){var el=document.getElementById('counter');"
                    "if(el){el.textContent='000042';}});\n")
        elif ctype == "text/css":
            body = "body{background:#000080;color:#ffff00;font-family:serif}\n"
        elif ctype == "image/svg+xml":
            body = ('<svg xmlns="http://www.w3.org/2000/svg" '
                    'viewBox="0 0 100 40"><rect width="100" height="40" '
                    'fill="#000080"/><text x="50" y="25" fill="#ffff00" '
                    'text-anchor="middle">aohell</text></svg>')
        elif "xml" in ctype:
            body = ('<?xml version="1.0"?><urlset>'
                    "<url><loc>/</loc></url>"
                    "<url><loc>/zones/</loc></url></urlset>")
        elif ctype == "text/plain":
            body = "aohell fake text resource: " + target + "\n"
        else:
            body = ("<html><head><title>aohell fake: " + target +
                    "</title></head><body bgcolor=\"#000080\" "
                    "text=\"#ffff00\"><h1>welcome to " + target + "</h1>"
                    "<p>this page was dreamed by the fake model.</p>"
                    "<p id=\"counter\">000000</p>"
                    "<a href=\"/zones/\">zones</a> "
                    "<a href=\"/guestbook.html\">sign the guestbook</a>"
                    "</body></html>")
        for i in range(0, len(body), 48):
            yield body[i:i + 48]


def model_from_env():
    """pick the model route from the environment. fake only when asked."""
    if os.environ.get("AOHELL_FAKE_MODEL") == "1":
        return FakeModel()
    key = os.environ.get("GROQ_API_KEY") or os.environ.get("AOHELL_GROQ_KEY")
    if not key:
        raise GenerationError("no model key configured")
    return GroqModel(key, os.environ.get("AOHELL_MODEL",
                                         "openai/gpt-oss-20b"))


# ----------------------------------------------------------------------
# validation / repair
# ----------------------------------------------------------------------

_FENCE_RE = re.compile(r"^```[\w-]*\n|```\s*$", re.M)


def strip_fences(text: str) -> str:
    return _FENCE_RE.sub("", text).strip() + "\n"


def incomplete_reason(content_type: str, text: str) -> str | None:
    """why this artifact is a truncation, or None if it looks whole.

    structural terminators per type: html must close </html>, css
    braces must balance, xml/svg must end on a closing tag. plain
    text has no terminator — stream-level signals (terminal marker,
    finish_reason) are its only integrity check.
    """
    stripped = text.rstrip()
    if not stripped:
        return "empty output"
    low = stripped.lower()
    if content_type == "text/html":
        if not low.endswith("</html>"):
            return "html missing closing </html> (cut mid-page)"
    elif content_type == "text/css":
        # crude brace balance ignoring strings/comments is enough:
        # a truncation leaves depth > 0, a whole sheet returns to 0
        depth = 0
        for ch in re.sub(r"/\*.*?\*/", "", text, flags=re.S):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
        if depth > 0:
            return "css missing closing braces (cut mid-rule)"
        if "/*" in text and "*/" not in text.rsplit("/*", 1)[1]:
            return "css unterminated comment (cut mid-rule)"
    elif content_type in ("application/xml", "application/rss+xml",
                          "image/svg+xml"):
        root = re.search(r"<([\w:.-]+)[\s>]", re.sub(
            r"<\?.*?\?>|<!--.*?-->", "", stripped, flags=re.S))
        if not root or not (
                low.endswith(f"</{root.group(1).lower()}>")
                or stripped.endswith("/>")):
            return "xml missing closing root tag (cut mid-document)"
    return None


def repair_close(content_type: str, text: str) -> str:
    """deterministic close for a truncated artifact being *served*.

    the served bytes render sanely; canon only ever stores a complete
    generation, never this repair.
    """
    if content_type == "text/html" and \
            not text.rstrip().lower().endswith("</html>"):
        suffix = ""
        if "</body>" not in text.lower():
            suffix += "</body>"
        return text + suffix + "</html>\n"
    if content_type == "text/css":
        depth = text.count("{") - text.count("}")
        if depth > 0:
            return text + "\n" + "}" * depth + "\n"
    return text


def validate(content_type: str, text: str) -> str | None:
    """return an error string, or None if the artifact is valid enough."""
    if not text.strip():
        return "empty output"
    if content_type == "application/json":
        try:
            json.loads(text)
        except Exception as e:
            return f"invalid json: {e}"
    elif content_type == "text/javascript":
        node = shutil.which("node")
        if node:
            with tempfile.NamedTemporaryFile(
                    "w", suffix=".js", delete=False) as f:
                f.write(text)
                path = f.name
            try:
                proc = subprocess.run([node, "--check", path],
                                      capture_output=True, text=True,
                                      timeout=10)
                if proc.returncode != 0:
                    return "javascript syntax error: " + \
                        proc.stderr.strip().splitlines()[-1][:300]
            except Exception:
                pass
            finally:
                os.unlink(path)
    elif content_type == "image/svg+xml":
        if "<svg" not in text:
            return "not an svg document"
        if "<script" in text.lower():
            return "svg must not contain scripts"
    elif content_type == "text/html":
        if "<" not in text:
            return "not html"
    return incomplete_reason(content_type, text)


def generate_buffered(model, system: str, user: str, content_type: str,
                      max_repairs: int = 2) -> tuple[str, int]:
    """generate fully, validate, repair up to max_repairs times.

    used for js/json/svg where a syntax error is dead in a boring way.
    returns (text, repair_attempts). if still invalid/incomplete after
    repairs, raises GenerationError: a truncation never canonizes,
    the next visit regenerates.
    """
    max_tokens = MAX_TOKENS.get(content_type, 1200)
    text = strip_fences("".join(model.stream(system, user, max_tokens)))
    repairs = 0
    error = validate(content_type, text)
    while error and repairs < max_repairs:
        repairs += 1
        repair_user = (user + f"\n\nyour previous attempt was invalid: "
                       f"{error}\nprevious attempt:\n{text[:4000]}\n"
                       "output the corrected resource only.")
        candidate = strip_fences(
            "".join(model.stream(system, repair_user, max_tokens)))
        if validate(content_type, candidate) is None:
            return candidate, repairs
        text, error = candidate, validate(content_type, candidate)
    if error:
        raise GenerationError(
            f"generation incomplete after {repairs} repairs: {error}")
    return text, repairs
