# Python Array Visualizer

A lightweight, local single-page **Python Array Visualizer** built for personal DSA study (no auth, no database, no frontend build step).

Paste any Python solution operating on a single array/list and step through execution line by line with auto-detected pointer badges, active window shading, swap/mutation highlights, tracker diffs, and plain-English explanations.

## Run Locally

From this project folder:

```powershell
# 1. Create a virtual environment (already created if `.venv` exists)
python -m venv .venv

# 2. Install dependencies
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. Start the server
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --port 8000
```

On macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --reload --port 8000
```

Then open **http://127.0.0.1:8000** in your browser.

## Project Structure

```text
├── backend/
│   ├── main.py                  # FastAPI server serving static UI + POST /trace
│   ├── models.py                # Pydantic request/response schemas
│   └── tracers/
│       ├── base.py              # BaseTracer interface & safety helpers
│       └── array_tracer.py      # sys.settrace engine for single-array diffs & explanations
├── frontend/
│   ├── index.html               # Single-page UI
│   ├── styles.css               # Minimalist warm off-white & olive theme
│   └── app.js                   # Editor, 4 starter examples, canvas renderer, playback
└── requirements.txt
```

## API

- `POST /trace` — accepts `{ "code": "...", "visualizer": "array", "max_steps": 500 }` and returns line-by-line snapshots with diffs, pointers, active ranges, tracker updates, and plain-English explanations.

## Keyboard Shortcuts

- `Ctrl + Enter` (in editor): Run / Trace
- `←` / `→`: Previous / Next step
- `Space`: Play / Pause
- `Home` / `End`: Jump to first / last step
