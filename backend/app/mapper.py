"""
Plain-code mapper: writes/updates active_events.json and appends to events_log.jsonl.
No Gemma here.
"""
import json
import hashlib
import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional

DATA_DIR = Path(__file__).parent.parent / "data"
DATA_DIR.mkdir(exist_ok=True)
ACTIVE_EVENTS_FILE = DATA_DIR / "active_events.json"
EVENTS_LOG_FILE = DATA_DIR / "events_log.jsonl"

# Single source of truth for "is this extraction a real, positive event" — used both
# here (decides whether an event gets written to active_events.json) and by
# main.py's /api/metrics (decides whether a log entry counts as N_positive). These
# were out of sync (0.4 here vs 0.5 in main.py) until this constant was introduced.
POSITIVE_CONFIDENCE_THRESHOLD = 0.4


def _now_iso() -> str:
    return datetime.datetime.utcnow().isoformat() + "Z"


def _parse_iso(s: Optional[str]) -> Optional[datetime.datetime]:
    if not s:
        return None
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:
        return None


def _expires_in(estimated_end: Optional[str]) -> Optional[str]:
    end = _parse_iso(estimated_end)
    if end is None:
        return None
    now = datetime.datetime.utcnow()
    delta = end - now
    if delta.total_seconds() <= 0:
        return "expired"
    h = int(delta.total_seconds() // 3600)
    m = int((delta.total_seconds() % 3600) // 60)
    return f"{h}h {m}m" if h else f"{m}m"


def _load_active() -> List[dict]:
    if not ACTIVE_EVENTS_FILE.exists():
        return []
    with open(ACTIVE_EVENTS_FILE, encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return []


def _save_active(events: List[dict]) -> None:
    with open(ACTIVE_EVENTS_FILE, "w", encoding="utf-8") as f:
        json.dump(events, f, indent=2, ensure_ascii=False)


def update_active_events(
    extract: dict,
    geotag: dict,
    temporal: dict,
    source_type: str,
    raw_text: str,
) -> dict:
    """Write or update entries in active_events.json. Returns the event object."""
    events = _load_active()

    segment_ids = geotag.get("segment_ids", [])
    estimated_end = temporal.get("estimated_end")
    estimated_start = temporal.get("estimated_start", _now_iso())

    # source_hash groups all events that came from the same text+type (same disruption)
    # so the frontend can deduplicate for display purposes
    source_hash = hashlib.md5(
        f"{extract.get('event_type','')}{extract.get('location_raw','')}".encode()
    ).hexdigest()[:12]

    new_events: List[dict] = []
    for seg_id in segment_ids:
        is_temp = source_type in ("SMS", "TEST_SIMULATION")
        temp_expires_at = (datetime.datetime.utcnow() + datetime.timedelta(seconds=45)).isoformat() + "Z" if is_temp else None

        event_obj = {
            "segment_id": seg_id,
            "event_type": extract.get("event_type", "OTHER"),
            "location_raw": extract.get("location_raw", ""),
            "is_future_warning": extract.get("is_future_warning", False),
            "is_negation": extract.get("is_negation", False),
            "confidence": extract.get("confidence", 0.0),
            "geocode_confidence": geotag.get("geocode_confidence", 0.0),
            "source_type": source_type,
            "raw_text": raw_text[:500],
            "estimated_start": estimated_start,
            "estimated_end": estimated_end,
            "basis": temporal.get("basis", "typical"),
            "expires_in": _expires_in(estimated_end),
            "source_hash": source_hash,
            "lat_override": geotag.get("lat"),
            "lon_override": geotag.get("lon"),
            "updated_at": _now_iso(),
            "is_temp": is_temp,
            "temp_expires_at": temp_expires_at,
            "route_geometry": geotag.get("route_geometry", []),
        }

        # Remove old entry for same segment if it exists, then add new
        events = [e for e in events if e.get("segment_id") != seg_id]
        if not extract.get("is_negation", False) and extract.get("confidence", 0) >= POSITIVE_CONFIDENCE_THRESHOLD:
            events.append(event_obj)
            new_events.append(event_obj)

    _save_active(events)
    return new_events[0] if new_events else {
        "segment_ids": segment_ids,
        "is_negation": extract.get("is_negation"),
        "confidence": extract.get("confidence"),
        "note": "no event written (negation or low confidence)",
    }


def append_log(
    raw_text: str,
    source_type: str,
    extract: dict,
    geotag: dict,
    temporal: dict,
) -> None:
    """Append one line to events_log.jsonl."""
    entry = {
        "ts": _now_iso(),
        "source_type": source_type,
        "text": raw_text[:500],
        "extract_result": extract,
        "geotag_result": geotag,
        "temporal_result": temporal,
    }
    with open(EVENTS_LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
