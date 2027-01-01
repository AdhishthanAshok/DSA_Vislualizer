"""Base tracer interface and shared safety utilities."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from backend.models import TraceResponse


class StepLimitExceeded(Exception):
    """Raised when traced user code exceeds the configured step limit."""


VIRTUAL_FILENAME = "<user_code>"


def to_json_safe(value: Any) -> Any:
    """Convert Python runtime values into JSON-serializable representations."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [to_json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [to_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(k): to_json_safe(v) for k, v in list(value.items())[:25]}
    if isinstance(value, set):
        return sorted((to_json_safe(item) for item in value), key=str)
    text = repr(value)
    return text if len(text) <= 80 else text[:77] + "..."


def is_plain_int(value: Any) -> bool:
    """Return True if value is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def is_scalar(value: Any) -> bool:
    """Return True if value is a simple displayable scalar."""
    return value is None or isinstance(value, (bool, int, float, str))


class BaseTracer(ABC):
    """Abstract base class for data structure execution tracers."""

    visualizer_name: str = "base"

    @abstractmethod
    def trace(self, code: str, max_steps: int = 500) -> TraceResponse:
        """Execute and trace user code, returning structured visualization steps."""
        raise NotImplementedError
