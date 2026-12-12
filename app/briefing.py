from __future__ import annotations

import html
from typing import Any

from .parser import link_citations, normalize_citation_spacing, sanitize_svg, source_url
from .researcher import build_evidence_distribution_svg, is_degenerate_chart_svg


def build_export_markdown(dossier: dict[str, Any]) -> str:
    """Export a dossier as clean, self-contained Markdown with citations and sandbox proof."""
    lines: list[str] = [
        f"# {dossier['title']}",
        "",
        f"> **Topic:** {dossier['topic']}  ",
        f"> **Dossier ID:** `{dossier['id']}` · **Depth:** `{dossier['depth']}` · **Status:** `{dossier['status']}`  ",
        f"> **Generated:** {dossier.get('completed_at') or dossier.get('updated_at') or dossier['created_at']}",
        "",
    ]

    stats = dossier.get("citation_stats") or {}
    sources = dossier.get("sources") or []
    if dossier.get("demo_mode") and (dossier.get("telemetry") or {}).get("sample_kind") != "reference":
        sources = [{**source, "url": ""} for source in sources]
    if dossier.get("demo_mode"):
        lines.extend(["> Offline sample. No live research was run.", ""])
    if stats and (not dossier.get("demo_mode") or dossier.get("sources")):
        cited = stats.get("unique_citations", 0)
        lines.extend([f"**Sources cited** · {cited} of {len(sources)}", ""])
        if stats.get("invalid_indices"):
            missing = " ".join(f"[{idx}]" for idx in stats["invalid_indices"])
            lines.extend([f"> Missing references {missing}. Check the affected claims.", ""])
        elif not cited:
            lines.extend(["> No inline citations matched the saved sources.", ""])

    if dossier.get("report_markdown"):
        lines.append(link_citations(normalize_citation_spacing(dossier["report_markdown"]).strip(), sources))
        lines.append("")

    verifications = dossier.get("verifications") or []
    if verifications and verifications[0].get("sandbox_id") == "local-sample-citations":
        lines.extend(["---", "", "## Local citation check", "", verifications[0]["stdout"], ""])
    elif verifications:
        v = verifications[0]
        is_local_fallback = str(v.get("sandbox_id") or "").startswith("local-")
        heading = (
            "## Deterministic Corpus Verification (Local Fallback)"
            if is_local_fallback
            else "## Isolated Sandbox Verification (`code-interpreter`)"
        )
        policy_line = (
            "- **Execution Mode:** Local deterministic corpus audit (remote sandbox at concurrency limit)"
            if is_local_fallback
            else "- **Egress Policy:** `deny` (zero secrets, zero B3IQ grant)"
        )
        lines.extend(
            [
                "---",
                "",
                heading,
                "",
                f"- **Sandbox ID:** `{v.get('sandbox_id') or 'ephemeral'}`",
                policy_line,
                f"- **Execution Duration:** {round(v.get('duration_ms') or 0)} ms",
                "",
            ]
        )
        if v.get("error"):
            lines.extend(["> Code check failed. No successful result was recorded.", ""])
        if v.get("stdout"):
            lines.extend(["### Output", "", "```text", v["stdout"].strip(), "```", ""])
        if v.get("code") and not is_local_fallback:
            lines.extend(["### Python", "", "```python", v["code"].strip(), "```", ""])

    followups = dossier.get("followups") or []
    if followups:
        lines.extend(["---", "", "## Follow-up Q&A", ""])
        for turn in followups:
            lines.append(f"### Q: {turn['question']}")
            lines.append("")
            lines.append(link_citations(normalize_citation_spacing(turn.get("answer_markdown") or "").strip(), sources))
            lines.append("")

    if sources:
        lines.extend(["---", "", "## References", ""])
        for s in sources:
            url = source_url(s["url"])
            kind = s.get("evidence_type") or str(s["provider"]).upper()
            meta = f" · {s['published_at']}" if s.get("published_at") else ""
            title = html.escape(s["title"]).replace("[", "&#91;").replace("]", "&#93;")
            reference = f"[{title}](<{url}>)" if url else title
            lines.extend([f"[{s['citation_index']}] {reference} · {kind}{meta}", ""])

    return "\n".join(lines).strip() + "\n"


