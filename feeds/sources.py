"""
feeds/sources.py — Pull candidate items from every source in data/sources.json.

Three source types:
  govuk  — the GOV.UK search API (structured, with publication dates)
  rss    — any RSS or Atom feed (think tanks, media, the Bank of England)
  gnews  — a Google News search, used for sites with no feed of their own.
           Its links cannot be fetched for full text, so these items carry
           the headline only.

Each item: id, title, url, source, category, published_iso, summary,
focused (bool), fetchable (bool).
"""

import calendar
import hashlib
import logging
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import feedparser
import requests

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import MAX_ITEMS_PER_SOURCE, SOURCES

log = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"),
}
_TIMEOUT = 15
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

_GOVUK_SEARCH = "https://www.gov.uk/api/search.json"
_GNEWS = "https://news.google.com/rss/search?q={q}&hl=en-GB&gl=GB&ceid=GB:en"


def item_id(url: str) -> str:
    return hashlib.md5(url.encode("utf-8")).hexdigest()[:16]


def _clean(text: str) -> str:
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", text or "")).strip()


def _item(src: dict, title: str, url: str, published: datetime, summary: str,
          fetchable: bool = True) -> dict:
    return {
        "id": item_id(url),
        "title": title,
        "url": url,
        "source": src["name"],
        "category": src.get("category", "media"),
        "published_iso": published.isoformat(),
        "summary": summary[:600],
        "focused": bool(src.get("focused")),
        "fetchable": fetchable,
    }


def _fetch_govuk(src: dict, cutoff: datetime) -> list[dict]:
    params = {
        "q": src["query"],
        "order": "-public_timestamp",
        "count": str(MAX_ITEMS_PER_SOURCE),
        "fields": "title,link,description,public_timestamp",
    }
    resp = requests.get(_GOVUK_SEARCH, params=params, headers=_HEADERS, timeout=_TIMEOUT)
    resp.raise_for_status()
    out = []
    for r in resp.json().get("results", []):
        ts = r.get("public_timestamp")
        link = r.get("link", "")
        if not ts or not link.startswith("/"):
            continue
        try:
            published = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        if published < cutoff:
            continue
        out.append(_item(src, _clean(r.get("title", "")), "https://www.gov.uk" + link,
                         published, _clean(r.get("description", ""))))
    return out


def _entry_time(entry) -> datetime:
    for attr in ("published_parsed", "updated_parsed"):
        raw = getattr(entry, attr, None)
        if raw:
            try:
                return datetime.fromtimestamp(calendar.timegm(raw), tz=timezone.utc)
            except Exception:
                pass
    return datetime.now(tz=timezone.utc)


def _fetch_feed(src: dict, cutoff: datetime) -> list[dict]:
    is_gnews = src["type"] == "gnews"
    url = _GNEWS.format(q=urllib.parse.quote(src["query"])) if is_gnews else src["url"]
    parsed = feedparser.parse(url, request_headers=_HEADERS)
    out = []
    for entry in parsed.entries[:MAX_ITEMS_PER_SOURCE]:
        link = getattr(entry, "link", "") or ""
        title = _clean(getattr(entry, "title", ""))
        if not link or not title:
            continue
        published = _entry_time(entry)
        if published < cutoff:
            continue
        summary = _clean(getattr(entry, "summary", "") or "")
        if is_gnews:
            # Google News appends " - Publisher" to the headline and its
            # summary is just the headline again.
            title = re.sub(r"\s+-\s+[^-]+$", "", title)
            summary = ""
        out.append(_item(src, title, link, published, summary, fetchable=not is_gnews))
    return out


def _fetch_one(src: dict, cutoff: datetime) -> list[dict]:
    try:
        items = _fetch_govuk(src, cutoff) if src["type"] == "govuk" else _fetch_feed(src, cutoff)
        log.info("  %-28s %d items", src["name"][:28], len(items))
        return items
    except Exception as exc:
        log.warning("Source '%s' failed: %s", src["name"], exc)
        return []


def fetch_all(lookback_days: int) -> list[dict]:
    """Fetch every enabled source in parallel; dedupe by URL; newest first."""
    cutoff = datetime.now(tz=timezone.utc) - timedelta(days=lookback_days)
    items: list[dict] = []
    log.info("Fetching %d sources (last %d days)…", len(SOURCES), lookback_days)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_fetch_one, s, cutoff) for s in SOURCES]
        for f in as_completed(futures):
            items.extend(f.result())
    seen, unique = set(), []
    for it in items:
        if it["id"] not in seen:
            seen.add(it["id"])
            unique.append(it)
    unique.sort(key=lambda i: i["published_iso"], reverse=True)
    return unique
