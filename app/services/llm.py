"""Turn fetched page text into a structured report. Mock mode never invents prices."""

import json
import re

import httpx

from app.config import Settings, get_settings
from app.models import Analysis

DIMENSIONS = [
    "Products and key features",
    "Target customers",
    "Pricing and packaging",
    "Positioning and value proposition",
    "Differentiators",
    "Go-to-market",
]

SYSTEM_PROMPT = """You write a competitive analysis from supplied public-page excerpts only.
Rules:
- Do not invent prices, feature lists, customer counts, revenue, or market share.
- If a fact is not in the excerpts, say it is unavailable.
- Customer self-reported description is context from the customer, not an external source.
- Every sourced fact must copy a short phrase from an excerpt and include that page's source URL.
- Separate sourced facts from interpretation.
- Return one JSON object and no markdown fence.
- company_profile and competitor_profiles (length 2, same order as input) each have: name, website, summary, sourced_facts (list of {claim, source_urls}), unavailable (list of strings).
- comparison_table MUST be a JSON array of 6 objects (one for each item in required_dimensions), each with keys: dimension, company, competitor_1, competitor_2, evidence.
- evidence on each comparison row is exactly one of: sourced, unavailable, interpretation.
- strengths_weaknesses keys are company, competitor_1, competitor_2 (each with strengths and weaknesses lists).
- recommendations is a non-empty list of {priority, title, rationale, source_urls}.
"""


class SynthesisError(RuntimeError):
    pass


