"""Single-array Python execution tracer powered by sys.settrace."""

from __future__ import annotations

import ast
import contextlib
import io
import sys
import traceback
from typing import Any

from backend.models import (
    ActiveRange,
    PointerInfo,
    TraceResponse,
    TraceStep,
    VarChange,
)
from backend.tracers.base import (
    BaseTracer,
    StepLimitExceeded,
    VIRTUAL_FILENAME,
    is_plain_int,
    is_scalar,
    to_json_safe,
)

# Common pointer/index variable names auto-detected on the array canvas.
COMMON_POINTER_NAMES: set[str] = {
    "i",
    "j",
    "k",
    "l",
    "r",
    "left",
    "right",
    "mid",
    "low",
    "high",
    "start",
    "end",
    "slow",
    "fast",
    "p1",
    "p2",
    "lo",
    "hi",
    "idx",
    "index",
    "pos",
}

# Preferred names when selecting the primary array if multiple lists exist.
PREFERRED_ARRAY_NAMES: tuple[str, ...] = (
    "nums",
    "arr",
    "array",
    "a",
    "data",
    "values",
    "list1",
    "items",
    "elements",
    "s",
    "seq",
)

# Ordered pairs used to highlight an active subarray / window / search space.
RANGE_PAIRS: tuple[tuple[str, str], ...] = (
    ("left", "right"),
    ("start", "end"),
    ("low", "high"),
    ("lo", "hi"),
    ("l", "r"),
    ("slow", "fast"),
    ("p1", "p2"),
    ("i", "j"),
)

IGNORED_NAMES: set[str] = {"__name__", "__doc__", "__package__", "__loader__", "__spec__", "__builtins__"}


