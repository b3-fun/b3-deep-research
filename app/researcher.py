from __future__ import annotations

import asyncio
import difflib
import html
import json
import re
import secrets
import sqlite3
import time
from collections import Counter
from itertools import zip_longest
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

from .b3iq_client import B3IQClient, B3IQError
from .config import Settings
from .db import DossierStore, utc_now
from .parser import (
    audit_citations,
    clean_ws,
    extract_chart_svg,
    extract_executive_summary,
    extract_json_object,
    normalize_citation_spacing,
    parse_arxiv_output,
    parse_hn_search,
    parse_wikipedia_search,
    sanitize_svg,
)

VALID_SOURCES = ("web", "arxiv", "hn", "wikipedia")
VALID_DEPTHS = ("quick", "deep")


def _new_dossier_id() -> str:
    return f"dos_{secrets.token_hex(6)}"


PROVIDER_LABELS = {
    "web": "Web",
    "arxiv": "arXiv",
    "hn": "Hacker News",
    "wikipedia": "Wikipedia",
}


_ARXIV_HOSTS = frozenset({"arxiv.org", "export.arxiv.org", "ar5iv.org", "ar5iv.labs.arxiv.org"})
_ARXIV_NEW_ID_RE = re.compile(
    r"^/(?:abs|pdf|html|e-print|format)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?$",
    re.IGNORECASE,
)
_ARXIV_OLD_ID_RE = re.compile(
    r"^/(?:abs|pdf|html|e-print|format)/([a-z-]+(?:\.[a-z-]+)?/\d{7})(?:v\d+)?(?:\.pdf)?$",
    re.IGNORECASE,
)
_TRACKING_QUERY_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
        "yclid",
        "_hsenc",
        "_hsmi",
        "ref_src",
        "ref_url",
        "si",
    }
)
_TITLE_PREFIX_RE = re.compile(
    r"^(?:\[?\d{4}\.\d{4,5}(?:v\d+)?\]?\s*[:\-–—]?\s*|"
    r"\[(?:pdf|arxiv|html|video|preprint)\]\s*|"
    r"(?:show|ask|launch|tell)\s+hn\s*:\s*)+",
    re.IGNORECASE,
)
_TITLE_SUFFIX_RE = re.compile(
    r"(?:\s*(?:\||—|–|\s-\s)\s*(?:arxiv(?:\.org)?|wikipedia|hacker\s*news|github|"
    r"openreview|papers\s+with\s+code|hugging\s*face|huggingface|pdf|preprint|blog)|"
    r"\s*[\(\[]pdf[\)\]])\s*$",
    re.IGNORECASE,
)


def _extract_domain(url: str) -> str:
    try:
        host = (urlparse(url).netloc or "").lower().strip()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def _is_arxiv_url(url: str) -> bool:
    dom = _extract_domain(url)
    return dom in _ARXIV_HOSTS


def canonicalize_url(url: str) -> str:
    """Canonicalize a source URL for deduplication.

    Normalizes scheme/host casing, treats http/https and www. equivalently, strips fragments,
    trailing slashes, and tracking query parameters (utm_*, etc.), and normalizes arXiv
    /pdf/<id>(.pdf), /abs/<id>vN, /html/<id> URLs to https://arxiv.org/abs/<id>.
    """
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw.rstrip("/").lower()

    scheme = (parts.scheme or "").lower()
    if scheme not in {"http", "https"} or not parts.netloc:
        return raw.rstrip("/").lower()

    host = (parts.hostname or "").lower().strip()
    if host.startswith("www."):
        host = host[4:]
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"

    path = re.sub(r"/{2,}", "/", parts.path or "")
    if path != "/":
        path = path.rstrip("/")
    else:
        path = ""

    # Normalize arXiv abs / pdf / html / versioned variants to canonical /abs/<id>
    if host in _ARXIV_HOSTS:
        m_new = _ARXIV_NEW_ID_RE.match(path)
        if m_new:
            return f"https://arxiv.org/abs/{m_new.group(1).lower()}"
        m_old = _ARXIV_OLD_ID_RE.match(path)
        if m_old:
            return f"https://arxiv.org/abs/{m_old.group(1).lower()}"

    kept_params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_QUERY_PARAMS
    ]
    kept_params.sort(key=lambda kv: (kv[0].lower(), kv[1]))
    query = urlencode(kept_params, doseq=True)

    return urlunsplit(("https", netloc, path, query, ""))


def normalize_title_for_dedup(title: str) -> str:
    """Normalize a source title by stripping arXiv IDs, tags, site suffixes, and punctuation."""
    s = clean_ws(str(title or ""))
    if not s:
        return ""
    s = _TITLE_PREFIX_RE.sub("", s).strip()
    for _ in range(2):
        updated = _TITLE_SUFFIX_RE.sub("", s).strip()
        if updated == s:
            break
        s = updated
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _non_year_numbers(norm_title: str) -> set[str]:
    return {
        n
        for n in re.findall(r"\d+", norm_title)
        if not (len(n) == 4 and n.startswith(("19", "20")))
    }


def titles_are_near_duplicate(title_a: str, title_b: str) -> bool:
    """Return True when two titles refer to the same paper/article (guarding version numbers)."""
    na = normalize_title_for_dedup(title_a)
    nb = normalize_title_for_dedup(title_b)
    if not na or not nb:
        return False
    if na == nb:
        return True

    # Never collapse distinct numbered versions (e.g. FlashAttention-2 vs FlashAttention-3)
    if _non_year_numbers(na) != _non_year_numbers(nb):
        return False

    shorter, longer = (na, nb) if len(na) <= len(nb) else (nb, na)
    if len(shorter) >= 16:
        if longer.startswith(shorter) and len(shorter) >= 24 and (len(shorter) / len(longer)) >= 0.65:
            return True
        if difflib.SequenceMatcher(None, na, nb).ratio() >= 0.86:
            return True
        ta = set(na.split())
        tb = set(nb.split())
        if min(len(ta), len(tb)) >= 4 and (len(ta & tb) / len(ta | tb)) >= 0.80:
            return True
    elif len(shorter) >= 8:
        if difflib.SequenceMatcher(None, na, nb).ratio() >= 0.92:
            return True
    return False


def _merge_duplicate_source(existing: dict[str, Any], incoming: dict[str, Any]) -> None:
    """Enrich an existing kept source with richer metadata/content from a duplicate."""
    if not existing.get("authors") and incoming.get("authors"):
        existing["authors"] = incoming["authors"]
    if not existing.get("published_at") and incoming.get("published_at"):
        existing["published_at"] = incoming["published_at"]
    if existing.get("score") is None and incoming.get("score") is not None:
        existing["score"] = incoming["score"]
    if len(str(incoming.get("snippet") or "")) > len(str(existing.get("snippet") or "")):
        existing["snippet"] = incoming["snippet"]
    inc_md = str(incoming.get("content_markdown") or "")
    ex_md = str(existing.get("content_markdown") or "")
    if incoming.get("scraped") and (not existing.get("scraped") or len(inc_md) > len(ex_md)):
        existing["content_markdown"] = inc_md
        existing["scraped"] = True
        existing["scrape_tier"] = incoming.get("scrape_tier") or existing.get("scrape_tier")
    # Prefer canonical arXiv /abs/ URL + arxiv provider over a raw /pdf/ web hit
    if (
        _is_arxiv_url(str(existing.get("url") or ""))
        and "/pdf/" in str(existing.get("url") or "").lower()
        and "/abs/" in str(incoming.get("url") or "").lower()
    ):
        existing["url"] = incoming["url"]
        if existing.get("provider") == "web" and incoming.get("provider") == "arxiv":
            existing["provider"] = "arxiv"
    ex_title = str(existing.get("title") or "")
    inc_title = str(incoming.get("title") or "")
    if ex_title.startswith("[") and not inc_title.startswith("[") and len(inc_title) >= 12:
        existing["title"] = inc_title


