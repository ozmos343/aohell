"""url normalization: artifact identity rules, decided once, tested.

- path: percent-decoded once, duplicate slashes collapsed, dot segments
  resolved, trailing slash stripped except root, default documents
  (index.html / index.htm / default.htm) folded to their directory.
- query: parameters sorted by (name, value); aohell-internal parameters
  (``_a`` anchor hint) are context, never identity, and are stripped.
- fragments never reach the server and are not identity.
- query strings otherwise are identity: ?page=2 is a different place
  from ?page=3, because in a hallucinated web pagination is a place.
"""

from __future__ import annotations

import posixpath
from urllib.parse import parse_qsl, quote, unquote, urlencode

INTERNAL_PARAMS = {"_a"}
DEFAULT_DOCS = {"index.html", "index.htm", "default.htm", "index.php"}


def normalize_path(path: str) -> str:
    """normalize a site path to its artifact-identity form."""
    path = unquote(path or "/")
    if not path.startswith("/"):
        path = "/" + path
    # resolve dot segments without escaping root
    parts: list[str] = []
    for seg in path.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    if parts and parts[-1].lower() in DEFAULT_DOCS:
        parts.pop()
    return "/" + "/".join(parts)


def normalize_query(query: str) -> str:
    """normalize a query string; internal params stripped, rest sorted."""
    pairs = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True)
             if k not in INTERNAL_PARAMS]
    pairs.sort()
    return urlencode(pairs)


def artifact_key(fork: str, era: str, path: str, query: str = "") -> str:
    """the identity of an artifact: fork + era + normalized path/query."""
    p = normalize_path(path)
    q = normalize_query(query)
    return f"{fork}|{era}|{p}" + (f"?{q}" if q else "")


def fork_url(fork: str, era: str, path: str, query: str = "") -> str:
    """the public aohell url for an artifact."""
    p = normalize_path(path)
    q = normalize_query(query)
    url = f"/f/{fork}/{era}{quote(p)}"
    return url + (f"?{q}" if q else "")


def parse_fork_url(path: str) -> tuple[str, str, str] | None:
    """split /f/<fork>/<era>/<site path> into (fork, era, site path)."""
    if not path.startswith("/f/"):
        return None
    rest = path[3:]
    bits = rest.split("/", 2)
    if len(bits) < 2 or not bits[0] or not bits[1]:
        return None
    fork, era = bits[0], bits[1]
    site_path = "/" + bits[2] if len(bits) == 3 else "/"
    return fork, era, site_path


def content_type_for(path: str, accept: str = "") -> str:
    """infer what shape the hallucination should take.

    extension first, accept header as the hint when the path has none.
    """
    ext = posixpath.splitext(path.lower())[1]
    by_ext = {
        ".html": "text/html", ".htm": "text/html", ".php": "text/html",
        ".asp": "text/html", ".aspx": "text/html", ".jsp": "text/html",
        ".js": "text/javascript", ".mjs": "text/javascript",
        ".css": "text/css",
        ".json": "application/json",
        ".xml": "application/xml", ".rss": "application/rss+xml",
        ".txt": "text/plain", ".md": "text/plain",
        ".svg": "image/svg+xml",
        ".png": "image/svg+xml", ".gif": "image/svg+xml",
        ".jpg": "image/svg+xml", ".jpeg": "image/svg+xml",
        ".ico": "image/svg+xml", ".webp": "image/svg+xml",
        ".bmp": "image/svg+xml",
    }
    if ext in by_ext:
        return by_ext[ext]
    if "application/json" in accept:
        return "application/json"
    if "text/css" in accept:
        return "text/css"
    if "javascript" in accept:
        return "text/javascript"
    if "image/" in accept:
        return "image/svg+xml"
    return "text/html"
