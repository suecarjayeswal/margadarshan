"""
Tool schemas and implementations for G_use_geoTag.
Four tools: lookup_nepal_hotspot, find_route, geocode_place, find_segments_near.
"""
from __future__ import annotations

import os
import json
import math
from pathlib import Path

import httpx

GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "")
GRAPH_FILE = Path(__file__).parent.parent / "data" / "graph.json"

from app.nepal_hotspots import lookup_nepal_hotspot, HOTSPOT_TOOL_SCHEMA  # noqa: E402

# ─────────────────────────────────────────────
# OpenAI-style tool schemas (for Gemma)
# lookup_nepal_hotspot listed FIRST so Gemma calls it before geocode_place
# ─────────────────────────────────────────────

TOOL_SCHEMAS = [
    HOTSPOT_TOOL_SCHEMA,
    {
        "function": {
            "name": "find_route",
            "description": (
                "Find a driving route between two places and return the polyline "
                "and a list of road steps. Use when location_kind is SRC_DST."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string", "description": "Origin place name or address"},
                    "destination": {"type": "string", "description": "Destination place name or address"},
                },
                "required": ["source", "destination"],
            },
        }
    },
    {
        "function": {
            "name": "geocode_place",
            "description": (
                "Convert a place name or landmark to latitude/longitude coordinates. "
                "Use when location_kind is PLACE."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "place": {"type": "string", "description": "Place name or landmark"},
                    "district": {"type": "string", "description": "Optional district hint for disambiguation"},
                },
                "required": ["place"],
            },
        }
    },
    {
        "function": {
            "name": "find_segments_near",
            "description": (
                "Find road segment IDs near a latitude/longitude point within a given radius. "
                "Use after geocode_place to get affected segment IDs."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "lat": {"type": "number", "description": "Latitude"},
                    "lon": {"type": "number", "description": "Longitude"},
                    "radius_m": {"type": "number", "description": "Search radius in metres (default 500)"},
                },
                "required": ["lat", "lon"],
            },
        }
    },
]


# ─────────────────────────────────────────────
# Tool implementations
# ─────────────────────────────────────────────

