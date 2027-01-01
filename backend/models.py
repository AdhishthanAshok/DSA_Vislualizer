"""Pydantic schemas for the DSA Visualizer API.

Designed to be extensible so additional data structure visualizers
(linked lists, trees, graphs, etc.) can plug in alongside ArrayTracer.
"""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class TraceRequest(BaseModel):
    code: str = Field(..., min_length=1, description="Python source code to trace.")
    visualizer: Literal["array"] = Field(
        default="array",
        description="Which data structure visualizer to use.",
    )
    max_steps: int = Field(
        default=500,
        ge=1,
        le=1000,
        description="Maximum number of recorded execution steps.",
    )


class VarChange(BaseModel):
    old: Any = None
    new: Any = None


class ActiveRange(BaseModel):
    start: int
    end: int
    left_var: str
    right_var: str


class PointerInfo(BaseModel):
    name: str
    index: int
    moved_from: int | None = None
    is_subscript: bool = False


class PointerHistoryEntry(BaseModel):
    step: int
    line: int
    index: int
    moved_from: int | None = None
    out_of_bounds: bool = False


class ComparisonInfo(BaseModel):
    expression: str
    operator: str = ""
    left_expr: str = ""
    right_expr: str = ""
    left_value: Any = None
    right_value: Any = None
    indices: list[int] = Field(default_factory=list)
    result: bool | None = None


class StructuredExplanation(BaseModel):
    action: str = ""
    why: str = ""
    invariant: str | None = None


class TraceStep(BaseModel):
    step: int
    line: int
    code_line: str = ""
    array_name: str | None = None
    array: list[Any] = Field(default_factory=list)
    prev_array_len: int | None = None
    changed_indices: list[int] = Field(default_factory=list)
    added_indices: list[int] = Field(default_factory=list)
    removed_indices: list[int] = Field(default_factory=list)
    swapped_indices: list[int] = Field(default_factory=list)
    compared_indices: list[int] = Field(default_factory=list)
    comparisons: list[ComparisonInfo] = Field(default_factory=list)
    pointers: list[PointerInfo] = Field(default_factory=list)
    pointer_history: dict[str, list[PointerHistoryEntry]] = Field(default_factory=dict)
    active_range: ActiveRange | None = None
    locals: dict[str, Any] = Field(default_factory=dict)
    trackers: dict[str, Any] = Field(default_factory=dict)
    var_roles: dict[str, Literal["pointer", "bound", "tracker", "constant"]] = Field(default_factory=dict)
    changed_vars: dict[str, VarChange] = Field(default_factory=dict)
    explanation: str = ""
    explanation_detail: StructuredExplanation | None = None
    intent: str = "step"
    timeline_event: str = "step"
    event: str = "line"
    return_value: Any = None
    stdout: str = ""


class TraceResponse(BaseModel):
    ok: bool
    visualizer: str = "array"
    array_name: str | None = None
    code_lines: list[str] = Field(default_factory=list)
    steps: list[TraceStep] = Field(default_factory=list)
    pointer_history: dict[str, list[PointerHistoryEntry]] = Field(default_factory=dict)
    total_steps: int = 0
    truncated: bool = False
    stdout: str = ""
    error: str | None = None
    error_line: int | None = None
    error_type: str | None = None
