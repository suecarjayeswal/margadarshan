"""
2nd-pass smart filter: screens incoming text BEFORE the main Gemma pipeline.
Rejects: memes, old news, maintenance-completion reports, political content,
         weather-only forecasts, advertisements.
Passes:  any text containing credible Nepal road-disruption signals.

Usage:
    from app.content_filter import filter_content
    result = filter_content(text)
    if result.verdict == "REJECT":
        return {"filtered": True, "reason": result.reason}
"""
from __future__ import annotations
import re

# ── Disruption pass-signals ──────────────────────────────────────────────────
_DISRUPTION_PATS = [
    # English road-disruption verbs / nouns
    r"\bblock(?:ed|ing|s)?\b",
    r"\bclos(?:ed|ing|ure)?\b",
    r"\bdisrupt(?:ed|ion|s)?\b",
    r"\bobstruct(?:ed|ion)?\b",
    r"\blandslide\b",
    r"\bflood(?:ed|ing)?\b",
    r"\bheavy\s+rain\b",
    r"\bavalanche\b",
    r"\bdebris\b",
    r"\bcurfew\b",
    r"\baccident\b",
    r"\bcrash\b",
    r"\bhalted?\b",
    r"\btraffic\s+(?:jam|stopped?|halt)\b",
    r"\broad\s+(?:fail|dam|wash)\w*",
    r"\bbridg\w+\s+(?:fail|wash|block|clos)\w*",
    r"\bDoR\b",
    r"\bhighway\s+(?:block|clos|disrupt)\w*",
    # Nepal-specific
    r"\bpahiro\b",
    r"\bbadhi\b",
    r"\bbaadhi\b",
    # Nepali script keywords
    r"पहिरो",
    r"बाढी",
    r"अवरुद्ध",
    r"थप्प",
    r"रोकि",
    r"सडक\s+बन्द",
    r"राजमार्ग",
    r"DoR",
    # Authority warning (future disruption)
    r"\bwarn(?:s|ing|ed)?\b.*(?:rain|flood|landslide|storm|cloud)",
    r"(?:rain|flood|landslide|storm).*\bwarn(?:s|ing|ed)?\b",
    r"भारी\s+वर्षा",
    r"सतर्क",
]

DISRUPTION_RE = re.compile(
    "|".join(_DISRUPTION_PATS),
    re.IGNORECASE | re.UNICODE,
)

# ── Rejection rules (id, pattern, human reason) ─────────────────────────────
_REJECTION_RULES: list[tuple[str, re.Pattern, str]] = [

    # 1. Maintenance / road-opening completion reports
    ("completion_report",
     re.compile(
         r"\b("
         r"(?:road|highway|bridge)\s+(?:re)?open(?:ed|s)?\b"
         r"|construction\s+(?:done|complete|finish)\w*"
         r"|pavement?\s+(?:done|laid|complet)\w*"
         r"|traffic\s+restor\w*"
         r"|maintenance\s+(?:done|complet|finish)\w*"
         r"|खुलेको\s+छ"          # "is now open" in Nepali
         r"|यातायात\s+सुचारु"     # "traffic resumed"
         r")",
         re.IGNORECASE | re.UNICODE,
     ),
     "Road-opening or maintenance-completion report — not an active disruption"),

    # 2. Weather-only forecast (no road keyword alongside)
    ("weather_only",
     re.compile(
         r"\b("
         r"weather\s+(?:forecast|report|update|advisory)"
         r"|partly\s+cloud\w+"
         r"|clear\s+sky"
         r"|मौसम\s+(?:सामान्य|सफा|राम्रो)"
         r"|precipitation\s+(?:expected|likely|chance)"
         r")\b",
         re.IGNORECASE | re.UNICODE,
     ),
     "Weather-only forecast without road disruption signal"),

    # 3. Old-news date markers (pre-2024 references)
    ("old_news",
     re.compile(
         r"\b(201[0-9]|202[012]|202[3])[-/]",
         re.IGNORECASE,
     ),
     "References an old date — likely archival or irrelevant"),

    # 4. Memes / jokes / entertainment
    ("meme_entertainment",
     re.compile(
         r"(😂|🤣|😆|🙈|🙉|🙊|👍|🔥|💀)"
         r"|(haha|hehe|\blol\b|lmao|lmfao|😂|xD|kek)"
         r"|\b(meme|viral|trending|bruh|oof|ratio|yikes|sus)\b"
         r"|\b(jokes?|kidding|😆)\b",
         re.IGNORECASE | re.UNICODE,
     ),
     "Likely a meme or entertainment post"),

    # 5. Political / election content
    ("political",
     re.compile(
         r"\b("
         r"election|ballot|candidate|party\s+rally|manifesto"
         r"|congress|माओवादी|प्रचण्ड|ओली|देउवा|नेकपा"
         r"|vote|polling|democracy"
         r")\b",
         re.IGNORECASE | re.UNICODE,
     ),
     "Political content — not a road disruption"),

    # 6. Advertisements
    ("advertisement",
     re.compile(
         r"\b("
         r"(?:buy|order|purchase)\s+now"
         r"|(?:limited|special)\s+(?:time\s+)?(?:offer|deal)"
         r"|(?:free|express)\s+deliver\w+"
         r"|(?:discount|voucher|coupon|promo|sale)"
         r"|follow\s+us|subscribe\s+(?:now|today|for)"
         r"|click\s+(?:link|here|below)"
         r")\b",
         re.IGNORECASE,
     ),
     "Looks like an advertisement"),

    # 7. Explicit 'no disruption' announcement
    ("no_disruption",
     re.compile(
         r"\bno\s+(?:road\s+)?(?:disruption|blockage|closure|accident|incident)s?\s+"
         r"(?:report(?:ed)?|found|detected|today)\b",
         re.IGNORECASE,
     ),
     "Explicit 'no disruption' statement"),
]


class FilterResult:
    __slots__ = ("verdict", "reason", "disruption_match")

    def __init__(self, verdict: str, reason: str, disruption_match: str | None = None):
        self.verdict = verdict            # "PASS" or "REJECT"
        self.reason = reason
        self.disruption_match = disruption_match  # which keyword triggered pass

    def __repr__(self) -> str:
        return f"FilterResult(verdict={self.verdict!r}, reason={self.reason!r})"


def filter_content(text: str) -> FilterResult:
    """
    Screen text before the Gemma pipeline.
    Returns FilterResult(verdict="PASS") when the text deserves full Gemma analysis,
    or FilterResult(verdict="REJECT", reason=...) otherwise.
    """
    if not text or len(text.strip()) < 15:
        return FilterResult("REJECT", "Text too short")

    # ── 1. Check rejection patterns ──────────────────────────────────────────
    for rule_id, pattern, description in _REJECTION_RULES:
        if pattern.search(text):
            # Exception: if a strong disruption signal ALSO appears, defer to Gemma.
            # Example: "Road reopened after landslide debris cleared" — may contain
            # "landslide" + "reopened" → let Gemma classify as negation, not pre-reject.
            if DISRUPTION_RE.search(text) and rule_id not in ("meme_entertainment", "political", "advertisement", "old_news"):
                break  # don't reject — fall through to disruption check below
            return FilterResult("REJECT", description)

    # ── 2. Require at least one disruption keyword ───────────────────────────
    m = DISRUPTION_RE.search(text)
    if m:
        return FilterResult("PASS", "Disruption keyword matched", m.group())

    return FilterResult(
        "REJECT",
        "No credible road disruption signal (no block/flood/landslide/warning keywords)",
    )
