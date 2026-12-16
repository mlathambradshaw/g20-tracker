"""
app.py — Flask web application for the G20 Tracker.

A read-only tracker of the UK's 2027 G20 presidency, built as a companion to
the Burnham Tracker and deployed the same way (Railway, gunicorn, Redis).

Pipeline:  fetch sources -> keyword check -> fetch page text -> Claude screen
           -> Claude extraction -> store developments (Redis).

Nothing a visitor does calls the Anthropic API. Scans run on a timer in the
background, and each page is only ever screened and extracted once.
"""

import hashlib
import json
import logging
import mimetypes
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Optional

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, send_from_directory

load_dotenv(override=True)

from ai.extract import extract                      # noqa: E402
from ai.filter import screen                        # noqa: E402
from config import (                                # noqa: E402
    BACKFILL_DAYS, BURNHAM_TRACKER_URL, CONTACT_EMAIL, KEY_DATES, KEYWORDS,
    LOOKBACK_DAYS, MAX_NEW_ITEMS_PER_SCAN, PHASES, SECTORS, SEEDS,
    STAKEHOLDERS, STATUS_LEVELS, SUMMIT_DATE, THEMES, TRACKS, TRACKS_CONFIRMED,
    TRACKS_NOTE,
)
from feeds.article_text import enrich               # noqa: E402
from feeds.sources import fetch_all, item_id        # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

mimetypes.add_type("image/webp", ".webp")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "g20-dev-key-change-in-prod")

# ---------------------------------------------------------------------------
# Storage: Redis in production, a local JSON file or memory otherwise.
# All keys are prefixed "g20:" so this can share a Redis database with the
# Burnham Tracker without the two touching each other's data.
# ---------------------------------------------------------------------------

try:
    import redis as redis_lib
    _redis_url = os.environ.get("REDIS_URL", "")
    if _redis_url:
        _redis = redis_lib.from_url(
            _redis_url, decode_responses=True,
            socket_connect_timeout=5, socket_timeout=5,
        )
        _redis.ping()
        log.info("Redis connected")
    else:
        _redis = None
        log.info("No REDIS_URL - using local store")
except Exception as exc:
    _redis = None
    log.warning("Redis unavailable (%s) - using local store", exc)

_local: dict = {}
_LOCAL_STORE_FILE = os.environ.get("LOCAL_STORE_FILE", "")
if not _redis and _LOCAL_STORE_FILE and os.path.exists(_LOCAL_STORE_FILE):
    try:
        with open(_LOCAL_STORE_FILE) as _f:
            _local.update(json.load(_f))
        log.info("Loaded local store (%d keys)", len(_local))
    except Exception as _exc:
        log.warning("Could not load local store: %s", _exc)

_DEVS_KEY = "g20:developments"
_META_KEY = "g20:meta"
_SEEN_TTL = 90 * 24 * 3600
_MAX_DEVS = 800


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _get(key: str) -> Optional[str]:
    try:
        return _redis.get(key) if _redis else _local.get(key)
    except Exception:
        return None


def _set(key: str, value: str, ttl: Optional[int] = None) -> None:
    try:
        if _redis:
            _redis.setex(key, ttl, value) if ttl else _redis.set(key, value)
        else:
            _local[key] = value
            if _LOCAL_STORE_FILE:
                with open(_LOCAL_STORE_FILE, "w") as f:
                    json.dump(_local, f)
    except Exception as exc:
        log.debug("Store write failed: %s", exc)


def _seen_key(url: str) -> str:
    return "g20:seen:" + hashlib.md5(url.encode()).hexdigest()[:16]


def _is_seen(url: str) -> bool:
    return _get(_seen_key(url)) is not None


def _mark_seen(url: str) -> None:
    _set(_seen_key(url), "1", _SEEN_TTL)


def _load_devs() -> list[dict]:
    raw = _get(_DEVS_KEY)
    try:
        return json.loads(raw) if raw else []
    except json.JSONDecodeError:
        return []