def synthesize(analysis: Analysis, evidence: dict, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    if settings.llm_provider == "mock":
        report = _mock_report(analysis, evidence)
    elif settings.llm_provider == "openai":
        report = _llm_report(analysis, evidence, settings)
    else:
        raise SynthesisError(f"Unknown LLM_PROVIDER '{settings.llm_provider}'.")
    return _sanitize(report, evidence)


def _llm_report(analysis: Analysis, evidence: dict, settings: Settings) -> dict:
    if not settings.llm_api_key.strip():
        raise SynthesisError("LLM_API_KEY is not configured.")
    payload = _prompt_payload(analysis, evidence)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    raw = _chat(messages, settings)
    try:
        return _parse_json(raw)
    except SynthesisError as first_error:
        messages.append({"role": "assistant", "content": raw[:8000]})
        messages.append(
            {
                "role": "user",
                "content": (
                    "The previous JSON failed validation: "
                    f"{first_error}. Return only a corrected JSON object."
                ),
            }
        )
        return _parse_json(_chat(messages, settings))


def _chat(messages: list[dict], settings: Settings) -> str:
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {settings.llm_api_key}"}
    body = {
        "model": settings.llm_model,
        "temperature": 0.2,
        "messages": messages,
        "response_format": {"type": "json_object"},
    }
    try:
        response = httpx.post(url, headers=headers, json=body, timeout=90)
        if response.status_code == 400 and "response_format" in response.text:
            body.pop("response_format")
            response = httpx.post(url, headers=headers, json=body, timeout=90)
    except httpx.HTTPError as exc:
        raise SynthesisError(f"LLM request failed: {exc.__class__.__name__}.") from exc
    if response.status_code >= 400:
        raise SynthesisError(f"LLM request failed ({response.status_code}).")
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise SynthesisError("LLM response did not contain message content.") from exc
    if not isinstance(content, str) or not content.strip():
        raise SynthesisError("LLM response was empty.")
    return content


def _parse_json(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SynthesisError("Model did not return valid JSON.") from exc
    if not isinstance(data, dict):
        raise SynthesisError("Model JSON was not an object.")
    _require(data)
    return data


def _require(data: dict) -> None:
    if not str(data.get("executive_summary") or "").strip():
        raise SynthesisError("executive_summary is missing.")
    if not isinstance(data.get("company_profile"), dict):
        raise SynthesisError("company_profile is missing.")
    profiles = data.get("competitor_profiles")
    if not isinstance(profiles, list) or len(profiles) != 2:
        raise SynthesisError("competitor_profiles must contain two objects.")
    table = data.get("comparison_table")
    if not isinstance(table, list) or len(table) < 4:
        raise SynthesisError("comparison_table needs at least four rows.")
    recs = data.get("recommendations")
    if not isinstance(recs, list) or not recs:
        raise SynthesisError("recommendations are missing.")
    sw = data.setdefault("strengths_weaknesses", {})
    for key in ("company", "competitor_1", "competitor_2"):
        block = sw.get(key) if isinstance(sw, dict) else None
        if not isinstance(block, dict):
            sw[key] = {"strengths": [], "weaknesses": []}
        else:
            block.setdefault("strengths", [])
            block.setdefault("weaknesses", [])


def _prompt_payload(analysis: Analysis, evidence: dict) -> dict:
    pages = []
    for page in evidence.get("pages") or []:
        pages.append(
            {
                "role": page.get("role"),
                "name": page.get("name"),
                "url": page.get("final_url") or page.get("requested_url"),
                "http_status": page.get("http_status"),
                "title": page.get("title"),
                "excerpt": (page.get("text") or "")[:4000],
                "error": page.get("error"),
            }
        )
    return {
        "company": {
            "name": analysis.company_name,
            "website": analysis.company_website,
            "self_reported_description": evidence.get("self_reported_description"),
        },
        "competitors": [
            {"name": analysis.competitor_1_name, "website": analysis.competitor_1_website},
            {"name": analysis.competitor_2_name, "website": analysis.competitor_2_website},
        ],
        "priorities": json.loads(analysis.priorities_json or "[]"),
        "required_dimensions": DIMENSIONS,
        "pages": pages,
        "output_keys": [
            "executive_summary",
            "company_profile",
            "competitor_profiles",
            "comparison_table",
            "similarities",
            "differences",
            "strengths_weaknesses",
            "opportunities",
            "threats",
            "recommendations",
            "interpretations",
            "limitations",
        ],
    }


def _mock_report(analysis: Analysis, evidence: dict) -> dict:
    grouped = _group_pages(evidence)
    company_url = analysis.company_website
    c1_url = analysis.competitor_1_website
    c2_url = analysis.competitor_2_website

    def profile(name: str, website: str, role: str) -> dict:
        text = grouped.get(role, "")
        facts = []
        if text:
            facts.append(
                {
                    "claim": text[:220],
                    "source_urls": [website],
                }
            )
        unavailable = ["Pricing and packaging were not asserted by the mock synthesizer."]
        if not _has_price(text):
            unavailable.append("No public price figure was present in the fetched excerpt.")
        return {
            "name": name,
            "website": website,
            "summary": (text[:400] or "No readable public text was collected for this site."),
            "sourced_facts": facts,
            "unavailable": unavailable,
        }

    def cell(role: str) -> tuple[str, str]:
        text = grouped.get(role, "")
        if not text:
            return "Unavailable — no readable public text was collected.", "unavailable"
        return text[:280], "sourced"

    rows = []
    for dimension in DIMENSIONS:
        company_cell, company_kind = cell("company")
        left, left_kind = cell("competitor_1")
        right, right_kind = cell("competitor_2")
        if dimension == "Pricing and packaging":
            company_cell, company_kind = _price_cell(grouped.get("company", ""))
            left, left_kind = _price_cell(grouped.get("competitor_1", ""))
            right, right_kind = _price_cell(grouped.get("competitor_2", ""))
        kinds = {company_kind, left_kind, right_kind}
        evidence_level = "sourced" if kinds == {"sourced"} else (
            "unavailable" if kinds == {"unavailable"} else "interpretation"
        )
        if "unavailable" in kinds and "sourced" in kinds:
            evidence_level = "interpretation"
        rows.append(
            {
                "dimension": dimension,
                "company": company_cell,
                "competitor_1": left,
                "competitor_2": right,
                "evidence": evidence_level if dimension != "Pricing and packaging" else (
                    "sourced" if "sourced" in kinds and "unavailable" not in kinds else "unavailable"
                    if kinds == {"unavailable"} else "interpretation"
                ),
            }
        )

    return {
        "executive_summary": (
            f"{analysis.company_name} was compared with {analysis.competitor_1_name} and "
            f"{analysis.competitor_2_name} using fetched public pages only. "
            "Gaps below are unavailable, not estimated."
        ),
        "company_profile": profile(analysis.company_name, company_url, "company"),
        "competitor_profiles": [
            profile(analysis.competitor_1_name, c1_url, "competitor_1"),
            profile(analysis.competitor_2_name, c2_url, "competitor_2"),
        ],
        "comparison_table": rows,
        "similarities": [
            "All three were described only from the public text collected in this run."
        ],
        "differences": [
            "Differences below are limited to wording present in those excerpts."
        ],
        "strengths_weaknesses": {
            "company": {
                "strengths": ["Public homepage text was collected."] if grouped.get("company") else [],
                "weaknesses": ["Several commercial facts are unavailable from the fetched pages."],
            },
            "competitor_1": {
                "strengths": ["Public homepage text was collected."] if grouped.get("competitor_1") else [],
                "weaknesses": ["Unstated pricing and packaging stay unavailable."],
            },
            "competitor_2": {
                "strengths": ["Public homepage text was collected."] if grouped.get("competitor_2") else [],
                "weaknesses": ["Unstated pricing and packaging stay unavailable."],
            },
        },
        "opportunities": [
            "Use the unavailable rows as a research list before making pricing or feature claims."
        ],
        "threats": [
            "Competitor pages may change. This report is a snapshot of the pages fetched in this run."
        ],
        "recommendations": [
            {
                "priority": 1,
                "title": f"Confirm {analysis.company_name} positioning against the two public excerpts",
                "rationale": "Start from sourced homepage language, then fill only the unavailable rows with new public sources.",
                "related_sources": [company_url],
            },
            {
                "priority": 2,
                "title": "Do not publish pricing comparisons until a public price page is fetched",
                "rationale": "The mock synthesizer leaves pricing unavailable when the excerpt has no price signal.",
                "related_sources": [c1_url, c2_url],
            },
        ],
        "interpretations": [
            {
                "statement": "This narrative was assembled by the local mock synthesizer from excerpts, not by a hosted model.",
                "based_on": [company_url, c1_url, c2_url],
            }
        ],
        "limitations": [
            "LLM_PROVIDER=mock built this report for a dry run. Use an OpenAI-compatible model for the submission demo."
        ],
    }


def _group_pages(evidence: dict) -> dict[str, str]:
    grouped: dict[str, list[str]] = {}
    for page in evidence.get("pages") or []:
        text = (page.get("text") or "").strip()
        if text:
            grouped.setdefault(page.get("role") or "", []).append(text)
    return {role: " ".join(parts)[:1500] for role, parts in grouped.items()}


def _has_price(text: str) -> bool:
    return bool(re.search(r"(\$\s?\d|\b\d+\s?/\s?(mo|month|user)\b|\bpricing\b)", text or "", re.I))


def _price_cell(text: str) -> tuple[str, str]:
    if not text:
        return "Unavailable — no readable public text was collected.", "unavailable"
    if not _has_price(text):
        return "Unavailable — fetched pages did not include a public price.", "unavailable"
    return text[:280], "sourced"


def _sanitize(report: dict, evidence: dict) -> dict:
    allowed = []
    for page in evidence.get("pages") or []:
        for key in ("final_url", "requested_url"):
            url = page.get(key)
            if url and url not in allowed:
                allowed.append(url)
    allowed_set = set(allowed)

    def keep_urls(urls) -> list[str]:
        if not isinstance(urls, list):
            return []
        return [url for url in urls if isinstance(url, str) and url in allowed_set]

    def clean_profile(profile: dict) -> dict:
        kept = []
        unavailable = list(profile.get("unavailable") or [])
        for fact in profile.get("sourced_facts") or []:
            if not isinstance(fact, dict):
                continue
            urls = keep_urls(fact.get("source_urls"))
            claim = str(fact.get("claim") or "").strip()
            if claim and urls:
                kept.append({"claim": claim[:500], "source_urls": urls})
            elif claim:
                unavailable.append(f"Unverified claim removed: {claim[:180]}")
        profile["sourced_facts"] = kept
        profile["unavailable"] = unavailable
        profile["summary"] = str(profile.get("summary") or "")[:2000]
        return profile

    report["company_profile"] = clean_profile(dict(report.get("company_profile") or {}))
    report["competitor_profiles"] = [
        clean_profile(dict(item)) for item in (report.get("competitor_profiles") or [])
    ]
    cleaned_rows = []
    for row in report.get("comparison_table") or []:
        if not isinstance(row, dict):
            continue
        evidence_level = row.get("evidence")
        if evidence_level not in ("sourced", "unavailable", "interpretation"):
            evidence_level = "interpretation"
        cleaned_rows.append(
            {
                "dimension": str(row.get("dimension") or "Comparison")[:120],
                "company": str(row.get("company") or "Unavailable")[:500],
                "competitor_1": str(row.get("competitor_1") or "Unavailable")[:500],
                "competitor_2": str(row.get("competitor_2") or "Unavailable")[:500],
                "evidence": evidence_level,
            }
        )
    report["comparison_table"] = cleaned_rows
    recs = []
    for index, rec in enumerate(report.get("recommendations") or [], start=1):
        if not isinstance(rec, dict):
            continue
        try:
            priority = int(rec.get("priority") or index)
        except (TypeError, ValueError):
            priority = index
        recs.append(
            {
                "priority": priority,
                "title": str(rec.get("title") or "Recommendation")[:200],
                "rationale": str(rec.get("rationale") or "")[:1000],
                "related_sources": keep_urls(rec.get("related_sources")),
            }
        )
    report["recommendations"] = recs
    interpretations = []
    for item in report.get("interpretations") or []:
        if isinstance(item, dict) and item.get("statement"):
            interpretations.append(
                {
                    "statement": str(item["statement"])[:800],
                    "based_on": keep_urls(item.get("based_on")),
                }
            )
    report["interpretations"] = interpretations
    limitations = [str(item) for item in (report.get("limitations") or []) if str(item).strip()]
    for item in evidence.get("limitations") or []:
        if item not in limitations:
            limitations.append(str(item))
    report["limitations"] = limitations
    report["sources_consulted"] = [
        {
            "role": page.get("role"),
            "name": page.get("name"),
            "url": page.get("final_url") or page.get("requested_url"),
            "http_status": page.get("http_status"),
            "error": page.get("error"),
        }
        for page in evidence.get("pages") or []
    ]
    report.setdefault("similarities", [])
    report.setdefault("differences", [])
    report.setdefault("opportunities", [])
    report.setdefault("threats", [])
    return report
