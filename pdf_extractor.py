"""
PDF text extraction using PyMuPDF.
Extracts text with page numbers, detects headings, builds chunks for LLM input.
"""

import re
from typing import Optional
import fitz  # PyMuPDF


CLAUSE_RE = re.compile(r"^\s*(\d+(?:\.\d+)*)\s*[.\-–:]?\s+(.+)", re.MULTILINE)
HEADING_RE = re.compile(r"^\s*(\d+(?:\.\d+)*)\s*[.\-–:]?\s*(.{3,80})\s*$")


def extract_pdf(file_bytes: bytes) -> dict:
    """
    Extract text from PDF bytes.
    Returns dict with:
      - pages: list of {page_number, text, headings}
      - full_text: concatenated text with page markers
      - sections: detected sections {heading_text: {page, content}}
      - chunks: list of {text, pages, section}  (for LLM input)
      - page_count: int
      - filename_hint: str (empty, set by caller)
    """
    doc = fitz.open(stream=file_bytes, filetype="pdf")

    if doc.is_encrypted:
        doc.close()
        raise ValueError("PDF is password-protected. Please provide an unlocked version.")

    pages = []
    all_blocks = []

    for page_num in range(len(doc)):
        page = doc[page_num]
        blocks = page.get_text("dict")["blocks"]

        page_text_parts = []
        page_headings = []

        # Determine body font size for this page
        font_sizes = []
        for block in blocks:
            if block.get("type") == 0:  # text block
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        if span.get("size"):
                            font_sizes.append(span["size"])

        body_size = _median(font_sizes) if font_sizes else 10.0

        for block in blocks:
            if block.get("type") != 0:
                continue
            block_text = ""
            block_max_size = 0.0
            for line in block.get("lines", []):
                line_text = ""
                line_max_size = 0.0
                for span in line.get("spans", []):
                    line_text += span.get("text", "")
                    size = span.get("size", 0)
                    if size > line_max_size:
                        line_max_size = size
                block_text += line_text + "\n"
                if line_max_size > block_max_size:
                    block_max_size = line_max_size

            block_text = block_text.strip()
            if not block_text:
                continue

            page_text_parts.append(block_text)

            # Detect heading: larger font OR matches clause number pattern
            is_heading = (
                block_max_size >= body_size * 1.15
                or HEADING_RE.match(block_text)
            )
            if is_heading and len(block_text) < 120:
                page_headings.append(block_text)

            all_blocks.append({
                "page": page_num + 1,
                "text": block_text,
                "is_heading": is_heading,
                "font_size": block_max_size,
            })

        pages.append({
            "page_number": page_num + 1,
            "text": "\n".join(page_text_parts),
            "headings": page_headings,
        })

    doc.close()

    # Build section index
    sections = _build_section_index(all_blocks)

    # Build full text with page markers (for display/reference)
    full_text_parts = []
    for p in pages:
        full_text_parts.append(f"\n\n[PAGE {p['page_number']}]\n{p['text']}")
    full_text = "".join(full_text_parts)

    # Build overlapping chunks for LLM
    chunks = _build_chunks(all_blocks)

    return {
        "pages": pages,
        "full_text": full_text,
        "sections": sections,
        "chunks": chunks,
        "page_count": len(pages),
    }


def _median(lst):
    if not lst:
        return 10.0
    s = sorted(lst)
    n = len(s)
    return s[n // 2]


def _build_section_index(blocks: list) -> dict:
    """
    Build a dict mapping detected section headings to their start page.
    Returns list of {heading, page, clause_number (if detected)}
    """
    sections = []
    for block in blocks:
        if not block["is_heading"]:
            continue
        text = block["text"].strip()
        m = HEADING_RE.match(text)
        clause_num = m.group(1) if m else None
        sections.append({
            "heading": text,
            "page": block["page"],
            "clause_number": clause_num,
        })
    # Deduplicate consecutive identical headings
    seen = set()
    unique = []
    for s in sections:
        key = s["heading"]
        if key not in seen:
            seen.add(key)
            unique.append(s)
    return unique


def _build_chunks(blocks: list, target_words: int = 500, overlap_words: int = 80) -> list:
    """
    Split blocks into overlapping word-count chunks tagged with page range.
    Each chunk: {text, start_page, end_page, section_hint}
    """
    chunks = []
    current_words = []
    current_pages = []
    current_section = None
    word_count = 0

    def flush(overlap_start: int = 0):
        nonlocal current_words, current_pages, word_count
        if not current_words:
            return
        text = " ".join(current_words)
        start_p = current_pages[0] if current_pages else 1
        end_p = current_pages[-1] if current_pages else 1
        chunks.append({
            "text": text,
            "start_page": start_p,
            "end_page": end_p,
            "section_hint": current_section or "",
        })
        # Keep overlap
        if overlap_start > 0:
            keep = current_words[-overlap_start:]
            keep_pages = current_pages[-overlap_start:]
        else:
            keep = []
            keep_pages = []
        current_words = keep
        current_pages = keep_pages
        word_count = len(keep)

    for block in blocks:
        if block["is_heading"]:
            current_section = block["text"][:80]

        words = block["text"].split()
        for w in words:
            current_words.append(w)
            current_pages.append(block["page"])
            word_count += 1
            if word_count >= target_words:
                flush(overlap_words)

    flush()
    return chunks


def keyword_filter_chunks(chunks: list, keywords: list, top_n: int = 4) -> list:
    """
    Score each chunk by keyword hits and return top_n most relevant chunks.
    """
    if not keywords:
        return chunks[:top_n]

    kw_lower = [k.lower() for k in keywords]
    scored = []
    for chunk in chunks:
        text_lower = chunk["text"].lower()
        score = sum(1 for kw in kw_lower if kw in text_lower)
        scored.append((score, chunk))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = [c for _, c in scored[:top_n]]

    # If top chunks have zero hits, still return them (for ABSENT detection)
    return top if top else chunks[:top_n]
