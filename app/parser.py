from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlsplit

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
_TAG_RE = re.compile(r"<[^>]+>")
_CITATION_RE = re.compile(r"\[([0-9]{1,9})\](?:\((?:[^()\n]|\([^()\n]*\))*\))?")
_CHART_MARKERS_RE = re.compile(
    r"<!--CHART_SVG_START-->(.*?)<!--CHART_SVG_END-->", re.DOTALL | re.IGNORECASE
)
_SVG_RE = re.compile(r"(<svg\b[^>]*>.*?</svg>)", re.DOTALL | re.IGNORECASE)
_UNSAFE_SVG_BLOCKS_RE = re.compile(
    r"<(script|foreignObject|iframe|object|embed)\b[^>]*>.*?</\1>",
    re.DOTALL | re.IGNORECASE,
)
_UNSAFE_SVG_SELF_CLOSING_RE = re.compile(
    r"<(script|foreignObject|iframe|object|embed)\b[^>]*/?>",
    re.IGNORECASE,
)
_ON_ATTR_RE = re.compile(r"""\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE)
_JS_URI_RE = re.compile(r"""(?:href|xlink:href)\s*=\s*["']\s*javascript:[^"']*["']""", re.IGNORECASE)
_CODE_SPAN_SPLIT_RE = re.compile(r"(```[\s\S]*?```|`[^`\n]+`)")
_ADJACENT_CITATIONS_RE = re.compile(r"(\[\d+\])[ \t]+(?=\[\d+\])")
_MULTI_SPACE_BEFORE_CIT_RE = re.compile(r"[ \t]{2,}(\[\d+\])")
_SPACE_AFTER_CIT_BEFORE_PUNCT_RE = re.compile(r"(\[\d+\])[ \t]+([.,;:!?)])(?!\.)")
_STRAY_SPACE_BEFORE_PUNCT_RE = re.compile(r"(?<=[A-Za-z0-9\)\]\*`])[ \t]+([.,;:!?])(?=\s|$|[\)\]]|[\"'])")


def normalize_citation_spacing(text: str | None) -> str:
    """Normalize whitespace around inline [n] citations and trailing punctuation outside code blocks."""
    if not text:
        return ""
    parts = _CODE_SPAN_SPLIT_RE.split(text)
    for idx in range(0, len(parts), 2):
        seg = parts[idx]
        if not seg:
            continue
        # Collapse spaces between consecutive citations: "[3] [7] [11]" -> "[3][7][11]"
        seg = _ADJACENT_CITATIONS_RE.sub(r"\1", seg)
        # Collapse multiple horizontal spaces before a citation
        seg = _MULTI_SPACE_BEFORE_CIT_RE.sub(r" \1", seg)
        # Remove stray whitespace between citation(s) and punctuation: "[11] ." -> "[11]."
        seg = _SPACE_AFTER_CIT_BEFORE_PUNCT_RE.sub(r"\1\2", seg)
        # Remove stray horizontal whitespace before prose punctuation (preserving ellipsis "..." and decimals ".5")
        seg = _STRAY_SPACE_BEFORE_PUNCT_RE.sub(r"\1", seg)
        parts[idx] = seg
    return "".join(parts)


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    cleaned = _TAG_RE.sub(" ", text)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def clean_ws(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def parse_arxiv_output(output: Any) -> list[dict[str, Any]]:
    """Parse io.b3os/arxiv/search output (Atom 1.0 XML or structured JSON list)."""
    if not isinstance(output, dict):
        return []

    atom_xml = output.get("atom")
    if isinstance(atom_xml, str) and atom_xml.strip():
        # Guard against XML entity expansion payloads
        if "<!ENTITY" in atom_xml.upper() or "<!DOCTYPE" in atom_xml.upper():
            atom_xml = re.sub(r"<!DOCTYPE[^>]*>", "", atom_xml, flags=re.IGNORECASE)
            atom_xml = re.sub(r"<!ENTITY[^>]*>", "", atom_xml, flags=re.IGNORECASE)
        try:
            root = ET.fromstring(atom_xml)
        except ET.ParseError:
            return []
        items: list[dict[str, Any]] = []
        for entry in root.findall("atom:entry", ATOM_NS):
            title = clean_ws(entry.findtext("atom:title", default="", namespaces=ATOM_NS))
            entry_id = clean_ws(entry.findtext("atom:id", default="", namespaces=ATOM_NS))
            summary = clean_ws(entry.findtext("atom:summary", default="", namespaces=ATOM_NS))
            published = clean_ws(entry.findtext("atom:published", default="", namespaces=ATOM_NS))
            authors = [
                clean_ws(a.findtext("atom:name", default="", namespaces=ATOM_NS))
                for a in entry.findall("atom:author", ATOM_NS)
            ]
            authors = [a for a in authors if a]
            url = entry_id
            for link in entry.findall("atom:link", ATOM_NS):
                if link.attrib.get("rel") == "alternate" and link.attrib.get("href"):
                    url = link.attrib["href"]
                    break
            if not url or not title:
                continue
            items.append(
                {
                    "provider": "arxiv",
                    "title": title,
                    "url": url,
                    "snippet": summary[:500],
                    "content_markdown": f"# {title}\n\nAuthors: {', '.join(authors[:6])}\nPublished: {published}\n\n{summary}",
                    "published_at": published[:10] if published else None,
                    "authors": ", ".join(authors[:5]) if authors else None,
                    "score": None,
                    "scraped": True,
                    "scrape_tier": "pack",
                }
            )
        return items

    # Fallback if structured list is supplied
    raw_entries = output.get("papers") or output.get("entries") or output.get("results") or []
    if not isinstance(raw_entries, list):
        return []
    items = []
    for entry in raw_entries:
        if not isinstance(entry, dict):
            continue
        title = clean_ws(str(entry.get("title") or ""))
        url = clean_ws(str(entry.get("url") or entry.get("id") or ""))
        summary = clean_ws(str(entry.get("summary") or entry.get("abstract") or ""))
        authors_val = entry.get("authors")
        if isinstance(authors_val, list):
            authors = ", ".join(str(a) for a in authors_val[:5])
        elif isinstance(authors_val, str):
            authors = authors_val
        else:
            authors = None
        if not url or not title:
            continue
        items.append(
            {
                "provider": "arxiv",
                "title": title,
                "url": url,
                "snippet": summary[:500],
                "content_markdown": f"# {title}\n\n{summary}",
                "published_at": str(entry.get("published") or "")[:10] or None,
                "authors": authors,
                "score": None,
                "scraped": True,
                "scrape_tier": "pack",
            }
        )
    return items


def parse_wikipedia_search(output: Any) -> list[dict[str, Any]]:
    if not isinstance(output, dict):
        return []
    results = output.get("results")
    if not isinstance(results, list):
        return []
    items: list[dict[str, Any]] = []
    for r in results:
        if not isinstance(r, dict):
            continue
        title = clean_ws(str(r.get("title") or ""))
        url = clean_ws(str(r.get("url") or ""))
        snippet = strip_html(str(r.get("snippet") or ""))
        if not title or not url:
            continue
        items.append(
            {
                "provider": "wikipedia",
                "title": title,
                "url": url,
                "snippet": snippet[:450],
                "content_markdown": snippet,
                "published_at": str(r.get("last_edited") or "")[:10] or None,
                "authors": "Wikipedia Contributors",
                "score": None,
                "scraped": False,
                "scrape_tier": "pack",
            }
        )
    return items


def parse_hn_search(output: Any) -> list[dict[str, Any]]:
    if not isinstance(output, dict):
        return []
    stories = output.get("stories") or output.get("hits") or []
    if not isinstance(stories, list):
        return []
    items: list[dict[str, Any]] = []
    for s in stories:
        if not isinstance(s, dict):
            continue
        title = clean_ws(str(s.get("title") or ""))
        url = clean_ws(str(s.get("url") or s.get("hn_url") or ""))
        hn_url = clean_ws(str(s.get("hn_url") or ""))
        if not title or not url:
            continue
        points = s.get("points")
        comments = s.get("comments")
        author = s.get("author")
        text = strip_html(str(s.get("text") or ""))
        meta_bits = []
        if points is not None:
            meta_bits.append(f"{points} points")
        if comments is not None:
            meta_bits.append(f"{comments} comments")
        if hn_url and hn_url != url:
            meta_bits.append(f"HN discussion: {hn_url}")
        snippet = text[:400] if text else " · ".join(meta_bits)
        items.append(
            {
                "provider": "hn",
                "title": title,
                "url": url,
                "snippet": snippet,
                "content_markdown": f"# {title}\n\n{' · '.join(meta_bits)}\n\n{text}".strip(),
                "published_at": str(s.get("created_at") or "")[:10] or None,
                "authors": str(author) if author else None,
                "score": float(points) if isinstance(points, (int, float)) else None,
                "scraped": False,
                "scrape_tier": None,
            }
        )
    items.sort(key=lambda x: x["score"] or 0.0, reverse=True)
    return items


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Extract a JSON object from an LLM reply, tolerating markdown code fences."""
    if not text:
        return None
    stripped = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL)
    candidates = [fence_match.group(1)] if fence_match else []
    candidates.append(stripped)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        candidates.append(stripped[start : end + 1])

    for cand in candidates:
        try:
            parsed = json.loads(cand)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


