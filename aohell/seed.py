"""seed fetching, ssrf guard, source cleaning, link rewriting.

the seed url is user input pointed at our server's network position;
treat it that way. no private ips, no localhost, no metadata endpoints,
redirect/size/time caps, and every redirect hop re-checked.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

MAX_SEED_BYTES = 1_500_000
SEED_TIMEOUT = 12
MAX_REDIRECTS = 4
USER_AGENT = "aohell/0.1 (+https://aohell.preview.casuconsulto.click)"


class SeedError(Exception):
    """seed fetch refused or failed; message is safe to show in-fiction."""


def _host_is_public(host: str) -> bool:
    """resolve host and require every address to be globally routable."""
    if not host or host.lower() in ("localhost",):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    if not infos:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return True


def validate_seed_url(url: str) -> str:
    """normalize and ssrf-check a user-supplied seed url."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SeedError("aohell can only dial http and https addresses.")
    if parsed.username or parsed.password:
        raise SeedError("aohell does not dial addresses with credentials in them.")
    host = parsed.hostname or ""
    # literal ip hosts get the same global check without dns
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise SeedError("that address is not on the public web.")
    except ValueError:
        if not _host_is_public(host):
            raise SeedError("aohell could not reach that address.")
    return url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D102
        return None


def fetch_seed(url: str) -> tuple[str, str]:
    """fetch the seed page. returns (final_url, html_text)."""
    opener = urllib.request.build_opener(_NoRedirect)
    current = validate_seed_url(url)
    for _ in range(MAX_REDIRECTS + 1):
        req = urllib.request.Request(current, headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
        })
        try:
            resp = opener.open(req, timeout=SEED_TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                loc = e.headers.get("Location", "")
                if not loc:
                    raise SeedError("the seed page redirected nowhere.")
                current = validate_seed_url(urljoin(current, loc))
                continue
            raise SeedError(f"the seed page answered {e.code}.")
        except Exception:
            raise SeedError("aohell could not reach that address.")
        with resp:
            ctype = resp.headers.get_content_type()
            if ctype not in ("text/html", "application/xhtml+xml"):
                raise SeedError("the seed address is not a web page.")
            raw = resp.read(MAX_SEED_BYTES + 1)
            if len(raw) > MAX_SEED_BYTES:
                raw = raw[:MAX_SEED_BYTES]
            charset = resp.headers.get_content_charset() or "utf-8"
            return current, raw.decode(charset, errors="replace")
    raise SeedError("the seed page redirected too many times.")


# ----------------------------------------------------------------------
# cleaning: remove bulk, not meaning
# ----------------------------------------------------------------------

_DROP_BODY = {"script", "style", "noscript", "iframe", "object", "embed",
              "form", "button", "input", "select", "textarea", "link",
              "base", "frame", "frameset"}
_VOID = {"br", "hr", "img", "meta", "link", "input", "col", "wbr"}


class _Cleaner(HTMLParser):
    """cleaned source for generation context.

    keeps dom structure, text, hrefs, class/id names, inline styles, meta,
    json-ld, data attributes, alt text, short comments. script/style bodies
    and form controls go; svg becomes a placeholder keeping class/title.
    """

    def __init__(self, cap: int = 12000):
        super().__init__(convert_charrefs=False)
        self.out: list[str] = []
        self.size = 0
        self.cap = cap
        self.skip_depth = 0
        self.in_svg = 0

    def _emit(self, s: str) -> None:
        if self.size < self.cap:
            self.out.append(s)
            self.size += len(s)

    def handle_starttag(self, tag, attrs):
        if tag == "svg":
            if self.in_svg == 0:
                keep = {k: v for k, v in attrs if k in ("class", "id", "title")}
                attr = "".join(f' {k}="{v}"' for k, v in keep.items() if v)
                self._emit(f"<svg{attr}>[svg]</svg>")
            self.in_svg += 1
            return
        if self.in_svg:
            return
        if tag in _DROP_BODY:
            if tag not in _VOID:
                self.skip_depth += 1
            if tag == "script":
                src = dict(attrs).get("src")
                self._emit(f'<script src="{src}"></script>' if src
                           else "<script></script>")
            return
        if self.skip_depth:
            return
        keep = []
        for k, v in attrs:
            if v is None:
                keep.append(f" {k}")
            elif v.startswith("data:") and len(v) > 80:
                keep.append(f' {k}="data:[...]"')
            elif k.startswith("on"):
                continue
            else:
                keep.append(f' {k}="{v[:300]}"')
        self._emit(f"<{tag}{''.join(keep)}>")

    def handle_endtag(self, tag):
        if tag == "svg":
            self.in_svg = max(0, self.in_svg - 1)
            return
        if self.in_svg:
            return
        if tag in _DROP_BODY:
            if tag not in _VOID and self.skip_depth:
                self.skip_depth -= 1
            return
        if not self.skip_depth and tag not in _VOID:
            self._emit(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip_depth and not self.in_svg:
            text = re.sub(r"\s+", " ", data)
            if text.strip():
                self._emit(text)

    def handle_comment(self, data):
        if len(data) < 200 and not self.skip_depth:
            self._emit(f"<!--{data}-->")

    def handle_entityref(self, name):
        if not self.skip_depth:
            self._emit(f"&{name};")

    def handle_charref(self, name):
        if not self.skip_depth:
            self._emit(f"&#{name};")


def clean_source(html: str, cap: int = 12000) -> str:
    """cleaned-as-context form of a page. see _Cleaner."""
    parser = _Cleaner(cap)
    try:
        parser.feed(html)
    except Exception:
        pass
    return "".join(parser.out)[:cap]


def extract_title(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if not m:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip()[:200]


# ----------------------------------------------------------------------
# seed rewriting: strip danger, pull links into the fork
# ----------------------------------------------------------------------

_STRIP_TAGS = {"script", "iframe", "object", "embed", "base", "frame",
               "frameset", "noscript"}


class _Rewriter(HTMLParser):
    """rewrite a seed page for serving inside a fork.

    strips scripts/iframes/objects, removes password fields and form
    actions that leave aohell, rewrites same-host links/assets into the
    fork and external links to /_ext/<host>/... hallucination paths.
    """

    def __init__(self, base_url: str, fork_prefix: str):
        super().__init__(convert_charrefs=False)
        self.base = base_url
        self.host = urlparse(base_url).hostname or ""
        self.prefix = fork_prefix  # /f/<fork>/<era>
        self.out: list[str] = []
        self.skip = 0

    def _rewrite_url(self, url: str) -> str | None:
        if not url or url.startswith(("#", "mailto:", "tel:", "javascript:",
                                       "data:")):
            return None
        absolute = urljoin(self.base, url)
        p = urlparse(absolute)
        if p.scheme not in ("http", "https"):
            return None
        path = p.path or "/"
        query = f"?{p.query}" if p.query else ""
        if (p.hostname or "") == self.host:
            return f"{self.prefix}{path}{query}"
        return f"{self.prefix}/_ext/{p.hostname}{path}{query}"

    def handle_starttag(self, tag, attrs):
        if tag in _STRIP_TAGS:
            if tag not in _VOID:
                self.skip += 1
            return
        if self.skip:
            return
        adict = dict(attrs)
        if tag == "input" and (adict.get("type") or "").lower() == "password":
            return  # credential fields never exist in aohell
        if tag == "form":
            action = self._rewrite_url(adict.get("action") or self.base)
            attrs = [(k, v) for k, v in attrs if k != "action"]
            if action:
                attrs.append(("action", action))
        rendered = []
        for k, v in attrs:
            if k.startswith("on"):
                continue
            if k in ("href", "src", "poster") and v:
                new = self._rewrite_url(v)
                if new is None:
                    if k == "href" and v.startswith("#"):
                        rendered.append(f' href="{v}"')
                    continue
                v = new
            if v is None:
                rendered.append(f" {k}")
            else:
                rendered.append(f' {k}="{v.replace(chr(34), "&quot;")}"')
        self.out.append(f"<{tag}{''.join(rendered)}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in _STRIP_TAGS:
            if tag not in _VOID and self.skip:
                self.skip -= 1
            return
        if not self.skip and tag not in _VOID:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)

    def handle_comment(self, data):
        if not self.skip:
            self.out.append(f"<!--{data}-->")

    def handle_entityref(self, name):
        if not self.skip:
            self.out.append(f"&{name};")

    def handle_charref(self, name):
        if not self.skip:
            self.out.append(f"&#{name};")


def rewrite_seed(html: str, base_url: str, fork_prefix: str) -> str:
    parser = _Rewriter(base_url, fork_prefix)
    try:
        parser.feed(html)
    except Exception:
        pass
    return "".join(parser.out)


_PASSWORD_RE = re.compile(
    r"<input[^>]*type\s*=\s*[\"']?password[\"']?[^>]*>", re.I)
_EXTERNAL_FORM_RE = re.compile(
    r"(<form[^>]*action\s*=\s*[\"'])https?://[^\"']*([\"'])", re.I)


def sanitize_generated(html: str) -> str:
    """last-line defense on generated html: no credential fields, ever,
    and no form posts leaving aohell."""
    html = _PASSWORD_RE.sub("", html)
    html = _EXTERNAL_FORM_RE.sub(r"\1#\2", html)
    return html