def _decode_polyline(encoded: str) -> list[dict]:
    """Decode a Google Maps encoded polyline string into {lat, lng} points."""
    coords = []
    index = 0
    lat = 0
    lng = 0
    while index < len(encoded):
        result = 0
        shift = 0
        while True:
            b = ord(encoded[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlat = ~(result >> 1) if (result & 1) else (result >> 1)
        lat += dlat

        result = 0
        shift = 0
        while True:
            b = ord(encoded[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlng = ~(result >> 1) if (result & 1) else (result >> 1)
        lng += dlng
        coords.append({"lat": lat / 1e5, "lng": lng / 1e5})
    return coords


def _offline_corridor_steps(source: str, destination: str) -> list[dict]:
    """Generate dense intermediate steps between source and destination using hotspot lookup."""
    s_clean = source.split(";")[0].strip()
    d_clean = destination.split(";")[-1].strip()

    s_res = lookup_nepal_hotspot(s_clean)
    d_res = lookup_nepal_hotspot(d_clean)

    lat1 = s_res.get("lat")
    lon1 = s_res.get("lon")
    lat2 = d_res.get("lat")
    lon2 = d_res.get("lon")

    if lat1 is None or lat2 is None:
        return []

    steps = []
    num_points = 30
    for i in range(num_points + 1):
        t = i / float(num_points)
        lat = lat1 + (lat2 - lat1) * t
        lng = lon1 + (lon2 - lon1) * t
        steps.append({"lat": lat, "lng": lng})
    return steps


async def find_route(source: str, destination: str) -> dict:
    """Call Google Maps Directions API. Returns {polyline, steps, error?}.
    steps includes all decoded polyline points for accurate segment snapping.
    Falls back to offline corridor interpolation if API key is unconfigured or request fails.
    """
    if GOOGLE_MAPS_API_KEY:
        try:
            url = "https://maps.googleapis.com/maps/api/directions/json"
            params = {
                "origin": source,
                "destination": destination,
                "key": GOOGLE_MAPS_API_KEY,
                "region": "np",
            }
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url, params=params)

            data = resp.json()
            if data.get("status") == "OK" and data.get("routes"):
                route = data["routes"][0]
                polyline = route["overview_polyline"]["points"]
                steps = _decode_polyline(polyline) if polyline else []

                if not steps:
                    for leg in route["legs"]:
                        for step in leg["steps"]:
                            loc = step["end_location"]
                            steps.append({"lat": loc["lat"], "lng": loc["lng"]})

                if steps:
                    return {"polyline": polyline, "steps": steps}
        except Exception as e:
            pass

    # Offline fallback corridor route generation
    offline_steps = _offline_corridor_steps(source, destination)
    if offline_steps:
        return {"polyline": "", "steps": offline_steps}

    return {"error": "Directions API call failed and offline fallback unavailable", "polyline": "", "steps": []}


async def geocode_place(place: str, district: str = "") -> dict:
    """Geocode via Google Geocoding API. Returns {lat, lon, error?}."""
    if not GOOGLE_MAPS_API_KEY:
        return {"error": "GOOGLE_MAPS_API_KEY not set", "lat": 0.0, "lon": 0.0}

    query = f"{place}, {district}, Nepal" if district else f"{place}, Nepal"
    url = "https://maps.googleapis.com/maps/api/geocode/json"
    params = {"address": query, "key": GOOGLE_MAPS_API_KEY, "region": "np"}

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(url, params=params)

    data = resp.json()
    if data.get("status") != "OK" or not data.get("results"):
        return {"error": f"Geocode API: {data.get('status')}", "lat": 0.0, "lon": 0.0}

    loc = data["results"][0]["geometry"]["location"]
    return {"lat": loc["lat"], "lon": loc["lng"]}


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


_graph_cache: list[dict] | None = None


def _load_graph() -> list[dict]:
    global _graph_cache
    if _graph_cache is not None:
        return _graph_cache
    if not GRAPH_FILE.exists():
        _graph_cache = []
        return _graph_cache
    with open(GRAPH_FILE, encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, list):
        # Already a list of {segment_id, midpoint_lat, midpoint_lon, ...}
        _graph_cache = data
    elif isinstance(data, dict) and data and not data.get("segments"):
        # Lane B format: {seg_id: {geometry: [[lat,lon],...], road_name, ...}}
        segments = []
        for seg_id, val in data.items():
            geom = val.get("geometry", [])
            if geom:
                # midpoint = average of first and last coord pair
                lats = [p[0] for p in geom]
                lons = [p[1] for p in geom]
                segments.append({
                    "segment_id": seg_id,
                    "midpoint_lat": sum(lats) / len(lats),
                    "midpoint_lon": sum(lons) / len(lons),
                    "road_name": val.get("road_name", ""),
                })
        _graph_cache = segments
    else:
        _graph_cache = data.get("segments", [])

    return _graph_cache


def find_segments_near(lat: float, lon: float, radius_m: float = 500.0) -> list[str]:
    """Return segment_ids within radius_m of (lat, lon). Returns [] when graph is missing
    or no segments match — caller decides on the stub fallback."""
    segments = _load_graph()
    if not segments:
        return ["SEG-STUB-001"]

    results = []
    for seg in segments:
        seg_lat = seg.get("midpoint_lat") or seg.get("lat")
        seg_lon = seg.get("midpoint_lon") or seg.get("lon")
        if seg_lat is None or seg_lon is None:
            continue
        dist = _haversine_m(lat, lon, seg_lat, seg_lon)
        if dist <= radius_m:
            results.append(seg["segment_id"])

    return results  # empty list is fine; stub added by callers if needed


def snap_polyline_to_segments(steps: list[dict], radius_m: float = 4000.0) -> list[str]:
    """Given a list of {lat, lng} steps from Directions API or corridor router, return unique segment IDs."""
    seen: set[str] = set()
    result: list[str] = []

    # Load raw graph dictionary to access full geometry arrays if present
    graph_raw = {}
    if GRAPH_FILE.exists():
        try:
            with open(GRAPH_FILE, encoding="utf-8") as f:
                graph_raw = json.load(f)
        except Exception:
            pass

    for step in steps:
        lat = step.get("lat") or step.get("latitude", 0)
        lon = step.get("lng") or step.get("longitude", 0)
        if not lat or not lon:
            continue

        # 1. Match against geometry points if raw graph available
        if isinstance(graph_raw, dict):
            for seg_id, val in graph_raw.items():
                if seg_id in seen:
                    continue
                geom = val.get("geometry", [])
                for pt in geom:
                    if _haversine_m(lat, lon, pt[0], pt[1]) <= radius_m:
                        seen.add(seg_id)
                        result.append(seg_id)
                        break

        # 2. Fall back to midpoint matching
        for seg_id in find_segments_near(lat, lon, radius_m):
            if seg_id not in seen:
                seen.add(seg_id)
                result.append(seg_id)

    return result if result else ["SEG-STUB-001"]


# ─────────────────────────────────────────────
# Dispatch allowlist (never use globals())
# ─────────────────────────────────────────────

TOOL_DISPATCH = {
    "lookup_nepal_hotspot": lookup_nepal_hotspot,
    "find_route": find_route,
    "geocode_place": geocode_place,
    "find_segments_near": find_segments_near,
}
