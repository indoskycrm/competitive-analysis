"""Render the structured report as Markdown for humans and for email."""

from app.models import Analysis


def render_markdown(report: dict, analysis: Analysis) -> str:
    company = analysis.company_name
    left = analysis.competitor_1_name
    right = analysis.competitor_2_name
    lines = [
        f"# Competitive analysis: {company}",
        "",
        f"Compared with **{left}** and **{right}**.",
        "",
        "## Executive summary",
        "",
        str(report.get("executive_summary") or "").strip(),
        "",
        "## Profiles",
        "",
    ]
    profiles = [report.get("company_profile") or {}]
    profiles.extend(report.get("competitor_profiles") or [])
    labels = [company, left, right]
    for label, profile in zip(labels, profiles):
        lines.append(f"### {profile.get('name') or label}")
        lines.append("")
        if profile.get("website"):
            lines.append(f"Website: {profile['website']}")
            lines.append("")
        lines.append(str(profile.get("summary") or ""))
        lines.append("")
        facts = profile.get("sourced_facts") or []
        if facts:
            lines.append("Sourced facts:")
            lines.append("")
            for fact in facts:
                urls = ", ".join(fact.get("source_urls") or [])
                lines.append(f"- {fact.get('claim')} ({urls})")
            lines.append("")
        unavailable = profile.get("unavailable") or []
        if unavailable:
            lines.append("Unavailable:")
            lines.append("")
            for item in unavailable:
                lines.append(f"- {item}")
            lines.append("")

    lines.extend(["## Comparison", ""])
    lines.append(f"| Dimension | { _cell(company) } | { _cell(left) } | { _cell(right) } | Evidence |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in report.get("comparison_table") or []:
        lines.append(
            "| {d} | {c} | {a} | {b} | {e} |".format(
                d=_cell(row.get("dimension")),
                c=_cell(row.get("company")),
                a=_cell(row.get("competitor_1")),
                b=_cell(row.get("competitor_2")),
                e=_cell(row.get("evidence")),
            )
        )
    lines.append("")
    _section(lines, "Similarities", report.get("similarities"))
    _section(lines, "Differences", report.get("differences"))
    lines.extend(["## Strengths and weaknesses", ""])
    labels_by_key = {
        "company": company,
        "competitor_1": left,
        "competitor_2": right,
    }
    block = report.get("strengths_weaknesses") or {}
    for key, label in labels_by_key.items():
        item = block.get(key) or {}
        lines.append(f"### {label}")
        lines.append("")
        lines.append("Strengths:")
        lines.append("")
        for point in item.get("strengths") or ["None recorded from the fetched pages."]:
            lines.append(f"- {point}")
        lines.append("")
        lines.append("Weaknesses:")
        lines.append("")
        for point in item.get("weaknesses") or ["None recorded from the fetched pages."]:
            lines.append(f"- {point}")
        lines.append("")
    _section(lines, "Opportunities", report.get("opportunities"))
    _section(lines, "Threats", report.get("threats"))
    lines.extend(["## Recommendations", ""])
    recs = list(report.get("recommendations") or [])
    recs.sort(key=lambda item: item.get("priority") or 99)
    for rec in recs:
        sources = ", ".join(rec.get("related_sources") or [])
        lines.append(f"{rec.get('priority')}. **{rec.get('title')}**")
        lines.append("")
        lines.append(str(rec.get("rationale") or ""))
        if sources:
            lines.append("")
            lines.append(f"Sources: {sources}")
        lines.append("")
    lines.extend(["## Interpretation (not sourced facts)", ""])
    interpretations = report.get("interpretations") or []
    if not interpretations:
        lines.append("- None recorded.")
        lines.append("")
    for item in interpretations:
        lines.append(f"- {item.get('statement')}")
    lines.append("")
    lines.extend(["## Sources consulted", ""])
    for source in report.get("sources_consulted") or []:
        err = f" — {source['error']}" if source.get("error") else ""
        lines.append(
            f"- {source.get('role')}: {source.get('url')} (HTTP {source.get('http_status')}){err}"
        )
    lines.append("")
    lines.extend(["## Limitations", ""])
    for item in report.get("limitations") or []:
        lines.append(f"- {item}")
    lines.append("")
    lines.append(
        "Public-source proof of concept. Facts without a source URL from this run are omitted. "
        "Pricing and customer counts appear only when present in fetched pages."
    )
    lines.append("")
    return "\n".join(lines)


def markdown_to_html(markdown: str) -> str:
    escaped = (
        markdown.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    html_lines = []
    for line in escaped.splitlines():
        if line.startswith("# "):
            html_lines.append(f"<h1>{line[2:]}</h1>")
        elif line.startswith("## "):
            html_lines.append(f"<h2>{line[3:]}</h2>")
        elif line.startswith("### "):
            html_lines.append(f"<h3>{line[4:]}</h3>")
        elif line.startswith("- "):
            html_lines.append(f"<p>• {line[2:]}</p>")
        elif not line.strip():
            html_lines.append("")
        else:
            html_lines.append(f"<p>{line}</p>")
    body = "\n".join(html_lines)
    return (
        "<html><body style=\"font-family: Georgia, serif; line-height: 1.45;\">"
        f"{body}</body></html>"
    )


def _section(lines: list[str], title: str, items) -> None:
    lines.extend([f"## {title}", ""])
    values = list(items or [])
    if not values:
        lines.append("- None recorded.")
    else:
        for item in values:
            lines.append(f"- {item}")
    lines.append("")


def _cell(value) -> str:
    return str(value or "Unavailable").replace("|", "/").replace("\n", " ")
