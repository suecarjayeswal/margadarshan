# `events_log.jsonl` schema

Written by `backend/app/mapper.py::append_log()` (Lane A), one JSON object per line, one
line per pipeline run (both positive extractions and negative/low-confidence ones — this
is the full log `G_use_improveFilter` reads, not just the hits). No entries existed yet at
the time this doc was written (Task 5, before Lane A's Task 7/9), so this reflects the
actual writer code in `mapper.py`, not a guess.

```json
{
  "ts": "2026-07-31T09:41:00Z",
  "source_type": "FACEBOOK",
  "text": "<raw input text, truncated to 500 chars>",
  "extract_result": {
    "location_raw": "string",
    "location_kind": "SRC_DST | PLACE",
    "event_type": "FLOOD | LANDSLIDE | HEAVY_RAIN | ACCIDENT | CURFEW | OTHER",
    "is_negation": true,
    "confidence": 0.0
  },
  "geotag_result": {
    "segment_ids": ["SEG-..."],
    "geocode_confidence": 0.0
  },
  "temporal_result": {
    "estimated_start": "2026-07-31T09:41:00Z",
    "estimated_end": "2026-07-31T15:41:00Z or null",
    "basis": "explicit | typical"
  }
}
```

Notes for readers (`G_use_improveFilter`, and Lane B generally):

- `ts` is UTC, no timezone offset math needed, always `...Z` suffixed.
- `source_type` as logged by the pipeline is the pipeline-call value (`"FACEBOOK"`, `"GOV"`,
  `"SMS"`) — note `/api/metrics` in `main.py` checks for `"GOV"`/`"GOVERNMENT"`,
  `"FACEBOOK"`/`"FB"`, `"SMS"`, so don't assume exact casing/spelling is locked in yet;
  match case-insensitively and treat common synonyms as equivalent.
- A "positive" extraction (per `/api/metrics`' own definition) is
  `extract_result.confidence >= 0.5 and not extract_result.is_negation`. Note the mapper's
  own write-to-`active_events.json` threshold is slightly different (`confidence >= 0.4`) —
  the two aren't the same cutoff, don't assume they agree at the margin.
- `geotag_result.segment_ids` can be an empty list (or, per current `tools.py`
  fallback, `["SEG-STUB-001"]` if graph lookup found nothing — see the graph-shape
  mismatch flagged in `prompts/lane-B-STATUS.md`).
- `temporal_result.estimated_end` is `null` whenever `basis == "typical"` for an
  event_type with an unknown/until-lifted duration (LANDSLIDE, CURFEW) — `null` here is
  meaningful (means "needs `G_use_reverify`"), not a missing-field bug.
- This file is append-only and can grow unbounded across a session; readers should
  filter by `ts` (e.g. last 24h) rather than assuming any particular length or rotation.
