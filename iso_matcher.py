"""
LLM-based clause matching using Claude API.
One API call per ISO 9001:2015 subclause.
"""

import json
import asyncio
import re
from typing import AsyncGenerator

import anthropic

from pdf_extractor import keyword_filter_chunks

MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 1024
MAX_RETRIES = 3
RETRY_DELAY = 5  # seconds


SYSTEM_PROMPT = """You are an ISO 9001:2015 compliance auditor with deep expertise in quality management systems.

You will be given:
1. A specific ISO 9001:2015 clause with its requirements
2. Excerpts from a company's Quality Manual

Your task: determine whether the Quality Manual adequately addresses the ISO requirement.

Rules:
- Base your assessment ONLY on the provided excerpts. Do not assume content exists if it is not shown.
- ADDRESSED = the Quality Manual clearly and substantially covers all aspects of the requirement
- PARTIAL = the Quality Manual covers some but not all aspects, or addresses it vaguely/incompletely
- ABSENT = the Quality Manual does not address this requirement at all in the provided excerpts

Respond ONLY with a valid JSON object — no markdown, no explanation, just the JSON:
{
  "status": "ADDRESSED" | "PARTIAL" | "ABSENT",
  "confidence": <float 0.0-1.0>,
  "quality_manual_reference": {
    "page": <integer or null>,
    "section": "<section heading or null>",
    "relevant_text": "<verbatim excerpt max 200 chars, or null if ABSENT>"
  },
  "gap_description": "<one sentence describing what is missing or inadequate, null if ADDRESSED>",
  "recommendation": "<one sentence improvement action, null if ADDRESSED>"
}"""


def _build_user_prompt(clause: dict, chunks: list) -> str:
    clause_num = clause.get("clause", "")
    clause_title = clause.get("title", "")

    requirements = clause.get("requirements", [])
    # Also gather requirements from sub-subclauses if any
    for sub in clause.get("subclauses", []):
        requirements.extend(sub.get("requirements", []))

    req_text = "\n".join(f"• {r}" for r in requirements) if requirements else "(See title)"

    if chunks:
        excerpts = []
        for c in chunks:
            page_ref = (
                f"p.{c['start_page']}"
                if c["start_page"] == c["end_page"]
                else f"pp.{c['start_page']}–{c['end_page']}"
            )
            section = f" [{c['section_hint']}]" if c.get("section_hint") else ""
            excerpts.append(f"--- Excerpt ({page_ref}{section}) ---\n{c['text'][:1200]}")
        qm_text = "\n\n".join(excerpts)
    else:
        qm_text = "(No relevant content found in Quality Manual)"

    return f"""ISO 9001:2015 Clause {clause_num}: {clause_title}

REQUIREMENTS:
{req_text}

QUALITY MANUAL EXCERPTS:
{qm_text}

Does the Quality Manual adequately address this ISO 9001:2015 requirement?"""


def _collect_all_clauses(iso_data: dict) -> list:
    """
    Flatten ISO JSON into a list of clauses to analyze.
    Returns clauses at the most granular level with requirements.
    """
    clauses = []

    def recurse(node, depth=0):
        has_reqs = bool(node.get("requirements"))
        has_subs = bool(node.get("subclauses"))

        if has_reqs and not has_subs:
            # Leaf with requirements — analyze this
            clauses.append(node)
        elif has_subs:
            # Has children — recurse, but also include this level if it has reqs
            if has_reqs:
                clauses.append(node)
            for sub in node["subclauses"]:
                recurse(sub, depth + 1)

    for section in iso_data.get("sections", []):
        for subclause in section.get("subclauses", []):
            recurse(subclause)

    return clauses


async def analyze_clause_async(
    clause: dict,
    chunks: list,
    client: anthropic.AsyncAnthropic,
) -> dict:
    """Make one Claude API call for a single ISO clause. Retries on rate limit."""
    relevant_chunks = keyword_filter_chunks(chunks, clause.get("keywords", []), top_n=4)
    prompt = _build_user_prompt(clause, relevant_chunks)

    for attempt in range(MAX_RETRIES):
        try:
            response = await client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = response.content[0].text.strip()

            # Strip markdown code fences if present
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)

            result = json.loads(raw)
            result["clause"] = clause.get("clause", "")
            result["clause_title"] = clause.get("title", "")
            result["input_tokens"] = response.usage.input_tokens
            result["output_tokens"] = response.usage.output_tokens
            return result

        except anthropic.RateLimitError:
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(RETRY_DELAY * (attempt + 1))
            else:
                return _error_result(clause, "Rate limit exceeded after retries")

        except (json.JSONDecodeError, KeyError, IndexError) as e:
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(2)
            else:
                return _error_result(clause, f"Response parse error: {e}")

        except anthropic.APIError as e:
            return _error_result(clause, f"API error: {e}")

    return _error_result(clause, "Max retries exceeded")


def _error_result(clause: dict, message: str) -> dict:
    return {
        "clause": clause.get("clause", ""),
        "clause_title": clause.get("title", ""),
        "status": "ERROR",
        "confidence": 0.0,
        "quality_manual_reference": {"page": None, "section": None, "relevant_text": None},
        "gap_description": message,
        "recommendation": "Manual review required.",
    }


async def run_analysis(
    pdf_data: dict,
    iso_data: dict,
    client: anthropic.AsyncAnthropic,
) -> AsyncGenerator[dict, None]:
    """
    Async generator: yields progress events as each clause is analyzed.
    Event types: start, clause_start, clause_done, complete, error
    """
    clauses = _collect_all_clauses(iso_data)
    chunks = pdf_data.get("chunks", [])
    total = len(clauses)

    yield {"event": "start", "total": total}

    for i, clause in enumerate(clauses):
        yield {
            "event": "clause_start",
            "clause": clause.get("clause", ""),
            "title": clause.get("title", ""),
            "index": i,
            "total": total,
        }

        result = await analyze_clause_async(clause, chunks, client)
        result["index"] = i

        yield {
            "event": "clause_done",
            "clause": result["clause"],
            "title": result["clause_title"],
            "status": result["status"],
            "confidence": result.get("confidence", 0),
            "qm_page": result.get("quality_manual_reference", {}).get("page"),
            "qm_section": result.get("quality_manual_reference", {}).get("section"),
            "gap_description": result.get("gap_description"),
            "recommendation": result.get("recommendation"),
            "relevant_text": result.get("quality_manual_reference", {}).get("relevant_text"),
            "index": i,
            "total": total,
            "progress": round((i + 1) / total, 3),
            "full_result": result,
        }

    yield {"event": "complete", "total": total}
