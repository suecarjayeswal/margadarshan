"""
Curated Nepal road-disruption hotspot registry.
Pre-verified lat/lon for common impact zones on major Nepal highways.

Gemma calls lookup_nepal_hotspot() BEFORE geocode_place() so that common
locations get accurate, demo-safe coordinates without burning API quota.
"""
from __future__ import annotations

# ── Hotspot table (key = canonical lowercase slug) ─────────────────────────
# All coordinates verified against OSM/Google Maps for Nepal road network.
HOTSPOTS: dict[str, dict] = {

    # ── Prithvi Highway NH-01 (Kathmandu → Pokhara) ────────────────────────
    "naubise":      {"lat": 27.695, "lon": 85.104, "highway": "Prithvi Highway", "district": "Dhading"},
    "galchhi":      {"lat": 27.797, "lon": 84.921, "highway": "Prithvi Highway", "district": "Dhading"},
    "malekhu":      {"lat": 27.838, "lon": 84.816, "highway": "Prithvi Highway", "district": "Dhading"},
    "benighat":     {"lat": 27.842, "lon": 84.677, "highway": "Prithvi Highway", "district": "Dhading"},
    "trishuli":     {"lat": 27.855, "lon": 84.790, "highway": "Prithvi Highway", "district": "Nuwakot"},
    "mugling":      {"lat": 27.857, "lon": 84.524, "highway": "Prithvi Highway", "district": "Chitwan"},
    "muglin":       {"lat": 27.857, "lon": 84.524, "highway": "Prithvi Highway", "district": "Chitwan"},
    "daraundi":     {"lat": 27.870, "lon": 84.467, "highway": "Prithvi Highway", "district": "Gorkha"},

    # ── Mugling–Narayanghat Road NH-42 ─────────────────────────────────────
    "narayanghat":  {"lat": 27.704, "lon": 84.432, "highway": "Mugling-Narayanghat / Mahendra Hwy", "district": "Chitwan"},
    "narayangarh":  {"lat": 27.704, "lon": 84.432, "highway": "Mugling-Narayanghat / Mahendra Hwy", "district": "Chitwan"},
    "kawasoti":     {"lat": 27.648, "lon": 84.120, "highway": "Mahendra Highway", "district": "Nawalparasi"},
    "daunne":       {"lat": 27.545, "lon": 83.825, "highway": "Mahendra Highway", "district": "Nawalparasi"},
    "dumkibas":     {"lat": 27.530, "lon": 83.920, "highway": "Mahendra Highway", "district": "Nawalparasi"},
    "bardaghat":    {"lat": 27.560, "lon": 83.790, "highway": "Mahendra Highway", "district": "Nawalparasi"},

    # ── BP Koirala Highway NH-17 (Kathmandu → Sindhuli → Ramechhap) ────────
    "banepa":       {"lat": 27.630, "lon": 85.521, "highway": "BP Koirala Highway", "district": "Kavrepalanchok"},
    "dhulikhel":    {"lat": 27.620, "lon": 85.561, "highway": "BP Koirala Highway", "district": "Kavrepalanchok"},
    "panchkhal":    {"lat": 27.636, "lon": 85.633, "highway": "BP Koirala Highway", "district": "Kavrepalanchok"},
    "dolalghat":    {"lat": 27.584, "lon": 85.870, "highway": "BP Koirala Highway", "district": "Kavrepalanchok"},
    "sunkoshi":     {"lat": 27.584, "lon": 85.870, "highway": "BP Koirala Highway", "district": "Kavrepalanchok"},
    "roshi":        {"lat": 27.558, "lon": 85.596, "highway": "BP Koirala Highway", "district": "Kavrepalanchok"},
    "chowkighat":   {"lat": 27.536, "lon": 85.689, "highway": "BP Koirala Highway", "district": "Kavrepalanchok"},
    "khurkot":      {"lat": 27.515, "lon": 86.017, "highway": "BP Koirala Highway", "district": "Sindhuli"},
    "nepalthok":    {"lat": 27.452, "lon": 86.057, "highway": "BP Koirala Highway", "district": "Sindhuli"},
    "sindhuli":     {"lat": 27.237, "lon": 85.968, "highway": "BP Koirala Highway", "district": "Sindhuli"},
    "kamalamai":    {"lat": 27.237, "lon": 85.968, "highway": "BP Koirala Highway", "district": "Sindhuli"},
    "manthali":     {"lat": 27.395, "lon": 86.089, "highway": "BP Koirala Highway", "district": "Ramechhap"},
    "ramechhap":    {"lat": 27.391, "lon": 86.093, "highway": "BP Koirala Highway", "district": "Ramechhap"},

    # ── Tribhuvan Highway NH-06 (Kathmandu → Hetauda) ──────────────────────
    "nagdhunga":    {"lat": 27.671, "lon": 85.177, "highway": "Tribhuvan Highway", "district": "Kathmandu"},
    "thankot":      {"lat": 27.672, "lon": 85.175, "highway": "Tribhuvan Highway", "district": "Kathmandu"},
    "sisneri":      {"lat": 27.548, "lon": 85.083, "highway": "Tribhuvan Highway", "district": "Makwanpur"},
    "bhimphedi":    {"lat": 27.533, "lon": 85.094, "highway": "Tribhuvan Highway", "district": "Makwanpur"},
    "hetauda":      {"lat": 27.428, "lon": 85.032, "highway": "Tribhuvan / Mahendra Highway", "district": "Makwanpur"},

    # ── Mahendra Highway NH-01 (East-West) ─────────────────────────────────
    # ── Mahendra & Siddhartha Highway NH-01 / NH-10 (Lumbini / Palpa) ───────
    "butwal":       {"lat": 27.700, "lon": 83.448, "highway": "Mahendra / Siddhartha Highway", "district": "Rupandehi"},
    "bhairahawa":   {"lat": 27.506, "lon": 83.454, "highway": "Siddhartha Highway", "district": "Rupandehi"},
    "tansen":       {"lat": 27.867, "lon": 83.548, "highway": "Siddhartha Highway", "district": "Palpa"},
    "palpa":        {"lat": 27.867, "lon": 83.548, "highway": "Siddhartha Highway", "district": "Palpa"},
    "rampur":       {"lat": 27.850, "lon": 83.880, "highway": "Siddhartha Highway", "district": "Palpa"},
    "birgunj":      {"lat": 27.015, "lon": 84.874, "highway": "Mahendra Highway", "district": "Parsa"},
    "kohalpur":     {"lat": 28.194, "lon": 81.625, "highway": "Mahendra Highway", "district": "Banke"},
    "biratnagar":   {"lat": 26.455, "lon": 87.283, "highway": "Mahendra Highway (east)", "district": "Morang"},

    # ── Araniko Highway (Kathmandu → Kodari / China) ───────────────────────
    "tatopani":     {"lat": 28.006, "lon": 85.941, "highway": "Araniko Highway", "district": "Sindhupalchok"},
    "kodari":       {"lat": 27.951, "lon": 85.967, "highway": "Araniko Highway", "district": "Sindhupalchok"},
    "charikot":     {"lat": 27.666, "lon": 86.056, "highway": "Tamakoshi Road", "district": "Dolakha"},

    # ── Major city / junction hubs ──────────────────────────────────────────
    "kathmandu":    {"lat": 27.717, "lon": 85.324, "highway": "Multiple", "district": "Kathmandu"},
    "pokhara":      {"lat": 28.209, "lon": 83.985, "highway": "Prithvi Highway (west end)", "district": "Kaski"},
    "dharan":       {"lat": 26.812, "lon": 87.283, "highway": "Dharan-Biratnagar Road", "district": "Sunsari"},
}

