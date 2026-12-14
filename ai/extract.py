"""
ai/extract.py — Turn a relevant item into one or more tracked developments.

For each item Claude writes a short headline and summary in its own words,
places the development in the presidency's structure (track and group), tags
the themes, grades how far it has got (signal / proposal / agreed), and says
which UK sectors it matters to and whether that is an opportunity or a risk.

It is also shown the developments already recorded so that a second article
about the same thing is attached to the existing entry instead of repeated.
"""

import json
import logging
import os
import re
from typing import Optional

import anthropic

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import (
    EXTRACT_MODEL, IMPACT_LEVELS, SECTORS, STAKEHOLDERS, STATUS_DESCRIPTIONS,
    STATUS_LEVELS, THEMES, TRACKS,
)

log = logging.getLogger(__name__)

_SYSTEM = """\
You maintain a tracker of the UK's 2027 G20 presidency for Bradshaw Advisory,
a British public affairs and economics consultancy. Its readers are senior
people in business who want to know what is happening in the G20 and what it
could mean for their sector.

From the item provided, record the DEVELOPMENTS it reports: things that have
happened, been proposed or been decided in or around the G20. Most items
contain one. Record at most three, and only where they are genuinely separate.
If the item contains nothing substantive about the G20, return an empty list.

HOW TO WRITE
- British English. Plain, direct and factual, in the register of a good
  briefing note. No hype, no adjectives doing the work of facts, no
  rhetorical questions, no "landmark", "pivotal", "game-changing" or similar.
- Write in your own words. Do not copy sentences from the source.
- Report only what the source supports. Attribute claims ("the CBI says",
  "the Prime Minister said"). Do not speculate about outcomes.
- headline: at most 14 words, says what happened.
- summary: two or three sentences. What happened, who did it, and why it
  matters to the presidency.

HOW TO CLASSIFY

track - one id:
{tracks}

group - where the development clearly belongs to one of a track's groups, the
group's name exactly as listed; otherwise "".

themes - one to three ids, most relevant first:
{themes}

status - how far it has got:
{status}

sectors - the UK sectors this most matters to (none, or up to four). For each
give the sector id, whether it is an "opportunity", a "risk" or "mixed" for
firms in that sector, and one plain sentence saying why. Only include a sector
where the link is real and specific. Sector ids:
{sectors}

stakeholders - names from this list that the item shows to be involved (use
the name exactly as written): {stakeholders}

engagement - true only if there is a live way for businesses to take part or
respond: a consultation, call for evidence, B20 task force or similar. If
true, say what it is in engagement_note; otherwise "".

duplicate_of - you will be given developments ALREADY RECORDED. If this item
reports the same development as one of them (the same event or announcement,
not merely the same topic), give that entry's id here and leave the other
fields minimal. Otherwise "".

OUTPUT
Respond with ONLY valid JSON:
{{"developments": [{{
  "headline": "", "summary": "", "track": "", "group": "",
  "themes": [], "status": "",
  "sectors": [{{"id": "", "impact": "", "note": ""}}],
  "stakeholders": [], "engagement": false, "engagement_note": "",
  "duplicate_of": ""
}}]}}
"""


def _build_system() -> str:
    tracks = "\n".join(
        f"- {t['id']}: {t['name']}" + (f" (groups: {'; '.join(t['groups'])})" if t["groups"] else "")
        for t in TRACKS
    )
    themes = "\n".join(f"- {t['id']}: {t['name']} - {t['description']}" for t in THEMES)
    status = "\n".join(f"- {s}: {STATUS_DESCRIPTIONS[s]}" for s in STATUS_LEVELS)
    sectors = "\n".join(f"- {s['id']}: {s['name']}" for s in SECTORS)
    people = ", ".join(s["name"] for s in STAKEHOLDERS)
    return _SYSTEM.format(tracks=tracks, themes=themes, status=status,
                          sectors=sectors, stakeholders=people)


_SYSTEM_PROMPT = _build_system()

_TRACK_IDS = {t["id"] for t in TRACKS}
_GROUPS = {t["id"]: set(t["groups"]) for t in TRACKS}
_THEME_IDS = {t["id"] for t in THEMES}
_SECTOR_IDS = {s["id"] for s in SECTORS}
_PEOPLE = {s["name"] for s in STAKEHOLDERS}


def _parse(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\n?|\n?```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        if match:
            return json.loads(re.sub(r",\s*([}\]])", r"\1", match.group()))
        raise


def _text(msg) -> str:
    """The reply's text, skipping any thinking blocks the model returns first."""
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _clean(raw: dict, known_ids: set) -> list[dict]:
    out = []
    for d in (raw.get("developments") or [])[:3]:
        if not isinstance(d, dict):
            continue
        dup = (d.get("duplicate_of") or "").strip()
        if dup and dup in known_ids:
            out.append({"duplicate_of": dup})
            continue
        headline = (d.get("headline") or "").strip()
        summary = (d.get("summary") or "").strip()
        track = (d.get("track") or "").strip()
        if not headline or not summary or track not in _TRACK_IDS:
            continue
        status = (d.get("status") or "").strip().lower()
        if status not in STATUS_LEVELS:
            status = "signal"
        group = (d.get("group") or "").strip()
        if group not in _GROUPS.get(track, set()):
            group = ""
        themes = [t for t in (d.get("themes") or []) if t in _THEME_IDS][:3]
        sectors = []
        for s in (d.get("sectors") or [])[:4]:
            if isinstance(s, dict) and s.get("id") in _SECTOR_IDS:
                impact = (s.get("impact") or "").lower()
                sectors.append({
                    "id": s["id"],
                    "impact": impact if impact in IMPACT_LEVELS else "mixed",
                    "note": (s.get("note") or "").strip(),
                })
        out.append({
            "headline": headline,
            "summary": summary,
            "track": track,
            "group": group,
            "themes": themes,
            "status": status,
            "sectors": sectors,
            "stakeholders": [p for p in (d.get("stakeholders") or []) if p in _PEOPLE],
            "engagement": bool(d.get("engagement")),
            "engagement_note": (d.get("engagement_note") or "").strip(),
        })
    return out


def extract(item: dict, recorded: list[dict], client=None) -> Optional[list[dict]]:
    """
    Extract developments from one item. `recorded` is a list of
    {"id", "headline", "date"} for entries already in the store.

    Returns a list (possibly empty), or None if the call failed and the item
    should be retried on a later scan.
    """
    client = client or anthropic.Anthropic(
        api_key=os.environ.get("ANTHROPIC_API_KEY"), timeout=120.0, max_retries=2)
    already = "\n".join(f"- [{r['id']}] {r['date'][:10]} {r['headline']}" for r in recorded[:60]) or "(none yet)"
    text = (item.get("body") or item.get("summary") or "")[:7000]
    prompt = (
        f"ALREADY RECORDED\n{already}\n\n"
        f"ITEM\nSource: {item['source']}\nPublished: {item['published_iso'][:10]}\n"
        f"Title: {item['title']}\nText: {text or '(headline only)'}"
    )
    try:
        msg = client.messages.create(
            model=EXTRACT_MODEL, max_tokens=8000, system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
        )
        return _clean(_parse(_text(msg)), {r["id"] for r in recorded})
    except Exception as exc:
        log.error("Extraction failed for %s (will retry next scan): %s", item.get("url"), exc)
        return None
