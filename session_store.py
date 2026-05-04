"""
In-memory session store. Each upload creates a session that holds
extracted PDF data and accumulates analysis results.
"""

from typing import Optional
import threading

_store: dict = {}
_lock = threading.Lock()


def create(session_id: str, pdf_data: dict):
    with _lock:
        _store[session_id] = {
            "pdf_data": pdf_data,
            "results": [],
            "status": "ready",   # ready | analyzing | complete | error
            "error": None,
        }


def get(session_id: str) -> Optional[dict]:
    return _store.get(session_id)


def append_result(session_id: str, result: dict):
    with _lock:
        if session_id in _store:
            _store[session_id]["results"].append(result)


def set_status(session_id: str, status: str, error: str = None):
    with _lock:
        if session_id in _store:
            _store[session_id]["status"] = status
            if error:
                _store[session_id]["error"] = error


def delete(session_id: str):
    with _lock:
        _store.pop(session_id, None)
