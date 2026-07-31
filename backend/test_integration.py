"""
Task 9 — integration test: run every fixture in data/fixtures/*.jsonl through
the full Gemma pipeline. Requires real network access to generativelanguage.googleapis.com
(will NOT run inside the Cowork sandbox — run locally / via Claude Code).

Run with: python test_integration.py
"""
import asyncio
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent))
from dotenv import load_dotenv
load_dotenv()

from app.pipeline import run_pipeline


async def main():
    fixture_dir = Path(__file__).parent / "data" / "fixtures"
    files = sorted(fixture_dir.glob("*.jsonl"))
    if not files:
        print("No fixture files found in data/fixtures/")
        return

    total, ok, failed = 0, 0, 0
    for f in files:
        print(f"\n=== {f.name} ===")
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                total += 1
                item = json.loads(line)
                text = item.get("text", "")
                source_type = item.get("source_type", "GOV")
                try:
                    result = await run_pipeline(text, source_type)
                    ok += 1
                    print(f"[OK] {text[:60]!r} -> {result.get('event_type', '?')}")
                except Exception as e:
                    failed += 1
                    print(f"[CRASH] {text[:60]!r} -> {e}")

    print(f"\n{ok}/{total} succeeded, {failed} crashed")
    print("Check backend/data/active_events.json and events_log.jsonl to confirm they populated.")


if __name__ == "__main__":
    asyncio.run(main())