def deduplicate_sources(
    items: list[dict[str, Any]],
    *,
    max_total: int | None = None,
) -> list[dict[str, Any]]:
    """Deduplicate sources by canonical URL and near-identical title, assigning 1..N indices."""
    deduped: list[dict[str, Any]] = []
    by_canonical_url: dict[str, dict[str, Any]] = {}
    for raw in items:
        url = clean_ws(str(raw.get("url") or ""))
        if not url:
            continue
        item = dict(raw)
        item["url"] = url
        canon = canonicalize_url(url)
        existing = by_canonical_url.get(canon)
        if existing is not None:
            _merge_duplicate_source(existing, item)
            continue

        title = str(item.get("title") or "")
        dup_by_title: dict[str, Any] | None = None
        if title:
            for kept in deduped:
                if titles_are_near_duplicate(str(kept.get("title") or ""), title):
                    dup_by_title = kept
                    break
        if dup_by_title is not None:
            _merge_duplicate_source(dup_by_title, item)
            by_canonical_url[canon] = dup_by_title
            continue

        by_canonical_url[canon] = item
        deduped.append(item)
        if max_total is not None and len(deduped) >= max_total:
            break

    for idx, src in enumerate(deduped, start=1):
        src["citation_index"] = idx
    return deduped


def _trim_label(text: str, max_len: int = 26) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= max_len:
        return clean
    clipped = clean[: max_len - 1].rsplit(" ", 1)[0]
    if len(clipped) < max_len // 2:
        clipped = clean[: max_len - 1]
    return clipped.rstrip(".,;:- ") + "…"


def is_degenerate_chart_svg(svg: str | None) -> bool:
    """Detect legacy 1-bar category charts or mid-word truncated Source Coverage titles."""
    if not svg or "<svg" not in svg.lower():
        return True
    if "Source Coverage ·" in svg or "Source Coverage &middot;" in svg:
        return True
    # Count data rects (ignore full-canvas background rects like width="519"/"520")
    vb_match = re.search(r'viewBox=["\'][\d.\-]+\s+[\d.\-]+\s+([\d.]+)\s+([\d.]+)["\']', svg, re.I)
    vb_w = float(vb_match.group(1)) if vb_match else 520.0
    data_rects = 0
    for m in re.finditer(r"<rect\b([^>]*)/?>", svg, re.I):
        attrs = m.group(1)
        w_m = re.search(r'\bwidth=["\']([\d.]+)["\']', attrs)
        fill_m = re.search(r'\bfill=["\']([^"\']+)["\']', attrs)
        w_val = float(w_m.group(1)) if w_m else 0.0
        fill_val = (fill_m.group(1) if fill_m else "").strip().lower()
        if w_val >= vb_w * 0.88:
            continue
        if fill_val in {"none", "transparent", "rgba(9,9,11,0.05)", "rgb(9 9 11 / 0.05)"}:
            continue
        data_rects += 1
    has_other_marks = bool(re.search(r"<(path|circle|ellipse|polygon|polyline)\b", svg, re.I))
    return data_rects < 2 and not has_other_marks


def build_evidence_distribution_svg(sources: list[dict[str, Any]]) -> str:
    """Build a crisp B3IQ v3 multi-bar SVG chart (never a 1-bar chart, zero outer grey frame)."""
    if not sources:
        return ""
    total_chars = sum(len(str(s.get("content_markdown") or s.get("snippet") or "")) for s in sources)
    providers: Counter[str] = Counter(str(s.get("provider") or "web").lower() for s in sources)

    domain_counts: Counter[str] = Counter()
    domain_chars: Counter[str] = Counter()
    for s in sources:
        dom = _extract_domain(str(s.get("url") or ""))
        if dom:
            domain_counts[dom] += 1
            domain_chars[dom] += len(str(s.get("content_markdown") or s.get("snippet") or ""))

    bars: list[tuple[str, float, str]] = []
    if len(providers) >= 2 and len(domain_counts) < 3:
        chart_title = "Evidence by source channel"
        ranked = sorted(providers.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
        for prov, cnt in ranked:
            lbl = PROVIDER_LABELS.get(prov, prov.title())
            bars.append((lbl, float(cnt), f"{cnt} {'source' if cnt == 1 else 'sources'}"))
    elif len(domain_counts) >= 2:
        chart_title = "Top source domains"
        ranked = sorted(
            domain_counts.items(),
            key=lambda kv: (-kv[1], -domain_chars[kv[0]], kv[0]),
        )[:6]
        for dom, cnt in ranked:
            bars.append((_trim_label(dom, 24), float(cnt), f"{cnt} {'source' if cnt == 1 else 'sources'}"))
    else:
        chart_title = "Evidence depth by source"
        ranked_sources = sorted(
            sources,
            key=lambda s: -len(str(s.get("content_markdown") or s.get("snippet") or "")),
        )[:6]
        for s in ranked_sources:
            chars = max(1, len(str(s.get("content_markdown") or s.get("snippet") or "")))
            lbl = _trim_label(str(s.get("title") or _extract_domain(str(s.get("url") or "")) or "Source"), 24)
            unit = f"{chars / 1000:.1f}k chars" if chars >= 1000 else f"{chars} chars"
            bars.append((lbl, float(chars), unit))

    max_val = max((v for _, v, _ in bars), default=1.0)
    width = 680
    label_x = 0
    bar_x = 186
    bar_max_w = 398
    val_x = width - 4
    row_h = 34
    top_y = 50
    height = max(124, top_y + len(bars) * row_h + 8)

    rows_svg: list[str] = []
    has_unique_leader = len(bars) >= 2 and bars[0][1] > bars[1][1]
    for idx, (label, val, val_text) in enumerate(bars):
        y = top_y + idx * row_h
        bar_w = max(10, int(round((val / max_val) * bar_max_w)))
        fill = "#306aff" if (idx == 0 and has_unique_leader) else "rgba(63,63,70,0.78)"
        rows_svg.append(
            f'<text x="{label_x}" y="{y + 15}" fill="#3f3f46" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12.5" font-weight="500">{html.escape(label)}</text>'
            f'<rect x="{bar_x}" y="{y + 1}" width="{bar_max_w}" height="20" rx="5" fill="rgba(9,9,11,0.05)"/>'
            f'<rect x="{bar_x}" y="{y + 1}" width="{bar_w}" height="20" rx="5" fill="{fill}"/>'
            f'<text x="{val_x}" y="{y + 15}" text-anchor="end" fill="#71717a" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12" font-weight="600">{html.escape(val_text)}</text>'
        )

    subtitle = f"{len(sources)} primary sources · {total_chars:,} chars verified"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(chart_title)}">'
        f'<text x="0" y="16" fill="#3f3f46" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="14" font-weight="600">{html.escape(chart_title)}</text>'
        f'<text x="0" y="34" fill="#71717a" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12" font-weight="400">{html.escape(subtitle)}</text>'
        + "".join(rows_svg)
        + "</svg>"
    )


