"""
ai/filter.py — Cheap first pass: is this item substantively about the G20?

Plenty of pages mention the G20 in passing ("...the UK's G20 partners...").
This screen keeps only items that tell you something about the G20 process,
the UK presidency or what the G20 is being asked to do. The extraction step
does the careful work.
"""

import json
import logging
import os
import re
from typing import Optional

import anthropic

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import FILTER_MODEL

log = logging.getLogger(__name__)

BATCH_SIZE = 25

_SYSTEM = """\
You screen news items, government pages and think-tank pieces for a tracker of
the UK's 2027 G20 presidency. It is read by businesses who want to know what
the G20 is doing and what it could mean for them.

For each item answer: does it tell the reader something substantive about
- the G20 process (summits, Sherpa or Finance Track, working groups,
  ministerial meetings, engagement groups such as the B20), or
- the UK presidency (priorities, appointments, dates, venues, plans), or
- a policy the G20 is being asked to act on, or has acted on?

Keep (true): announcements, appointments, proposals, communiques, analysis of
what the presidency should or will do, business or civil-society
recommendations to the G20, summit outcomes.

Drop (false): passing mentions of the G20 in a piece about something else;
routine pages that merely list G20 countries; pure colour or protest coverage
with no policy content; anything not really about the G20.

Respond with ONLY a JSON array, one object per item:
  {"id": "<copy exactly>", "relevant": true|false}
"""


def _parse(text: str) -> list[dict]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\n?|\n?```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\[.*\]", text, re.S)
        return json.loads(match.group()) if match else []


def _text(msg) -> str:
    """The reply's text, skipping any thinking blocks the model returns first."""
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _compact(item: dict) -> str:
    text = (item.get("body") or item.get("summary") or "")[:1200]
    return (f"ID: {item['id']}\nSource: {item['source']}\n"
            f"Title: {item['title']}\nText: {text}")


def screen(items: list[dict]) -> Optional[dict]:
    """
    Return {item_id: bool} for the items Claude gave a verdict on.
    Items missing from the result (for example because the API call failed)
    have not been judged and should be retried on a later scan.
    """
    if not items:
        return {}
    client = anthropic.Anthropic(
        api_key=os.environ.get("ANTHROPIC_API_KEY"), timeout=120.0, max_retries=2)
    verdicts: dict = {}
    for start in range(0, len(items), BATCH_SIZE):
        batch = items[start:start + BATCH_SIZE]
        prompt = "\n\n".join(_compact(i) for i in batch)
        try:
            msg = client.messages.create(
                model=FILTER_MODEL, max_tokens=8000, system=_SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )
            for row in _parse(_text(msg)):
                if isinstance(row, dict) and row.get("id"):
                    verdicts[row["id"]] = bool(row.get("relevant"))
        except Exception as exc:
            log.error("Filter batch failed (will retry next scan): %s", exc)
    kept = sum(1 for v in verdicts.values() if v)
    log.info("Filter: %d judged, %d relevant", len(verdicts), kept)
    return verdicts
