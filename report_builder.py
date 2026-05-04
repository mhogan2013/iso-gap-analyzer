"""
Assembles final gap analysis report from per-clause results.
Produces both a structured dict and a printable HTML report.
"""

from datetime import date
from typing import Optional


STATUS_ORDER = {"ADDRESSED": 0, "PARTIAL": 1, "ABSENT": 2, "ERROR": 3}
STATUS_LABEL = {
    "ADDRESSED": "Addressed",
    "PARTIAL": "Partial",
    "ABSENT": "Absent",
    "ERROR": "Review Required",
}
STATUS_COLOR = {
    "ADDRESSED": "#2e7d32",
    "PARTIAL": "#e65100",
    "ABSENT": "#c62828",
    "ERROR": "#6a1b9a",
}
STATUS_BG = {
    "ADDRESSED": "#e8f5e9",
    "PARTIAL": "#fff3e0",
    "ABSENT": "#ffebee",
    "ERROR": "#f3e5f5",
}


def build_report(results: list, pdf_filename: str = "") -> dict:
    counts = {"ADDRESSED": 0, "PARTIAL": 0, "ABSENT": 0, "ERROR": 0}
    for r in results:
        s = r.get("status", "ERROR")
        counts[s] = counts.get(s, 0) + 1

    total = len(results)
    addressed_pct = round(counts["ADDRESSED"] / total * 100) if total else 0

    sorted_results = sorted(results, key=lambda r: (
        STATUS_ORDER.get(r.get("status", "ERROR"), 3),
        r.get("clause", "")
    ))

    return {
        "standard": "ISO 9001:2015",
        "generated_date": date.today().isoformat(),
        "quality_manual_filename": pdf_filename,
        "summary": {
            "total_clauses": total,
            "addressed": counts["ADDRESSED"],
            "partial": counts["PARTIAL"],
            "absent": counts["ABSENT"],
            "error": counts["ERROR"],
            "compliance_pct": addressed_pct,
        },
        "findings": sorted_results,
    }