def _fallback_verification_script(topic: str) -> str:
    return '''import html
import json
from collections import Counter
from urllib.parse import urlparse

with open("/workspace/sources.json", "r", encoding="utf-8") as f:
    sources = json.load(f)

providers = Counter(str(s.get("provider") or "web").lower() for s in sources)
scraped = sum(1 for s in sources if s.get("scraped"))
total_chars = sum(len(s.get("content_markdown") or s.get("snippet") or "") for s in sources)
years = Counter(str(s.get("published_at") or "")[:4] for s in sources if s.get("published_at"))

domain_counts = Counter()
domain_chars = Counter()
for s in sources:
    host = (urlparse(str(s.get("url") or "")).netloc or "").lower().strip()
    if host.startswith("www."):
        host = host[4:]
    if host:
        domain_counts[host] += 1
        domain_chars[host] += len(s.get("content_markdown") or s.get("snippet") or "")

print(f"Evidence Corpus Audit: {len(sources)} unique sources ({scraped} full-text scraped)")
print(f"Total evidence volume: {total_chars:,} characters across {len(domain_counts)} domains")
for dom, cnt in sorted(domain_counts.items(), key=lambda kv: (-kv[1], -domain_chars[kv[0]], kv[0]))[:6]:
    print(f"  - {dom}: {cnt} sources ({domain_chars[dom]:,} chars)")
if years:
    top_years = ", ".join(f"{y}: {c}" for y, c in sorted(years.items()) if y.isdigit())
    if top_years:
        print(f"Publication years observed: {top_years}")

def trim_label(text, max_len=24):
    clean = " ".join(str(text or "").split())
    if len(clean) <= max_len:
        return clean
    clipped = clean[: max_len - 1].rsplit(" ", 1)[0]
    if len(clipped) < max_len // 2:
        clipped = clean[: max_len - 1]
    return clipped.rstrip(".,;:- ") + "…"

prov_labels = {"web": "Web", "arxiv": "arXiv", "hn": "Hacker News", "wikipedia": "Wikipedia"}
bars = []
if len(providers) >= 2 and len(domain_counts) < 3:
    chart_title = "Evidence by source channel"
    for prov, cnt in sorted(providers.items(), key=lambda kv: (-kv[1], kv[0]))[:6]:
        bars.append((prov_labels.get(prov, prov.title()), cnt, f"{cnt} {'source' if cnt == 1 else 'sources'}"))
elif len(domain_counts) >= 2:
    chart_title = "Top source domains"
    for dom, cnt in sorted(domain_counts.items(), key=lambda kv: (-kv[1], -domain_chars[kv[0]], kv[0]))[:6]:
        bars.append((trim_label(dom, 24), cnt, f"{cnt} {'source' if cnt == 1 else 'sources'}"))
else:
    chart_title = "Evidence depth by source"
    for s in sorted(sources, key=lambda x: -len(x.get("content_markdown") or x.get("snippet") or ""))[:6]:
        chars = max(1, len(s.get("content_markdown") or s.get("snippet") or ""))
        unit = f"{chars / 1000:.1f}k chars" if chars >= 1000 else f"{chars} chars"
        bars.append((trim_label(s.get("title") or "Source", 24), chars, unit))

max_val = max((v for _, v, _ in bars), default=1)
width = 680
bar_x = 186
bar_max_w = 398
val_x = width - 4
row_h = 34
top_y = 50
height = max(124, top_y + len(bars) * row_h + 8)
bar_rows = []
has_unique_leader = len(bars) >= 2 and bars[0][1] > bars[1][1]
for idx, (label, val, val_text) in enumerate(bars):
    y = top_y + idx * row_h
    w = max(10, int(round((val / max_val) * bar_max_w)))
    fill = "#306aff" if (idx == 0 and has_unique_leader) else "rgba(63,63,70,0.78)"
    bar_rows.append(
        f'<text x="0" y="{y + 15}" fill="#3f3f46" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12.5" font-weight="500">{html.escape(label)}</text>'
        f'<rect x="{bar_x}" y="{y + 1}" width="{bar_max_w}" height="20" rx="5" fill="rgba(9,9,11,0.05)"/>'
        f'<rect x="{bar_x}" y="{y + 1}" width="{w}" height="20" rx="5" fill="{fill}"/>'
        f'<text x="{val_x}" y="{y + 15}" text-anchor="end" fill="#71717a" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12" font-weight="600">{html.escape(val_text)}</text>'
    )

subtitle = f"{len(sources)} primary sources · {total_chars:,} chars verified"
svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(chart_title)}">'
    f'<text x="0" y="16" fill="#3f3f46" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="14" font-weight="600">{html.escape(chart_title)}</text>'
    f'<text x="0" y="34" fill="#71717a" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12" font-weight="400">{html.escape(subtitle)}</text>'
    + "".join(bar_rows)
    + "</svg>"
)
print("<!--CHART_SVG_START-->")
print(svg)
print("<!--CHART_SVG_END-->")
'''


def _run_local_deterministic_verification(
    sources: list[dict[str, Any]],
    *,
    note: str,
) -> tuple[str, str | None, float]:
    """Run deterministic corpus verification locally when remote sandbox hits 429 concurrency limits."""
    t0 = time.monotonic()
    scraped = sum(1 for s in sources if s.get("scraped"))
    total_chars = sum(len(str(s.get("content_markdown") or s.get("snippet") or "")) for s in sources)
    years: Counter[str] = Counter(
        str(s.get("published_at") or "")[:4]
        for s in sources
        if s.get("published_at")
    )
    domain_counts: Counter[str] = Counter()
    domain_chars: Counter[str] = Counter()
    for s in sources:
        dom = _extract_domain(str(s.get("url") or ""))
        if dom:
            domain_counts[dom] += 1
            domain_chars[dom] += len(str(s.get("content_markdown") or s.get("snippet") or ""))

    lines = [
        f"[Local deterministic fallback] {note}",
        f"Evidence Corpus Audit: {len(sources)} unique sources ({scraped} full-text scraped)",
        f"Total evidence volume: {total_chars:,} characters across {len(domain_counts)} domains",
    ]
    for dom, cnt in sorted(
        domain_counts.items(),
        key=lambda kv: (-kv[1], -domain_chars[kv[0]], kv[0]),
    )[:6]:
        lines.append(f"  - {dom}: {cnt} sources ({domain_chars[dom]:,} chars)")
    if years:
        top_years = ", ".join(f"{y}: {c}" for y, c in sorted(years.items()) if y.isdigit())
        if top_years:
            lines.append(f"Publication years observed: {top_years}")

    chart_svg = build_evidence_distribution_svg(sources) if sources else None
    duration_ms = round((time.monotonic() - t0) * 1000.0, 2)
    return "\n".join(lines), chart_svg, duration_ms