def _extract_ast_metadata(tree: ast.AST) -> tuple[dict[int, set[str]], dict[int, str]]:
    """Extract per-line subscript index variable names and function defs."""
    subscript_vars: dict[int, set[str]] = {}
    func_defs: dict[int, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript):
            line = getattr(node, "lineno", None)
            if line is None:
                continue
            names = subscript_vars.setdefault(line, set())
            for sub in ast.walk(node.slice):
                if isinstance(sub, ast.Name):
                    names.add(sub.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func_defs[node.lineno] = node.name

    return subscript_vars, func_defs


def _pick_primary_array(
    local_vars: dict[str, Any],
    global_vars: dict[str, Any],
    preferred_name: str | None,
) -> tuple[str | None, list[Any] | None]:
    """Select the single primary list to visualize from the current scope."""
    candidates: dict[str, list[Any]] = {}
    for name, val in local_vars.items():
        if name not in IGNORED_NAMES and not name.startswith("__") and isinstance(val, list):
            candidates[name] = val

    if not candidates:
        for name, val in global_vars.items():
            if name not in IGNORED_NAMES and not name.startswith("__") and isinstance(val, list):
                candidates[name] = val

    if not candidates:
        return None, None

    if preferred_name and preferred_name in candidates:
        return preferred_name, candidates[preferred_name]

    for pref in PREFERRED_ARRAY_NAMES:
        if pref in candidates:
            return pref, candidates[pref]

    # Fallback: first non-empty list, else first list.
    for name, val in candidates.items():
        if len(val) > 0:
            return name, val
    first_name = next(iter(candidates))
    return first_name, candidates[first_name]


def _extract_scalars(frame_locals: dict[str, Any]) -> dict[str, Any]:
    """Extract clean scalar variables from a frame's locals."""
    result: dict[str, Any] = {}
    for name, val in frame_locals.items():
        if name in IGNORED_NAMES or name.startswith("__"):
            continue
        if is_scalar(val):
            result[name] = to_json_safe(val)
    return result


def _compute_array_diff(
    prev_arr: list[Any] | None,
    curr_arr: list[Any],
    same_array: bool,
) -> tuple[list[int], list[int], list[int], list[int]]:
    """Compute (changed, added, removed, swapped) indices between snapshots."""
    if prev_arr is None or not same_array:
        return [], [], [], []

    prev_len = len(prev_arr)
    curr_len = len(curr_arr)

    if prev_len == curr_len:
        diffs = [i for i in range(curr_len) if curr_arr[i] != prev_arr[i]]
        if len(diffs) == 2:
            i, j = diffs
            if curr_arr[i] == prev_arr[j] and curr_arr[j] == prev_arr[i]:
                return [], [], [], [i, j]
        return diffs, [], [], []

    if curr_len > prev_len:
        common = [i for i in range(prev_len) if curr_arr[i] != prev_arr[i]]
        added = list(range(prev_len, curr_len))
        return common, added, [], []

    # curr_len < prev_len
    common = [i for i in range(curr_len) if curr_arr[i] != prev_arr[i]]
    removed = list(range(curr_len, prev_len))
    return common, [], removed, []


def _format_val(val: Any) -> str:
    if isinstance(val, str):
        return repr(val)
    return str(val)


def _detect_pointers_and_trackers(
    scalars: dict[str, Any],
    arr_len: int,
    subscript_vars_on_line: set[str],
    prev_pointers: dict[str, int],
    arr_name: str | None,
) -> tuple[list[PointerInfo], dict[str, Any]]:
    """Split scalar variables into array pointers vs tracker/state variables."""
    pointers: list[PointerInfo] = []
    trackers: dict[str, Any] = {}

    for name, val in scalars.items():
        is_subscript = name in subscript_vars_on_line
        is_common_ptr = name in COMMON_POINTER_NAMES

        # Treat as pointer if it's an int used as a subscript or a common pointer name.
        # For `k`, only show it as a pointer badge when it's used as a subscript or
        # when it wasn't obviously acting as a window-size constant while unused.
        if is_plain_int(val) and (is_subscript or is_common_ptr):
            moved_from = prev_pointers.get(name)
            if moved_from == val:
                moved_from = None
            pointers.append(
                PointerInfo(
                    name=name,
                    index=val,
                    moved_from=moved_from,
                    is_subscript=is_subscript,
                )
            )
            # Keep `k` visible in trackers too if it's a window-size-like constant not used as subscript
            if name == "k" and not is_subscript and arr_len > 0 and val > 0:
                trackers[name] = val
        else:
            if name != arr_name:
                trackers[name] = val

    # Sort pointers by index, then name for consistent badge stacking
    pointers.sort(key=lambda p: (p.index, p.name))
    return pointers, trackers


def _detect_active_range(
    pointers: list[PointerInfo],
    arr_len: int,
) -> ActiveRange | None:
    """Detect the active window/subarray/search range from pointer pairs."""
    if arr_len <= 0:
        return None
    by_name = {p.name: p.index for p in pointers}
    for left_name, right_name in RANGE_PAIRS:
        if left_name in by_name and right_name in by_name:
            a, b = by_name[left_name], by_name[right_name]
            if 0 <= a <= b < arr_len:
                return ActiveRange(start=a, end=b, left_var=left_name, right_var=right_name)
    return None


def _build_explanation(
    arr_name: str | None,
    prev_arr: list[Any] | None,
    curr_arr: list[Any],
    same_array: bool,
    changed_indices: list[int],
    added_indices: list[int],
    removed_indices: list[int],
    swapped_indices: list[int],
    changed_vars: dict[str, VarChange],
    pointer_names: set[str],
    code_line: str,
    event: str,
    return_value: Any,
    func_def_name: str | None,
) -> str:
    """Generate a concise plain-English explanation for the current step."""
    parts: list[str] = []

    if arr_name and prev_arr is None and len(curr_arr) > 0:
        parts.append(f"Initialized {arr_name} = {curr_arr} (length {len(curr_arr)})")

    if arr_name and swapped_indices and prev_arr is not None:
        i, j = swapped_indices
        parts.append(
            f"Swapped {arr_name}[{i}] and {arr_name}[{j}] "
            f"(values {_format_val(prev_arr[i])} ↔ {_format_val(prev_arr[j])})"
        )

    if arr_name and changed_indices and prev_arr is not None and same_array:
        for i in changed_indices[:3]:
            parts.append(
                f"Updated {arr_name}[{i}] from {_format_val(prev_arr[i])} to {_format_val(curr_arr[i])}"
            )
        if len(changed_indices) > 3:
            parts.append(f"Updated {len(changed_indices) - 3} more index(es)")

    if arr_name and added_indices:
        if len(added_indices) == 1:
            idx = added_indices[0]
            parts.append(f"Appended {_format_val(curr_arr[idx])} to {arr_name} at index {idx}")
        else:
            parts.append(f"Extended {arr_name} by {len(added_indices)} element(s)")

    if arr_name and removed_indices and prev_arr is not None:
        if len(removed_indices) == 1:
            idx = removed_indices[0]
            parts.append(f"Removed {_format_val(prev_arr[idx])} from {arr_name} at index {idx}")
        else:
            parts.append(f"Shrank {arr_name} by {len(removed_indices)} element(s)")

    for name, ch in changed_vars.items():
        if name in pointer_names:
            if ch.old is None:
                parts.append(f"{name} initialized to {_format_val(ch.new)}")
            else:
                parts.append(f"{name} moved from {_format_val(ch.old)} to {_format_val(ch.new)}")
        else:
            if ch.old is None:
                parts.append(f"{name} set to {_format_val(ch.new)}")
            else:
                parts.append(f"{name} updated from {_format_val(ch.old)} to {_format_val(ch.new)}")

    if event == "return" and return_value is not None:
        parts.append(f"Returned {_format_val(return_value)}")

    if parts:
        return " · ".join(parts)

    stripped = code_line.strip()
    if func_def_name:
        return f"Defined function `{func_def_name}`"
    if stripped.startswith("if "):
        return f"Checked condition: {stripped[3:].rstrip(':')}"
    if stripped.startswith("elif "):
        return f"Checked condition: {stripped[5:].rstrip(':')}"
    if stripped.startswith("while "):
        return f"Evaluated loop condition: {stripped[6:].rstrip(':')}"
    if stripped.startswith("for "):
        return f"Advanced loop: {stripped.rstrip(':')}"
    if stripped.startswith("print("):
        return f"Printed output: {stripped}"
    if stripped.startswith("return"):
        return "Finished execution" if stripped == "return" else f"Executed {stripped}"
    if stripped:
        return f"Executed: {stripped}"
    return "Stepped"


class ArrayTracer(BaseTracer):
    """Traces Python single-array algorithms line by line."""

    visualizer_name = "array"

    def trace(self, code: str, max_steps: int = 500) -> TraceResponse:
        code_lines = code.splitlines()

        try:
            tree = ast.parse(code, filename=VIRTUAL_FILENAME)
        except SyntaxError as exc:
            return TraceResponse(
                ok=False,
                visualizer=self.visualizer_name,
                code_lines=code_lines,
                error=f"SyntaxError: {exc.msg}",
                error_line=exc.lineno,
                error_type="SyntaxError",
            )

        subscript_vars_map, func_defs_map = _extract_ast_metadata(tree)

        try:
            compiled = compile(tree, VIRTUAL_FILENAME, "exec")
        except Exception as exc:  # pragma: no cover
            return TraceResponse(
                ok=False,
                visualizer=self.visualizer_name,
                code_lines=code_lines,
                error=f"{type(exc).__name__}: {exc}",
                error_type=type(exc).__name__,
            )

        steps: list[TraceStep] = []
        stdout_buf = io.StringIO()
        last_stdout_len = 0

        # Per-frame tracking of the line that is currently executing
        pending_line: dict[int, int] = {}
        primary_array_name: str | None = None
        prev_array_name: str | None = None
        prev_array: list[Any] | None = None
        prev_scalars: dict[str, Any] = {}
        prev_pointers: dict[str, int] = {}
        truncated = False
        error_msg: str | None = None
        error_line: int | None = None
        error_type: str | None = None

        def record_step(frame: Any, line_no: int, event: str, return_val: Any = None) -> None:
            nonlocal primary_array_name, prev_array_name, prev_array
            nonlocal prev_scalars, prev_pointers, last_stdout_len, truncated

            if len(steps) >= max_steps:
                truncated = True
                raise StepLimitExceeded()

            code_line = code_lines[line_no - 1] if 1 <= line_no <= len(code_lines) else ""
            raw_locals = dict(frame.f_locals)
            raw_globals = dict(frame.f_globals)

            arr_name, arr_obj = _pick_primary_array(raw_locals, raw_globals, primary_array_name)
            if arr_name is not None and primary_array_name is None:
                primary_array_name = arr_name

            curr_arr: list[Any] = to_json_safe(arr_obj) if arr_obj is not None else []
            same_array = arr_name is not None and arr_name == prev_array_name

            changed_idx, added_idx, removed_idx, swapped_idx = _compute_array_diff(
                prev_array, curr_arr, same_array
            )

            curr_scalars = _extract_scalars(raw_locals)
            changed_vars: dict[str, VarChange] = {}
            for name, val in curr_scalars.items():
                if name not in prev_scalars:
                    changed_vars[name] = VarChange(old=None, new=val)
                elif prev_scalars[name] != val:
                    changed_vars[name] = VarChange(old=prev_scalars[name], new=val)

            subscript_vars = subscript_vars_map.get(line_no, set())
            pointers, trackers = _detect_pointers_and_trackers(
                curr_scalars,
                len(curr_arr),
                subscript_vars,
                prev_pointers,
                arr_name,
            )
            pointer_names = {p.name for p in pointers}
            active_range = _detect_active_range(pointers, len(curr_arr))

            # Capture any new stdout produced by this line
            full_stdout = stdout_buf.getvalue()
            new_stdout = full_stdout[last_stdout_len:]
            last_stdout_len = len(full_stdout)

            safe_ret = to_json_safe(return_val) if event == "return" else None
            # Don't spam "Returned None" for <module>
            if event == "return" and frame.f_code.co_name == "<module>":
                safe_ret = None

            explanation = _build_explanation(
                arr_name=arr_name,
                prev_arr=prev_array,
                curr_arr=curr_arr,
                same_array=same_array,
                changed_indices=changed_idx,
                added_indices=added_idx,
                removed_indices=removed_idx,
                swapped_indices=swapped_idx,
                changed_vars=changed_vars,
                pointer_names=pointer_names,
                code_line=code_line,
                event=event,
                return_value=safe_ret,
                func_def_name=func_defs_map.get(line_no),
            )

            # Skip empty no-op module return step if nothing changed and nothing printed
            if (
                event == "return"
                and frame.f_code.co_name == "<module>"
                and not changed_idx
                and not added_idx
                and not removed_idx
                and not swapped_idx
                and not changed_vars
                and not new_stdout
                and len(steps) > 0
            ):
                return

            steps.append(
                TraceStep(
                    step=len(steps) + 1,
                    line=line_no,
                    code_line=code_line,
                    array_name=arr_name,
                    array=curr_arr,
                    prev_array_len=len(prev_array) if prev_array is not None and same_array else None,
                    changed_indices=changed_idx,
                    added_indices=added_idx,
                    removed_indices=removed_idx,
                    swapped_indices=swapped_idx,
                    pointers=pointers,
                    active_range=active_range,
                    locals=curr_scalars,
                    trackers=trackers,
                    changed_vars=changed_vars,
                    explanation=explanation,
                    event=event,
                    return_value=safe_ret,
                    stdout=new_stdout,
                )
            )

            prev_array_name = arr_name
            prev_array = list(curr_arr) if arr_obj is not None else None
            prev_scalars = dict(curr_scalars)
            prev_pointers = {p.name: p.index for p in pointers}

        def tracer_fn(frame: Any, event: str, arg: Any) -> Any:
            if frame.f_code.co_filename != VIRTUAL_FILENAME:
                return None

            fid = id(frame)

            if event == "call":
                return tracer_fn

            if event == "line":
                prev_ln = pending_line.get(fid)
                if prev_ln is not None:
                    record_step(frame, prev_ln, "line")
                pending_line[fid] = frame.f_lineno
                return tracer_fn

            if event == "return":
                prev_ln = pending_line.pop(fid, None)
                if prev_ln is not None:
                    record_step(frame, prev_ln, "return", arg)
                return None

            return tracer_fn

        namespace: dict[str, Any] = {"__name__": "__main__"}
        old_trace = sys.gettrace()
        try:
            with contextlib.redirect_stdout(stdout_buf):
                sys.settrace(tracer_fn)
                exec(compiled, namespace, namespace)
        except StepLimitExceeded:
            truncated = True
        except Exception as exc:
            error_type = type(exc).__name__
            error_msg = f"{error_type}: {exc}"
            tb = traceback.extract_tb(exc.__traceback__)
            for frame_summary in reversed(tb):
                if frame_summary.filename == VIRTUAL_FILENAME:
                    error_line = frame_summary.lineno
                    break
        finally:
            sys.settrace(old_trace)

        if error_msg:
            return TraceResponse(
                ok=False,
                visualizer=self.visualizer_name,
                array_name=primary_array_name,
                code_lines=code_lines,
                steps=steps,
                total_steps=len(steps),
                truncated=truncated,
                stdout=stdout_buf.getvalue(),
                error=error_msg,
                error_line=error_line,
                error_type=error_type,
            )

        return TraceResponse(
            ok=True,
            visualizer=self.visualizer_name,
            array_name=primary_array_name,
            code_lines=code_lines,
            steps=steps,
            total_steps=len(steps),
            truncated=truncated,
            stdout=stdout_buf.getvalue(),
        )