# Surface-form aliases → canonical key
_ALIASES: dict[str, str] = {
    "muglin":           "mugling",
    "narayangarh":      "narayanghat",
    "15 kilo":          "mugling",
    "15 kms":           "mugling",
    "sunkoshi bridge":  "dolalghat",
    "roshi river":      "roshi",
    "trishuli river":   "trishuli",
    "kamalamai":        "sindhuli",
    "bp highway":       "dolalghat",   # generic BP Highway ref → first major hazard point
}

# Highway keyword → representative safe hotspot (fallback when no town found)
_HIGHWAY_FALLBACKS: dict[str, str] = {
    "prithvi":      "mugling",
    "bp koirala":   "khurkot",
    "sindhuli":     "khurkot",
    "mahendra":     "narayanghat",
    "tribhuvan":    "nagdhunga",
    "araniko":      "tatopani",
    "siddhartha":   "butwal",
}


def lookup_nepal_hotspot(location_name: str, highway_hint: str = "") -> dict:
    """
    Return pre-verified {lat, lon, highway, district, matched_key} for a known
    Nepal road hotspot. On miss return {error: ...} so caller falls back to
    geocode_place. Supports:
      • exact key match     ("mugling")
      • alias match         ("15 kilo" → mugling)
      • substring match     ("near Mugling" → mugling)
      • highway fallback    ("BP Koirala Highway" → khurkot)
    """
    key = location_name.strip().lower()

    # 1. Alias resolution
    canonical = _ALIASES.get(key, key)
    if canonical in HOTSPOTS:
        return {**HOTSPOTS[canonical], "matched_key": canonical}

    # 2. Direct key match
    if key in HOTSPOTS:
        return {**HOTSPOTS[key], "matched_key": key}

    # 3. Substring match in query (handles "near Mugling", "Mugling Bridge", etc.)
    for hkey, h in HOTSPOTS.items():
        if hkey in key or key in hkey:
            return {**h, "matched_key": hkey}

    # 4. Substring match in values' highway/district fields (e.g. "Sindhuli area")
    for hkey, h in HOTSPOTS.items():
        haystack = f"{h.get('highway','')} {h.get('district','')}".lower()
        if key in haystack:
            return {**h, "matched_key": hkey}

    # 5. Highway hint fallback
    if highway_hint:
        hint_lower = highway_hint.lower()
        for hw_keyword, fallback_key in _HIGHWAY_FALLBACKS.items():
            if hw_keyword in hint_lower:
                h = HOTSPOTS[fallback_key]
                return {**h, "matched_key": fallback_key, "note": "highway_fallback"}

    return {
        "error": (
            f"Hotspot '{location_name}' not in curated registry. "
            "Call geocode_place as fallback."
        )
    }


# ── Gemma tool schema ────────────────────────────────────────────────────────
HOTSPOT_TOOL_SCHEMA = {
    "function": {
        "name": "lookup_nepal_hotspot",
        "description": (
            "Look up pre-verified lat/lon for a known Nepal road disruption hotspot "
            "(e.g. Mugling, Nepalthok, Dolalghat, Malekhu, Roshi, Khurkot). "
            "ALWAYS call this FIRST before geocode_place — it returns accurate, "
            "demo-safe coordinates for every major hazard zone on all major Nepal highways. "
            "Only call geocode_place if this returns an error field."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "location_name": {
                    "type": "string",
                    "description": "Place name to look up, e.g. 'Nepalthok', 'Mugling', 'Dolalghat'"
                },
                "highway_hint": {
                    "type": "string",
                    "description": "Optional highway name for disambiguation, e.g. 'BP Koirala Highway'"
                },
            },
            "required": ["location_name"],
        },
    }
}
