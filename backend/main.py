"""FastAPI server for the local Python Array Visualizer."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.models import TraceRequest, TraceResponse
from backend.tracers import ArrayTracer, BaseTracer

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"

# Registry of available data structure tracers (easy to extend later).
TRACERS: dict[str, BaseTracer] = {
    "array": ArrayTracer(),
}

app = FastAPI(title="Python Array Visualizer", version="1.0.0")


@app.post("/trace", response_model=TraceResponse)
def trace_code(request: TraceRequest) -> TraceResponse:
    tracer = TRACERS.get(request.visualizer)
    if tracer is None:
        return TraceResponse(
            ok=False,
            visualizer=request.visualizer,
            error=f"Unsupported visualizer: {request.visualizer}",
            error_type="ValueError",
        )
    return tracer.trace(request.code, max_steps=request.max_steps)


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