def _save_devs(devs: list[dict]) -> None:
    devs = sorted(devs, key=lambda d: d.get("date", ""), reverse=True)
    _set(_DEVS_KEY, json.dumps(devs[:_MAX_DEVS]))


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

_scan_running = {"on": False}


def _has_keyword(*parts: str) -> bool:
    text = " ".join(p or "" for p in parts).lower()
    return any(k in text for k in KEYWORDS)


def _make_record(item: dict, d: dict) -> dict:
    return {
        "id": hashlib.md5(f"{item['url']}|{d['headline']}".encode()).hexdigest()[:12],
        **d,
        "source": item["source"],
        "category": item.get("category", "media"),
        "url": item["url"],
        "date": item["published_iso"],
        "captured_iso": _now_iso(),
        "more_sources": [],
    }


def _process(items: list[dict]) -> int:
    """Run extraction on screened items, one at a time. Returns new entries."""
    added = 0
    for item in items:
        devs = _load_devs()
        recorded = [{"id": d["id"], "headline": d["headline"], "date": d["date"]} for d in devs]
        result = extract(item, recorded)
        if result is None:          # API failure: leave unseen so it is retried
            continue
        by_id = {d["id"]: d for d in devs}
        for d in result:
            dup = d.get("duplicate_of")
            if dup:
                existing = by_id.get(dup)
                if existing and existing["url"] != item["url"] and \
                        all(m["url"] != item["url"] for m in existing["more_sources"]):
                    existing["more_sources"] = (existing["more_sources"] + [
                        {"source": item["source"], "url": item["url"]}])[:6]
                continue
            rec = _make_record(item, d)
            if rec["id"] not in by_id:
                by_id[rec["id"]] = rec
                added += 1
        _save_devs(list(by_id.values()))
        _mark_seen(item["url"])
    return added


def _seed_items() -> list[dict]:
    items = []
    for s in SEEDS:
        if _is_seen(s["url"]):
            continue
        slug = s["url"].rstrip("/").rsplit("/", 1)[-1]
        items.append({
            "id": item_id(s["url"]),
            "title": re.sub(r"[-_]+", " ", slug).capitalize(),
            "url": s["url"],
            "source": s.get("source", "Source"),
            "category": "official" if "gov.uk" in s["url"] else "media",
            "published_iso": s.get("date", _now_iso()[:10]) + "T09:00:00+00:00",
            "summary": "",
            "focused": True,
            "fetchable": True,
        })
    return items


def run_scan() -> int:
    """One full scan. Returns the number of new developments recorded."""
    added = 0

    # 1. Read any seed pages not yet processed, so the site does not open empty.
    seeds = _seed_items()           # only those not yet dealt with
    if seeds:
        seeds = [s for s in enrich(seeds) if s.get("body")]
        log.info("Seeding from %d pages", len(seeds))
        added += _process(sorted(seeds, key=lambda s: s["published_iso"]))

    # 2. Fetch every source and drop what we have already dealt with.
    first_run = not _get(_META_KEY)
    raw = fetch_all(BACKFILL_DAYS if first_run else LOOKBACK_DAYS)
    new = [i for i in raw if not _is_seen(i["url"])]
    log.info("%d items fetched, %d not seen before", len(raw), len(new))

    # 3. Keyword check. GOV.UK search matches loosely, so those pages are
    #    fetched first and checked against their full text.
    govuk = [i for i in new if i["url"].startswith("https://www.gov.uk/")]
    others = [i for i in new if not i["url"].startswith("https://www.gov.uk/")]
    enrich(govuk)
    candidates = []
    for i in govuk:
        if _has_keyword(i["title"], i["summary"], i.get("body", "")):
            candidates.append(i)
        else:
            _mark_seen(i["url"])
    for i in others:
        if i["focused"] or _has_keyword(i["title"], i["summary"]):
            candidates.append(i)
        else:
            _mark_seen(i["url"])
    candidates = candidates[:MAX_NEW_ITEMS_PER_SCAN]
    enrich([i for i in candidates if not i.get("body")])
    log.info("%d candidates after keyword check", len(candidates))

    # 4. Claude screen, then extraction for what passes.
    verdicts = screen(candidates)
    relevant = []
    for i in candidates:
        v = verdicts.get(i["id"])
        if v is True:
            relevant.append(i)
        elif v is False:
            _mark_seen(i["url"])
    added += _process(sorted(relevant, key=lambda r: r["published_iso"]))

    _set(_META_KEY, json.dumps({"last_run": _now_iso()}))
    log.info("Scan complete - %d new developments", added)
    return added


