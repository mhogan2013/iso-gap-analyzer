"""
One-time conversion script: Excel ISO 9001:2015 data → iso_9001_2015.json
Run once: py -3 convert_iso_excel.py
"""

import json
import re
import openpyxl

EXCEL_PATH = r"C:\Users\Michael H\Downloads\ISO Project\IATF Checklist - v1.0.xlsx"
SHEET_NAME = "ISO 9001-2015 4-10"
OUTPUT_PATH = "data/iso_9001_2015.json"

CLAUSE_RE = re.compile(r"^(\d+(?:\.\d+)*)\s*(.*)")


def extract_clause_number(text):
    if not text:
        return None, None
    text = str(text).strip()
    m = CLAUSE_RE.match(text)
    if m:
        return m.group(1), m.group(2).strip()
    return None, text


def is_iatf_only(clause_num):
    """IATF 16949 supplemental clauses have 3+ levels like 4.3.1, 5.1.1.1"""
    if not clause_num:
        return False
    parts = clause_num.split(".")
    # If 3+ levels, it's IATF supplemental (ISO 9001 only goes to x.x.x at most,
    # and those appear in col C not col F)
    return len(parts) >= 3


def build_json():
    wb = openpyxl.load_workbook(EXCEL_PATH, read_only=True)
    ws = wb[SHEET_NAME]

    sections = []
    current_section = None
    current_clause = None
    current_subclause = None
    in_iatf = False

    for row in ws.iter_rows(min_row=2, values_only=True):
        col_a = str(row[0]).strip() if row[0] else None
        col_b = str(row[1]).strip() if row[1] else None
        col_c = str(row[2]).strip() if row[2] else None
        col_f = str(row[5]).strip() if row[5] else None
        col_g = str(row[6]).strip() if row[6] else None
        col_h = str(row[7]).strip() if row[7] else None  # document type

        # Top-level section header (col A)
        if col_a and not col_b and not col_g:
            num, title = extract_clause_number(col_a)
            if num:
                current_section = {
                    "clause": num,
                    "title": title or col_a,
                    "subclauses": []
                }
                sections.append(current_section)
                current_clause = None
                current_subclause = None
                in_iatf = False
            continue

        # Level-1 subclause header (col B)
        if col_b and not col_c:
            num, title = extract_clause_number(col_b)
            if num and current_section:
                current_clause = {
                    "clause": num,
                    "title": title or col_b,
                    "subclauses": [],
                    "requirements": [],
                    "documented_info": []
                }
                current_section["subclauses"].append(current_clause)
                current_subclause = None
                in_iatf = False
            continue

        # Level-2 ISO subclause (col C)
        if col_c:
            num, title = extract_clause_number(col_c)
            if num and current_clause is not None:
                current_subclause = {
                    "clause": num,
                    "title": title or col_c,
                    "requirements": [],
                    "documented_info": []
                }
                current_clause["subclauses"].append(current_subclause)
                in_iatf = False
            continue

        # IATF supplemental header (col F) — mark as IATF, skip requirements
        if col_f:
            in_iatf = True
            continue

        # Requirement text (col G) — only collect for ISO sections
        if col_g and not in_iatf:
            # Skip NOTEs
            if col_g.startswith("NOTE"):
                continue
            target = current_subclause if current_subclause else current_clause
            if target is None:
                continue
            target["requirements"].append(col_g)
            if col_h and col_h not in target["documented_info"]:
                target["documented_info"].append(col_h)

    wb.close()

    # Post-process: remove empty entries, build keywords
    def clean_clause(c):
        c["requirements"] = [r for r in c.get("requirements", []) if r]
        c["documented_info"] = [d for d in c.get("documented_info", []) if d]
        c["keywords"] = extract_keywords(c["requirements"], c.get("title", ""))
        if "subclauses" in c:
            c["subclauses"] = [clean_clause(s) for s in c["subclauses"]]
        return c

    sections = [clean_clause(s) for s in sections if s.get("subclauses") or s.get("requirements")]

    output = {
        "standard": "ISO 9001:2015",
        "source": "IATF Checklist - v1.0.xlsx (sheet: ISO 9001-2015 4-10)",
        "sections": sections
    }

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    # Print summary
    total_clauses = sum(
        1 + len(sc.get("subclauses", []))
        for s in sections
        for sc in s.get("subclauses", [])
    )
    print(f"Converted {len(sections)} top-level sections, ~{total_clauses} subclauses")
    print(f"Output: {OUTPUT_PATH}")


def extract_keywords(requirements, title):
    """Extract meaningful keywords from requirements text for pre-filtering."""
    stop = {"the", "a", "an", "and", "or", "of", "to", "in", "is", "shall",
            "be", "for", "its", "that", "this", "with", "as", "are", "by",
            "not", "if", "on", "at", "it", "from", "have", "has", "been",
            "organization", "quality", "management", "system", "process",
            "processes", "applicable", "requirements", "requirement",
            "information", "documented", "relevant", "ensure", "maintain",
            "determine", "provide", "necessary", "these", "their", "which",
            "when", "where", "any", "all", "including", "such", "more"}

    words = set()
    for text in requirements + [title]:
        for w in re.findall(r"[a-zA-Z]{4,}", text.lower()):
            if w not in stop:
                words.add(w)

    return sorted(words)[:20]


if __name__ == "__main__":
    build_json()
