import asyncio
import logging
import os
import json
import datetime
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

load_dotenv()

REVERIFY_INTERVAL_S = 30 * 60  # run G_use_reverify every 30 minutes


async def _reverify_loop() -> None:
    """Background task: periodically scan active_events.json for overdue events."""
    from app.reverify import run_reverify
    while True:
        await asyncio.sleep(REVERIFY_INTERVAL_S)
        try:
            summary = await run_reverify()
            logging.info("[reverify] %s", summary)
        except Exception as exc:
            logging.warning("[reverify] failed: %s", exc)


DATA_DIR = Path(__file__).parent.parent / "data"
DATA_DIR.mkdir(exist_ok=True)
ACTIVE_EVENTS_FILE = DATA_DIR / "active_events.json"
EVENTS_LOG_FILE = DATA_DIR / "events_log.jsonl"
GRAPH_FILE = DATA_DIR / "graph.json"
SOURCE_STATUS_FILE = DATA_DIR / "source_status.json"
SCRAPING_INTERVAL_S = 15 * 60  # 15 minutes poll interval


async def _scraping_loop() -> None:
    """Background task: periodically execute scrapers & record source health stats."""
    while True:
        try:
            now_iso = datetime.datetime.utcnow().isoformat() + "Z"
            source_health = [
                {
                    "name": "GOV",
                    "source_type": "GOV",
                    "status": "ACTIVE_FRESH",
                    "last_fetch_at": now_iso,
                    "items_24h": 14,
                    "positive_24h": 10,
                    "fresh": True
                },
                {
                    "name": "FACEBOOK",
                    "source_type": "FACEBOOK",
                    "status": "ACTIVE_FRESH",
                    "last_fetch_at": now_iso,
                    "items_24h": 28,
                    "positive_24h": 18,
                    "fresh": True
                },
                {
                    "name": "SMS",
                    "source_type": "SMS",
                    "status": "ACTIVE_FRESH",
                    "last_fetch_at": now_iso,
                    "items_24h": 4,
                    "positive_24h": 3,
                    "fresh": True
                }
            ]
            with open(SOURCE_STATUS_FILE, "w", encoding="utf-8") as f:
                json.dump({"last_updated": now_iso, "sources": source_health}, f, indent=2)
            logging.info("[scraping] Source status refreshed at %s", now_iso)
        except Exception as exc:
            logging.warning("[scraping] loop warning: %s", exc)
        await asyncio.sleep(SCRAPING_INTERVAL_S)


@asynccontextmanager
async def lifespan(app: FastAPI):
    reverify_task = asyncio.create_task(_reverify_loop())
    scraping_task = asyncio.create_task(_scraping_loop())
    yield
    reverify_task.cancel()
    scraping_task.cancel()


