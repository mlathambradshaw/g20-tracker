"""
config.py — Configuration for the G20 Tracker.

Tracks the UK's 2027 G20 presidency: policy developments, the tracks and
working groups they sit in, the themes they bear on, and what they mean for
sectors of the UK economy.

The reference data (themes, tracks, sectors, people, dates, sources, seed
pages) lives in plain JSON files under data/ so it can be edited without
touching code.
"""

import json
import os

_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def _load(name: str):
    with open(os.path.join(_DATA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


THEMES = _load("themes.json")
SECTORS = _load("sectors.json")
STAKEHOLDERS = _load("stakeholders.json")

_tracks = _load("tracks.json")
TRACKS = _tracks["tracks"]
TRACKS_CONFIRMED = _tracks.get("structure_confirmed", False)
TRACKS_NOTE = _tracks.get("structure_note", "")

_dates = _load("dates.json")
SUMMIT_DATE = _dates["summit_date"]
PHASES = _dates["phases"]
KEY_DATES = [d for d in _dates["dates"] if d.get("public", True)]

SOURCES = [s for s in _load("sources.json")["sources"] if s.get("enabled") and (s.get("url") or s.get("query"))]
SEEDS = _load("seeds.json")["seeds"]

THEME_IDS = [t["id"] for t in THEMES]
SECTOR_IDS = [s["id"] for s in SECTORS]
TRACK_IDS = [t["id"] for t in TRACKS]

# ---------------------------------------------------------------------------
# Status — how far a development has got. Mirrors the Burnham Tracker's
# topic / emerging / firm scale.
# ---------------------------------------------------------------------------

STATUS_LEVELS = ["signal", "proposal", "agreed"]

STATUS_DESCRIPTIONS = {
    "signal": (
        "Something raised, trailed or argued for: a speech, a briefing, a "
        "think-tank recommendation, an early indication of intent. Nothing "
        "formal is on the table yet."
    ),
    "proposal": (
        "A formal proposal or initiative: something a government, the "
        "presidency or an official group has put forward for the G20 to "
        "consider, or a process that has formally started (an appointment, "
        "a review, a consultation, a task force)."
    ),
    "agreed": (
        "Decided or adopted: agreed by G20 members, written into a "
        "communique or declaration, or formally confirmed by the UK as "
        "presidency (for example a confirmed date, venue or priority)."
    ),
}

IMPACT_LEVELS = ["opportunity", "risk", "mixed"]

# ---------------------------------------------------------------------------
# Fetch tuning
# ---------------------------------------------------------------------------

# Words that must appear in an item's title or summary for it to go forward
# (skipped for feeds marked "focused" in data/sources.json).
KEYWORDS = ["g20", "g-20", "group of 20", "group of twenty", "b20", "sherpa track", "finance track"]

LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "21"))            # normal scans
BACKFILL_DAYS = int(os.environ.get("BACKFILL_DAYS", "75"))            # first scan on an empty store
MAX_ITEMS_PER_SOURCE = 40
MAX_NEW_ITEMS_PER_SCAN = int(os.environ.get("MAX_NEW_ITEMS_PER_SCAN", "60"))

# Sites the article fetcher should not attempt (hard paywalls).
PAYWALLED_DOMAINS = [
    "ft.com", "thetimes.co.uk", "thetimes.com", "telegraph.co.uk",
    "economist.com", "wsj.com", "bloomberg.com",
]

# ---------------------------------------------------------------------------
# Links and models
# ---------------------------------------------------------------------------

BURNHAM_TRACKER_URL = os.environ.get(
    "BURNHAM_TRACKER_URL", "https://web-production-e49a4.up.railway.app/"
)
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "hello@bradshawadvisory.com")

FILTER_MODEL = os.environ.get("FILTER_MODEL", "claude-haiku-5-5")
EXTRACT_MODEL = os.environ.get("EXTRACT_MODEL", "claude-sonnet-5-5")
