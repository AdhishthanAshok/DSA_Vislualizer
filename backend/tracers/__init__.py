"""Visualizer tracer registry and base interfaces."""

from .base import BaseTracer
from .array_tracer import ArrayTracer

__all__ = ["BaseTracer", "ArrayTracer"]
