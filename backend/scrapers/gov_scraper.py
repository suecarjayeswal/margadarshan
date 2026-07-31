"""
Nepal government road-obstruction scraper.

Two confirmed live sources (verified 2026-07-31 against real pages):

  1. DoR News  — https://www.dor.gov.np/home/news
     HTML list of road-status news items; each headline is a meaningful
     record for G_use_extract. Structure: div.shadowed-box per item,
     title in h6 a, date in first div.mt-2.

  2. Nepal Police Disaster Notice (विपद सूचना)
     — https://www.nepalpolice.gov.np/notices/bipad-notice/
     Daily consolidated road-blockage bulletin covering all districts.
     List page: table.table-01 tbody tr rows link to the full notice.
     Notice page: content in article > p.MsoNormal elements.

Both write {ts, source_type: "GOV", text} records to raw_gov.jsonl.
Dedup is text-hash based — safe to call on any schedule without
re-emitting identical records. Recommended poll interval: 6h (DoR news
updates ~once per day during monsoon; Police bulletin updates daily).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import httpx
from selectolax.parser import HTMLParser

from base import Source, RawRecord, now_iso, FIXTURES_DIR

# ── source URLs (override via env for testing) ────────────────────────────────
DOR_NEWS_URL = os.environ.get(
    "DOR_NEWS_URL", "https://www.dor.gov.np/home/news"
)
POLICE_LIST_URL = os.environ.get(
    "POLICE_LIST_URL",
    "https://www.nepalpolice.gov.np/notices/bipad-notice/",
)
POLICE_BASE = "https://www.nepalpolice.gov.np"

REQUEST_TIMEOUT = 20.0
HEADERS = {"User-Agent": "Mozilla/5.0 (Margadarshan/1.0; road-monitoring)"}


# ── helpers ───────────────────────────────────────────────────────────────────

def _get(url: str) -> str | None:
    """HTTP GET; return response text or None on any failure.
    Nepal gov sites often have certificate issues — retry with verify=False
    if SSL verification fails (acceptable for read-only public bulletins).
    """
    for verify in (True, False):
        try:
            resp = httpx.get(url, timeout=REQUEST_TIMEOUT, headers=HEADERS,
                             follow_redirects=True, verify=verify)
            resp.raise_for_status()
            return resp.text
        except httpx.ConnectError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e) and verify:
                print(f"[gov_scraper] SSL verify failed for {url}, retrying without verify")
                continue
            print(f"[gov_scraper] GET {url} failed: ConnectError: {e}")
            return None
        except Exception as e:
            print(f"[gov_scraper] GET {url} failed: {type(e).__name__}: {e}")
            return None
    return None


def _seen_hashes(jsonl_path: Path) -> set[str]:
    """Load MD5 hashes of already-written records for dedup."""
    seen: set[str] = set()
    if not jsonl_path.exists():
        return seen
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
                seen.add(hashlib.md5(r["text"].encode()).hexdigest())
            except (json.JSONDecodeError, KeyError):
                pass
    return seen


def _hash(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


# ── DoR News scraper ──────────────────────────────────────────────────────────

class DorNewsScraper(Source):
    """
    Scrapes DoR news page headlines.

    Page structure (verified 2026-07-31):
      main > section.content-block > ...
        div.shadowed-box.p-3  ← one per news item
          h6 > a[href]        ← title (href is relative to /home/)
          hr
          div.mt-2            ← Nepali date string
          div.block-list.mt-2 > p > a.more-link

    Titles alone are rich enough for G_use_extract (they state location +
    event). The full article body usually just repeats the title sentence.
    """
    source_type = "GOV"
    output_filename = "raw_gov.jsonl"

    def __init__(self, url: str = DOR_NEWS_URL, pages: int = 1):
        self.url = url
        self.pages = pages  # how many list pages to scan (default: 1 = ~10 items)

    def fetch(self) -> list[RawRecord]:
        seen = _seen_hashes(FIXTURES_DIR / self.output_filename)
        records: list[RawRecord] = []
        ts = now_iso()

        for page in range(1, self.pages + 1):
            page_url = self.url if page == 1 else f"{self.url}?page={page}"
            html = _get(page_url)
            if not html:
                break

            tree = HTMLParser(html)
            items = tree.css("div.shadowed-box")
            if not items:
                print(f"[dor_scraper] no .shadowed-box items on page {page}; "
                      "selector may have changed — inspect dor.gov.np/home/news")
                break

            for item in items:
                link_node = item.css_first("h6 a")
                if not link_node:
                    continue
                title = link_node.text(strip=True)
                if not title or len(title) < 10:
                    continue  # skip nav-link noise

                date_node = item.css_first("div.mt-2")
                date_str = date_node.text(strip=True) if date_node else ""
                # strip the calendar icon text that sometimes leaks in
                date_str = date_str.replace("  ", " ").strip()

                text = title + (f" | {date_str}" if date_str else "")
                h = _hash(text)
                if h not in seen:
                    seen.add(h)
                    records.append({"ts": ts, "source_type": self.source_type,
                                    "text": text})

        print(f"[dor_scraper] {len(records)} new record(s) from {self.pages} page(s)")
        return records


# ── Nepal Police Disaster Notice scraper ──────────────────────────────────────

class NepalPoliceScraper(Source):
    """
    Scrapes the Nepal Police consolidated road-blockage bulletin.

    List page structure (verified 2026-07-31):
      table.table-01 > tbody > tr
        td (date) | td.text-primary.f1 > a[href] (title + notice link) | td (action)

    Notice article structure:
      article
        div.d-flex > div > h4.text-blue-2  ← title
        div.d-flex > div > p.des           ← Nepali date
        p.MsoNormal                         ← content paragraphs (one per district/item)

    The bulletin typically lists 5–15 districts in one document; we store it as
    a single record so G_use_extract can process each district section.
    """
    source_type = "GOV"
    output_filename = "raw_gov.jsonl"

    def __init__(self, list_url: str = POLICE_LIST_URL):
        self.list_url = list_url

    def fetch(self) -> list[RawRecord]:
        seen = _seen_hashes(FIXTURES_DIR / self.output_filename)

        # Step 1: find the latest notice URL from the list page
        list_html = _get(self.list_url)
        if not list_html:
            return []

        tree = HTMLParser(list_html)
        rows = tree.css("table.table-01 tbody tr")
        if not rows:
            print("[police_scraper] no rows in विपद सूचना table; "
                  "inspect nepalpolice.gov.np/notices/bipad-notice/")
            return []

        notice_url: str | None = None
        for row in rows:
            link = row.css_first("td a")
            if link:
                href = link.attributes.get("href", "")
                if href and not href.startswith("http"):
                    href = POLICE_BASE + href
                if href:
                    notice_url = href
                    break  # take the most recent (first row)

        if not notice_url:
            print("[police_scraper] no notice link found in विपद सूचना table")
            return []

        # Step 2: fetch the full notice article
        article_html = _get(notice_url)
        if not article_html:
            return []

        atree = HTMLParser(article_html)
        article = atree.css_first("article")
        if not article:
            print(f"[police_scraper] no <article> element at {notice_url}; "
                  "page structure may have changed")
            return []

        # Title
        title_node = article.css_first("h4")
        title = title_node.text(strip=True) if title_node else ""

        # Content: class MsoNormal paragraphs (skip empty / short ones)
        paras = [
            n.text(separator=" ", strip=True)
            for n in article.css("p.MsoNormal")
            if n.text(strip=True) and len(n.text(strip=True)) > 5
        ]
        content = "\n".join(paras)

        if not content:
            # Fallback: whole article visible text
            content = article.text(separator="\n", strip=True)[:6000]
            print(f"[police_scraper] p.MsoNormal fallback used — "
                  "verify article structure at {notice_url}")

        text = (f"{title}\n{content}").strip()
        if not text:
            print(f"[police_scraper] empty text extracted from {notice_url}")
            return []

        h = _hash(text)
        if h in seen:
            print("[police_scraper] notice already recorded (hash match), skipping")
            return []

        ts = now_iso()
        print(f"[police_scraper] 1 new record from {notice_url}")
        return [{"ts": ts, "source_type": self.source_type, "text": text}]


# ── Aggregate GovScraper ──────────────────────────────────────────────────────

class GovScraper(Source):
    """
    Aggregates DoR news + Nepal Police notices into raw_gov.jsonl.
    This is the single entry point Lane A's pipeline should call.

    Recommended poll interval: 6h (both sources update ~daily).
    """
    source_type = "GOV"
    output_filename = "raw_gov.jsonl"

    def __init__(self) -> None:
        self.dor = DorNewsScraper()
        self.police = NepalPoliceScraper()

    def fetch(self) -> list[RawRecord]:
        records: list[RawRecord] = []
        records.extend(self.dor.fetch())
        records.extend(self.police.fetch())
        return records


# ── standalone run ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    scraper = GovScraper()
    records = scraper.run(append=True)
    print(f"\n[gov_scraper] wrote {len(records)} record(s) to "
          f"{FIXTURES_DIR / scraper.output_filename}")
    for r in records[:3]:
        print(f"  [{r['ts']}] {r['text'][:120]}")