def build_briefing_html(dossier: dict[str, Any]) -> str:
    """Render a self-contained 1200x675 industrial briefing card HTML document for B3IQ Render."""
    title = html.escape(str(dossier.get("title") or dossier.get("topic") or "Research Dossier"))
    topic = html.escape(str(dossier.get("topic") or ""))
    summary = html.escape(normalize_citation_spacing(str(dossier.get("executive_summary") or "")))[:420]
    dossier_id = html.escape(str(dossier.get("id") or ""))
    depth = html.escape(str(dossier.get("depth") or "deep").upper())
    completed = html.escape(str(dossier.get("completed_at") or dossier.get("created_at") or "")[:19].replace("T", " "))

    sources = dossier.get("sources") or []
    sample_kind = (dossier.get("telemetry") or {}).get("sample_kind")
    if sample_kind == "plan":
        title = "Research plan"
    elif sample_kind == "reference":
        title = html.escape(dossier.get("angle") or "Sample report")
    stats = dossier.get("citation_stats") or {}
    coverage_pct = int(round(float(stats.get("coverage_ratio") or 0) * 100))
    unique_cit = int(stats.get("unique_citations") or 0)
    providers = sorted({str(s.get("provider") or "web").upper() for s in sources})

    verifications = dossier.get("verifications") or []
    chart_block = ""
    if verifications:
        safe_svg = sanitize_svg(verifications[0].get("chart_svg"))
        if safe_svg and is_degenerate_chart_svg(safe_svg) and len(sources) >= 2:
            safe_svg = build_evidence_distribution_svg(sources)
        if safe_svg:
            chart_block = f'<div class="chart-wrap">{safe_svg}</div>'
        elif verifications[0].get("stdout"):
            out_preview = html.escape(str(verifications[0]["stdout"])[:420])
            chart_block = f'<pre class="stdout-box">{out_preview}</pre>'

    if not chart_block:
        sub_qs = dossier.get("sub_questions") or []
        q_items = "".join(
            f"<li><span class='q-idx'>0{i+1}</span><span>{html.escape(str(q))}</span></li>"
            for i, q in enumerate(sub_qs[:4])
        )
        chart_block = f'<div class="questions-box"><div class="panel-label">INVESTIGATION AXES</div><ul>{q_items}</ul></div>'

    source_rows = []
    cited = set(stats.get("cited_indices") or [])
    cited_sources = [s for s in sources if s.get("citation_index") in cited]
    for s in cited_sources[:5]:
        idx = int(s.get("citation_index") or 0)
        prov = html.escape(str(s.get("provider") or "web").upper())
        stitle = html.escape(str(s.get("title") or s.get("url") or ""))[:74]
        url = source_url(str(s.get("url") or ""))
        if url and (not dossier.get("demo_mode") or sample_kind == "reference"):
            stitle = f'<a href="{html.escape(url)}" style="color:inherit">{stitle}</a>'
        source_rows.append(
            f'<li><span class="cit">[{idx}]</span><span class="prov">{prov}</span><span class="stitle">{stitle}</span></li>'
        )
    sources_html = "".join(source_rows) or '<li class="muted">No sources cited</li>'
    if dossier.get("demo_mode"):
        verif_badge = "SAMPLE REPORT" if sources else "RESEARCH PLAN"
    elif stats.get("invalid_indices"):
        verif_badge = "MISSING REFERENCES"
    elif verifications and not verifications[0].get("error"):
        verif_badge = (
            "LOCAL CORPUS AUDIT"
            if str(verifications[0].get("sandbox_id") or "").startswith("local-")
            else "CODE EXECUTED"
        )
    else:
        verif_badge = "MULTI-SOURCE"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — B3 Deep Research Briefing</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 1200px;
    min-height: 675px;
    background: #f4f4f5;
    color: #111114;
    font-family: "Manrope", "Geist", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    padding: 32px 38px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    border-top: 4px solid #306aff;
  }}
  .topbar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 12px 16px;
    background: #ffffff;
    border-radius: 12px;
    box-shadow: 0 0 0 1px rgb(12 10 9 / 0.07), 0 1px 2px rgb(12 10 9 / 0.05);
  }}
  .brand {{
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 12.5px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #3f3f46;
    font-weight: 700;
  }}
  .mark {{
    width: 28px;
    height: 28px;
    background: #306aff;
    color: #ffffff;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 7px;
  }}
  .pills {{
    display: flex;
    gap: 8px;
    font-family: "Geist Mono", ui-monospace, "SF Mono", monospace;
    font-size: 11px;
  }}
  .pill {{
    padding: 3px 9px;
    border-radius: 5px;
    border: 1px solid #e4e4e7;
    background: #fafafa;
    color: #52525b;
    font-weight: 600;
  }}
  .pill.accent {{
    background: #e8f3ff;
    border-color: #86baff;
    color: #0c3eff;
  }}
  .main {{
    display: grid;
    grid-template-columns: 1.15fr 0.85fr;
    gap: 20px;
    margin: 20px 0;
    flex: 1;
  }}
  h1 {{
    font-size: 28px;
    line-height: 1.18;
    letter-spacing: -0.025em;
    color: #111114;
    margin-bottom: 8px;
  }}
  .topic {{
    font-size: 13px;
    color: #71717a;
    margin-bottom: 16px;
    line-height: 1.45;
  }}
  .summary-box {{
    background: #ffffff;
    border-radius: 12px;
    box-shadow: 0 0 0 1px rgb(12 10 9 / 0.07), 0 1px 2px rgb(12 10 9 / 0.05);
    padding: 18px 20px;
    margin-bottom: 14px;
  }}
  .panel-label {{
    font-family: "Geist Mono", ui-monospace, "SF Mono", monospace;
    font-size: 10px;
    letter-spacing: 0.12em;
    color: #71717a;
    text-transform: uppercase;
    font-weight: 600;
    margin-bottom: 9px;
  }}
  .summary {{
    font-size: 14px;
    line-height: 1.58;
    color: #3f3f46;
  }}
  .metrics {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 10px;
  }}
  .metric {{
    background: #ffffff;
    border-radius: 12px;
    box-shadow: 0 0 0 1px rgb(12 10 9 / 0.07), 0 1px 2px rgb(12 10 9 / 0.05);
    padding: 12px 14px;
  }}
  .metric .val {{
    font-family: "Geist Mono", ui-monospace, "SF Mono", monospace;
    font-size: 22px;
    font-weight: 700;
    color: #111114;
  }}
  .metric .lbl {{
    font-size: 11px;
    color: #71717a;
    margin-top: 2px;
  }}
  .right {{
    display: flex;
    flex-direction: column;
    gap: 14px;
  }}
  .chart-wrap, .questions-box, .stdout-box, .sources-box {{
    background: #ffffff;
    border-radius: 12px;
    box-shadow: 0 0 0 1px rgb(12 10 9 / 0.07), 0 1px 2px rgb(12 10 9 / 0.05);
    padding: 16px 18px;
  }}
  .chart-wrap svg {{
    width: 100%;
    height: auto;
    max-height: 220px;
    display: block;
    border-radius: 8px;
  }}
  .stdout-box {{
    font-family: "Geist Mono", ui-monospace, "SF Mono", monospace;
    font-size: 11.5px;
    line-height: 1.5;
    color: #27272a;
    background: #fafafa;
    white-space: pre-wrap;
    overflow: hidden;
  }}
  .questions-box ul {{
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 8px;
    font-size: 12.5px;
    line-height: 1.4;
    color: #3f3f46;
  }}
  .questions-box li {{
    display: flex;
    gap: 10px;
  }}
  .q-idx {{
    font-family: "Geist Mono", ui-monospace, "SF Mono", monospace;
    color: #0c3eff;
    font-weight: 600;
  }}
  .sources-box ul {{
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 7px;
  }}
  .sources-box li {{
    display: grid;
    grid-template-columns: 32px 66px 1fr;
    gap: 8px;
    align-items: baseline;
    font-size: 12px;
    color: #3f3f46;
  }}
  .cit {{
    font-family: "Geist Mono", ui-monospace, "SF Mono", monospace;
    color: #0c3eff;
    font-weight: 600;
  }}
  .prov {{
    font-family: "Geist Mono", ui-monospace, "SF Mono", monospace;
    font-size: 10px;
    color: #71717a;
    background: #fafafa;
    border: 1px solid #e4e4e7;
    border-radius: 4px;
    padding: 1px 5px;
    text-align: center;
  }}
  .stitle {{
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .footer {{
    display: flex;
    justify-content: space-between;
    padding-top: 12px;
    border-top: 1px solid #e4e4e7;
    font-family: "Geist Mono", ui-monospace, "SF Mono", monospace;
    font-size: 11px;
    color: #71717a;
  }}
</style>
</head>
<body>
  <div class="topbar">
    <div class="brand"><span class="mark"><svg viewBox="0 0 28 28" width="28" height="28" fill="none"><g transform="translate(14 14) scale(0.072) translate(-160.41 -103.17)"><path d="M231.076 91.958H237.162C243.305 91.958 247.826 91.4364 250.724 90.3931C253.738 89.3499 255.244 86.51 255.244 81.8734C255.244 76.5413 254.201 73.0638 252.115 71.441C250.028 69.7023 245.45 68.8329 238.379 68.8329H236.814L219.246 68.3113L204.287 68.8329C199.187 68.8329 195.303 69.7602 192.637 71.6149C190.087 73.3536 188.812 76.6572 188.812 81.5256V84.6553H156.124C156.124 70.7455 158.326 61.1245 162.731 55.7924C167.252 50.4603 174.265 47.3886 183.77 46.5772C193.391 45.6498 198.671 45.1282 203.076 45.0123C207.597 44.7805 213.393 44.6646 220.463 44.6646H225.158L250.376 45.1862C263.59 45.1862 273.153 47.4465 279.065 51.9672C285.093 56.372 288.106 64.9497 288.106 77.7004C288.106 81.4097 287.875 84.5394 287.411 87.0895C286.947 89.6397 285.904 92.1319 284.281 94.5661C282.774 96.8844 279.876 98.797 275.588 100.304C270.487 101.695 266.894 102.68 264.807 103.26C274.892 104.419 281.789 106.737 285.498 110.215C289.208 113.576 291.062 120.241 291.062 130.21C291.062 140.411 288.164 148.235 282.369 153.683C276.689 159.015 264.46 161.681 245.681 161.681H219.942L199.418 161.507C184.118 161.507 172.932 159.421 165.861 155.248C158.906 150.959 155.428 141.628 155.428 127.254L155.776 120.995H187.595C187.595 127.138 188.638 131.485 190.725 134.035C192.811 136.469 196.868 137.687 202.896 137.687L221.333 137.86H239.074L243.073 138.034C247.594 138.034 251.187 137.281 253.853 135.774C256.635 134.267 258.026 131.311 258.026 126.906C258.026 122.038 256.925 118.734 254.723 116.996C252.52 115.141 248.927 114.214 243.943 114.214L235.423 114.388H209.336V91.958H231.076Z" fill="#ffffff"/><path d="M29.7458 45.4004H125.369C138.707 45.4004 145.983 46.613 152.046 49.5579C161.4 54.4083 165.211 62.2037 165.211 76.9282C165.211 91.6527 160.014 99.7944 149.101 101.873C160.014 104.731 165.038 113.306 165.038 130.11C165.038 146.913 161.227 152.11 152.046 156.96C146.676 159.732 138.707 160.944 125.369 160.944H29.7458V45.4004ZM114.455 91.4794C121.211 91.4794 123.636 91.133 125.888 90.0936C128.66 88.5345 130.392 85.4164 130.392 81.4321C130.392 77.4478 128.14 73.2903 124.329 71.9045C122.077 71.2116 120.345 71.0384 113.589 71.0384H64.0453V91.4794H114.455ZM114.455 135.133C121.211 135.133 123.636 134.787 125.888 133.747C128.66 132.188 130.392 129.07 130.392 125.086C130.392 121.102 128.14 116.944 124.329 115.558C122.077 114.865 120.345 114.692 113.589 114.692H64.0453V135.133H114.455Z" fill="#ffffff"/></g></svg></span>DEEP RESEARCH STUDIO · EXECUTIVE BRIEFING</div>
    <div class="pills">
      <span class="pill accent">{verif_badge}</span>
      <span class="pill">{depth}</span>
      <span class="pill">{html.escape(" · ".join(providers) or ("NO SOURCES" if sample_kind else "WEB"))}</span>
    </div>
  </div>
  <div class="main">
    <div class="left">
      <h1>{title}</h1>
      <p class="topic">{topic}</p>
      <div class="summary-box">
        <div class="panel-label">EXECUTIVE SUMMARY</div>
        <p class="summary">{summary}</p>
      </div>
      <div class="metrics">
        <div class="metric"><div class="val">{len(sources)}</div><div class="lbl">Sources</div></div>
        <div class="metric"><div class="val">{unique_cit}</div><div class="lbl">Cited Sources</div></div>
        <div class="metric"><div class="val">{coverage_pct}%</div><div class="lbl">Sources Cited</div></div>
      </div>
    </div>
    <div class="right">
      {chart_block}
      <div class="sources-box">
        <div class="panel-label">CITED SOURCES</div>
        <ul>{sources_html}</ul>
      </div>
    </div>
  </div>
  <div class="footer">
    <span>DOSSIER {dossier_id}</span>
    <span>ZERO EXTERNAL API KEYS · B3IQ IN-SANDBOX GRANT · {completed} UTC</span>
  </div>
</body>
</html>
"""
