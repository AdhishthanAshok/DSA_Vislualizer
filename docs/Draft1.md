# Python Array Visualizer — Documentation (Draft 1)

> A lightweight, local, single-page **Python Array Visualizer** for personal DSA study. Paste any Python solution operating on a single array/list and step through execution line by line to build intuition for how pointers, windows, swaps, and tracker variables evolve.

---

## 1. Overview & Design Goals

- **Local-first & zero friction:** Runs entirely on `localhost` with no authentication, no database, and no frontend build step (HTML/CSS/JS served directly by FastAPI).
- **Single-array focus:** Rock-solid visualization for classic array patterns (Two Pointers, Sliding Window, Prefix Sum, Binary Search, Sorting/Partitioning, Kadane's Algorithm, Dutch National Flag, Rotate Array). Trees, graphs, linked lists, heaps, and hash maps are intentionally deferred.
- **Extensible architecture:** Backend tracers implement a shared `BaseTracer` interface and register inside `TRACERS` so future data-structure visualizers can be added without rewriting the API contract.
- **Minimalist study UI:** Warm off-white background (`#F5F2EA`), muted olive accents (`#78856A` / `#535F47` for accessible contrast), crisp dark text, and subtle borders. State highlights always pair color with iconography/labels rather than relying on color alone.

---

## 2. Tech Stack

| Layer | Technology |
| --- | --- |
| Backend | Python (3.12+ compatible; verified on 3.14), FastAPI, Uvicorn, Pydantic v2 |
| Tracing Engine | Python standard library `sys.settrace`, `ast`, `io.StringIO` |
| Frontend | Vanilla HTML5, CSS3, ES6+ JavaScript (served statically by FastAPI) |
| Dependencies | `fastapi>=0.115.0`, `uvicorn>=0.32.0`, `pydantic>=2.0.0` |

---

## 3. Project Structure

```text
DSA_VISUALIZER/
├── backend/
│   ├── __init__.py
│   ├── main.py                  # FastAPI server, TRACERS registry, POST /trace, static mount
│   ├── models.py                # Pydantic request/response schemas
│   └── tracers/
│       ├── __init__.py          # Exports BaseTracer and ArrayTracer
│       ├── base.py              # BaseTracer ABC, StepLimitExceeded, JSON/type helpers
│       └── array_tracer.py      # sys.settrace engine, diffing, pointer/range detection, explanations
├── frontend/
│   ├── index.html               # Single-page UI layout
│   ├── styles.css               # Theme tokens, unified editor styling, responsive layout
│   └── app.js                   # Starter examples, API client, canvas renderer, playback controls
├── docs/
│   └── Draft1.md                # This document
├── requirements.txt
└── README.md
```

---

## 4. Setup & Running Locally

### Windows (PowerShell)

```powershell
# 1. Create virtual environment (if not already present)
python -m venv .venv

# 2. Install dependencies
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. Start the server
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --port 8000
```

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --reload --port 8000
```

Open **`http://127.0.0.1:8000`** in your browser.

---

## 5. Backend Architecture

### 5.1 Entrypoint & Endpoints (`backend/main.py`)

- **`POST /trace`** — The single API endpoint. Dispatches `TraceRequest` to `TRACERS[request.visualizer]` (currently `"array"` → `ArrayTracer()`).
- **`GET /`** — Serves `frontend/index.html`.
- **`/static/*`** — Serves `frontend/styles.css` and `frontend/app.js` via `StaticFiles`.

### 5.2 Data Models (`backend/models.py`)

- **`TraceRequest`**:
  - `code: str` (min length 1)
  - `visualizer: Literal["array"] = "array"`
  - `max_steps: int = Field(default=500, ge=1, le=1000)`
- **`TraceStep`**:
  - `step: int` (1-indexed), `line: int`, `code_line: str`
  - `array_name: str | None`, `array: list[Any]`, `prev_array_len: int | None`
  - `changed_indices: list[int]`, `added_indices: list[int]`, `removed_indices: list[int]`, `swapped_indices: list[int]`
  - `pointers: list[PointerInfo]` (`name`, `index`, `moved_from`, `is_subscript`)
  - `active_range: ActiveRange | None` (`start`, `end`, `left_var`, `right_var`)
  - `locals: dict[str, Any]`, `trackers: dict[str, Any]`
  - `changed_vars: dict[str, VarChange]` (`old`, `new`)
  - `explanation: str`, `event: str` (`"line"` or `"return"`), `return_value: Any`, `stdout: str`
- **`TraceResponse`**:
  - `ok: bool`, `visualizer: str`, `array_name: str | None`, `code_lines: list[str]`
  - `steps: list[TraceStep]`, `total_steps: int`, `truncated: bool`, `stdout: str`
  - `error: str | None`, `error_line: int | None`, `error_type: str | None`

### 5.3 Base Tracer Utilities (`backend/tracers/base.py`)

- `BaseTracer` ABC defining `trace(self, code: str, max_steps: int = 500) -> TraceResponse`.
- `StepLimitExceeded` exception raised to safely terminate infinite or overly long loops.
- `VIRTUAL_FILENAME = "<user_code>"` so `sys.settrace` only records frames belonging to user code (ignoring stdlib/FastAPI frames).
- `to_json_safe(value)` recursively converts runtime values to JSON-serializable structures.
- `is_plain_int(value)` excludes Python `bool` values (`isinstance(True, int)` is `True`).
- `is_scalar(value)` identifies simple displayable locals.

### 5.4 Array Tracer Engine (`backend/tracers/array_tracer.py`)

How each trace runs:

1. **AST Pre-pass (`_extract_ast_metadata`)**:
   - Parses `code` with `ast.parse` (returning graceful `SyntaxError` with line number if invalid).
   - Extracts per-line variable names used inside list subscripts (`arr[i]`, `nums[mid]`, `nums[scan]`, etc.) so any integer variable indexing a list on a line is automatically recognized as a pointer.
   - Records `def` function names per line for readable explanations.
2. **Controlled Execution (`sys.settrace`)**:
   - Redirects `stdout` into an `io.StringIO` buffer and captures per-step output deltas.
   - Uses a per-frame `pending_line` map so each recorded step reflects the **state immediately after** a line finishes executing (rather than before it runs), which works cleanly for both top-level code and user-defined functions.
   - Always restores the previous trace function in a `finally` block.
   - Catches `StepLimitExceeded` (returning `ok=True`, `truncated=True`, and the steps recorded so far) and runtime exceptions (returning `ok=False`, `error`, `error_line`, `error_type`, plus partial steps captured before the crash).
3. **Primary Array Selection (`_pick_primary_array`)**:
   - Prefers keeping the already-selected `array_name` to prevent flickering across steps.
   - Otherwise prioritizes common names (`nums`, `arr`, `array`, `a`, `data`, `values`, `list1`, `items`, `elements`, `s`, `seq`), falling back to the first non-empty list.
   - Copies the array snapshot at each step so later in-place mutations never overwrite past frames.
4. **Array Diffing (`_compute_array_diff`)**:
   - When array length is unchanged: detects differing indices; if exactly 2 indices exchanged values (`curr[i] == prev[j]` and `curr[j] == prev[i]`), classifies them as `swapped_indices` rather than `changed_indices`.
   - When length grows/shrinks: populates `added_indices` / `removed_indices` alongside any modified common prefix indices.
5. **Pointer & Range Detection**:
   - Matches common names (`i`, `j`, `k`, `l`, `r`, `left`, `right`, `mid`, `low`, `high`, `start`, `end`, `slow`, `fast`, `p1`, `p2`, `lo`, `hi`, `idx`, `index`, `pos`) **or** any plain integer used as a subscript on that line.
   - Detects `k` as a tracker too when it is a positive constant not actively indexing the array (e.g., window size in Sliding Window).
   - Evaluates ordered range pairs (`left`/`right`, `start`/`end`, `low`/`high`, `lo`/`hi`, `l`/`r`, `slow`/`fast`, `p1`/`p2`, `i`/`j`) to shade the active subarray/window/search space when `0 <= a <= b < len(arr)`.
6. **Natural-Language Explanations (`_build_explanation`)**:
   - Combines array initialization, swaps (`Swapped nums[0] and nums[5] (values 2 ↔ 23)`), index mutations (`Updated nums[2] from 3 to 9`), appends/removals, pointer movements (`left moved from 0 to 1`), tracker updates (`max_sum updated from 4 to 7`), and return values.
   - Falls back to describing control flow / evaluated lines (`if`, `elif`, `while`, `for`, `def`, `print`, `return`).

---

## 6. Frontend Architecture

### 6.1 Unified Code Editor (`frontend/index.html`, `styles.css`, `app.js`)

In the initial layout, separate **Edit Code** and **Synced Trace** panes were rendered; a CSS specificity issue (`display: flex` overriding `[hidden]`) caused both panes to stack vertically. This was replaced with a **single unified code view**:

- A single `.unified-code-wrap` container with:
  - `#code-gutter` — line numbers with active/error left-border markers.
  - `#code-highlight-layer` — backdrop highlight rows directly behind the editable text.
  - `#code-editor` — transparent-background `<textarea>` with `Tab` (4 spaces) and `Ctrl+Enter` support.
- Scroll positions (`scrollTop`) are synced across gutter, highlight layer, and textarea, and the currently executing or failing line auto-scrolls into view.
- Editing the code clears any stale highlight and immediately updates the gutter line count.
- `[hidden] { display: none !important; }` is enforced globally to prevent display overrides.

### 6.2 Visual Array Canvas

- Renders each element as a crisp boxed cell with bold **value** inside and **index** underneath.
- Stacks colored **pointer pill badges** with `▼` arrows above their target indices; out-of-bounds pointers appear in an **"Outside bounds"** strip underneath so nothing disappears silently.
- Shades the active subarray/window/search space and displays an **`Active range: left=… … right=…`** chip when a range pair is detected.
- Distinguishes mutations with both styling and badge icons:
  - **Changed:** warm amber fill/border + `•` tag
  - **Swapped:** sage-green fill/border + `↔` tag
  - **Added:** dashed sage-green border + `+` tag
- Displays a **"What just happened?"** box directly beneath the canvas.

### 6.3 Playback Controls & Keyboard Shortcuts

- Controls: `Reset`, `Prev Step`, `Play / Pause`, `Next Step`, styled native `<input type="range">` step slider (synced active fill track + `aria-valuetext`), speed toggle (`0.5x`, `1x`, `2x`), and `Step X / Y` counter.
- Shortcuts (when focus is outside editor/inputs):
  - `Ctrl + Enter` (inside editor): Run / Trace
  - `←` / `→`: Previous / Next step
  - `Space`: Play / Pause
  - `Home` / `End`: Jump to first / last step

### 6.4 Tracker Variables, Output & Error Banners

- **State & Tracker Variables** card highlights updated variables and renders `old → new` transitions (or `(new)` on first assignment).
- **Output & Return** card accumulates `stdout` up to the current step and shows any function return value.
- **Status Banner** displays syntax/runtime errors (with line numbers) and a warning banner when the 500-step limit is reached.

---

## 7. Built-In Starter Examples

Defined in `frontend/app.js` under `EXAMPLES`:

1. **Two Pointers — Reverse Array** (`left`, `right` moving inward, in-place swaps, shrinking active range)
2. **Sliding Window — Max Sum Subarray of size `k`** (`left`, `right` sliding window, `window_sum` & `max_sum` tracker updates)
3. **Binary Search** (`low`, `high`, `mid`, shrinking search space, `target` & `ans`)
4. **Kadane's Algorithm — Maximum Subarray** (`i` scanning with `curr_sum` & `max_sum` tracking negative/positive values)

---

## 8. Verification Summary

All checks passed during development:

| Test Case | Result |
| --- | --- |
| `two_pointers` | `ok=True`, 17 steps, 3 swaps, 12 range steps, `stdout='Reversed: [23, 16, 12, 8, 5, 2]'` |
| `sliding_window` | `ok=True`, 24 steps, 19 range steps, `stdout='Max sum: 9'` |
| `binary_search` | `ok=True`, 16 steps, 13 range steps, `stdout='Found at index: 5'` |
| `kadane` | `ok=True`, 33 steps, `stdout='Max subarray sum: 6'` |
| `SyntaxError` handling | `ok=False`, `error_type='SyntaxError'`, line reported |
| `IndexError` handling | `ok=False`, `error_type='IndexError'`, line reported |
| Infinite loop (`max_steps=50`) | `ok=True`, `truncated=True`, stopped at 50 steps |
| Custom subscript pointer (`nums[scan]`) | Detected `'scan'` as a pointer badge |
| Live HTTP check | `GET /` → `200`; `POST /trace` → `ok=True` with expected swap explanation |
| Frontend JS syntax check | `node --check frontend/app.js` passed with zero errors |

---

## 9. Known Limitations & Potential Next Steps (Draft 2 Ideas)

- **Horizontal scroll sync:** If very long lines are pasted in the unified editor, `code-highlight-layer` extends vertically; horizontal width sync for full-line highlight bars on scrolled long lines could be refined if needed.
- **No syntax coloring yet:** The unified editor uses plain monospace text for reliability with the transparent overlay approach.
- **Single-array scope:** Multi-array problems (e.g., Merge Sorted Arrays) and additional structures (hash maps, linked lists, stacks/queues, trees, graphs) are out of scope for Draft 1.
- **No execution sandbox beyond `sys.settrace` step limit:** Intended strictly for personal local study with trusted snippets.