def source_material(source: dict[str, Any], depth: str, *, demo: bool = False) -> dict[str, str]:
    """Use the same text boundaries for synthesis, readers and follow-ups."""
    body = str(source.get("content_markdown") or source.get("snippet") or "").strip()
    if demo:
        kind = "Saved note"
    elif not body:
        kind = "Metadata only"
    elif source.get("scrape_tier") == "pack":
        kind = {"arxiv": "Abstract", "wikipedia": "Summary"}.get(source["provider"], "Listing")
    elif source.get("scraped"):
        kind = "Page extract"
    elif source["provider"] == "hn":
        kind = "HN listing"
    else:
        kind = "Search snippet"
    return {"evidence_type": kind, "evidence_excerpt": body[:1400 if depth == "quick" else 2200]}


def source_url(raw: str) -> str:
    if not raw or any(ch.isspace() or ch in "<>\\" for ch in raw):
        return ""
    try:
        url = urlsplit(raw)
        if url.scheme in {"http", "https"} and url.hostname and url.username is None:
            return raw
    except ValueError:
        pass
    return ""


def link_citations(markdown: str, sources: list[dict[str, Any]]) -> str:
    """Bind numeric references to the stored corpus, never a model-generated link."""
    urls = {int(s["citation_index"]): source_url(s["url"]) for s in sources}

    def replace(match: re.Match[str]) -> str:
        idx = int(match[1])
        if idx not in urls:
            return f"[{idx}] **(missing source)**"
        return f"[{idx}](<{urls[idx]}>)" if urls[idx] else f"[{idx}]"

    parts = _CODE_SPAN_SPLIT_RE.split(markdown)
    for i in range(0, len(parts), 2):
        parts[i] = _CITATION_RE.sub(replace, parts[i])
    return "".join(parts)