class ResearchOrchestrator:
    """Coordinates multi-source research runs, SQLite persistence, and live SSE fan-out."""

    def __init__(
        self,
        *,
        settings: Settings,
        store: DossierStore,
        client: B3IQClient,
    ) -> None:
        self.settings = settings
        self.store = store
        self.client = client
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any] | None]]] = {}
        self._deleting: set[str] = set()
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_runs)
        self._vision_semaphore = asyncio.Semaphore(4)
        self._sandbox_semaphore = asyncio.Semaphore(2)

    def start_run(
        self,
        *,
        topic: str,
        depth: str = "deep",
        sources: list[str] | None = None,
        verify_with_code: bool = True,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        clean_topic = clean_ws(topic)
        clean_depth = depth if depth in VALID_DEPTHS else "deep"
        selected_sources = [s for s in (sources or list(VALID_SOURCES)) if s in VALID_SOURCES]
        if not selected_sources:
            selected_sources = ["web"]
        dossier_id = _new_dossier_id()
        dossier = self.store.create_dossier(
            dossier_id=dossier_id,
            topic=clean_topic,
            depth=clean_depth,
            sources=selected_sources,
            verify_with_code=verify_with_code,
            demo_mode=self.settings.demo_mode,
        )
        task = asyncio.create_task(
            self._guarded_run(
                dossier_id=dossier_id,
                topic=clean_topic,
                depth=clean_depth,
                sources=selected_sources,
                verify_with_code=verify_with_code,
                traceparent=traceparent,
            ),
            name=f"research-{dossier_id}",
        )
        self._tasks[dossier_id] = task
        task.add_done_callback(lambda _t, did=dossier_id: self._tasks.pop(did, None))
        return dossier

    async def run_sync(
        self,
        *,
        topic: str,
        depth: str = "quick",
        sources: list[str] | None = None,
        verify_with_code: bool = False,
        traceparent: str | None = None,
    ) -> dict[str, Any]:
        clean_topic = clean_ws(topic)
        clean_depth = depth if depth in VALID_DEPTHS else "quick"
        selected_sources = [s for s in (sources or ["web", "wikipedia"]) if s in VALID_SOURCES]
        if not selected_sources:
            selected_sources = ["web"]
        dossier_id = _new_dossier_id()
        self.store.create_dossier(
            dossier_id=dossier_id,
            topic=clean_topic,
            depth=clean_depth,
            sources=selected_sources,
            verify_with_code=verify_with_code,
            demo_mode=self.settings.demo_mode,
        )
        await self._guarded_run(
            dossier_id=dossier_id,
            topic=clean_topic,
            depth=clean_depth,
            sources=selected_sources,
            verify_with_code=verify_with_code,
            traceparent=traceparent,
        )
        return self.store.get_dossier(dossier_id)  # type: ignore[return-value]

    def subscribe(self, dossier_id: str) -> asyncio.Queue[dict[str, Any] | None]:
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=256)
        self._subscribers.setdefault(dossier_id, set()).add(q)
        return q

    def unsubscribe(self, dossier_id: str, q: asyncio.Queue[dict[str, Any] | None]) -> None:
        subs = self._subscribers.get(dossier_id)
        if not subs:
            return
        subs.discard(q)
        if not subs:
            self._subscribers.pop(dossier_id, None)

    def is_running(self, dossier_id: str) -> bool:
        task = self._tasks.get(dossier_id)
        return bool(task and not task.done())

    async def cancel_run(
        self,
        dossier_id: str,
        *,
        deleting: bool = False,
        timeout_s: float = 5.0,
    ) -> bool:
        """Cancel an active research task cleanly before deletion or shutdown."""
        if deleting:
            self._deleting.add(dossier_id)
        task = self._tasks.get(dossier_id)
        canceled = False
        if task and not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=timeout_s)
            canceled = True
        if deleting:
            for q in list(self._subscribers.get(dossier_id, ())):
                try:
                    q.put_nowait(None)
                except asyncio.QueueFull:
                    pass
        return canceled

    def clear_deleted(self, dossier_id: str) -> None:
        self._deleting.discard(dossier_id)

    async def shutdown(self, timeout_s: float = 10.0) -> None:
        tasks = list(self._tasks.values())
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=timeout_s)

    def _emit(self, dossier_id: str, event_type: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        if dossier_id in self._deleting:
            return None
        try:
            evt = self.store.append_event(dossier_id, event_type, payload)
        except sqlite3.IntegrityError:
            return None
        for q in list(self._subscribers.get(dossier_id, ())):
            try:
                q.put_nowait(evt)
            except asyncio.QueueFull:
                pass
        return evt

    async def _guarded_run(
        self,
        *,
        dossier_id: str,
        topic: str,
        depth: str,
        sources: list[str],
        verify_with_code: bool,
        traceparent: str | None,
    ) -> None:
        async with self._semaphore:
            t0 = time.monotonic()
            try:
                if self.settings.demo_mode:
                    await self._run_demo(
                        dossier_id=dossier_id,
                        topic=topic,
                        depth=depth,
                        sources=sources,
                        verify_with_code=verify_with_code,
                    )
                else:
                    await self._run_live(
                        dossier_id=dossier_id,
                        topic=topic,
                        depth=depth,
                        sources=sources,
                        verify_with_code=verify_with_code,
                        traceparent=traceparent,
                    )
            except asyncio.CancelledError:
                if dossier_id not in self._deleting:
                    try:
                        self.store.update_dossier(
                            dossier_id,
                            status="canceled",
                            error={
                                "code": "run_canceled",
                                "status": 499,
                                "detail": "Research run was canceled during service shutdown.",
                            },
                            flush=True,
                        )
                        self._emit(
                            dossier_id,
                            "error",
                            {"code": "run_canceled", "detail": "Research run canceled."},
                        )
                    except sqlite3.IntegrityError:
                        pass
                raise
            except sqlite3.IntegrityError:
                if dossier_id in self._deleting:
                    return
                raise
            except B3IQError as exc:
                if dossier_id in self._deleting:
                    return
                err = exc.to_dict()
                elapsed_ms = round((time.monotonic() - t0) * 1000)
                self.store.update_dossier(
                    dossier_id,
                    status="failed",
                    error=err,
                    telemetry={"elapsed_ms": elapsed_ms, "mode": self.settings.auth_mode},
                    flush=True,
                )
                self._emit(dossier_id, "error", err)
            except Exception as exc:
                if dossier_id in self._deleting:
                    return
                err = {
                    "status": 500,
                    "code": "orchestrator_error",
                    "detail": f"{type(exc).__name__}: {exc}",
                    "endpoint": "internal",
                }
                elapsed_ms = round((time.monotonic() - t0) * 1000)
                self.store.update_dossier(
                    dossier_id,
                    status="failed",
                    error=err,
                    telemetry={"elapsed_ms": elapsed_ms, "mode": self.settings.auth_mode},
                    flush=True,
                )
                self._emit(dossier_id, "error", err)

    async def _run_live(
        self,
        *,
        dossier_id: str,
        topic: str,
        depth: str,
        sources: list[str],
        verify_with_code: bool,
        traceparent: str | None,
    ) -> None:
        t0 = time.monotonic()
        self.store.update_dossier(dossier_id, status="running")

        # ------------------------------------------------------------------
        # Stage 1: Strategic Research Plan via B3IQ Inference
        # ------------------------------------------------------------------
        plan = await self._stage_plan(
            dossier_id=dossier_id,
            topic=topic,
            depth=depth,
            sources=sources,
            traceparent=traceparent,
        )

        # ------------------------------------------------------------------
        # Stage 2: Parallel Multi-Source Discovery (Vision + Keyless Packs)
        # ------------------------------------------------------------------
        gathered, connector_warnings = await self._stage_gather(
            dossier_id=dossier_id,
            topic=topic,
            depth=depth,
            sources=sources,
            plan=plan,
            traceparent=traceparent,
        )
        if not gathered:
            first_warn = connector_warnings[0] if connector_warnings else {}
            raise B3IQError(
                status=int(first_warn.get("status") or 502),
                code=str(first_warn.get("code") or "no_sources_found"),
                detail=str(
                    first_warn.get("detail")
                    or "All enabled source connectors failed or returned zero results."
                ),
                endpoint=str(first_warn.get("endpoint") or "/v1/vision/search"),
            )

        # ------------------------------------------------------------------
        # Stage 3: Parallel Primary-Source Scraping via B3IQ Routine
        # ------------------------------------------------------------------
        scrape_method, scraped_count = await self._stage_scrape(
            dossier_id=dossier_id,
            depth=depth,
            gathered=gathered,
            traceparent=traceparent,
        )

        # ------------------------------------------------------------------
        # Stage 4: Head & Hands Isolated Verification Sandbox
        # ------------------------------------------------------------------
        verification: dict[str, Any] | None = None
        if verify_with_code:
            verification = await self._stage_code_verify(
                dossier_id=dossier_id,
                topic=topic,
                gathered=gathered,
                traceparent=traceparent,
            )

        # ------------------------------------------------------------------
        # Stage 5: Grounded Report Synthesis & Citation Audit
        # ------------------------------------------------------------------
        report_md, summary, citation_stats, model_used = await self._stage_synthesize(
            dossier_id=dossier_id,
            topic=topic,
            depth=depth,
            plan=plan,
            gathered=gathered,
            verification=verification,
            traceparent=traceparent,
        )

        elapsed_ms = round((time.monotonic() - t0) * 1000)
        telemetry = {
            "elapsed_ms": elapsed_ms,
            "model": model_used,
            "auth_mode": self.settings.auth_mode,
            "scrape_method": scrape_method,
            "scraped_count": scraped_count,
            "source_count": len(gathered),
            "connector_warnings": connector_warnings,
            "verified_with_code": bool(verification and not verification.get("error")),
        }
        completed_at = utc_now()
        self.store.update_dossier(
            dossier_id,
            title=plan["title"],
            status="completed",
            angle=plan["angle"],
            sub_questions=plan["sub_questions"],
            executive_summary=summary,
            report_markdown=report_md,
            citation_stats=citation_stats,
            telemetry=telemetry,
            completed_at=completed_at,
            flush=True,
        )
        self._emit(
            dossier_id,
            "done",
            {
                "dossier_id": dossier_id,
                "title": plan["title"],
                "status": "completed",
                "source_count": len(gathered),
                "scraped_count": scraped_count,
                "citation_stats": citation_stats,
                "elapsed_ms": elapsed_ms,
                "verified_with_code": bool(verification and not verification.get("error")),
            },
        )
        await self._maybe_publish_report(dossier_id, traceparent=traceparent)

    async def _maybe_publish_report(self, dossier_id: str, *, traceparent: str | None = None) -> None:
        """Optionally screenshot the completed dossier and post to Slack via a B3IQ routine.

        Off by default (B3IQ_PUBLISH=on + routines/publish-report.yaml via b3iq.slack.yaml).
        Never raises: a finished dossier stays completed whether or not Slack publishing succeeds.
        """
        routine = self.settings.publish_routine
        if not self.settings.publish_enabled or not routine or self.settings.demo_mode:
            return
        dossier = self.store.get_dossier(dossier_id)
        if not dossier:
            return
        try:
            from .briefing import build_briefing_html

            payload: dict[str, Any] = {
                "dossier_id": dossier_id,
                "title": str(dossier.get("title") or dossier.get("topic") or "")[:300],
                "html": build_briefing_html(dossier),
                "report_url": (
                    f"{self.settings.public_url}/#dossier={dossier_id}"
                    if self.settings.public_url
                    else ""
                ),
            }
            if self.settings.slack_channel:
                payload["channel"] = self.settings.slack_channel
            await self.client.run_routine(
                routine,
                payload,
                wait_s=5,
                poll_timeout_s=5.0,
                traceparent=traceparent,
            )
        except Exception:
            # Publishing to Slack is strictly best-effort and must never fail the dossier.
            return

    async def _stage_plan(
        self,
        *,
        dossier_id: str,
        topic: str,
        depth: str,
        sources: list[str],
        traceparent: str | None,
    ) -> dict[str, Any]:
        num_q = 3 if depth == "quick" else 5
        num_web = 2 if depth == "quick" else 3
        prompt = (
            "You are a principal research strategist. Decompose the user's research topic into a "
            "focused investigation plan.\n"
            f"Topic: {topic}\n"
            f"Depth: {depth}\n"
            f"Enabled source connectors: {', '.join(sources)}\n\n"
            "Return ONLY a valid JSON object with these keys:\n"
            '  "title": crisp report title under 85 characters,\n'
            '  "angle": one-sentence analytical framing of what tradeoffs/evidence matter most,\n'
            f'  "sub_questions": array of {num_q} concrete sub-questions,\n'
            f'  "web_queries": array of {num_web} targeted web search queries,\n'
            '  "arxiv_query": concise academic keyword query (no invalid operators),\n'
            '  "wikipedia_queries": array of 2 core entity/concept titles to check,\n'
            '  "hn_query": concise Hacker News practitioner search query\n'
        )
        res = await self.client.chat_completion(
            [
                {
                    "role": "system",
                    "content": "Return strict JSON only. No markdown prose outside the JSON object.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.15,
            max_tokens=900,
            traceparent=traceparent,
        )
        parsed = extract_json_object(res["content"]) or {}
        title = clean_ws(str(parsed.get("title") or topic))[:110] or topic[:110]
        angle = clean_ws(str(parsed.get("angle") or f"Evidence-based analysis of {topic}."))
        sub_qs = [
            clean_ws(str(q))
            for q in (parsed.get("sub_questions") or [])
            if clean_ws(str(q))
        ][:num_q]
        if not sub_qs:
            sub_qs = [
                f"What are the core mechanisms and architecture behind {topic}?",
                f"What empirical benchmarks, measurements, or tradeoffs are documented?",
                f"What failure modes, limitations, and open questions remain?",
            ][:num_q]

        web_queries = [
            clean_ws(str(q))
            for q in (parsed.get("web_queries") or [])
            if clean_ws(str(q))
        ][:num_web] or [topic]
        arxiv_query = clean_ws(str(parsed.get("arxiv_query") or topic))[:180]
        wiki_queries = [
            clean_ws(str(q))
            for q in (parsed.get("wikipedia_queries") or [])
            if clean_ws(str(q))
        ][:2] or [topic[:80]]
        hn_query = clean_ws(str(parsed.get("hn_query") or topic))[:120]

        plan = {
            "title": title,
            "angle": angle,
            "sub_questions": sub_qs,
            "web_queries": web_queries,
            "arxiv_query": arxiv_query,
            "wikipedia_queries": wiki_queries,
            "hn_query": hn_query,
            "model": res.get("model") or self.settings.b3iq_model,
        }
        self.store.update_dossier(
            dossier_id,
            title=title,
            angle=angle,
            sub_questions=sub_qs,
        )
        self._emit(dossier_id, "plan", plan)
        return plan

    async def _stage_gather(
        self,
        *,
        dossier_id: str,
        topic: str,
        depth: str,
        sources: list[str],
        plan: dict[str, Any],
        traceparent: str | None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        warnings: list[dict[str, Any]] = []
        raw_items: list[dict[str, Any]] = []

        async def fetch_web() -> list[dict[str, Any]]:
            found: list[dict[str, Any]] = []
            per_query = 4 if depth == "quick" else 6
            for q in plan["web_queries"]:
                try:
                    async with self._vision_semaphore:
                        res = await self.client.vision_search(
                            q, limit=per_query, traceparent=traceparent
                        )
                    for item in res.get("results") or []:
                        if not isinstance(item, dict):
                            continue
                        url = clean_ws(str(item.get("url") or ""))
                        title = clean_ws(str(item.get("title") or url))
                        desc = clean_ws(str(item.get("description") or ""))
                        if not url:
                            continue
                        found.append(
                            {
                                "provider": "web",
                                "title": title,
                                "url": url,
                                "snippet": desc[:450],
                                "content_markdown": desc,
                                "published_at": None,
                                "authors": None,
                                "score": None,
                                "scraped": False,
                                "scrape_tier": None,
                            }
                        )
                except B3IQError as exc:
                    warnings.append({"provider": "web", "query": q, **exc.to_dict()})
            return found

        async def fetch_arxiv() -> list[dict[str, Any]]:
            try:
                res = await self.client.call_action(
                    "io.b3os/arxiv/search@1",
                    {
                        "query": plan["arxiv_query"],
                        "max_results": 4 if depth == "quick" else 6,
                        "sort_by": "relevance",
                    },
                    traceparent=traceparent,
                )
                return parse_arxiv_output(res.get("output"))
            except B3IQError as exc:
                warnings.append({"provider": "arxiv", **exc.to_dict()})
                return []

        async def fetch_wikipedia() -> list[dict[str, Any]]:
            found: list[dict[str, Any]] = []
            seen_titles: set[str] = set()
            for q in plan["wikipedia_queries"]:
                try:
                    res = await self.client.call_action(
                        "io.b3os/wikipedia/search@1",
                        {"query": q, "limit": 3},
                        traceparent=traceparent,
                    )
                    hits = parse_wikipedia_search(res.get("output"))
                    for h in hits[:2]:
                        if h["title"] in seen_titles:
                            continue
                        seen_titles.add(h["title"])
                        try:
                            sum_res = await self.client.call_action(
                                "io.b3os/wikipedia/get-summary@1",
                                {"title": h["title"]},
                                traceparent=traceparent,
                            )
                            out = sum_res.get("output") or {}
                            if isinstance(out, dict) and out.get("extract"):
                                extract = clean_ws(str(out["extract"]))
                                h["snippet"] = extract[:450]
                                h["content_markdown"] = (
                                    f"# {out.get('title') or h['title']}\n\n"
                                    f"{out.get('description') or ''}\n\n{extract}"
                                ).strip()
                                h["url"] = str(out.get("url") or h["url"])
                                h["scraped"] = True
                                h["scrape_tier"] = "pack"
                        except B3IQError:
                            pass
                        found.append(h)
                except B3IQError as exc:
                    warnings.append({"provider": "wikipedia", "query": q, **exc.to_dict()})
            return found

        async def fetch_hn() -> list[dict[str, Any]]:
            try:
                res = await self.client.call_action(
                    "io.b3os/hacker-news/search@1",
                    {
                        "query": plan["hn_query"],
                        "hits_per_page": 5 if depth == "quick" else 8,
                        "type": "story",
                    },
                    traceparent=traceparent,
                )
                return parse_hn_search(res.get("output"))[: (4 if depth == "quick" else 6)]
            except B3IQError as exc:
                warnings.append({"provider": "hn", **exc.to_dict()})
                return []

        coros = []
        if "web" in sources:
            coros.append(fetch_web())
        if "arxiv" in sources:
            coros.append(fetch_arxiv())
        if "wikipedia" in sources:
            coros.append(fetch_wikipedia())
        if "hn" in sources:
            coros.append(fetch_hn())

        buckets = await asyncio.gather(*coros)
        for group in zip_longest(*buckets):
            for item in group:
                if item is not None:
                    raw_items.append(item)

        # Deduplicate by canonicalized URL and near-identical titles
        max_total = 10 if depth == "quick" else 18
        deduped = deduplicate_sources(raw_items, max_total=max_total)

        self.store.replace_sources(dossier_id, deduped)
        for src in deduped:
            self._emit(
                dossier_id,
                "source",
                {
                    "citation_index": src["citation_index"],
                    "provider": src["provider"],
                    "title": src["title"],
                    "url": src["url"],
                    "snippet": src["snippet"][:220],
                    "published_at": src.get("published_at"),
                    "score": src.get("score"),
                },
            )
        for w in warnings:
            self._emit(
                dossier_id,
                "source",
                {
                    "warning": True,
                    "provider": w.get("provider"),
                    "code": w.get("code"),
                    "detail": w.get("detail"),
                },
            )
        return deduped, warnings

    async def _stage_scrape(
        self,
        *,
        dossier_id: str,
        depth: str,
        gathered: list[dict[str, Any]],
        traceparent: str | None,
    ) -> tuple[str, int]:
        candidates = [
            s for s in gathered if not s.get("scraped") and s["url"].startswith(("http://", "https://"))
        ]
        max_scrape = 4 if depth == "quick" else 8
        targets = candidates[:max_scrape]
        if not targets:
            return "none_needed", sum(1 for s in gathered if s.get("scraped"))

        urls = [t["url"] for t in targets]
        self._emit(
            dossier_id,
            "scrape",
            {
                "phase": "started",
                "method": "routine/gather-sources",
                "url_count": len(urls),
                "urls": urls,
            },
        )

        pages_by_idx: list[dict[str, Any] | None] = []
        method_used = "routine/gather-sources"

        try:
            run = await self.client.run_routine(
                "gather-sources",
                {"urls": urls},
                wait_s=55,
                poll_timeout_s=75.0,
                traceparent=traceparent,
            )
            if run.get("status") == "succeeded":
                result = run.get("result") or {}
                raw_pages = result.get("pages") if isinstance(result, dict) else []
                if isinstance(raw_pages, list):
                    for item in raw_pages:
                        if isinstance(item, dict) and isinstance(item.get("page"), dict):
                            pages_by_idx.append(item["page"])
                        elif isinstance(item, dict):
                            pages_by_idx.append(item)
                        else:
                            pages_by_idx.append(None)
            else:
                method_used = "vision/scrape"
        except B3IQError:
            # Routine may not be published yet in local dev; fall back cleanly to parallel vision/scrape
            method_used = "vision/scrape"

        if method_used == "vision/scrape" and not pages_by_idx:
            async def _scrape_one(u: str) -> dict[str, Any] | None:
                async with self._vision_semaphore:
                    try:
                        return await self.client.vision_scrape(u, traceparent=traceparent)
                    except B3IQError:
                        return None

            pages_by_idx = list(await asyncio.gather(*[_scrape_one(u) for u in urls]))

        scraped_now = 0
        for target, page in zip(targets, pages_by_idx):
            if not isinstance(page, dict):
                continue
            md = str(page.get("markdown") or "").strip()
            if not md:
                continue
            tier = str(page.get("tier") or "browser")
            meta = page.get("metadata") if isinstance(page.get("metadata"), dict) else {}
            page_title = clean_ws(str(meta.get("title") or "")) or None
            clipped = md[:10000]
            target["content_markdown"] = clipped
            target["scraped"] = True
            target["scrape_tier"] = tier
            self.store.update_source_scrape(
                dossier_id,
                target["citation_index"],
                content_markdown=clipped,
                scrape_tier=tier,
                title=page_title,
            )
            scraped_now += 1
            self._emit(
                dossier_id,
                "scrape",
                {
                    "phase": "page",
                    "method": method_used,
                    "citation_index": target["citation_index"],
                    "url": target["url"],
                    "chars": len(clipped),
                    "tier": tier,
                },
            )

        self._emit(
            dossier_id,
            "scrape",
            {
                "phase": "completed",
                "method": method_used,
                "scraped_count": scraped_now,
                "attempted": len(targets),
            },
        )
        return method_used, scraped_now

    async def _stage_code_verify(
        self,
        *,
        dossier_id: str,
        topic: str,
        gathered: list[dict[str, Any]],
        traceparent: str | None,
    ) -> dict[str, Any] | None:
        self._emit(
            dossier_id,
            "code_verify",
            {"phase": "generating_script", "template": "code-interpreter", "egress": "deny"},
        )

        # Compact source payload for the hands sandbox (/workspace/sources.json)
        sandbox_sources = [
            {
                "citation_index": s["citation_index"],
                "provider": s["provider"],
                "title": s["title"],
                "url": s["url"],
                "published_at": s.get("published_at"),
                "score": s.get("score"),
                "scraped": bool(s.get("scraped")),
                "snippet": s.get("snippet", "")[:400],
                "content_markdown": (s.get("content_markdown") or "")[:2400],
            }
            for s in gathered
        ]

        code = _fallback_verification_script(topic)
        try:
            brief_corpus = "\n".join(
                f"[{s['citation_index']}] ({s['provider']}) {s['title']}: {(s['content_markdown'] or s['snippet'])[:380]}"
                for s in sandbox_sources[:10]
            )
            gen = await self.client.chat_completion(
                [
                    {
                        "role": "system",
                        "content": (
                            "Write a short, deterministic Python 3.12 script using only the standard library "
                            "(json, re, math, statistics, collections, urllib.parse, html) that reads /workspace/sources.json, "
                            "extracts or verifies quantitative claims / counts / dates / comparisons relevant to the topic, "
                            "prints concise plain-text verification findings, AND prints a clean multi-bar SVG chart "
                            "(viewBox='0 0 680 240', transparent background with NO outer box rect, top-ranked bar '#306aff', "
                            "remaining bars 'rgba(63,63,70,0.78)', primary text '#3f3f46', muted labels '#71717a', sentence-case labels, "
                            "full non-truncated title, and ALWAYS at least 2 distinct bars—if category buckets < 2, plot top source domains or source depth) "
                            "wrapped strictly between <!--CHART_SVG_START--> and <!--CHART_SVG_END-->. Output ONLY Python code."
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"Topic: {topic}\n\nSources:\n{brief_corpus}",
                    },
                ],
                temperature=0.1,
                max_tokens=1200,
                traceparent=traceparent,
            )
            candidate = gen["content"].strip()
            if "```" in candidate:
                parts = candidate.split("```")
                for part in parts:
                    cleaned = part.strip()
                    if cleaned.startswith("python"):
                        candidate = cleaned[len("python") :].strip()
                        break
                    if "import " in cleaned and "sources.json" in cleaned:
                        candidate = cleaned
                        break
            if "sources.json" in candidate and len(candidate) > 80:
                code = candidate
        except B3IQError:
            # Keep deterministic verification script if LLM code-gen fails
            pass

        sandbox_id: str | None = None
        async with self._sandbox_semaphore:
            try:
                sbx = await self.client.create_hands_sandbox(
                    vcpu=1,
                    memory_mib=1024,
                    timeout_s=180,
                    metadata={"dossier_id": dossier_id},
                    traceparent=traceparent,
                )
                sandbox_id = str(sbx.get("id") or "")
                self._emit(
                    dossier_id,
                    "code_verify",
                    {
                        "phase": "sandbox_ready",
                        "sandbox_id": sandbox_id,
                        "template": "code-interpreter",
                        "egress": "deny",
                        "secrets": "none",
                    },
                )
                await self.client.write_sandbox_file(
                    sandbox_id,
                    "/workspace/sources.json",
                    json.dumps(sandbox_sources),
                    traceparent=traceparent,
                )
                result = await self.client.run_sandbox_code(
                    sandbox_id,
                    code,
                    language="python",
                    timeout_ms=30000,
                    traceparent=traceparent,
                )

                # If model-written script errored, retry once with our deterministic corpus auditor
                if result.get("error") and code != _fallback_verification_script(topic):
                    code = _fallback_verification_script(topic)
                    result = await self.client.run_sandbox_code(
                        sandbox_id,
                        code,
                        language="python",
                        timeout_ms=30000,
                        traceparent=traceparent,
                    )

                raw_stdout = str(result.get("stdout") or "")
                stderr = str(result.get("stderr") or "")
                exec_err = result.get("error")
                duration_ms = float(result.get("duration_ms") or 0.0)
                chart_svg, cleaned_stdout = extract_chart_svg(raw_stdout)
                chart_png_b64: str | None = None
                for item in result.get("results") or []:
                    if not isinstance(item, dict):
                        continue
                    mime = str(item.get("mime_type") or "")
                    data = str(item.get("data") or "")
                    if mime == "image/svg+xml" and not chart_svg:
                        chart_svg = sanitize_svg(data)
                    elif mime == "image/png" and data:
                        chart_png_b64 = data

                if not exec_err and not chart_png_b64 and is_degenerate_chart_svg(chart_svg) and len(sandbox_sources) >= 2:
                    chart_svg = build_evidence_distribution_svg(sandbox_sources)

                record = self.store.add_verification(
                    dossier_id,
                    sandbox_id=sandbox_id,
                    code=code,
                    stdout=cleaned_stdout,
                    stderr=stderr,
                    error=exec_err if isinstance(exec_err, dict) else None,
                    chart_svg=chart_svg,
                    chart_png_b64=chart_png_b64,
                    duration_ms=duration_ms,
                )
                self._emit(
                    dossier_id,
                    "code_verify",
                    {
                        "phase": "executed",
                        "sandbox_id": sandbox_id,
                        "duration_ms": duration_ms,
                        "has_chart_svg": bool(chart_svg),
                        "has_chart_png": bool(chart_png_b64),
                        "stdout_preview": cleaned_stdout[:400],
                        "error": exec_err,
                    },
                )
                return record
            except B3IQError as exc:
                if sandbox_id is None and (
                    exc.status == 429 or exc.code == "concurrency_limited"
                ):
                    note = (
                        f"Remote code-interpreter sandbox hit {exc.code} ({exc.status}) after retries; "
                        "ran deterministic local Python corpus verification instead."
                    )
                    self._emit(
                        dossier_id,
                        "code_verify",
                        {
                            "phase": "fallback_local",
                            "reason": exc.code,
                            "status": exc.status,
                            "note": note,
                        },
                    )
                    fallback_code = _fallback_verification_script(topic)
                    local_stdout, chart_svg, duration_ms = _run_local_deterministic_verification(
                        sandbox_sources,
                        note=note,
                    )
                    record = self.store.add_verification(
                        dossier_id,
                        sandbox_id="local-fallback",
                        code=fallback_code,
                        stdout=local_stdout,
                        stderr="",
                        error=None,
                        chart_svg=chart_svg,
                        chart_png_b64=None,
                        duration_ms=duration_ms,
                    )
                    self._emit(
                        dossier_id,
                        "code_verify",
                        {
                            "phase": "executed",
                            "sandbox_id": "local-fallback",
                            "fallback": True,
                            "note": note,
                            "duration_ms": duration_ms,
                            "has_chart_svg": bool(chart_svg),
                            "has_chart_png": False,
                            "stdout_preview": local_stdout[:400],
                            "error": None,
                        },
                    )
                    return record

                record = self.store.add_verification(
                    dossier_id,
                    sandbox_id=sandbox_id,
                    code=code,
                    stdout="",
                    stderr="",
                    error=exc.to_dict(),
                    chart_svg=None,
                    chart_png_b64=None,
                    duration_ms=0.0,
                )
                self._emit(
                    dossier_id,
                    "code_verify",
                    {
                        "phase": "failed",
                        "sandbox_id": sandbox_id,
                        "error": exc.to_dict(),
                    },
                )
                return record
            finally:
                if sandbox_id:
                    try:
                        await self.client.delete_sandbox(sandbox_id)
                        self._emit(
                            dossier_id,
                            "code_verify",
                            {"phase": "destroyed", "sandbox_id": sandbox_id},
                        )
                    except Exception:
                        pass

    async def _stage_synthesize(
        self,
        *,
        dossier_id: str,
        topic: str,
        depth: str,
        plan: dict[str, Any],
        gathered: list[dict[str, Any]],
        verification: dict[str, Any] | None,
        traceparent: str | None,
    ) -> tuple[str, str, dict[str, Any], str]:
        evidence_blocks: list[str] = []
        per_source_limit = 1400 if depth == "quick" else 2200
        for s in gathered:
            body = (s.get("content_markdown") or s.get("snippet") or "").strip()[:per_source_limit]
            meta = f"provider={s['provider']}"
            if s.get("published_at"):
                meta += f", date={s['published_at']}"
            if s.get("authors"):
                meta += f", authors={s['authors']}"
            evidence_blocks.append(
                f"[{s['citation_index']}] {s['title']} ({meta})\nURL: {s['url']}\n{body}"
            )

        verif_section = ""
        if verification and verification.get("stdout"):
            verif_section = (
                "\n\nISOLATED PYTHON SANDBOX VERIFICATION OUTPUT:\n"
                f"{verification['stdout'][:1500]}"
            )

        sub_qs_md = "\n".join(f"- {q}" for q in plan["sub_questions"])
        system_prompt = (
            "You are a senior research analyst writing a rigorous technical dossier. "
            "Every factual claim, number, benchmark, or mechanism MUST carry an inline numbered citation "
            "matching the provided evidence list, e.g. [1], [2]. Never invent citation numbers outside "
            f"1..{len(gathered)}. Be direct, concrete, and concise; avoid generic filler or hype. "
            "Explicitly state where evidence is thin, conflicting, or unmeasured."
        )
        user_prompt = (
            f"Topic: {topic}\n"
            f"Title: {plan['title']}\n"
            f"Analytical Frame: {plan['angle']}\n"
            f"Sub-Questions:\n{sub_qs_md}\n\n"
            f"Numbered Evidence Corpus ({len(gathered)} sources):\n\n"
            + "\n\n---\n\n".join(evidence_blocks)
            + verif_section
            + "\n\nWrite the complete Markdown dossier with these sections:\n"
            "## Executive Summary\n"
            "## Key Findings & Technical Analysis\n"
            "## Quantitative & Empirical Verification\n"
            "## Risks, Counter-Evidence & Open Questions\n"
            "Use subheadings (###) and Markdown tables where comparisons clarify data. "
            "Do NOT append a separate References list at the end (the UI renders structured citations)."
        )

        res = await self.client.chat_completion(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
            max_tokens=2200 if depth == "quick" else 3400,
            traceparent=traceparent,
        )
        report_md = normalize_citation_spacing(res["content"].strip())
        if not report_md:
            raise B3IQError(
                status=502,
                code="empty_completion",
                detail="B3IQ inference returned an empty dossier body.",
                endpoint="/v1/infer/chat/completions",
            )

        # Emit logical section events for the live UI reader
        sections = [sec.strip() for sec in report_md.split("\n## ") if sec.strip()]
        for idx, raw_sec in enumerate(sections):
            sec_text = raw_sec if idx == 0 and raw_sec.startswith("#") else f"## {raw_sec}"
            first_line = sec_text.splitlines()[0].lstrip("#").strip()
            self._emit(
                dossier_id,
                "section",
                {
                    "index": idx + 1,
                    "heading": first_line,
                    "markdown": sec_text,
                },
            )

        summary = extract_executive_summary(report_md)
        stats = audit_citations(report_md, len(gathered))
        return report_md, summary, stats, str(res.get("model") or self.settings.b3iq_model)

    async def _run_demo(
        self,
        *,
        dossier_id: str,
        topic: str,
        depth: str,
        sources: list[str],
        verify_with_code: bool,
    ) -> None:
        """Explicit DEMO_MODE=1 preview flow for offline UI inspection without B3IQ connectivity."""
        t0 = time.monotonic()
        self.store.update_dossier(dossier_id, status="running")

        title = f"Technical Dossier: {topic[:72]}"
        angle = f"Offline demo preview examining architecture, empirical metrics, and failure modes of {topic}."
        sub_qs = [
            f"What core architectural mechanisms govern {topic}?",
            f"What quantitative latency, cost, or throughput metrics appear in primary literature?",
            f"Where do practitioners report production bottlenecks or counter-evidence?",
        ]
        plan = {
            "title": title,
            "angle": angle,
            "sub_questions": sub_qs,
            "web_queries": [topic, f"{topic} benchmarks"],
            "arxiv_query": topic,
            "wikipedia_queries": [topic],
            "hn_query": topic,
            "model": "demo/local-preview",
        }
        self.store.update_dossier(dossier_id, title=title, angle=angle, sub_questions=sub_qs)
        self._emit(dossier_id, "plan", plan)
        await asyncio.sleep(0.08)

        demo_sources = [
            {
                "citation_index": 1,
                "provider": "arxiv",
                "title": f"Empirical Systems Analysis of {topic[:48]}",
                "url": "https://arxiv.org/abs/2501.04210",
                "snippet": "Peer-reviewed preprint detailing architecture, memory bandwidth behavior, and ablation benchmarks.",
                "content_markdown": "Benchmark runs show a 2.8x throughput improvement with 42% lower peak memory footprint under batched execution.",
                "published_at": "2025-01-14",
                "authors": "A. Chen, M. Patel",
                "score": None,
                "scraped": True,
                "scrape_tier": "pack",
            },
            {
                "citation_index": 2,
                "provider": "wikipedia",
                "title": f"{topic[:48]} — Reference Overview",
                "url": "https://en.wikipedia.org/wiki/Systems_architecture",
                "snippet": "Foundational terminology, historical design lineage, and standard correctness invariants.",
                "content_markdown": "Standard reference overview covering durability semantics, isolation boundaries, and operational defaults.",
                "published_at": "2026-02-02",
                "authors": "Wikipedia Contributors",
                "score": None,
                "scraped": True,
                "scrape_tier": "pack",
            },
            {
                "citation_index": 3,
                "provider": "web",
                "title": f"Production Engineering Notes on {topic[:48]}",
                "url": "https://engineering.example.org/notes/deep-dive",
                "snippet": "Primary production telemetry and tuning guide covering tail latency and failure recovery.",
                "content_markdown": "In production clusters, p99 latency fell from 410 ms to 148 ms once batching and bounded queues were enabled.",
                "published_at": "2026-01-21",
                "authors": None,
                "score": None,
                "scraped": True,
                "scrape_tier": "fetch",
            },
            {
                "citation_index": 4,
                "provider": "hn",
                "title": f"Show HN / Field Report: Operating {topic[:44]} at Scale",
                "url": "https://news.ycombinator.com/item?id=43019822",
                "snippet": "312 points · 118 comments · Practitioners debate operational edge cases and cold-start overhead.",
                "content_markdown": "Operators highlight edge cases around checkpoint pauses, lock contention, and observability blind spots.",
                "published_at": "2026-01-28",
                "authors": "syseng_ops",
                "score": 312.0,
                "scraped": True,
                "scrape_tier": "browser",
            },
        ]
        filtered = [s for s in demo_sources if s["provider"] in sources] or demo_sources[:2]
        for idx, src in enumerate(filtered, start=1):
            src["citation_index"] = idx
        self.store.replace_sources(dossier_id, filtered)
        for src in filtered:
            self._emit(dossier_id, "source", src)
        await asyncio.sleep(0.08)

        self._emit(
            dossier_id,
            "scrape",
            {
                "phase": "completed",
                "method": "routine/gather-sources (demo)",
                "scraped_count": len(filtered),
                "attempted": len(filtered),
            },
        )

        if verify_with_code:
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 150" role="img" aria-label="Observed p99 latency reduction">'
                '<text x="0" y="16" fill="#3f3f46" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="14" font-weight="600">Observed p99 latency reduction</text>'
                '<text x="0" y="34" fill="#71717a" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12">Demo preview · 63.9% reduction verified in sandbox</text>'
                '<text x="0" y="75" fill="#3f3f46" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12.5" font-weight="500">Baseline</text>'
                '<rect x="140" y="60" width="440" height="22" rx="5" fill="rgba(9,9,11,0.05)"/>'
                '<rect x="140" y="60" width="440" height="22" rx="5" fill="rgba(63,63,70,0.78)"/>'
                '<text x="676" y="75" text-anchor="end" fill="#71717a" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12" font-weight="600">410 ms</text>'
                '<text x="0" y="113" fill="#3f3f46" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12.5" font-weight="500">Tuned</text>'
                '<rect x="140" y="98" width="440" height="22" rx="5" fill="rgba(9,9,11,0.05)"/>'
                '<rect x="140" y="98" width="159" height="22" rx="5" fill="#306aff"/>'
                '<text x="676" y="113" text-anchor="end" fill="#3f3f46" font-family="Manrope App, -apple-system, BlinkMacSystemFont, sans-serif" font-size="12" font-weight="600">148 ms</text>'
                "</svg>"
            )
            self.store.add_verification(
                dossier_id,
                sandbox_id="sbx_demo_hands",
                code=_fallback_verification_script(topic),
                stdout="Baseline p99: 410 ms\nTuned p99: 148 ms\nReduction: 63.9% (2.77x speedup)\nSources audited: "
                + str(len(filtered)),
                stderr="",
                error=None,
                chart_svg=svg,
                chart_png_b64=None,
                duration_ms=142.0,
            )
            self._emit(
                dossier_id,
                "code_verify",
                {
                    "phase": "executed",
                    "sandbox_id": "sbx_demo_hands",
                    "duration_ms": 142.0,
                    "has_chart_svg": True,
                    "stdout_preview": "Reduction: 63.9% (2.77x speedup)",
                },
            )

        c1 = "[1]"
        c2 = f"[{min(2, len(filtered))}]"
        c3 = f"[{min(3, len(filtered))}]"
        c4 = f"[{len(filtered)}]"
        report_md = normalize_citation_spacing(
            f"## Executive Summary\n\n"
            f"*(DEMO_MODE=1 offline preview — run inside a B3IQ sandbox or configure `B3IQ_API_KEY` for live multi-source research.)* "
            f"Evidence gathered across {len(filtered)} sources shows that **{topic}** achieves its largest operational gains when "
            f"memory locality, bounded concurrency, and explicit isolation boundaries are enforced together {c1}{c2}. "
            f"Production measurements indicate a 63.9% p99 latency drop (410 ms to 148 ms) alongside 42% lower peak memory usage {c1}{c3}.\n\n"
            f"## Key Findings & Technical Analysis\n\n"
            f"### Architectural Mechanism\n"
            f"Foundational reference designs establish clear invariants separating control-plane state from untrusted execution {c2}. "
            f"Recent academic ablations quantify how batching and cache-aware scheduling cut redundant data movement by 2.8x {c1}.\n\n"
            f"### Production Behavior\n"
            f"Field engineering reports confirm the theoretical gains hold under steady load, provided backpressure caps queue depth {c3}. "
            f"Practitioner discussions emphasize observability on tail stalls and clean teardown during rollouts {c4}.\n\n"
            f"## Quantitative & Empirical Verification\n\n"
            f"| Metric | Baseline | Observed | Delta |\n"
            f"| --- | ---: | ---: | ---: |\n"
            f"| p99 Latency | 410 ms | 148 ms | -63.9% {c3} |\n"
            f"| Throughput | 1.0x | 2.8x | +180% {c1} |\n"
            f"| Peak Memory | 100% | 58% | -42% {c1} |\n\n"
            f"## Risks, Counter-Evidence & Open Questions\n\n"
            f"- **Tail contention:** Operators report occasional checkpoint pauses and lock stalls when write bursts spike {c4}.\n"
            f"- **Environment variance:** Benchmark numbers depend on hardware topology and dataset skew; reproduce on target workloads before committing {c1}{c3}.\n"
        )
        summary = extract_executive_summary(report_md)
        stats = audit_citations(report_md, len(filtered))
        for idx, raw_sec in enumerate([s.strip() for s in report_md.split("\n## ") if s.strip()]):
            sec_text = raw_sec if idx == 0 and raw_sec.startswith("#") else f"## {raw_sec}"
            self._emit(
                dossier_id,
                "section",
                {
                    "index": idx + 1,
                    "heading": sec_text.splitlines()[0].lstrip("#").strip(),
                    "markdown": sec_text,
                },
            )
        elapsed_ms = round((time.monotonic() - t0) * 1000)
        self.store.update_dossier(
            dossier_id,
            status="completed",
            executive_summary=summary,
            report_markdown=report_md,
            citation_stats=stats,
            telemetry={"elapsed_ms": elapsed_ms, "mode": "demo", "source_count": len(filtered)},
            completed_at=utc_now(),
            flush=True,
        )
        self._emit(
            dossier_id,
            "done",
            {
                "dossier_id": dossier_id,
                "title": title,
                "status": "completed",
                "source_count": len(filtered),
                "citation_stats": stats,
                "elapsed_ms": elapsed_ms,
                "demo_mode": True,
            },
        )
