"""
Facebook scraper: pulls posts from Nepal road/news pages via monid/Apify,
behind the Source interface.

Live-fetch strategy (2026-07-31 update):
  Primary live path: monid CLI → apify/cleansyntax/facebook-profile-posts-scraper
    - Requires: `monid` CLI installed, API key configured (`monid keys list`)
    - endpoint: profile_posts_by_url, max_posts=10
    - Cost: ~$0.009/post + 1 profile-ID record per page
  Fallback: frozen JSONL snapshot (fb_frozen_snapshot.jsonl)
    - 7 real posts from officialroutineofnepalbanda + Nepalnewspage (fetched 2026-07-31)
    - 8 hand-crafted road-disruption posts on the KTM→Butwal corridor (demo)
    - Total: 15 records, mix of Nepali/English/Romanized Nepali

Pages tracked:
  - officialroutineofnepalbanda  ("Routine of Nepal banda") — Nepal news/updates, Roman+Nepali
  - Nepalnewspage                ("Nepal News English")      — English Nepal news
  - roadnoticeboard              (RONB, if accessible)       — road obstruction volunteer page
  - ekantipur                    (Kantipur)                  — national news, road updates

facebook-scraper library is kept as a tertiary attempt but is expected to fail
in production (login walls, rate limiting, FB ToS). Don't chase it.
"""
from __future__ import annotations

import datetime
import json
import subprocess
import tempfile
from pathlib import Path

from base import Source, RawRecord, now_iso, FIXTURES_DIR

# Full page URLs for monid/Apify (need complete URLs, not just slugs)
FB_PAGE_URLS: list[str] = [
    "https://www.facebook.com/officialroutineofnepalbanda",
    "https://www.facebook.com/Nepalnewspage",
    "https://www.facebook.com/roadnoticeboard",
    "https://www.facebook.com/ekantipur",
]
POSTS_PER_PAGE = 10

# Legacy slugs for the facebook-scraper library (tertiary fallback)
_FB_SLUGS = ["roadnoticeboard", "ekantipur",
             "officialroutineofnepalbanda", "Nepalnewspage"]

FROZEN_SNAPSHOT_PATH = FIXTURES_DIR / "fb_frozen_snapshot.jsonl"

# Monid endpoint details (verified 2026-07-31)
_MONID_PROVIDER = "apify"
_MONID_ENDPOINT = "/cleansyntax/facebook-profile-posts-scraper"
_MONID_TIMEOUT = 120  # seconds — apify runs typically 30-90s