def audit_citations(report_markdown: str, source_count: int) -> dict[str, Any]:
    prose = _CODE_SPAN_SPLIT_RE.split(report_markdown or "")[::2]
    matches = [int(m.group(1)) for block in prose for m in _CITATION_RE.finditer(block)]
    valid = [n for n in matches if 1 <= n <= source_count]
    invalid = sorted({n for n in matches if n < 1 or n > source_count})
    unique_valid = sorted(set(valid))
    coverage = round(len(unique_valid) / source_count, 3) if source_count > 0 else 0.0
    return {
        "total_citations": len(valid),
        "unique_citations": len(unique_valid),
        "cited_indices": unique_valid,
        "invalid_indices": invalid,
        "source_count": source_count,
        "coverage_ratio": coverage,
    }


def sanitize_svg(svg_raw: str | None) -> str | None:
    if not svg_raw or "<svg" not in svg_raw.lower():
        return None
    m = _SVG_RE.search(svg_raw)
    if not m:
        return None
    svg = m.group(1)
    svg = _UNSAFE_SVG_BLOCKS_RE.sub("", svg)
    svg = _UNSAFE_SVG_SELF_CLOSING_RE.sub("", svg)
    svg = _ON_ATTR_RE.sub("", svg)
    svg = _JS_URI_RE.sub("", svg)
    return svg.strip()


def extract_chart_svg(stdout: str) -> tuple[str | None, str]:
    """Extract sanitized SVG chart from sandbox stdout and return (svg, cleaned_stdout)."""
    if not stdout:
        return None, ""
    marker_match = _CHART_MARKERS_RE.search(stdout)
    if marker_match:
        svg = sanitize_svg(marker_match.group(1))
        cleaned = (stdout[: marker_match.start()] + stdout[marker_match.end() :]).strip()
        return svg, cleaned
    svg_match = _SVG_RE.search(stdout)
    if svg_match:
        svg = sanitize_svg(svg_match.group(1))
        cleaned = (stdout[: svg_match.start()] + stdout[svg_match.end() :]).strip()
        return svg, cleaned
    return None, stdout.strip()


def extract_executive_summary(report_markdown: str) -> str:
    """Pull the first executive-summary paragraph out of the synthesized report."""
    if not report_markdown:
        return ""
    lines = report_markdown.splitlines()
    collecting = False
    paras: list[str] = []
    buf: list[str] = []
    for line in lines:
        s = line.strip()
        if s.startswith("## "):
            heading = s[3:].strip().lower()
            if "executive" in heading or "summary" in heading or "overview" in heading:
                collecting = True
                continue
            if collecting:
                break
        if collecting:
            if not s:
                if buf:
                    paras.append(" ".join(buf))
                    buf = []
                    if len(" ".join(paras)) >= 280:
                        break
            elif not s.startswith("#"):
                buf.append(s)
    if buf:
        paras.append(" ".join(buf))
    if paras:
        return " ".join(paras)[:600]
    # Fallback: first non-heading paragraph
    for block in report_markdown.split("\n\n"):
        b = block.strip()
        if b and not b.startswith("#") and not b.startswith("|"):
            return re.sub(r"\s+", " ", b)[:500]
    return report_markdown[:400]
