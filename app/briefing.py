from __future__ import annotations

import html
from typing import Any

from .parser import sanitize_svg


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
    if stats:
        lines.append(
            f"**Evidence Profile:** {dossier.get('source_count', len(dossier.get('sources', [])))} sources gathered · "
            f"{stats.get('unique_citations', 0)} uniquely cited ({int(round(stats.get('coverage_ratio', 0) * 100))}% coverage) · "
            f"{stats.get('total_citations', 0)} inline citations"
        )
        lines.append("")

    if dossier.get("report_markdown"):
        lines.append(dossier["report_markdown"].strip())
        lines.append("")

    verifications = dossier.get("verifications") or []
    if verifications:
        v = verifications[0]
        lines.extend(
            [
                "---",
                "",
                "## Isolated Sandbox Verification (`code-interpreter`)",
                "",
                f"- **Sandbox ID:** `{v.get('sandbox_id') or 'ephemeral'}`",
                f"- **Egress Policy:** `deny` (zero secrets, zero B3IQ grant)",
                f"- **Execution Duration:** {round(v.get('duration_ms') or 0)} ms",
                "",
            ]
        )
        if v.get("stdout"):
            lines.extend(["### Verification Output", "", "```text", v["stdout"].strip(), "```", ""])
        if v.get("code"):
            lines.extend(["### Executed Python", "", "```python", v["code"].strip(), "```", ""])

    sources = dossier.get("sources") or []
    if sources:
        lines.extend(["---", "", "## References", ""])
        for s in sources:
            prov = str(s.get("provider") or "web").upper()
            meta = f" ({s['published_at']})" if s.get("published_at") else ""
            lines.append(f"[{s['citation_index']}] **{s['title']}** [{prov}]{meta} — {s['url']}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def build_briefing_html(dossier: dict[str, Any]) -> str:
    """Render a self-contained 1200x675 industrial briefing card HTML document for B3IQ Render."""
    title = html.escape(str(dossier.get("title") or dossier.get("topic") or "Research Dossier"))
    topic = html.escape(str(dossier.get("topic") or ""))
    summary = html.escape(str(dossier.get("executive_summary") or ""))[:420]
    dossier_id = html.escape(str(dossier.get("id") or ""))
    depth = html.escape(str(dossier.get("depth") or "deep").upper())
    completed = html.escape(str(dossier.get("completed_at") or dossier.get("created_at") or "")[:19].replace("T", " "))

    sources = dossier.get("sources") or []
    stats = dossier.get("citation_stats") or {}
    coverage_pct = int(round(float(stats.get("coverage_ratio") or 0) * 100))
    unique_cit = int(stats.get("unique_citations") or 0)
    providers = sorted({str(s.get("provider") or "web").upper() for s in sources})

    verifications = dossier.get("verifications") or []
    chart_block = ""
    if verifications:
        safe_svg = sanitize_svg(verifications[0].get("chart_svg"))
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
    for s in sources[:5]:
        idx = int(s.get("citation_index") or 0)
        prov = html.escape(str(s.get("provider") or "web").upper())
        stitle = html.escape(str(s.get("title") or s.get("url") or ""))[:74]
        source_rows.append(
            f'<li><span class="cit">[{idx}]</span><span class="prov">{prov}</span><span class="stitle">{stitle}</span></li>'
        )
    sources_html = "".join(source_rows) or '<li class="muted">No sources captured</li>'
    verif_badge = "SANDBOX VERIFIED" if verifications and not verifications[0].get("error") else "MULTI-SOURCE"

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
    background: #0b0f1e;
    color: #e6e8f0;
    font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    padding: 36px 42px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    border-top: 4px solid #2450ff;
  }}
  .topbar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding-bottom: 18px;
    border-bottom: 1px solid #222b4b;
  }}
  .brand {{
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: 13px;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: #c9c8d0;
    font-weight: 600;
  }}
  .mark {{
    width: 24px;
    height: 24px;
    background: #2450ff;
    color: #ffffff;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-family: ui-monospace, "SF Mono", monospace;
    font-weight: 700;
    font-size: 12px;
    border-radius: 4px;
  }}
  .pills {{
    display: flex;
    gap: 8px;
    font-family: ui-monospace, "SF Mono", monospace;
    font-size: 11px;
  }}
  .pill {{
    padding: 4px 10px;
    border-radius: 999px;
    border: 1px solid #2c3861;
    background: #11172f;
    color: #c9c8d0;
  }}
  .pill.accent {{
    background: #2450ff;
    border-color: #2450ff;
    color: #ffffff;
  }}
  .main {{
    display: grid;
    grid-template-columns: 1.15fr 0.85fr;
    gap: 28px;
    margin: 22px 0;
    flex: 1;
  }}
  h1 {{
    font-size: 30px;
    line-height: 1.16;
    letter-spacing: -0.02em;
    color: #ffffff;
    margin-bottom: 10px;
  }}
  .topic {{
    font-size: 13px;
    color: #9496a8;
    margin-bottom: 18px;
    line-height: 1.45;
  }}
  .summary-box {{
    background: #11172f;
    border: 1px solid #232d52;
    border-radius: 8px;
    padding: 18px 20px;
    margin-bottom: 18px;
  }}
  .panel-label {{
    font-family: ui-monospace, "SF Mono", monospace;
    font-size: 10px;
    letter-spacing: 0.14em;
    color: #9496a8;
    text-transform: uppercase;
    margin-bottom: 10px;
  }}
  .summary {{
    font-size: 14px;
    line-height: 1.58;
    color: #d9dce8;
  }}
  .metrics {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 10px;
  }}
  .metric {{
    background: #11172f;
    border: 1px solid #232d52;
    border-radius: 6px;
    padding: 12px 14px;
  }}
  .metric .val {{
    font-family: ui-monospace, "SF Mono", monospace;
    font-size: 22px;
    font-weight: 700;
    color: #ffffff;
  }}
  .metric .lbl {{
    font-size: 11px;
    color: #9496a8;
    margin-top: 2px;
  }}
  .right {{
    display: flex;
    flex-direction: column;
    gap: 16px;
  }}
  .chart-wrap, .questions-box, .stdout-box, .sources-box {{
    background: #11172f;
    border: 1px solid #232d52;
    border-radius: 8px;
    padding: 16px 18px;
  }}
  .chart-wrap svg {{
    width: 100%;
    height: auto;
    max-height: 220px;
    display: block;
  }}
  .stdout-box {{
    font-family: ui-monospace, "SF Mono", monospace;
    font-size: 11.5px;
    line-height: 1.5;
    color: #cfd5eb;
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
    color: #d9dce8;
  }}
  .questions-box li {{
    display: flex;
    gap: 10px;
  }}
  .q-idx {{
    font-family: ui-monospace, "SF Mono", monospace;
    color: #6b8cff;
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
    color: #d9dce8;
  }}
  .cit {{
    font-family: ui-monospace, "SF Mono", monospace;
    color: #6b8cff;
    font-weight: 600;
  }}
  .prov {{
    font-family: ui-monospace, "SF Mono", monospace;
    font-size: 10px;
    color: #9496a8;
    border: 1px solid #2a345c;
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
    padding-top: 14px;
    border-top: 1px solid #222b4b;
    font-family: ui-monospace, "SF Mono", monospace;
    font-size: 11px;
    color: #7c83a3;
  }}
</style>
</head>
<body>
  <div class="topbar">
    <div class="brand"><span class="mark">B3</span>DEEP RESEARCH STUDIO · EXECUTIVE BRIEFING</div>
    <div class="pills">
      <span class="pill accent">{verif_badge}</span>
      <span class="pill">{depth}</span>
      <span class="pill">{html.escape(" · ".join(providers) or "WEB")}</span>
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
        <div class="metric"><div class="val">{len(sources)}</div><div class="lbl">Primary Sources</div></div>
        <div class="metric"><div class="val">{unique_cit}</div><div class="lbl">Cited Sources</div></div>
        <div class="metric"><div class="val">{coverage_pct}%</div><div class="lbl">Citation Coverage</div></div>
      </div>
    </div>
    <div class="right">
      {chart_block}
      <div class="sources-box">
        <div class="panel-label">TOP CITED SOURCES</div>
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
