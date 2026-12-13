"""era registry: declarative definitions of aohell's eras.

an era is a bundle — shell chrome, generation style, allowed technology,
asset types, baud range, sound palette, corporate voice. the registry is
data, not prompt strings scattered through code (programmatic-first).
slice 0+1 ships 1997 / 1999 / 2003; the rest of the ladder is declared as
locked so the shell can tease it and later slices fill it in.
"""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class Era:
    """one era of the hallucinated web."""

    id: str
    year: int
    label: str
    unlocked: bool
    style: str          # generation style rules, fed to the model verbatim
    tech: str           # allowed technology constraints
    voice: str          # corporate voice for shell/status copy
    baud: tuple[int, ...]  # baud dial stops this era offers, bits/sec
    chrome: str         # shell css class suffix


ERAS: tuple[Era, ...] = (
    Era(
        id="1994", year=1994, label="1994 — documents", unlocked=False,
        style="grey background, blue underlined links, inline images, "
              "everything is a document with headings and horizontal rules",
        tech="html 2.0 only. no tables for layout, no css, no javascript",
        voice="academic, terse",
        baud=(14400, 28800), chrome="era-1994",
    ),
    Era(
        id="1997", year=1997, label="1997 — guestbooks", unlocked=True,
        style="frames-era amateur web: tiled starfield or textured "
              "backgrounds, animated gif dividers, hit counters, webrings, "
              "guestbooks, under-construction signs, visitor counters, "
              "midi autoplay references, earnest personal pages with "
              "handles, rainbow horizontal rules, centered table layouts",
        tech="html 3.2/4.0 tables and <font> tags, bgcolor attributes, "
             "tiny inline javascript rollovers at most. no flexbox, no "
             "grid, no css frameworks, no rounded corners",
        voice="earnest amateur, exclamation points, sign my guestbook",
        baud=(14400, 28800, 56000), chrome="era-1997",
    ),
    Era(
        id="1999", year=1999, label="1999 — aohell", unlocked=True,
        style="corporate portal web: channels and keywords, directory "
              "pages, zone navigation, cheerful sanitized corporate layer "
              "with a weird underbelly leaking through, table layouts with "
              "beveled buttons, search boxes, buddy lists, welcome screens",
        tech="html 4.0 tables, early css for fonts and colors, small "
             "inline javascript. no flexbox, no grid, no modern frameworks",
        voice="cheerful 1999 service provider that does not acknowledge "
              "anything is wrong",
        baud=(28800, 56000, 128000), chrome="era-1999",
    ),
    Era(
        id="2003", year=2003, label="2003 — broadband", unlocked=True,
        style="early broadband web: forums with avatars and signatures, "
              "blogs with sidebars and blogrolls, phpbb-style boards, "
              "flash intro references, popups, download pages with mirrors, "
              "guestbook replaced by comments",
        tech="xhtml-ish tables and css floats, javascript for menus and "
             "popups, iframes. no flexbox, no grid, no responsive design",
        voice="forum casual, signatures, lol, edit: fixed typo",
        baud=(56000, 128000, 1500000), chrome="era-2003",
    ),
    Era(
        id="2007", year=2007, label="2007 — web 2.0", unlocked=False,
        style="rounded corners, gradients, ajax, rss, social profiles, "
              "beta badges",
        tech="css floats, jquery-era javascript",
        voice="startup cheerful",
        baud=(128000, 1500000), chrome="era-2007",
    ),
    Era(
        id="2013", year=2013, label="2013 — flat", unlocked=False,
        style="flat design, responsive, app-like, infinite scroll, "
              "cookie banners",
        tech="html5, css3, frameworks",
        voice="product-manager neutral",
        baud=(1500000,), chrome="era-2013",
    ),
    Era(
        id="2026", year=2026, label="2026 — modern", unlocked=False,
        style="dark mode, chat widgets, ai slop, everything is a "
              "subscription",
        tech="modern frameworks, hydration",
        voice="growth-optimized",
        baud=(1500000,), chrome="era-2026",
    ),
    Era(
        id="beyond", year=2035, label="beyond — ???", unlocked=False,
        style="agent-native pages, spatial interfaces, the future plausibly",
        tech="unknown",
        voice="unknown",
        baud=(1500000,), chrome="era-beyond",
    ),
)

ERA_SPEC_VERSION = 1
HOME_ERA = "1999"
_BY_ID = {e.id: e for e in ERAS}
# only unlocked eras participate in leaks in slice 0+1
_LADDER = [e.id for e in ERAS if e.unlocked]


def get(era_id: str) -> Era:
    """return the era or raise KeyError."""
    return _BY_ID[era_id]


def is_unlocked(era_id: str) -> bool:
    return era_id in _LADDER


def adjacent(era_id: str) -> tuple[str | None, str | None]:
    """(older, newer) neighbor era ids in the unlocked ladder, or None."""
    i = _LADDER.index(era_id)
    older = _LADDER[i - 1] if i > 0 else None
    newer = _LADDER[i + 1] if i + 1 < len(_LADDER) else None
    return older, newer


def leak_probability(depth: int) -> float:
    """leaks rise with depth: surface web era-pure, deep web unstable."""
    if depth < 1:
        return 0.0
    return min(0.08 + 0.04 * depth, 0.35)


def decide_leak(era_id: str, depth: int, rng: random.Random,
                older_weight: float = 0.85) -> str | None:
    """decide whether a page generation leaks to an adjacent era.

    direction is asymmetric per oz: mostly older eras leaking into newer
    ones, occasionally and rarely the reverse. returns the leaked era id
    or None. adjacent only, never a jump.
    """
    if rng.random() >= leak_probability(depth):
        return None
    older, newer = adjacent(era_id)
    if older and newer:
        return older if rng.random() < older_weight else newer
    # at a ladder end only one direction exists; a leak there is the rare
    # reverse by construction, so gate it harder
    only = older or newer
    if only and rng.random() < (1.0 - older_weight):
        return only
    return None
