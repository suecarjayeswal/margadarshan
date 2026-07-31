"""
Offline gazetteer lookup for G_use_geoTag's geocode_place() tool.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, TypedDict

try:
    from rapidfuzz import fuzz, process
    HAS_RAPIDFUZZ = True
except ImportError:
    HAS_RAPIDFUZZ = False
    fuzz = None
    process = None


REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_PATH = REPO_ROOT / "prompts" / "lane-D-output" / "gazetteer_seed.json"
FALLBACK_SEED_PATH = REPO_ROOT / "backend" / "data" / "fixtures" / "gazetteer_seed.json"

FUZZY_MATCH_THRESHOLD = 70  # rapidfuzz score (0-100) below which we treat it as "no match"


class PlaceMatch(TypedDict):
    canonical_place: str
    district: Optional[str]
    lat: Optional[float]
    lon: Optional[float]
    matched_alias: str
    score: float


class Gazetteer:
    def __init__(self):
        self._entries: list[dict] = []
        # alias string -> index into self._entries, built for fast fuzzy lookup
        self._alias_to_entry_idx: dict[str, int] = {}
        self.load()

    def load(self):
        path = SEED_PATH if SEED_PATH.exists() else FALLBACK_SEED_PATH
        if not path.exists():
            self._entries = []
            self._alias_to_entry_idx = {}
            self.source_path = None
            return

        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        self._entries = data.get("entries", [])
        self._alias_to_entry_idx = {}
        for idx, entry in enumerate(self._entries):
            for alias in entry.get("aliases", []):
                self._alias_to_entry_idx[alias] = idx
        self.source_path = path

    def reload(self):
        """Call after gazetteer_seed.json is edited (e.g. Lane D's real file lands,
        or a human confirms a candidate from gazetteer_candidates.json)."""
        self.load()

    def exact_lookup(self, place: str) -> Optional[PlaceMatch]:
        idx = self._alias_to_entry_idx.get(place.strip())
        if idx is None:
            return None
        return self._to_match(self._entries[idx], place, score=100.0)

    def fuzzy_lookup(self, place: str, district: Optional[str] = None) -> Optional[PlaceMatch]:
        """Fuzzy-match `place` against every known alias. Optionally narrow to a
        district to disambiguate common names. Returns None below the match threshold."""
        place = place.strip()
        if not place or not self._alias_to_entry_idx:
            return None

        exact = self.exact_lookup(place)
        if exact:
            return exact

        candidates = list(self._alias_to_entry_idx.keys())
        if district:
            candidates = [
                a for a in candidates
                if (self._entries[self._alias_to_entry_idx[a]].get("district") or "").lower()
                == district.lower()
            ] or candidates  # fall back to all aliases if district filter empties the set

        result = process.extractOne(place, candidates, scorer=fuzz.WRatio)
        if result is None:
            return None
        matched_alias, score, _ = result
        if score < FUZZY_MATCH_THRESHOLD:
            return None

        idx = self._alias_to_entry_idx[matched_alias]
        return self._to_match(self._entries[idx], matched_alias, score=float(score))

    @staticmethod
    def _to_match(entry: dict, matched_alias: str, score: float) -> PlaceMatch:
        return {
            "canonical_place": entry["canonical_place"],
            "district": entry.get("district"),
            "lat": entry.get("lat"),
            "lon": entry.get("lon"),
            "matched_alias": matched_alias,
            "score": score,
        }


# module-level singleton — this is what backend/app/tools.py's geocode_place()
# (offline branch, before the Google Geocoding fallback) should import and call.
gazetteer = Gazetteer()


def geocode_place_offline(place: str, district: Optional[str] = None) -> Optional[PlaceMatch]:
    """Convenience wrapper: fuzzy_lookup against the module-level gazetteer singleton.
    Returns None if there's no confident match — caller should fall back to the
    Google Geocoding API per 00-MVP-BRIEF.md §2."""
    return gazetteer.fuzzy_lookup(place, district=district)


if __name__ == "__main__":
    # quick manual smoke test
    tests = ["नारायणगढ", "Narayanghat", "मुग्लिङ", "buttwal", "काठमाडौं", "totally unknown place"]
    for t in tests:
        m = geocode_place_offline(t)
        print(f"{t!r:30s} -> {m}")
