"""Single-array Python execution tracer powered by sys.settrace."""

from __future__ import annotations

import ast
import contextlib
import io
import operator
import sys
import traceback
from typing import Any, Literal

from backend.models import (
    ActiveRange,
    ComparisonInfo,
    PointerHistoryEntry,
    PointerInfo,
    StructuredExplanation,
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

BOUND_POINTER_NAMES: set[str] = {
    "low",
    "high",
    "lo",
    "hi",
    "start",
    "end",
}

BOUND_SCALAR_NAMES: set[str] = {
    "n",
    "m",
    "length",
    "size",
    "limit",
    "bound",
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

IGNORED_NAMES: set[str] = {
    "__name__",
    "__doc__",
    "__package__",
    "__loader__",
    "__spec__",
    "__builtins__",
}

_COMPARE_OPS: dict[type[ast.cmpop], tuple[str, Any]] = {
    ast.Eq: ("==", operator.eq),
    ast.NotEq: ("!=", operator.ne),
    ast.Lt: ("<", operator.lt),
    ast.LtE: ("<=", operator.le),
    ast.Gt: (">", operator.gt),
    ast.GtE: (">=", operator.ge),
    ast.In: ("in", lambda a, b: a in b),
    ast.NotIn: ("not in", lambda a, b: a not in b),
    ast.Is: ("is", operator.is_),
    ast.IsNot: ("is not", operator.is_not),
}

_BIN_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

_SAFE_FUNCS: dict[str, Any] = {
    "len": len,
    "abs": abs,
    "min": min,
    "max": max,
}

VarRole = Literal["pointer", "bound", "tracker", "constant"]


def _extract_ast_metadata(
    tree: ast.AST,
) -> tuple[
    dict[int, set[str]],
    dict[int, str],
    dict[int, list[ast.Compare]],
    set[str],
    set[str],
    dict[int, list[ast.Subscript]],
]:
    """Extract per-line subscript vars, func defs, comparisons, constants, and subscripts."""
    subscript_vars: dict[int, set[str]] = {}
    func_defs: dict[int, str] = {}
    comparisons_by_line: dict[int, list[ast.Compare]] = {}
    subscripts_by_line: dict[int, list[ast.Subscript]] = {}
    assign_counts: dict[str, int] = {}
    aug_assigned: set[str] = set()
    loop_targets: set[str] = set()
    all_pointer_hints: set[str] = set(COMMON_POINTER_NAMES)

    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript):
            line = getattr(node, "lineno", None)
            if line is not None:
                names = subscript_vars.setdefault(line, set())
                subscripts_by_line.setdefault(line, []).append(node)
                for sub in ast.walk(node.slice):
                    if isinstance(sub, ast.Name):
                        names.add(sub.id)
                        all_pointer_hints.add(sub.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func_defs[node.lineno] = node.name
        elif isinstance(node, ast.Compare):
            line = getattr(node, "lineno", None)
            if line is not None:
                comparisons_by_line.setdefault(line, []).append(node)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assign_counts[target.id] = assign_counts.get(target.id, 0) + 1
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.value is not None:
                assign_counts[node.target.id] = assign_counts.get(node.target.id, 0) + 1
        elif isinstance(node, ast.AugAssign):
            if isinstance(node.target, ast.Name):
                aug_assigned.add(node.target.id)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            for target in ast.walk(node.target):
                if isinstance(target, ast.Name):
                    loop_targets.add(target.id)

    constant_candidates: set[str] = {
        name
        for name, count in assign_counts.items()
        if count == 1 and name not in aug_assigned and name not in loop_targets
    }

    return (
        subscript_vars,
        func_defs,
        comparisons_by_line,
        constant_candidates,
        all_pointer_hints,
        subscripts_by_line,
    )


def _node_has_interesting_ref(
    node: ast.AST,
    arr_name: str | None,
    pointer_hints: set[str],
    scalar_names: set[str],
) -> bool:
    """Return True if a comparison references an array subscript, pointer, or scalar tracker."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Subscript):
            return True
        if isinstance(sub, ast.Name):
            if sub.id in pointer_hints or sub.id == arr_name or sub.id in scalar_names:
                return True
    return False


def _safe_eval_expr(
    node: ast.AST,
    env: dict[str, Any],
    arr_name: str | None,
    touched_indices: list[int],
    arr_len: int,
) -> Any:
    """Safely evaluate a read-only Python AST expression against current locals."""
    if isinstance(node, ast.Constant):
        return node.value

    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise KeyError(node.id)

    if isinstance(node, ast.UnaryOp):
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError("Unsupported unary op")
        return op_fn(_safe_eval_expr(node.operand, env, arr_name, touched_indices, arr_len))

    if isinstance(node, ast.BinOp):
        op_fn = _BIN_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError("Unsupported binary op")
        left = _safe_eval_expr(node.left, env, arr_name, touched_indices, arr_len)
        right = _safe_eval_expr(node.right, env, arr_name, touched_indices, arr_len)
        return op_fn(left, right)

    if isinstance(node, ast.Subscript):
        if isinstance(node.slice, ast.Slice):
            raise ValueError("Slice subscript skipped")
        container = _safe_eval_expr(node.value, env, arr_name, touched_indices, arr_len)
        index = _safe_eval_expr(node.slice, env, arr_name, touched_indices, arr_len)
        if not isinstance(container, (list, tuple, str)):
            raise ValueError("Unsupported container")
        if is_plain_int(index):
            if (
                arr_name is not None
                and isinstance(node.value, ast.Name)
                and node.value.id == arr_name
            ):
                resolved = index if index >= 0 else arr_len + index
                if 0 <= resolved < arr_len and resolved not in touched_indices:
                    touched_indices.append(resolved)
        return container[index]

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            for v in node.values:
                result = _safe_eval_expr(v, env, arr_name, touched_indices, arr_len)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for v in node.values:
                result = _safe_eval_expr(v, env, arr_name, touched_indices, arr_len)
                if result:
                    return result
            return result

    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS and not node.keywords:
            args = [
                _safe_eval_expr(arg, env, arr_name, touched_indices, arr_len)
                for arg in node.args
            ]
            return _SAFE_FUNCS[node.func.id](*args)
        raise ValueError("Unsafe call skipped")

    raise ValueError(f"Unsupported node: {type(node).__name__}")


def _extract_comparisons_on_line(
    compare_nodes: list[ast.Compare],
    raw_locals: dict[str, Any],
    raw_globals: dict[str, Any],
    arr_name: str | None,
    arr_len: int,
    pointer_hints: set[str],
    scalar_names: set[str],
) -> tuple[list[ComparisonInfo], list[int]]:
    """Evaluate read-only comparison expressions on the current line."""
    if not compare_nodes:
        return [], []

    env = {**raw_globals, **raw_locals}
    infos: list[ComparisonInfo] = []
    all_indices: list[int] = []

    for node in compare_nodes:
        if not _node_has_interesting_ref(node, arr_name, pointer_hints, scalar_names):
            continue

        expr_text = ast.unparse(node) if hasattr(ast, "unparse") else ""
        op_symbol = _COMPARE_OPS.get(type(node.ops[0]), ("?", None))[0] if node.ops else ""
        left_expr = ast.unparse(node.left) if hasattr(ast, "unparse") else ""
        right_expr = (
            ast.unparse(node.comparators[0])
            if node.comparators and hasattr(ast, "unparse")
            else ""
        )

        touched: list[int] = []
        left_val: Any = None
        right_val: Any = None
        result: bool | None = None

        try:
            curr_left = _safe_eval_expr(node.left, env, arr_name, touched, arr_len)
            left_val = to_json_safe(curr_left)
            overall = True
            for idx, (op_node, comp_node) in enumerate(zip(node.ops, node.comparators)):
                op_entry = _COMPARE_OPS.get(type(op_node))
                if op_entry is None:
                    overall = None  # type: ignore[assignment]
                    break
                _, op_fn = op_entry
                curr_right = _safe_eval_expr(comp_node, env, arr_name, touched, arr_len)
                if idx == 0:
                    right_val = to_json_safe(curr_right)
                if not op_fn(curr_left, curr_right):
                    overall = False
                curr_left = curr_right
            result = bool(overall) if overall is not None else None
        except Exception:
            result = None

        for i in touched:
            if i not in all_indices:
                all_indices.append(i)

        infos.append(
            ComparisonInfo(
                expression=expr_text,
                operator=op_symbol,
                left_expr=left_expr,
                right_expr=right_expr,
                left_value=left_val,
                right_value=right_val,
                indices=touched,
                result=result,
            )
        )

    return infos, all_indices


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
            if name == "k" and not is_subscript and arr_len > 0 and val > 0:
                trackers[name] = val
        else:
            if name != arr_name:
                trackers[name] = val

    pointers.sort(key=lambda p: (p.index, p.name))
    return pointers, trackers


def _classify_var_roles(
    scalars: dict[str, Any],
    pointer_names: set[str],
    constant_candidates: set[str],
) -> dict[str, VarRole]:
    """Assign each visible scalar variable a study role tag."""
    roles: dict[str, VarRole] = {}
    for name in scalars:
        lower = name.lower()
        if name in pointer_names:
            if name == "k" and name not in BOUND_POINTER_NAMES and name in constant_candidates:
                roles[name] = "constant"
            elif name in BOUND_POINTER_NAMES:
                roles[name] = "bound"
            else:
                roles[name] = "pointer"
        elif lower in BOUND_SCALAR_NAMES:
            roles[name] = "bound"
        elif (
            name in constant_candidates
            and not lower.startswith(("curr", "max", "min", "ans", "res", "best", "count", "total", "win"))
        ):
            roles[name] = "constant"
        else:
            roles[name] = "tracker"
    return roles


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


def _detect_pattern_invariant(
    code_line: str,
    comparisons: list[ComparisonInfo],
    swapped_indices: list[int],
    changed_vars: dict[str, VarChange],
    pointer_names: set[str],
    active_range: ActiveRange | None,
) -> str | None:
    """Infer a concise 1-line algorithmic invariant/intuition when detectable."""
    stripped = code_line.strip()
    lower_line = stripped.lower()

    # Binary search patterns
    if "mid" in pointer_names and ("low" in pointer_names or "lo" in pointer_names):
        if "// 2" in stripped or ">> 1" in stripped:
            return "Binary search invariant: pick the midpoint to halve the remaining search space."
        if comparisons:
            c = comparisons[0]
            if "mid" in c.left_expr and c.result is not None:
                if c.operator == "==" and c.result:
                    return "Target found at mid — binary search can terminate immediately."
                if c.operator == "<":
                    return (
                        "Left half (<= mid) is too small, so discard it and search right."
                        if c.result
                        else "Midpoint is not smaller than target; keep searching left or equal."
                    )
                if c.operator == ">":
                    return (
                        "Right half (>= mid) is too large, so discard it and search left."
                        if c.result
                        else "Midpoint is not larger than target; keep searching right or equal."
                    )
        if "low" in changed_vars and "mid" in lower_line:
            return "Eliminated the left half because all elements at or before mid are too small."
        if "high" in changed_vars and "mid" in lower_line:
            return "Eliminated the right half because all elements at or after mid are too large."

    # Two pointers swap / converge
    if swapped_indices and active_range is not None:
        return (
            f"Two pointers invariant: outer elements outside {active_range.start}..{active_range.end} "
            f"are already in their final positions."
        )
    if (
        ("left" in changed_vars or "right" in changed_vars)
        and active_range is not None
        and "window" not in lower_line
    ):
        return f"Shrinking the active two-pointer range toward the middle ({active_range.start}..{active_range.end})."

    # Sliding window patterns
    if "window" in lower_line or ("left" in pointer_names and "right" in pointer_names and "k" in lower_line):
        if "+=" in stripped and "-" in stripped:
            return "Sliding window invariant: add the entering element and drop the leaving one to keep size constant."
        if "max_sum" in lower_line and comparisons:
            return (
                "Current window beats the best sum seen so far — record the new maximum."
                if comparisons[0].result
                else "Keep the previous best window sum since this window is not larger."
            )

    # Kadane's algorithm patterns
    if "curr_sum" in lower_line and "max(" in lower_line:
        return "Kadane choice: either extend the previous subarray or restart fresh at the current element."
    if "curr_sum" in lower_line and "max_sum" in lower_line and comparisons:
        return (
            "Best subarray ending here beats the global maximum — update max_sum."
            if comparisons[0].result
            else "Current subarray sum does not beat max_sum; keep the global best."
        )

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
    comparisons: list[ComparisonInfo],
    changed_vars: dict[str, VarChange],
    pointer_names: set[str],
    active_range: ActiveRange | None,
    code_line: str,
    event: str,
    return_value: Any,
    func_def_name: str | None,
) -> tuple[str, StructuredExplanation, str, str]:
    """Generate a concise plain-English summary plus structured explanation metadata."""
    action_parts: list[str] = []
    why_parts: list[str] = []
    intent = "step"
    timeline_event = "step"
    stripped = code_line.strip()

    if arr_name and prev_arr is None and len(curr_arr) > 0:
        action_parts.append(f"Initialized {arr_name} (length {len(curr_arr)})")
        why_parts.append(f"{arr_name} = {curr_arr}")
        intent = "init"
        timeline_event = "write"

    if arr_name and swapped_indices and prev_arr is not None:
        i, j = swapped_indices
        action_parts.append(f"Swapped {arr_name}[{i}] and {arr_name}[{j}]")
        why_parts.append(
            f"{_format_val(prev_arr[i])} ↔ {_format_val(prev_arr[j])}"
        )
        intent = "swap"
        timeline_event = "swap"

    if arr_name and changed_indices and prev_arr is not None and same_array:
        for i in changed_indices[:3]:
            action_parts.append(f"Wrote {arr_name}[{i}] = {_format_val(curr_arr[i])}")
            why_parts.append(
                f"{arr_name}[{i}] changed {_format_val(prev_arr[i])} → {_format_val(curr_arr[i])}"
            )
        if len(changed_indices) > 3:
            action_parts.append(f"Updated {len(changed_indices) - 3} more index(es)")
        intent = "write"
        timeline_event = "write"

    if arr_name and added_indices:
        if len(added_indices) == 1:
            idx = added_indices[0]
            action_parts.append(f"Appended {_format_val(curr_arr[idx])} at {arr_name}[{idx}]")
        else:
            action_parts.append(f"Extended {arr_name} by {len(added_indices)} element(s)")
        intent = "write"
        timeline_event = "write"

    if arr_name and removed_indices and prev_arr is not None:
        if len(removed_indices) == 1:
            idx = removed_indices[0]
            action_parts.append(f"Removed {_format_val(prev_arr[idx])} from {arr_name}[{idx}]")
        else:
            action_parts.append(f"Shrank {arr_name} by {len(removed_indices)} element(s)")
        intent = "write"
        timeline_event = "write"

    ptr_changed = False
    for name, ch in changed_vars.items():
        if name in pointer_names:
            ptr_changed = True
            if ch.old is None:
                action_parts.append(f"{name} = {_format_val(ch.new)}")
            else:
                action_parts.append(f"Moved {name}: {_format_val(ch.old)} → {_format_val(ch.new)}")
        else:
            if ch.old is None:
                action_parts.append(f"Set {name} = {_format_val(ch.new)}")
            else:
                action_parts.append(f"Updated {name}: {_format_val(ch.old)} → {_format_val(ch.new)}")

    if comparisons:
        c = comparisons[0]
        res_txt = "True" if c.result is True else ("False" if c.result is False else "?")
        if c.left_value is not None and c.right_value is not None:
            why_parts.append(
                f"{c.expression} ⇒ {_format_val(c.left_value)} {c.operator} {_format_val(c.right_value)} is {res_txt}"
            )
        else:
            why_parts.append(f"{c.expression} is {res_txt}")

        if not action_parts:
            if stripped.startswith(("if ", "elif ")):
                branch_txt = "Branch taken" if c.result is True else ("Branch skipped" if c.result is False else "Checked branch")
                action_parts.append(f"{branch_txt}: {c.expression}")
                intent = "branch"
            elif stripped.startswith("while "):
                loop_txt = "Continue loop" if c.result is True else ("Exit loop" if c.result is False else "Check loop")
                action_parts.append(f"{loop_txt}: {c.expression}")
                intent = "loop"
            else:
                action_parts.append(f"Compared {c.expression}")
                intent = "compare"
            timeline_event = "compare"
        elif timeline_event == "step":
            timeline_event = "compare"
    elif ptr_changed and intent == "step":
        intent = "pointer"
        timeline_event = "pointer"
    elif changed_vars and intent == "step":
        intent = "write"
        timeline_event = "write"

    if event == "return" and return_value is not None:
        action_parts.append(f"Returned {_format_val(return_value)}")
        intent = "return"
        timeline_event = "return"

    if not action_parts:
        if func_def_name:
            action_parts.append(f"Defined function {func_def_name}")
            intent = "init"
        elif stripped.startswith("if "):
            action_parts.append(f"Checked condition: {stripped[3:].rstrip(':')}")
            intent = "branch"
            timeline_event = "compare"
        elif stripped.startswith("elif "):
            action_parts.append(f"Checked condition: {stripped[5:].rstrip(':')}")
            intent = "branch"
            timeline_event = "compare"
        elif stripped.startswith("while "):
            action_parts.append(f"Evaluated loop: {stripped[6:].rstrip(':')}")
            intent = "loop"
            timeline_event = "compare"
        elif stripped.startswith("for "):
            action_parts.append(f"Loop iteration: {stripped.rstrip(':')}")
            intent = "loop"
        elif stripped.startswith("print("):
            action_parts.append(f"Printed output: {stripped}")
            intent = "print"
        elif stripped.startswith("return"):
            action_parts.append("Finished execution" if stripped == "return" else f"Executed {stripped}")
            intent = "return"
            timeline_event = "return"
        elif stripped == "break":
            action_parts.append("Exited loop with break")
            intent = "branch"
        elif stripped == "continue":
            action_parts.append("Skipped to next loop iteration")
            intent = "loop"
        elif stripped:
            action_parts.append(f"Executed: {stripped}")
        else:
            action_parts.append("Stepped")

    if active_range is not None:
        why_parts.append(
            f"Active range {active_range.left_var}..{active_range.right_var} = {active_range.start}..{active_range.end}"
        )

    invariant = _detect_pattern_invariant(
        code_line=code_line,
        comparisons=comparisons,
        swapped_indices=swapped_indices,
        changed_vars=changed_vars,
        pointer_names=pointer_names,
        active_range=active_range,
    )

    action_text = " · ".join(action_parts)
    why_text = " · ".join(why_parts)
    plain = action_text if not why_text else f"{action_text} ({why_text})"

    detail = StructuredExplanation(
        action=action_text,
        why=why_text,
        invariant=invariant,
    )
    return plain, detail, intent, timeline_event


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

        (
            subscript_vars_map,
            func_defs_map,
            comparisons_map,
            constant_candidates,
            all_pointer_hints,
            _subscripts_map,
        ) = _extract_ast_metadata(tree)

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

        pending_line: dict[int, int] = {}
        primary_array_name: str | None = None
        prev_array_name: str | None = None
        prev_array: list[Any] | None = None
        prev_scalars: dict[str, Any] = {}
        prev_pointers: dict[str, int] = {}
        pointer_history_acc: dict[str, list[PointerHistoryEntry]] = {}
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
            var_roles = _classify_var_roles(curr_scalars, pointer_names, constant_candidates)
            active_range = _detect_active_range(pointers, len(curr_arr))

            # Evaluate safe read-only comparisons on the executed line
            compare_nodes = comparisons_map.get(line_no, [])
            comparisons, compared_idx = _extract_comparisons_on_line(
                compare_nodes=compare_nodes,
                raw_locals=raw_locals,
                raw_globals=raw_globals,
                arr_name=arr_name,
                arr_len=len(curr_arr),
                pointer_hints=all_pointer_hints | pointer_names,
                scalar_names=set(curr_scalars.keys()),
            )

            # Capture any new stdout produced by this line
            full_stdout = stdout_buf.getvalue()
            new_stdout = full_stdout[last_stdout_len:]
            last_stdout_len = len(full_stdout)

            safe_ret = to_json_safe(return_val) if event == "return" else None
            if event == "return" and frame.f_code.co_name == "<module>":
                safe_ret = None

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
                and not comparisons
                and len(steps) > 0
            ):
                return

            step_num = len(steps) + 1

            # Update pointer movement history
            for p in pointers:
                hist = pointer_history_acc.setdefault(p.name, [])
                oob = arr_obj is not None and not (0 <= p.index < len(curr_arr))
                if not hist or hist[-1].index != p.index or hist[-1].out_of_bounds != oob:
                    hist.append(
                        PointerHistoryEntry(
                            step=step_num,
                            line=line_no,
                            index=p.index,
                            moved_from=hist[-1].index if hist and hist[-1].index != p.index else None,
                            out_of_bounds=oob,
                        )
                    )

            pointer_history_snapshot = {
                name: [entry.model_copy() for entry in entries]
                for name, entries in pointer_history_acc.items()
            }

            explanation, explanation_detail, intent, timeline_event = _build_explanation(
                arr_name=arr_name,
                prev_arr=prev_array,
                curr_arr=curr_arr,
                same_array=same_array,
                changed_indices=changed_idx,
                added_indices=added_idx,
                removed_indices=removed_idx,
                swapped_indices=swapped_idx,
                comparisons=comparisons,
                changed_vars=changed_vars,
                pointer_names=pointer_names,
                active_range=active_range,
                code_line=code_line,
                event=event,
                return_value=safe_ret,
                func_def_name=func_defs_map.get(line_no),
            )

            steps.append(
                TraceStep(
                    step=step_num,
                    line=line_no,
                    code_line=code_line,
                    array_name=arr_name,
                    array=curr_arr,
                    prev_array_len=len(prev_array) if prev_array is not None and same_array else None,
                    changed_indices=changed_idx,
                    added_indices=added_idx,
                    removed_indices=removed_idx,
                    swapped_indices=swapped_idx,
                    compared_indices=compared_idx,
                    comparisons=comparisons,
                    pointers=pointers,
                    pointer_history=pointer_history_snapshot,
                    active_range=active_range,
                    locals=curr_scalars,
                    trackers=trackers,
                    var_roles=var_roles,
                    changed_vars=changed_vars,
                    explanation=explanation,
                    explanation_detail=explanation_detail,
                    intent=intent,
                    timeline_event=timeline_event,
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
            if steps and (error_line is None or steps[-1].line == error_line):
                steps[-1].timeline_event = "error"
                steps[-1].intent = "error"
            elif error_line is not None:
                code_line = code_lines[error_line - 1] if 1 <= error_line <= len(code_lines) else ""
                err_step = TraceStep(
                    step=len(steps) + 1,
                    line=error_line,
                    code_line=code_line,
                    array_name=primary_array_name,
                    array=list(prev_array) if prev_array is not None else [],
                    locals=dict(prev_scalars),
                    pointer_history={
                        name: [entry.model_copy() for entry in entries]
                        for name, entries in pointer_history_acc.items()
                    },
                    explanation=f"Error on line {error_line}: {error_msg}",
                    explanation_detail=StructuredExplanation(
                        action=f"Raised {error_type}",
                        why=error_msg,
                        invariant="Check loop bounds and index expressions to prevent out-of-bounds access."
                        if error_type == "IndexError"
                        else None,
                    ),
                    intent="error",
                    timeline_event="error",
                    event="exception",
                )
                steps.append(err_step)

            return TraceResponse(
                ok=False,
                visualizer=self.visualizer_name,
                array_name=primary_array_name,
                code_lines=code_lines,
                steps=steps,
                pointer_history=pointer_history_acc,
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
            pointer_history=pointer_history_acc,
            total_steps=len(steps),
            truncated=truncated,
            stdout=stdout_buf.getvalue(),
        )