def build_html_report(report: dict) -> str:
    s = report["summary"]
    findings = report["findings"]
    today = report["generated_date"]
    filename = report.get("quality_manual_filename", "Quality Manual")

    findings_html = ""
    for f in findings:
        status = f.get("status", "ERROR")
        clause = f.get("clause", "")
        title = f.get("clause_title", f.get("title", ""))
        qm_ref = f.get("quality_manual_reference", {}) or {}
        page = qm_ref.get("page")
        section = qm_ref.get("section", "")
        excerpt = qm_ref.get("relevant_text", "")
        gap = f.get("gap_description", "")
        rec = f.get("recommendation", "")

        qm_ref_html = ""
        if status != "ABSENT" and status != "ERROR":
            ref_parts = []
            if page:
                ref_parts.append(f"Page {page}")
            if section:
                ref_parts.append(f'"{section}"')
            if ref_parts:
                qm_ref_html = f'<div class="ref-line"><span class="ref-label">Quality Manual reference:</span> {", ".join(ref_parts)}</div>'
            if excerpt:
                qm_ref_html += f'<div class="excerpt">&ldquo;{_esc(excerpt)}&rdquo;</div>'

        gap_html = ""
        if gap:
            gap_html = f'<div class="gap-desc"><span class="ref-label">Gap:</span> {_esc(gap)}</div>'

        rec_html = ""
        if rec:
            rec_html = f'<div class="rec"><span class="ref-label">Recommendation:</span> {_esc(rec)}</div>'

        color = STATUS_COLOR.get(status, "#555")
        bg = STATUS_BG.get(status, "#fafafa")
        label = STATUS_LABEL.get(status, status)

        findings_html += f"""
<div class="finding" style="border-left: 4px solid {color}; background: {bg};">
  <div class="finding-header">
    <span class="clause-num">Clause {_esc(clause)}</span>
    <span class="clause-title">{_esc(title)}</span>
    <span class="badge" style="background:{color};">{label}</span>
  </div>
  <div class="finding-body">
    {qm_ref_html}
    {gap_html}
    {rec_html}
  </div>
</div>"""

    compliance_color = "#2e7d32" if s["compliance_pct"] >= 80 else "#e65100" if s["compliance_pct"] >= 50 else "#c62828"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ISO 9001:2015 Gap Analysis Report</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
          font-size: 14px; color: #1a1a1a; background: #fff; padding: 32px; max-width: 960px; margin: auto; }}
  h1 {{ font-size: 22px; font-weight: 700; color: #1a2a4a; margin-bottom: 4px; }}
  .meta {{ color: #666; font-size: 13px; margin-bottom: 28px; }}
  .summary-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 32px; }}
  .stat-card {{ border-radius: 8px; padding: 16px; text-align: center; }}
  .stat-card .num {{ font-size: 32px; font-weight: 700; }}
  .stat-card .lbl {{ font-size: 12px; color: #555; margin-top: 4px; }}
  .compliance {{ font-size: 16px; font-weight: 600; color: {compliance_color}; margin-bottom: 24px; }}
  .section-title {{ font-size: 15px; font-weight: 700; color: #1a2a4a; margin: 28px 0 12px; border-bottom: 2px solid #e0e0e0; padding-bottom: 6px; }}
  .finding {{ border-radius: 6px; padding: 14px 16px; margin-bottom: 10px; }}
  .finding-header {{ display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }}
  .clause-num {{ font-weight: 700; font-size: 13px; color: #333; white-space: nowrap; }}
  .clause-title {{ font-size: 13px; color: #444; flex: 1; }}
  .badge {{ font-size: 11px; font-weight: 600; color: #fff; padding: 2px 8px; border-radius: 12px; white-space: nowrap; }}
  .finding-body {{ margin-top: 8px; font-size: 13px; }}
  .ref-line {{ margin-top: 6px; color: #444; }}
  .ref-label {{ font-weight: 600; color: #333; }}
  .excerpt {{ margin: 6px 0; padding: 8px 12px; background: rgba(0,0,0,0.04); border-radius: 4px;
              font-style: italic; color: #444; font-size: 12px; }}
  .gap-desc {{ margin-top: 6px; color: #5d2e00; }}
  .rec {{ margin-top: 4px; color: #1b4332; }}
  details summary {{ list-style: none; }}
  details summary::-webkit-details-marker {{ display: none; }}
  details[open] summary .expand-arrow {{ transform: rotate(90deg); display: inline-block; }}
  @media print {{
    body {{ padding: 16px; }}
    details {{ page-break-inside: avoid; }}
    details:not([open]) .finding-body {{ display: block !important; }}
  }}
</style>
</head>
<body>
<h1>ISO 9001:2015 Gap Analysis Report</h1>
<div class="meta">Generated: {today} &nbsp;|&nbsp; Quality Manual: {_esc(filename)}</div>

<div class="compliance">Overall compliance: {s["compliance_pct"]}% of clauses fully addressed</div>

<div class="summary-grid">
  <div class="stat-card" style="background:#e8f5e9;">
    <div class="num" style="color:#2e7d32;">{s["addressed"]}</div>
    <div class="lbl">Addressed</div>
  </div>
  <div class="stat-card" style="background:#fff3e0;">
    <div class="num" style="color:#e65100;">{s["partial"]}</div>
    <div class="lbl">Partial</div>
  </div>
  <div class="stat-card" style="background:#ffebee;">
    <div class="num" style="color:#c62828;">{s["absent"]}</div>
    <div class="lbl">Absent</div>
  </div>
  <div class="stat-card" style="background:#f5f5f5;">
    <div class="num" style="color:#555;">{s["total_clauses"]}</div>
    <div class="lbl">Total Clauses</div>
  </div>
</div>

<div class="section-title">Absent Clauses</div>
{_findings_by_status_html(findings, "ABSENT")}

<div class="section-title">Partial Clauses</div>
{_findings_by_status_html(findings, "PARTIAL")}

<div class="section-title">Addressed Clauses</div>
{_findings_by_status_html(findings, "ADDRESSED")}

{"<div class='section-title'>Requires Manual Review</div>" + _findings_by_status_html(findings, "ERROR") if s["error"] else ""}

</body>
</html>"""


def _clause_sort_key(f: dict):
    parts = f.get("clause", "").split(".")
    return [int(p) if p.isdigit() else 0 for p in parts]


def _findings_by_status_html(findings: list, status: str) -> str:
    color = STATUS_COLOR.get(status, "#555")
    bg = STATUS_BG.get(status, "#fafafa")
    label = STATUS_LABEL.get(status, status)
    parts = []
    sorted_findings = sorted(
        [f for f in findings if f.get("status") == status],
        key=_clause_sort_key
    )
    for f in sorted_findings:
        clause = f.get("clause", "")
        title = f.get("clause_title", f.get("title", ""))
        qm_ref = f.get("quality_manual_reference", {}) or {}
        page = qm_ref.get("page")
        section = qm_ref.get("section", "")
        excerpt = qm_ref.get("relevant_text", "")
        gap = f.get("gap_description", "")
        rec = f.get("recommendation", "")

        qm_ref_html = ""
        if status not in ("ABSENT", "ERROR"):
            ref_parts = []
            if page:
                ref_parts.append(f"Page {page}")
            if section:
                ref_parts.append(f'"{section}"')
            if ref_parts:
                qm_ref_html = f'<div class="ref-line"><span class="ref-label">Quality Manual reference:</span> {", ".join(ref_parts)}</div>'
            if excerpt:
                qm_ref_html += f'<div class="excerpt">&ldquo;{_esc(excerpt)}&rdquo;</div>'

        gap_html = f'<div class="gap-desc"><span class="ref-label">Gap:</span> {_esc(gap)}</div>' if gap else ""
        rec_html = f'<div class="rec"><span class="ref-label">Recommendation:</span> {_esc(rec)}</div>' if rec else ""

        parts.append(f"""
<details class="finding" style="border-left: 4px solid {color}; background: {bg}; border-radius:6px; margin-bottom:10px; overflow:hidden;">
  <summary class="finding-header" style="display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding:14px 16px; cursor:pointer; list-style:none;">
    <span class="expand-arrow" style="font-size:10px; color:#888; flex-shrink:0; transition:transform 0.2s;">&#9654;</span>
    <span class="clause-num">Clause {_esc(clause)}</span>
    <span class="clause-title">{_esc(title)}</span>
    <span class="badge" style="background:{color};">{label}</span>
  </summary>
  <div class="finding-body" style="padding:0 16px 14px 40px;">{qm_ref_html}{gap_html}{rec_html}</div>
</details>""")

    return "".join(parts) if parts else f'<p style="color:#888; font-size:13px;">None</p>'


def _findings_by_status(findings, status):
    """Compatibility shim — returns empty string (handled by _findings_by_status_html)."""
    return ""


def _esc(text) -> str:
    if not text:
        return ""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
