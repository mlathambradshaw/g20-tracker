"""
feeds/article_text.py — Fetch the body text of a page.

Feed summaries are usually a headline and a line of standfirst, which is not
enough to judge what a development means. For each candidate item we fetch the
page and pull the readable text. GOV.UK pages come from the GOV.UK content
API (clean text and an exact publication date); everything else is fetched as
HTML. Failures degrade to the feed summary.
"""

import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

import requests

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import PAYWALLED_DOMAINS

log = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/json",
    "Accept-Language": "en-GB,en;q=0.9",
}
_TIMEOUT = 12
_MAX_WORKERS = 8
_MIN_BODY = 300
_MAX_BODY = 7000

_SCRIPT_RE = re.compile(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", re.I | re.S)
_P_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

try:
    from bs4 import BeautifulSoup
    _HAVE_BS4 = True
except Exception:
    _HAVE_BS4 = False


def _strip(html: str) -> str:
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", html or "")).strip()


def _is_paywalled(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in PAYWALLED_DOMAINS)


def _extract_body(html: str) -> str:
    if _HAVE_BS4:
        try:
            soup = BeautifulSoup(html, "html.parser")
            for tag in soup(["script", "style", "noscript", "aside", "figure", "nav", "footer"]):
                tag.decompose()
            root = soup.find("article") or soup.find("main") or soup
            paras = [p.get_text(" ", strip=True) for p in root.find_all("p")]
            return _WS_RE.sub(" ", " ".join(p for p in paras if len(p) > 40)).strip()[:_MAX_BODY]
        except Exception:
            pass
    html = _SCRIPT_RE.sub(" ", html)
    paras = [_strip(m.group(1)) for m in _P_RE.finditer(html)]
    return " ".join(p for p in paras if len(p) > 40)[:_MAX_BODY]


def fetch_govuk(url: str) -> tuple[str, str]:
    """Return (body text, first published ISO date) for a GOV.UK page."""
    path = urlparse(url).path
    r = requests.get("https://www.gov.uk/api/content" + path, headers=_HEADERS, timeout=_TIMEOUT)
    if r.status_code != 200:
        return "", ""
    data = r.json()
    details = data.get("details") or {}
    body = details.get("body") or ""
    if isinstance(body, list):  # some formats give a list of {content_type, content}
        body = next((b.get("content", "") for b in body
                     if isinstance(b, dict) and b.get("content_type") == "text/html"), "")
    text = " ".join(x for x in [data.get("description") or "", _strip(body)] if x)
    return text[:_MAX_BODY], (data.get("first_published_at") or "")


def fetch_text(url: str) -> tuple[str, str]:
    """Return (body text, published ISO date or '') for any page."""
    if not url or _is_paywalled(url):
        return "", ""
    try:
        if (urlparse(url).hostname or "").endswith("gov.uk") and "/government/" in url:
            return fetch_govuk(url)
        r = requests.get(url, headers=_HEADERS, timeout=_TIMEOUT)
        if r.status_code != 200 or "html" not in r.headers.get("Content-Type", ""):
            return "", ""
        body = _extract_body(r.text)
        return (body if len(body) >= _MIN_BODY else ""), ""
    except Exception as exc:
        log.debug("Fetch failed for %s: %s", url, exc)
        return "", ""


def enrich(items: list[dict]) -> list[dict]:
    """Add 'body' to each fetchable item, in place."""
    targets = [i for i in items if i.get("fetchable", True)]
    if not targets:
        return items
    got = 0
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        futures = {pool.submit(fetch_text, i["url"]): i for i in targets}
        for fut in as_completed(futures):
            item = futures[fut]
            try:
                body, published = fut.result()
            except Exception:
                body, published = "", ""
            if body:
                item["body"] = body
                got += 1
            if published:
                item["published_iso"] = published
    log.info("Full text retrieved for %d/%d items", got, len(targets))
    return items
