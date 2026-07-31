"""
Experiment harness — run gold_set.jsonl through the live pipeline,
compute metrics, write metrics.json at repo root.

Usage: python backend/run_experiment.py [path/to/gold_set.jsonl]
"""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
BACKEND = Path(__file__).parent
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv
load_dotenv(BACKEND / ".env")

from app.pipeline import g_use_extract


async def run(gold_path: Path) -> dict:
    with open(gold_path, encoding="utf-8") as f:
        items = [json.loads(line) for line in f if line.strip()]

    total = len(items)
    correct_type = 0
    correct_neg = 0
    latencies = []

    for item in items:
        text = item["text"]
        source_type = item.get("source_type", "GOV")
        expected_type = item.get("expected_event_type")
        expected_neg = item.get("expected_is_negation", False)

        t0 = time.perf_counter()
        result = await g_use_extract(text, source_type)
        latency = time.perf_counter() - t0
        latencies.append(latency)

        if expected_type and result.get("event_type") == expected_type:
            correct_type += 1
        if result.get("is_negation") == expected_neg:
            correct_neg += 1

    metrics = {
        "total": total,
        "event_type_accuracy": round(correct_type / total, 4) if total else 0,
        "negation_accuracy": round(correct_neg / total, 4) if total else 0,
        "avg_latency_s": round(sum(latencies) / len(latencies), 3) if latencies else 0,
        "p90_latency_s": round(sorted(latencies)[int(0.9 * len(latencies))], 3) if latencies else 0,
    }
    return metrics


def main():
    gold_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "gold_set.jsonl"
    if not gold_path.exists():
        print(f"[ERROR] gold_set.jsonl not found at {gold_path}")
        sys.exit(1)

    metrics = asyncio.run(run(gold_path))
    out = ROOT / "metrics.json"
    with open(out, "w") as f:
        json.dump(metrics, f, indent=2)
    print("Metrics written to", out)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
