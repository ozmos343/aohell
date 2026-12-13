"""artifact store: sqlite canon.

artifacts are keyed by fork + era + normalized path/query. bytes as served
and cleaned-as-context are both stored, so switching context modes never
invalidates canonized pages. forks carry the seed; submissions are the
guestbook-shaped append log. wallet/unlock tables are the gamification
seam the spec asks slice 1 to leave room for.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import string
import threading
import time
from dataclasses import dataclass

_SCHEMA = """
create table if not exists forks (
  id text primary key,
  seed_url text,
  seed_host text,
  seed_title text,
  seed_excerpt text,
  keyword text,
  baud integer not null default 56000,
  created real not null
);
create table if not exists artifacts (
  key text primary key,
  fork text not null,
  era text not null,
  path text not null,
  query text not null default '',
  content_type text not null,
  status integer not null default 200,
  body blob not null,
  cleaned text not null default '',
  title text not null default '',
  parent_key text,
  anchor text not null default '',
  depth integer not null default 0,
  leak_from text,
  model text not null default '',
  prompt_hash text not null default '',
  repairs integer not null default 0,
  era_spec_version integer not null default 1,
  views integer not null default 0,
  created real not null
);
create index if not exists artifacts_fork on artifacts(fork, era);
create table if not exists submissions (
  id integer primary key autoincrement,
  fork text not null, era text not null, path text not null,
  fields text not null, created real not null
);
-- gamification seam (spec slice 5): wallet + era unlocks, unused in slice 1
create table if not exists wallet (
  fork text primary key, balance integer not null default 0
);
create table if not exists unlocks (
  fork text not null, era text not null, created real not null,
  primary key (fork, era)
);
"""

_ALPHABET = string.ascii_lowercase + string.digits


@dataclass
class Artifact:
    key: str
    fork: str
    era: str
    path: str
    query: str
    content_type: str
    status: int
    body: bytes
    cleaned: str
    title: str
    parent_key: str | None
    anchor: str
    depth: int
    leak_from: str | None
    model: str
    views: int


class Store:
    """thread-safe sqlite store; one connection, one lock, wal mode."""

    def __init__(self, db_path: str):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("pragma journal_mode=wal")
            self._db.execute("pragma synchronous=normal")
            self._db.executescript(_SCHEMA)
            self._db.commit()

    # -- forks ---------------------------------------------------------
    def create_fork(self, seed_url: str | None, seed_host: str | None,
                    seed_title: str, seed_excerpt: str,
                    keyword: str | None = None) -> str:
        fork = "".join(secrets.choice(_ALPHABET) for _ in range(10))
        with self._lock:
            self._db.execute(
                "insert into forks values (?,?,?,?,?,?,56000,?)",
                (fork, seed_url, seed_host, seed_title, seed_excerpt,
                 keyword, time.time()))
            self._db.commit()
        return fork

    def get_fork(self, fork: str) -> dict | None:
        with self._lock:
            row = self._db.execute(
                "select * from forks where id=?", (fork,)).fetchone()
        return dict(row) if row else None

    def set_baud(self, fork: str, baud: int) -> None:
        with self._lock:
            self._db.execute("update forks set baud=? where id=?",
                             (baud, fork))
            self._db.commit()

    # -- artifacts -----------------------------------------------------
    def get_artifact(self, key: str, count_view: bool = False) -> Artifact | None:
        with self._lock:
            row = self._db.execute(
                "select * from artifacts where key=?", (key,)).fetchone()
            if row and count_view:
                self._db.execute(
                    "update artifacts set views=views+1 where key=?", (key,))
                self._db.commit()
        if not row:
            return None
        return Artifact(
            key=row["key"], fork=row["fork"], era=row["era"],
            path=row["path"], query=row["query"],
            content_type=row["content_type"], status=row["status"],
            body=bytes(row["body"]), cleaned=row["cleaned"],
            title=row["title"], parent_key=row["parent_key"],
            anchor=row["anchor"], depth=row["depth"],
            leak_from=row["leak_from"], model=row["model"],
            views=row["views"])

    def put_artifact(self, art: Artifact, prompt_hash: str = "",
                     repairs: int = 0, era_spec_version: int = 1) -> None:
        """canonize. first writer wins; canon is never overwritten."""
        with self._lock:
            self._db.execute(
                "insert or ignore into artifacts (key,fork,era,path,query,"
                "content_type,status,body,cleaned,title,parent_key,anchor,"
                "depth,leak_from,model,prompt_hash,repairs,"
                "era_spec_version,views,created) values "
                "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (art.key, art.fork, art.era, art.path, art.query,
                 art.content_type, art.status, art.body, art.cleaned,
                 art.title, art.parent_key, art.anchor, art.depth,
                 art.leak_from, art.model, prompt_hash, repairs,
                 era_spec_version, 0, time.time()))
            self._db.commit()

    def ancestors(self, key: str | None, limit: int = 8) -> list[Artifact]:
        """walk the parent chain, nearest first. canon is a tree."""
        chain: list[Artifact] = []
        seen = set()
        while key and key not in seen and len(chain) < limit:
            seen.add(key)
            art = self.get_artifact(key)
            if not art:
                break
            chain.append(art)
            key = art.parent_key
        return chain

    def fork_artifact_count(self, fork: str) -> int:
        with self._lock:
            row = self._db.execute(
                "select count(*) c from artifacts where fork=?",
                (fork,)).fetchone()
        return int(row["c"])

    # -- submissions ---------------------------------------------------
    def add_submission(self, fork: str, era: str, path: str,
                       fields_json: str) -> None:
        with self._lock:
            self._db.execute(
                "insert into submissions (fork,era,path,fields,created) "
                "values (?,?,?,?,?)",
                (fork, era, path, fields_json, time.time()))
            self._db.commit()

    def recent_submissions(self, fork: str, path: str,
                           limit: int = 10) -> list[str]:
        with self._lock:
            rows = self._db.execute(
                "select fields from submissions where fork=? and path=? "
                "order by id desc limit ?", (fork, path, limit)).fetchall()
        return [r["fields"] for r in rows]


def prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]
