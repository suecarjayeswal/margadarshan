"""
Shared Source interface for backend/scrapers/*.

Every scraper writes plain records of shape {ts, source_type, text} to
backend/data/fixtures/raw_<source>.jsonl — that JSONL shape is the contract
Lane A's ingestion pipeline reads. Don't change the field names without
updating prompts/lane-B-STATUS.md so Lane A knows.
"""
from __future__ import annotations

import datetime
import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import TypedDict

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "backend" / "data" / "fixtures"


class RawRecord(TypedDict):
    ts: str          # ISO8601 UTC, e.g. "2026-07-31T09:41:00Z"
    source_type: str  # "GOV" | "FACEBOOK" | "SMS"
    text: str


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Source(ABC):
    """Common interface every scraper implements. fetch() should never raise on
    a source being unreachable or malformed — degrade to an empty list (or, for
    fb_scraper, to the frozen snapshot) and let the caller decide whether that's
    fatal."""

    source_type: str
    output_filename: str

    @abstractmethod
    def fetch(self) -> list[RawRecord]:
        ...

    def run(self, append: bool = True) -> list[RawRecord]:
        records = self.fetch()
        self.write_jsonl(records, append=append)
        return records

    def write_jsonl(self, records: list[RawRecord], append: bool = True) -> Path:
        FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
        path = FIXTURES_DIR / self.output_filename
        mode = "a" if append else "w"
        with open(path, mode, encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return path
