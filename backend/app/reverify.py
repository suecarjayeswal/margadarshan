"""
whatever's in that file — no endpoint change needed, just read the new field).

**Field name coordination note for Lane A**: the field is `reverify_suggestion`
(an object: {action, target, reason, generated_at}, or absent if the event isn't
due for reverify yet). If you'd rather a different name, this file is the only
place it needs to change — see prompts/lane-B-STATUS.md.

Human-in-the-loop by design: this suggests where a human should look/call. It
never autonomously contacts anyone or triggers a scrape mid-flow.

Run via `python -m app.reverify` from backend/, or wire into whatever
cron/poll loop Lane A adds.
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from app.gemma_client import call_gemma
from app.gazetteer import gazetteer

DATA_DIR = Path(__file__).parent.parent / "data"
ACTIVE_EVENTS_FILE = DATA_DIR / "active_events.json"
REPO_ROOT = Path(__file__).resolve().parents[2]
CONTACT_DIRECTORY_CSV = REPO_ROOT / "prompts" / "lane-D-output" / "contact_directory.csv"

REVERIFY_ESCALATION_HOURS = 6  # for events with estimated_end == null

REVERIFY_SYSTEM = """You are helping a road-disruption monitoring system in Nepal decide \
what to do about an active event that is overdue for a status check — it either passed \
its estimated clearance time, or has been open 6+ hours with no known end time and no \
update since.

Given the event details, decide ONE of:
- "CHECK_SOURCE" — re-check the original source (gov site / FB page) for an update
- "CHECK_WEATHER" — check current weather/hydrology data (appropriate for FLOOD/HEAVY_RAIN \
  events where conditions may have changed)
- "CONTACT" — suggest contacting a specific authoritative office (only when the event is \
  a landslide, flood or other serious disruption that's gone unusually long without \
  update, and only when a contact target is plausible for this location)

Report: action, target (a specific source name / weather service / contact office - be \
concrete, not generic), and reason (one sentence, reference the actual time-since-open or \
time-since-expected-clear and the event type).

IMPORTANT: you are suggesting where a HUMAN should look next. You are not contacting \
anyone or scraping anything yourself."""

REVERIFY_SCHEMA = {
    "function": {
        "name": "report_reverify_action",
        "description": "Report the suggested next check/contact action for an overdue event.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["CHECK_SOURCE", "CHECK_WEATHER", "CONTACT"]},
                "target": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["action", "target", "reason"],
        },
    }
}


def _parse_iso(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _load_active_events() -> list[dict]:
    if not ACTIVE_EVENTS_FILE.exists():
        return []
    with open(ACTIVE_EVENTS_FILE, encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return []


def _save_active_events(events: list[dict]) -> None:
    with open(ACTIVE_EVENTS_FILE, "w", encoding="utf-8") as f:
        json.dump(events, f, ensure_ascii=False, indent=2)


def _needs_reverify(event: dict, now: datetime) -> bool:
    if event.get("is_negation"):
        return False  # cleared events aren't "active" in the sense that matters here

    estimated_end = _parse_iso(event.get("estimated_end"))
    if estimated_end is not None:
        return now > estimated_end

    estimated_start = _parse_iso(event.get("estimated_start"))
    if estimated_start is not None:
        return now > estimated_start + timedelta(hours=REVERIFY_ESCALATION_HOURS)

    return False  # no timestamps at all — nothing to compare against, skip rather than guess


_contact_directory_cache: list[dict] | None = None


def _load_contact_directory() -> list[dict]:
    global _contact_directory_cache
    if _contact_directory_cache is not None:
        return _contact_directory_cache
    if not CONTACT_DIRECTORY_CSV.exists():
        _contact_directory_cache = []
        return _contact_directory_cache
    with open(CONTACT_DIRECTORY_CSV, encoding="utf-8", newline="") as f:
        _contact_directory_cache = list(csv.DictReader(f))
    return _contact_directory_cache


def _lookup_contact_for_place(location_raw: str) -> str:
    """Best-effort: resolve location_raw's district via the gazetteer, then find a
    matching row in contact_directory.csv. Falls back to an explicit placeholder,
    clearly marked, if either lookup misses."""
    directory = _load_contact_directory()
    if not directory:
        return "[PLACEHOLDER — confirm before using in demo] DoR Division Road Office, nearest to event"

    match = gazetteer.fuzzy_lookup(location_raw)
    district = match["district"] if match else None

    if district:
        for row in directory:
            if row.get("district", "").lower() == district.lower():
                target = f"{row['office_name']}, {row['phone']}"
                if "PLACEHOLDER" in row.get("notes", "") or "XXXXXX" in row.get("phone", ""):
                    target += " [PLACEHOLDER — confirm before using in demo]"
                return target

    # no district match — use the national fallback row if present
    for row in directory:
        if row.get("district", "").lower() == "national":
            return f"{row['office_name']}, {row['phone']} [PLACEHOLDER — confirm before using in demo]"

    return "[PLACEHOLDER — confirm before using in demo] DoR Division Road Office, nearest to event"


async def _reverify_one(event: dict) -> dict:
    user_msg = (
        f"event_type: {event.get('event_type')}\n"
        f"location_raw: {event.get('location_raw')}\n"
        f"segment_id: {event.get('segment_id')}\n"
        f"source_type: {event.get('source_type')}\n"
        f"estimated_start: {event.get('estimated_start')}\n"
        f"estimated_end: {event.get('estimated_end')}\n"
        f"basis: {event.get('basis')}\n"
        f"confidence: {event.get('confidence')}\n"
        f"updated_at: {event.get('updated_at')}"
    )
    result = await call_gemma(REVERIFY_SYSTEM, user_msg, tool_schemas=[REVERIFY_SCHEMA], temperature=0.2)

    if result.get("tool_calls"):
        args = result["tool_calls"][0]["arguments"]
    elif result.get("parsed_json"):
        args = result["parsed_json"]
    else:
        args = {
            "action": "CHECK_SOURCE",
            "target": event.get("source_type", "original source"),
            "reason": "Gemma call returned no structured result — default fallback action.",
        }

    if args.get("action") == "CONTACT":
        args["target"] = _lookup_contact_for_place(event.get("location_raw", ""))

    return {
        "action": args.get("action", "CHECK_SOURCE"),
        "target": args.get("target", ""),
        "reason": args.get("reason", ""),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


async def run_reverify() -> dict:
    events = _load_active_events()
    now = datetime.now(timezone.utc)

    due = [e for e in events if _needs_reverify(e, now)]
    checked = 0
    for event in due:
        suggestion = await _reverify_one(event)
        event["reverify_suggestion"] = suggestion
        checked += 1

    if due:
        _save_active_events(events)

    return {
        "total_active_events": len(events),
        "events_due_for_reverify": len(due),
        "events_checked": checked,
    }


if __name__ == "__main__":
    import asyncio
    summary = asyncio.run(run_reverify())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
