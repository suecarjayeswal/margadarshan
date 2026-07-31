"""
G_use_improveFilter — batch, periodic (run once at the end of an ingestion cycle,
not per-item). Reads the day's events_log.jsonl (every extraction call, both
positive and negative/low-confidence), asks Gemma to propose gazetteer alias
candidates, and writes them to gazetteer_candidates.json.

This is a proposal-only step. Candidates are NEVER auto-merged into the live
gazetteer (prompts/lane-D-output/gazetteer_seed.json) — a human clicks confirm
per 00-MVP-BRIEF.md §2. To promote a confirmed candidate, hand-add it to
gazetteer_seed.json's "entries" list and call gazetteer.reload().

Run directly: `python -m app.improve_filter` from backend/, or call
run_improve_filter() from a scheduled/periodic task.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.gemma_client import call_gemma
from app.gazetteer import gazetteer

DATA_DIR = Path(__file__).parent.parent / "data"
EVENTS_LOG_FILE = DATA_DIR / "events_log.jsonl"
CANDIDATES_FILE = DATA_DIR / "gazetteer_candidates.json"

MAX_LOG_ENTRIES_PER_BATCH = 200  # keep the prompt bounded even on a busy day

IMPROVE_FILTER_SYSTEM = """You are helping improve a gazetteer (place-name lookup table) \
for a Nepali road-disruption monitoring system. You will be shown a batch of extraction \
log entries — each one is a raw text plus the location string the extraction model \
pulled out of it (location_raw), which may be a transliteration variant, misspelling, \
informal name, or landmark reference the gazetteer doesn't yet cover well.

Your job: propose gazetteer ALIAS CANDIDATES — surface forms (as they actually appeared \
in the text) that should map to a canonical corridor place name, so future extractions \
resolve faster and more accurately. Only propose a candidate when you're reasonably \
confident of the canonical place it refers to; when in doubt, propose it anyway but with \
a lower confidence score rather than skipping it — a human reviews every candidate before \
it's merged, so recall matters more than precision here.

Known canonical places on this corridor (Kathmandu-Butwal): Kathmandu, Kalanki, Thankot, \
Naubise, Galchhi, Malekhu, Benighat, Mugling, Narayanghat, Gaidakot, Kawasoti, Ramnagar, \
Butwal, Marsyangdi River, Trishuli River, Prithvi Highway, Mahendra Highway.

For each candidate, report: surface_form (exact string as seen), canonical_place, \
district (if known, else null), confidence (0.0-1.0)."""

IMPROVE_FILTER_SCHEMA = {
    "function": {
        "name": "report_gazetteer_candidates",
        "description": "Report candidate gazetteer alias rows found in this batch of log entries.",
        "parameters": {
            "type": "object",
            "properties": {
                "candidates": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "surface_form": {"type": "string"},
                            "canonical_place": {"type": "string"},
                            "district": {"type": "string"},
                            "confidence": {"type": "number"},
                        },
                        "required": ["surface_form", "canonical_place", "confidence"],
                    },
                }
            },
            "required": ["candidates"],
        },
    }
}


def _load_log_entries(hours: int = 24) -> list[dict]:
    if not EVENTS_LOG_FILE.exists():
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    entries = []
    with open(EVENTS_LOG_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            try:
                ts = datetime.fromisoformat(entry.get("ts", "").replace("Z", "+00:00"))
                if ts < cutoff:
                    continue
            except Exception:
                pass  # keep entries with unparseable timestamps rather than drop silently
            entries.append(entry)
    return entries[-MAX_LOG_ENTRIES_PER_BATCH:]


def _entries_worth_reviewing(entries: list[dict]) -> list[dict]:
    """Filter to entries where the gazetteer's offline lookup didn't confidently
    resolve location_raw — these are exactly the misses that should drive new
    alias candidates. Entries with no location_raw at all are skipped."""
    worth_it = []
    for e in entries:
        location_raw = (e.get("extract_result") or {}).get("location_raw", "").strip()
        if not location_raw:
            continue
        match = gazetteer.fuzzy_lookup(location_raw)
        if match is None or match["score"] < 90:
            worth_it.append(e)
    return worth_it


def _build_batch_prompt(entries: list[dict]) -> str:
    lines = []
    for i, e in enumerate(entries, 1):
        extract = e.get("extract_result") or {}
        lines.append(
            f"{i}. text: {e.get('text', '')!r}\n"
            f"   location_raw: {extract.get('location_raw', '')!r}\n"
            f"   event_type: {extract.get('event_type', '')!r}  "
            f"confidence: {extract.get('confidence', 0)}  "
            f"is_negation: {extract.get('is_negation', False)}"
        )
    return "\n".join(lines)


async def run_improve_filter(hours: int = 24) -> dict:
    """Runs one batch Gemma call over recent events_log.jsonl entries and writes
    proposals to gazetteer_candidates.json. Returns the written payload."""
    all_entries = _load_log_entries(hours=hours)
    review_entries = _entries_worth_reviewing(all_entries)

    if not review_entries:
        payload = {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "log_entries_considered": len(all_entries),
            "log_entries_needing_review": 0,
            "candidates": [],
            "note": "No log entries with poorly-resolved location_raw in this window — "
                    "either events_log.jsonl is empty/small, or the current gazetteer "
                    "already covers everything seen.",
        }
        _write_candidates(payload)
        return payload

    prompt = _build_batch_prompt(review_entries)
    result = await call_gemma(
        IMPROVE_FILTER_SYSTEM,
        prompt,
        tool_schemas=[IMPROVE_FILTER_SCHEMA],
        temperature=0.1,
    )

    candidates = []
    if result.get("tool_calls"):
        candidates = result["tool_calls"][0]["arguments"].get("candidates", [])
    elif result.get("parsed_json"):
        candidates = result["parsed_json"].get("candidates", [])

    payload = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "log_entries_considered": len(all_entries),
        "log_entries_needing_review": len(review_entries),
        "candidates": candidates,
        "note": "Proposal only — NOT auto-merged into the live gazetteer. A human "
                "confirms each row, then hand-adds it to "
                "prompts/lane-D-output/gazetteer_seed.json.",
    }
    _write_candidates(payload)
    return payload


def _write_candidates(payload: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(CANDIDATES_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    import asyncio
    result = asyncio.run(run_improve_filter())
    print(json.dumps(result, ensure_ascii=False, indent=2))
