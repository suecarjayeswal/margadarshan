"""
Fast Concurrent Scraped Feed Processor & Baseline Seeder for Margadarshan.
Analyzes 137 scraped webportals & FB posts using asyncio.gather with concurrency control.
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
                    pass

    return items


async def process_item(sem: asyncio.Semaphore, idx: int, total: int, item: Dict):
    async with sem:
        text = item["text"]
        src = item["source_type"]
        try:
            res = await run_pipeline(text, source_type=src)
            if res.get("filtered"):
                logger.info(f"[{idx}/{total}] REJECTED by Safeguard ({res.get('category')}): {res.get('filter_reason')}")
                return {"status": "REJECT", "res": res}
            else:
                evt = res.get("event") or res.get("raw_result") or {}
                logger.info(f"[{idx}/{total}] PASSED: Extracted {evt.get('event_type')} at '{evt.get('location_raw')}'")
                return {"status": "PASS", "res": res}
        except Exception as err:
            logger.error(f"[{idx}/{total}] Error: {err}")
            return {"status": "ERROR", "error": str(err)}


async def main():
    logger.info("Initializing Fast Concurrent Feed Analysis across 137 scraped items...")
    items = load_fixtures()
    logger.info(f"Loaded {len(items)} scraped items.")

    # Clear active_events.json
    if ACTIVE_EVENTS_FILE.exists():
        ACTIVE_EVENTS_FILE.write_text("[]", encoding="utf-8")

    sem = asyncio.Semaphore(6)  # 6 concurrent pipeline extractions
    tasks = [process_item(sem, idx, len(items), item) for idx, item in enumerate(items, start=1)]
    results = await asyncio.gather(*tasks)

    passed = sum(1 for r in results if r and r.get("status") == "PASS")
    rejected = sum(1 for r in results if r and r.get("status") == "REJECT")

    # Read final compiled active events
    if ACTIVE_EVENTS_FILE.exists():
        active = json.loads(ACTIVE_EVENTS_FILE.read_text(encoding="utf-8"))
    else:
        active = []

    logger.info("=" * 60)
    logger.info(f"FAST BATCH ANALYSIS COMPLETE!")
    logger.info(f"Total Scraped Items Processed: {len(items)}")
    logger.info(f"Safeguard Filter Rejected: {rejected}")
    logger.info(f"Genuine Disruption Signals Extracted: {passed}")
    logger.info(f"Compiled Active Events Written: {len(active)}")
    logger.info("=" * 60)

    # Save to baseline file
    BASELINE_FILE.write_text(json.dumps(active, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(f"Saved default baseline target to {BASELINE_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