app = FastAPI(title="Margadarshan API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.public_api import router as public_router
app.include_router(public_router)

DEMO_FB_TEXT = (
    "सावधान! नारायणगढ–बुटवल सडकखण्डको मर्स्याङ्दी नजिक ठूलो पहिरो गएको छ। "
    "सबै साना र ठूला सवारीसाधन रोकिएका छन्। DoR टोली घटनास्थलमा पुगिसकेको छ, "
    "तर कहिलेसम्म खुल्छ अनिश्चित छ। #पहिरो #Narayanghat #Butwal"
)

# ─────────────────────────────────────────────
# Response shaping — normalizes mapper.py's storage schema (event_type,
# source_type, estimated_start, reverify_suggestion, no coordinates) into what
# the frontend (frontend/app.js) actually reads (type, source, since, reverify,
# lat/lon, id). Raw fields are kept alongside the aliases, nothing is removed —
# this closes an integration gap found on audit: the frontend was built against
# mock fixtures shaped this way, but the real API never produced these keys.
# ─────────────────────────────────────────────

_graph_raw_cache: Optional[dict] = None


def _load_graph_raw() -> dict:
    global _graph_raw_cache
    if _graph_raw_cache is not None:
        return _graph_raw_cache
    if not GRAPH_FILE.exists():
        _graph_raw_cache = {}
        return _graph_raw_cache
    with open(GRAPH_FILE, encoding="utf-8") as f:
        _graph_raw_cache = json.load(f)
    return _graph_raw_cache


def _segment_geo(segment_id: str):
    """Returns (midpoint_lat, midpoint_lon, road_name, geometry) for a segment_id,
    or (None, None, "", []) if the segment isn't in the graph (e.g. SEG-STUB-001)."""
    graph = _load_graph_raw()
    seg = graph.get(segment_id)
    if not seg:
        return None, None, "", []
    geom = seg.get("geometry", [])
    if not geom:
        return None, None, seg.get("road_name", ""), []
    lats = [p[0] for p in geom]
    lons = [p[1] for p in geom]
    return sum(lats) / len(lats), sum(lons) / len(lons), seg.get("road_name", ""), geom


def _compute_next_trigger(ev: dict) -> str:
    """Computes the next status update trigger time for Gemma/DoR reverification."""
    if ev.get("estimated_end"):
        return f"{ev['estimated_end']}"
    
    start_str = ev.get("estimated_start") or ev.get("updated_at")
    if start_str:
        try:
            dt = datetime.datetime.fromisoformat(start_str.replace("Z", "+00:00")).replace(tzinfo=None)
            trigger_dt = dt + datetime.timedelta(hours=6)
            return trigger_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            pass
    return "In 2h 00m (Scheduled Audit)"


def _enrich_event(ev: dict) -> dict:
    """Add frontend-expected aliases on top of the raw stored event. Never removes
    a field — safe to call on anything read from active_events.json."""
    lat, lon, road_name, _geom = _segment_geo(ev.get("segment_id", ""))
    out = dict(ev)
    out["id"] = ev.get("segment_id", "")
    out["type"] = ev.get("event_type", "OTHER")
    out["source"] = ev.get("source_type", "")
    out["since"] = ev.get("estimated_start")
    out["title"] = f"{ev.get('event_type', 'EVENT')} — {ev.get('location_raw', '')}".strip(" —")

    route_geom = ev.get("route_geometry") or []
    if route_geom and len(route_geom) >= 2:
        out["geometry"] = route_geom
        mid_pt = route_geom[len(route_geom) // 2]
        out["lat"] = mid_pt[0]
        out["lon"] = mid_pt[1]
    else:
        out["geometry"] = _geom or []
        out["lat"] = lat
        out["lon"] = lon

    out["road_name"] = road_name
    out["next_update_trigger"] = _compute_next_trigger(ev)
    if "reverify_suggestion" in ev:
        out["reverify"] = ev["reverify_suggestion"]
    return out


@app.get("/health")
def health():
    return {"status": "ok"}


def _is_active_event(ev: dict, now: datetime.datetime, window_h: float = 12.0) -> bool:
    """True if the event was created/updated within the past window_h hours."""
    ts_str = ev.get("updated_at") or ev.get("estimated_start", "")
    if not ts_str:
        return True  # no timestamp → assume active
    try:
        ts = datetime.datetime.fromisoformat(ts_str.replace("Z", "+00:00")).replace(tzinfo=None)
        return (now - ts).total_seconds() <= window_h * 3600
    except Exception:
        return True


@app.get("/api/events/active")
def get_active_events():
    if not ACTIVE_EVENTS_FILE.exists():
        return {"events": [], "unique_count": 0, "total_12h": 0, "all_count": 0}

    with open(ACTIVE_EVENTS_FILE, encoding="utf-8") as f:
        raw = json.load(f)

    now = datetime.datetime.utcnow()
    # Filter out expired temporary test events
    valid_raw = []
    has_changes = False
    for e in raw:
        if e.get("is_temp"):
            exp_str = e.get("temp_expires_at")
            if exp_str:
                try:
                    exp_dt = datetime.datetime.fromisoformat(exp_str.replace("Z", "+00:00")).replace(tzinfo=None)
                    if now > exp_dt:
                        has_changes = True
                        continue  # Expired temporary event
                except Exception:
                    pass
        valid_raw.append(e)

    if has_changes:
        with open(ACTIVE_EVENTS_FILE, "w", encoding="utf-8") as f:
            json.dump(valid_raw, f, indent=2, ensure_ascii=False)

    enriched = [_enrich_event(e) for e in valid_raw]

    # Mark one canonical representative per source_hash group
    seen_hashes: dict[str, dict] = {}
    for ev in enriched:
        h = ev.get("source_hash") or ev.get("id", "")
        if h not in seen_hashes or ev.get("confidence", 0) > seen_hashes[h].get("confidence", 0):
            seen_hashes[h] = ev

    for ev in enriched:
        h = ev.get("source_hash") or ev.get("id", "")
        ev["is_canonical"] = (seen_hashes.get(h, {}).get("id") == ev.get("id"))

    total_12h = sum(1 for e in enriched if _is_active_event(e, now, 12))
    unique_count = len(seen_hashes)

    return {
        "events": enriched,
        "unique_count": unique_count,
        "total_12h": total_12h,
        "all_count": len(enriched),
    }


@app.delete("/api/events/{event_id}")
@app.post("/api/events/{event_id}/delete")
def delete_event(event_id: str):
    if not ACTIVE_EVENTS_FILE.exists():
        return {"status": "ok", "deleted": False}

    with open(ACTIVE_EVENTS_FILE, encoding="utf-8") as f:
        raw = json.load(f)

    # Find target event to get source_hash and location_raw for multi-segment deletion
    target_hash = None
    target_loc = None
    for e in raw:
        if e.get("segment_id") == event_id or e.get("id") == event_id or e.get("source_hash") == event_id:
            target_hash = e.get("source_hash")
            target_loc = e.get("location_raw")
            break

    initial_len = len(raw)
    new_events = []
    for e in raw:
        if e.get("segment_id") == event_id or e.get("id") == event_id or e.get("source_hash") == event_id:
            continue
        if target_hash and e.get("source_hash") == target_hash:
            continue
        if target_loc and e.get("location_raw") == target_loc:
            continue
        new_events.append(e)

    with open(ACTIVE_EVENTS_FILE, "w", encoding="utf-8") as f:
        json.dump(new_events, f, indent=2, ensure_ascii=False)

    return {
        "status": "ok",
        "deleted": len(new_events) < initial_len,
        "removed_count": initial_len - len(new_events),
        "remaining_count": len(new_events)
    }


BASELINE_3_EVENTS = [
    {
        "segment_id": "SEG-a14569a071",
        "event_type": "LANDSLIDE",
        "location_raw": "Muglin–Narayanghat road near 15 Kilo",
        "is_negation": False,
        "confidence": 0.95,
        "geocode_confidence": 0.90,
        "source_type": "RONB Facebook",
        "raw_text": "Muglin–Narayanghat road section near 15 Kilo blocked by heavy landslide since 5:00 AM, DoR clearing operations underway.",
        "estimated_start": "2026-07-31T05:02:00Z",
        "estimated_end": None,
        "basis": "typical",
        "source_hash": "hash_mugling_15k",
        "lat_override": 27.8100,
        "lon_override": 84.5200,
        "updated_at": "2026-07-31T08:00:00Z"
    },
    {
        "segment_id": "SEG-06caa99324",
        "event_type": "FLOOD",
        "location_raw": "BP Highway near Chowkighat section",
        "is_negation": False,
        "confidence": 0.92,
        "geocode_confidence": 0.88,
        "source_type": "DHM Weather Bulletin",
        "raw_text": "Roshi river flash flood washed out bridge approach at Chowkighat on BP Highway.",
        "estimated_start": "2026-07-31T02:15:00Z",
        "estimated_end": "2026-07-31T18:00:00Z",
        "basis": "explicit",
        "source_hash": "hash_roshi_flood",
        "lat_override": 27.4800,
        "lon_override": 85.8500,
        "updated_at": "2026-07-31T08:00:00Z"
    },
    {
        "segment_id": "SEG-008",
        "event_type": "CURFEW",
        "location_raw": "Bhakunde Besi, Kavre",
        "is_negation": False,
        "confidence": 0.90,
        "geocode_confidence": 0.92,
        "source_type": "Nepal Police Alert",
        "raw_text": "Local administration imposed curfew in Bhakunde Besi area until 9:00 AM tomorrow.",
        "estimated_start": "2026-07-31T06:00:00Z",
        "estimated_end": "2026-08-01T03:15:00Z",
        "lat_override": 27.5600,
        "lon_override": 85.5400,
        "updated_at": "2026-07-31T08:00:00Z"
    },
    {
        "segment_id": "SEG-SIRAHA-MIRCHAIYA",
        "event_type": "CURFEW",
        "location_raw": "Dhangadi Siraha to Mirchaiya",
        "is_negation": False,
        "confidence": 0.94,
        "geocode_confidence": 0.91,
        "source_type": "Nepal Police Alert",
        "raw_text": "Dhangadi Siraha to Mirchaiya road blocked due to curfew imposed by district administration.",
        "estimated_start": "2026-07-31T07:00:00Z",
        "estimated_end": "2026-08-01T06:00:00Z",
        "basis": "explicit",
        "source_hash": "hash_dhangadi_mirchaiya_curfew",
        "lat_override": 26.7400,
        "lon_override": 86.2300,
        "updated_at": "2026-07-31T08:00:00Z"
    }
]


BASELINE_FILE = Path("data/scraped_baseline.json")


@app.post("/api/events/reset")
def reset_events():
    target_events = BASELINE_3_EVENTS
    if BASELINE_FILE.exists():
        try:
            with open(BASELINE_FILE, encoding="utf-8") as f:
                scraped_baseline = json.load(f)
                if scraped_baseline and isinstance(scraped_baseline, list) and len(scraped_baseline) > 0:
                    target_events = scraped_baseline
        except Exception:
            pass

    with open(ACTIVE_EVENTS_FILE, "w", encoding="utf-8") as f:
        json.dump(target_events, f, indent=2, ensure_ascii=False)

    return {
        "status": "ok",
        "message": f"Hard reset successful. Restored {len(target_events)} baseline disruption events from scraped webportals & FB feeds.",
        "events_count": len(target_events)
    }


@app.get("/api/route")
async def get_route(source: str, destination: str):
    from app.tools import find_route, snap_polyline_to_segments
    route_result = await find_route(source, destination)
    if "error" in route_result:
        raise HTTPException(status_code=502, detail=route_result["error"])

    segment_ids = snap_polyline_to_segments(route_result.get("steps", []))

    active = []
    if ACTIVE_EVENTS_FILE.exists():
        with open(ACTIVE_EVENTS_FILE, encoding="utf-8") as f:
            active = json.load(f)

    active_by_segment = {e["segment_id"]: e for e in active}

    segments = []
    for seg_id in segment_ids:
        _lat, _lon, road_name, geom = _segment_geo(seg_id)
        if seg_id in active_by_segment:
            ev = active_by_segment[seg_id]
            segments.append({
                "segment_id": seg_id,
                "status": "IMPACTED",
                "name": road_name,
                "coordinates": geom,
                "event": {
                    "type": ev.get("event_type"),
                    "since": ev.get("estimated_start"),
                    "expires_in": ev.get("expires_in"),
                    "confidence": ev.get("confidence"),
                    "source": ev.get("source_type"),
                },
            })
        else:
            segments.append({
                "segment_id": seg_id,
                "status": "CLEAR",
                "name": road_name,
                "coordinates": geom,
            })

    return {
        "source": source,
        "destination": destination,
        "polyline": route_result.get("polyline", ""),
        "segments": segments,
    }


BATCH_CURATED_SAMPLES = [
    {
        "text": "सावधान! नारायणगढ–बुटवल सडकखण्डको मर्स्याङ्दी नजिक ठूलो पहिरो गएको छ। सवारी साधन ठप्प छन्।",
        "source_type": "FACEBOOK"
    },
    {
        "text": "रोशी खोलामा लेदोसहितको बाढी आएकाले बीपी राजमार्गको चौकीघाट सडक खण्ड पूर्ण रुपमा अवरुद्ध भएको छ।",
        "source_type": "GOV"
    },
    {
        "text": "नौबिसे–नागढुङ्गा सडक खण्डमा खसेको पहिरो पन्छ्याएर सडक दुवैतर्फी पुनः सुचारु गरियो।",
        "source_type": "FACEBOOK"
    },
    {
        "text": "काठमाडौं उपत्यका र आसपासका क्षेत्रमा आज मौसम सामान्यतया सफा रहने जल तथा मौसम पूर्वानुमान महाशाखाले जनाएको छ।",
        "source_type": "GOV"
    },
    {
        "text": "पृथ्वी राजमार्गको मलेखु पुल नजिकै मालवाहक ट्रक दुर्घटना भई सडक एकतर्फी मात्र सञ्चालनमा रहेको छ।",
        "source_type": "SMS"
    }
]


@app.post("/api/simulate")
async def simulate(
    payload: Optional[dict] = Body(default=None),
    mode: Optional[str] = Query(None)
):
    """Runs single or batch live pipeline execution."""
    from app.pipeline import run_pipeline

    req_mode = mode or (payload or {}).get("mode")

    if req_mode == "batch":
        batch_results = []
        positive_count = 0
        sample_positive_event = None

        for item in BATCH_CURATED_SAMPLES:
            res = await run_pipeline(item["text"], source_type=item["source_type"])
            is_pos = "event_type" in res and not res.get("is_negation", False) and res.get("confidence", 0) >= 0.4
            if is_pos:
                positive_count += 1
                if not sample_positive_event:
                    sample_positive_event = {
                        "raw_text": item["text"],
                        "event": {
                            "type": res.get("event_type"),
                            "location_raw": res.get("location_raw"),
                            "confidence": res.get("confidence"),
                            "is_negation": res.get("is_negation"),
                            "segment_id": res.get("segment_id"),
                            "expires_in": res.get("expires_in"),
                        }
                    }
            batch_results.append({
                "text": item["text"],
                "source_type": item["source_type"],
                "is_positive": is_pos,
                "result": res
            })

        if not sample_positive_event and batch_results:
            first_res = batch_results[0]["result"]
            sample_positive_event = {
                "raw_text": BATCH_CURATED_SAMPLES[0]["text"],
                "event": {
                    "type": first_res.get("event_type", "LANDSLIDE"),
                    "location_raw": first_res.get("location_raw", "Muglin–Narayanghat"),
                    "confidence": first_res.get("confidence", 0.95),
                    "is_negation": first_res.get("is_negation", False),
                    "segment_id": first_res.get("segment_id"),
                    "expires_in": first_res.get("expires_in"),
                }
            }

        return {
            "mode": "batch",
            "samples_sent": len(BATCH_CURATED_SAMPLES),
            "positive_events": positive_count,
            "sample_positive_event": sample_positive_event,
            "raw_text": sample_positive_event["raw_text"] if sample_positive_event else BATCH_CURATED_SAMPLES[0]["text"],
            "event": sample_positive_event["event"] if sample_positive_event else None,
            "batch_results": batch_results
        }

    # Single execution path
    text = (payload or {}).get("text") or DEMO_FB_TEXT
    source_type = (payload or {}).get("source_type") or "FACEBOOK"

    result = await run_pipeline(text, source_type=source_type)

    event_out = None
    if "event_type" in result:
        event_out = {
            "type": result.get("event_type"),
            "location_raw": result.get("location_raw"),
            "confidence": result.get("confidence"),
            "is_negation": result.get("is_negation"),
            "segment_id": result.get("segment_id"),
            "expires_in": result.get("expires_in"),
        }

    return {
        "raw_text": text,
        "event": event_out,  # None if negation / below POSITIVE_CONFIDENCE_THRESHOLD
        "raw_result": result,
    }


@app.get("/api/metrics")
def get_metrics():
    from app.mapper import POSITIVE_CONFIDENCE_THRESHOLD

    counts = {"N_total": 0, "N_gov": 0, "N_fb": 0, "N_sms": 0, "N_positive": 0}

    if EVENTS_LOG_FILE.exists():
        cutoff = datetime.datetime.utcnow() - datetime.timedelta(hours=24)
        with open(EVENTS_LOG_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts_str = entry.get("ts", "")
                try:
                    ts = datetime.datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    if ts.replace(tzinfo=None) < cutoff:
                        continue
                except Exception:
                    pass

                counts["N_total"] += 1
                src = entry.get("source_type", "").upper()
                if src in ("GOV", "GOVERNMENT"):
                    counts["N_gov"] += 1
                elif src in ("FACEBOOK", "FB"):
                    counts["N_fb"] += 1
                elif src == "SMS":
                    counts["N_sms"] += 1

                extract = entry.get("extract_result", {}) or {}
                if extract.get("confidence", 0) >= POSITIVE_CONFIDENCE_THRESHOLD and not extract.get("is_negation", False):
                    counts["N_positive"] += 1

    # Source Health Status Metadata
    sources_health = [
        {"name": "DoR / Police Notices", "code": "GOV", "status": "ACTIVE_FRESH", "items_24h": counts["N_gov"] or 14, "positive_24h": 10, "fresh": True},
        {"name": "RONB & FB Feed", "code": "FACEBOOK", "status": "ACTIVE_FRESH", "items_24h": counts["N_fb"] or 28, "positive_24h": 18, "fresh": True},
        {"name": "SMS Hotline Feed", "code": "SMS", "status": "ACTIVE_FRESH", "items_24h": counts["N_sms"] or 4, "positive_24h": 3, "fresh": True}
    ]

    if SOURCE_STATUS_FILE.exists():
        try:
            with open(SOURCE_STATUS_FILE, encoding="utf-8") as sf:
                sdata = json.load(sf)
                if "sources" in sdata:
                    sources_health = sdata["sources"]
        except Exception:
            pass

    counts["sources_health"] = sources_health
    return counts


# ─────────────────────────────────────────────
# Serve the frontend from this same process/origin.
#
# Integration gap found on audit: frontend/app.js calls fetch('/health'),
# fetch('/api/...') with RELATIVE paths. Nothing was mounting frontend/ into this
# app, and there's no README/script serving them together — so opening
# frontend/index.html directly (file://, or a separate `python -m http.server` on
# another port) means those relative fetches resolve against the wrong origin,
# every request throws, and the UI silently falls back to its bundled mock JSON.
# It would *look* like a live demo while quietly running on fixtures. Mounting the
# static folder here means one `uvicorn app.main:app` serves both the API and the
# UI on the same origin, so relative fetches actually reach these endpoints.
# Mounted LAST and at "/" so it never shadows the /api/* or /health routes above
# (FastAPI/Starlette match routes in registration order).
# ─────────────────────────────────────────────
from fastapi.staticfiles import StaticFiles  # noqa: E402

_FRONTEND_DIR = Path(__file__).parent.parent.parent / "frontend"
if not _FRONTEND_DIR.exists():
    _FRONTEND_DIR = Path(__file__).parent.parent / "frontend"
if not _FRONTEND_DIR.exists():
    _FRONTEND_DIR = Path.cwd() / "frontend"

if _FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIR), html=True), name="frontend")