def _guarded_scan() -> None:
    if _scan_running["on"]:
        return
    _scan_running["on"] = True
    try:
        run_scan()
    except Exception as exc:
        log.error("Scan failed: %s", exc, exc_info=True)
    finally:
        _scan_running["on"] = False


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

_HIDDEN = {h.strip() for h in os.environ.get("HIDDEN_IDS", "").split(",") if h.strip()}


def _dashboard_data() -> dict:
    devs = [d for d in _load_devs() if d["id"] not in _HIDDEN]
    mentions = {s["name"]: 0 for s in STAKEHOLDERS}
    for d in devs:
        for name in d.get("stakeholders", []):
            if name in mentions:
                mentions[name] += 1
    meta_raw = _get(_META_KEY)
    meta = json.loads(meta_raw) if meta_raw else {}
    return {
        "developments": devs,
        "themes": THEMES,
        "tracks": TRACKS,
        "tracks_confirmed": TRACKS_CONFIRMED,
        "tracks_note": TRACKS_NOTE,
        "sectors": SECTORS,
        "stakeholders": [
            {k: s[k] for k in ("name", "role", "group", "why", "source_url")} | {"mentions": mentions[s["name"]]}
            for s in STAKEHOLDERS
        ],
        "status_levels": STATUS_LEVELS,
        "phases": PHASES,
        "key_dates": KEY_DATES,
        "summit_date": SUMMIT_DATE,
        "meta": {"last_run": meta.get("last_run"), "total": len(devs)},
    }


def _asset_version() -> str:
    """Short hash of the stylesheet and script, so browsers fetch new copies after a deploy."""
    h = hashlib.md5()
    for name in ("styles.css", "app.js"):
        try:
            with open(os.path.join(app.static_folder, name), "rb") as f:
                h.update(f.read())
        except OSError:
            pass
    return h.hexdigest()[:10]


_ASSET_VERSION = _asset_version()


@app.route("/")
def index():
    return render_template(
        "g20.html",
        data=_dashboard_data(),
        asset_version=_ASSET_VERSION,
        burnham_url=BURNHAM_TRACKER_URL,
        contact_email=CONTACT_EMAIL,
    )


@app.route("/api/g20-data")
def api_data():
    try:
        return jsonify(_dashboard_data())
    except Exception as exc:
        log.error("Error building data: %s", exc, exc_info=True)
        return jsonify({"error": "Failed to build data."}), 500


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(app.static_folder, "favicon.ico", mimetype="image/x-icon")


@app.route("/healthz")
def healthz():
    return "ok"


# ---------------------------------------------------------------------------
# Background refresh
# ---------------------------------------------------------------------------

_REFRESH_HOURS = float(os.environ.get("REFRESH_INTERVAL_HOURS", "8"))


def _background_loop() -> None:
    time.sleep(5)
    _guarded_scan()
    log.info("Background refresh every %.0f hours", _REFRESH_HOURS)
    while True:
        time.sleep(_REFRESH_HOURS * 3600)
        _guarded_scan()


if os.environ.get("WERKZEUG_RUN_MAIN") != "true" \
        and os.environ.get("RUN_STARTUP_SCAN", "1") == "1":
    threading.Thread(target=_background_loop, daemon=True).start()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    log.info("Starting G20 Tracker on port %d", port)
    app.run(host="0.0.0.0", port=port, debug=False)
