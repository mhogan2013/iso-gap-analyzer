"""
ISO 9001:2015 Gap Analysis Web Application
FastAPI backend — serves UI and analysis API.
"""

import json
import os
import uuid
import asyncio
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import session_store
from iso_matcher import run_analysis
from pdf_extractor import extract_pdf
from report_builder import build_html_report, build_report

load_dotenv()

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
TEMP_DIR = BASE_DIR / "temp"
TEMP_DIR.mkdir(exist_ok=True)

MAX_UPLOAD_MB = 50

# Load ISO 9001:2015 data once at startup
ISO_DATA_PATH = DATA_DIR / "iso_9001_2015.json"
with open(ISO_DATA_PATH, encoding="utf-8") as f:
    ISO_DATA = json.load(f)

app = FastAPI(title="ISO 9001:2015 Gap Analyzer", docs_url=None, redoc_url=None)

# Serve static files (index.html, style.css, app.js)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = BASE_DIR / "static" / "index.html"
    return html_path.read_text(encoding="utf-8")


@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...)):
    """Receive PDF, extract text, store session, return preview info."""
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are accepted.")

    contents = await file.read()
    size_mb = len(contents) / (1024 * 1024)
    if size_mb > MAX_UPLOAD_MB:
        raise HTTPException(400, f"File too large ({size_mb:.1f} MB). Maximum is {MAX_UPLOAD_MB} MB.")

    try:
        pdf_data = extract_pdf(contents)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Could not read PDF: {e}")

    session_id = str(uuid.uuid4())
    pdf_data["filename"] = file.filename
    session_store.create(session_id, pdf_data)
    session_store.get(session_id)["pdf_bytes"] = contents

    # Build detected headings preview (up to 12)
    headings_preview = [
        {"heading": s["heading"], "page": s["page"], "clause_number": s.get("clause_number")}
        for s in pdf_data["sections"][:12]
    ]

    return {
        "session_id": session_id,
        "filename": file.filename,
        "page_count": pdf_data["page_count"],
        "sections_detected": len(pdf_data["sections"]),
        "headings_preview": headings_preview,
    }


@app.get("/api/analyze/{session_id}")
async def analyze(session_id: str):
    """SSE stream — runs gap analysis clause by clause, emits progress events."""
    session = session_store.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found. Please upload your document again.")

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise HTTPException(500, "ANTHROPIC_API_KEY is not configured on the server.")

    async def event_stream():
        client = anthropic.AsyncAnthropic(api_key=api_key)
        session_store.set_status(session_id, "analyzing")
        all_results = []

        try:
            async for event in run_analysis(session["pdf_data"], ISO_DATA, client):
                if event["event"] == "clause_done":
                    full_result = event.pop("full_result", {})
                    all_results.append(full_result)
                    session_store.append_result(session_id, full_result)

                yield f"data: {json.dumps(event)}\n\n"
                await asyncio.sleep(0)  # yield control to event loop

            # Build and store final report
            filename = session["pdf_data"].get("filename", "")
            report = build_report(all_results, filename)
            session_store.get(session_id)["report"] = report
            session_store.set_status(session_id, "complete")

        except Exception as e:
            session_store.set_status(session_id, "error", str(e))
            yield f"data: {json.dumps({'event': 'error', 'message': str(e)})}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/pdf/{session_id}")
async def get_pdf(session_id: str):
    """Return the original uploaded PDF for inline viewing."""
    session = session_store.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found.")
    pdf_bytes = session.get("pdf_bytes")
    if not pdf_bytes:
        raise HTTPException(404, "PDF not available.")
    filename = session["pdf_data"].get("filename", "document.pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/api/report/{session_id}")
async def get_report_json(session_id: str):
    """Return the full report as JSON."""
    session = session_store.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found.")
    report = session.get("report")
    if not report:
        raise HTTPException(404, "Report not yet available.")
    return JSONResponse(report)


@app.get("/api/report/{session_id}/html")
async def get_report_html(session_id: str):
    """Return a self-contained printable HTML report."""
    session = session_store.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found.")
    report = session.get("report")
    if not report:
        raise HTTPException(404, "Report not yet available.")
    html = build_html_report(report)
    filename = report.get("quality_manual_filename", "report").replace(" ", "_").replace(".pdf", "")
    return HTMLResponse(
        content=html,
        headers={"Content-Disposition": f'attachment; filename="gap_analysis_{filename}.html"'},
    )