class FacebookScraper(Source):
    source_type = "FACEBOOK"
    output_filename = "raw_fb.jsonl"

    def __init__(self, page_urls: list[str] | None = None, use_live: bool = True):
        self.page_urls = page_urls or FB_PAGE_URLS
        self.use_live = use_live

    def fetch(self) -> list[RawRecord]:
        if self.use_live:
            records = self._fetch_via_monid()
            if records:
                return records
            print("[fb_scraper] monid fetch unavailable — trying facebook-scraper library")
            records = self._fetch_via_library()
            if records:
                return records
            print("[fb_scraper] all live paths failed — falling back to frozen snapshot")

        return self._load_frozen_snapshot()

    # ── live path 1: monid/Apify ──────────────────────────────────────────────

    def _fetch_via_monid(self) -> list[RawRecord]:
        """Call monid CLI to scrape Facebook posts via Apify. Requires monid installed.
        Uses -f (input file) to avoid shell quoting issues with multiline URLs.
        """
        try:
            urls_text = "\n".join(self.page_urls)
            today = datetime.date.today().isoformat()
            body = {
                "endpoint": "profile_posts_by_url",
                "urls_text": urls_text,
                "max_posts": POSTS_PER_PAGE,
                "start_date": today,
            }

            with tempfile.NamedTemporaryFile(mode="w", suffix="_in.json",
                                             delete=False, encoding="utf-8") as tf_in:
                json.dump(body, tf_in)
                input_path = tf_in.name

            with tempfile.NamedTemporaryFile(suffix="_out.json", delete=False) as tf_out:
                output_path = tf_out.name

            # shell=True so npm-installed monid is found on Windows/PATH
            # Binary capture + manual decode avoids Windows cp1252 _readerthread bug
            cmd = (f"monid run -p {_MONID_PROVIDER} -e {_MONID_ENDPOINT}"
                   f" -f \"{input_path}\" --wait {_MONID_TIMEOUT} -o \"{output_path}\"")
            result = subprocess.run(
                cmd, shell=True, capture_output=True,
                timeout=_MONID_TIMEOUT + 15
            )
            stdout = result.stdout.decode("utf-8", errors="replace") if result.stdout else ""
            stderr = result.stderr.decode("utf-8", errors="replace") if result.stderr else ""
            if result.returncode != 0:
                print(f"[fb_scraper] monid run failed (rc={result.returncode}): "
                      f"{(stderr or stdout)[:300]}")
                return []

            out = Path(output_path)
            if not out.exists() or out.stat().st_size == 0:
                print("[fb_scraper] monid output file empty or missing")
                return []

            with open(out, encoding="utf-8") as f:
                data = json.load(f)

            return self._parse_apify_output(data)

        except subprocess.TimeoutExpired:
            print(f"[fb_scraper] monid timed out after {_MONID_TIMEOUT}s")
            return []
        except Exception as e:
            print(f"[fb_scraper] monid fetch error: {type(e).__name__}: {e}")
            return []

    def _parse_apify_output(self, data: list[dict]) -> list[RawRecord]:
        """Convert apify/cleansyntax post records to {ts, source_type, text}."""
        records: list[RawRecord] = []
        for item in data:
            if item.get("type") != "post":
                continue  # skip profile_id records
            msg = (item.get("message") or "").strip()
            if not msg or len(msg) < 10:
                continue

            ts_unix = item.get("timestamp")
            if ts_unix:
                ts_str = datetime.datetime.fromtimestamp(
                    ts_unix, tz=datetime.timezone.utc
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
            else:
                ts_str = now_iso()

            author = (item.get("author") or {}).get("name", "")
            text = f"[{author}] {msg}" if author else msg
            records.append({"ts": ts_str, "source_type": self.source_type, "text": text})

        print(f"[fb_scraper] monid: parsed {len(records)} post record(s) from Apify output")
        return records

    # ── live path 2: facebook-scraper library (legacy, expected to fail) ─────

    def _fetch_via_library(self) -> list[RawRecord]:
        try:
            from facebook_scraper import get_posts
        except Exception as e:
            print(f"[fb_scraper] facebook_scraper import failed: {type(e).__name__}: {e}")
            return []

        records: list[RawRecord] = []
        for slug in _FB_SLUGS:
            try:
                for post in get_posts(slug, pages=1, options={"posts_per_page": 5}):
                    text = (post.get("text") or "").strip()
                    if not text:
                        continue
                    ts = post.get("time")
                    ts_str = (ts.strftime("%Y-%m-%dT%H:%M:%SZ")
                              if ts else now_iso())
                    records.append({"ts": ts_str, "source_type": self.source_type,
                                    "text": text})
            except Exception as e:
                print(f"[fb_scraper] library failed for {slug!r}: {type(e).__name__}: {e}")
                continue

        return records

    # ── fallback: frozen snapshot ─────────────────────────────────────────────

    def _load_frozen_snapshot(self) -> list[RawRecord]:
        if not FROZEN_SNAPSHOT_PATH.exists():
            print(f"[fb_scraper] no frozen snapshot at {FROZEN_SNAPSHOT_PATH}")
            return []
        records: list[RawRecord] = []
        with open(FROZEN_SNAPSHOT_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                entry = json.loads(line)
                # Re-stamp ts to "now" so /api/metrics' 24h window picks these up
                entry = {**entry, "ts": now_iso()}
                records.append(entry)
        return records


if __name__ == "__main__":
    scraper = FacebookScraper()
    records = scraper.run()
    print(f"[fb_scraper] wrote {len(records)} record(s) to {scraper.output_filename}")
    for r in records[:3]:
        print(f"  [{r['ts']}] {r['text'][:100]}")
