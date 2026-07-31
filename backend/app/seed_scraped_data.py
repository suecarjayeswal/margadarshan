"""
Batch Scraped Feed Processor & Baseline Seeder for Margadarshan.
Reads all scraped items across:
- backend/data/fixtures/curated.jsonl
- backend/data/fixtures/raw_gov.jsonl
- backend/data/fixtures/raw_fb.jsonl
- backend/data/fixtures/fb_frozen_snapshot.jsonl

Runs each text through the 4-stage Gemma pipeline:
1. 2-Pass Safeguard Filter (Regex + Gemma AI Safeguard)
2. G_use_extract (Disruption extraction)
3. G_use_geoTag (Hotspots + Google Maps driving route polylines)
4. G_use_temporalRange (Start/End timing prediction)

Saves the resulting clean active events to backend/data/active_events.json
and writes backend/data/scraped_baseline.json as the permanent hard-reset target.
"""

import asyncio
import json
import logging
from pathlib import Path
from typing import List, Dict

from app.pipeline import run_pipeline

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

FIXTURE_DIR = Path("data/fixtures")
ACTIVE_EVENTS_FILE = Path("data/active_events.json")
BASELINE_FILE = Path("data/scraped_baseline.json")


def load_fixtures() -> List[Dict]:
    items = []
    fixture_files = [
        ("curated.jsonl", "CURATED_NEWS"),
        ("raw_gov.jsonl", "GOV_BULLETIN"),
        ("raw_fb.jsonl", "FB_RONB"),
        ("fb_frozen_snapshot.jsonl", "FB_SNAPSHOT"),
    ]

    for fname, default_source in fixture_files:
        fpath = FIXTURE_DIR / fname
        if not fpath.exists():
            continue

        with open(fpath, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    text = obj.get("text", "")
                    src = obj.get("source_type", default_source).upper()
                    if text:
                        items.append({"text": text, "source_type": src, "file": fname})
                except Exception as err:
                    logger.warning(f"Error parsing line in {fname}: {err}")

    return items


async def main():
    logger.info("Initializing Batch Feed Analysis across scraped webportals and FB posts...")
    items = load_fixtures()
    logger.info(f"Loaded {len(items)} scraped items for evaluation.")

    # Clear active_events.json
    if ACTIVE_EVENTS_FILE.exists():
        ACTIVE_EVENTS_FILE.write_text("[]", encoding="utf-8")

    processed = 0
    passed = 0
    rejected = 0

    for idx, item in enumerate(items, start=1):
        text = item["text"]
        src = item["source_type"]
        logger.info(f"[{idx}/{len(items)}] Analyzing item from {item['file']} ({src}): '{text[:60]}...'")

        try:
            res = await run_pipeline(text, source_type=src)
            if res.get("filtered"):
                rejected += 1
                logger.info(f" -> REJECTED by Safeguard ({res.get('category')}): {res.get('filter_reason')}")
            else:
                passed += 1
                evt = res.get("event") or res.get("raw_result") or {}
                logger.info(f" -> PASSED: Extracted {evt.get('event_type')} at '{evt.get('location_raw')}'")
        except Exception as err:
            logger.error(f" -> Error processing item: {err}")

        processed += 1
        await asyncio.sleep(0.05)

    # Read final compiled active events
    if ACTIVE_EVENTS_FILE.exists():
        active = json.loads(ACTIVE_EVENTS_FILE.read_text(encoding="utf-8"))
    else:
        active = []

    logger.info("=" * 60)
    logger.info(f"BATCH ANALYSIS COMPLETE!")
    logger.info(f"Total Scraped Items Processed: {processed}")
    logger.info(f"Safeguard Filter Rejected (Memes/Ads/Past News): {rejected}")
    logger.info(f"Genuine Disruption Signals Extracted: {passed}")
    logger.info(f"Compiled Active Events Written: {len(active)}")
    logger.info("=" * 60)

    # Save to baseline file
    BASELINE_FILE.write_text(json.dumps(active, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(f"Saved default baseline target to {BASELINE_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
