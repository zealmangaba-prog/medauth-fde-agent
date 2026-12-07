"""
Dual-mode observability for MedAuth FDE Agent:
1. Structured JSON telemetry emitted to stdout for cloud log drains (Render/Cloud Run).
2. Optional Langfuse distributed tracing when LANGFUSE_PUBLIC_KEY & LANGFUSE_SECRET_KEY are set.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Generator

logger = logging.getLogger("medauth.telemetry")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def _init_langfuse():
    if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
        try:
            from langfuse import Langfuse  # type: ignore
            return Langfuse()
        except Exception:
            return None
    return None


_LANGFUSE = _init_langfuse()


@dataclass
class RequestTelemetry:
    trace_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    actor_role: str = "unknown"
    provider: str = "unknown"
    guardrail_triggered: str | None = None
    tools_called: list[str] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
    status: str = "ok"
    _start: float = field(default_factory=time.perf_counter)
    _lf_trace: Any = None

    def __post_init__(self) -> None:
        if _LANGFUSE is not None:
            self._lf_trace = _LANGFUSE.trace(
                id=self.trace_id,
                name="medauth-agent-query",
                metadata={"actor_role": self.actor_role, "provider": self.provider},
            )

    @contextmanager
    def span(self, name: str, metadata: dict[str, Any] | None = None) -> Generator[None, None, None]:
        t0 = time.perf_counter()
        lf_span = None
        if self._lf_trace is not None:
            lf_span = self._lf_trace.span(name=name, metadata=metadata or {})
        try:
            yield
        finally:
            elapsed = round((time.perf_counter() - t0) * 1000, 2)
            self.timings_ms[name] = elapsed
            if lf_span is not None:
                lf_span.end(metadata={"duration_ms": elapsed})

    def flush(self) -> dict[str, Any]:
        total_ms = round((time.perf_counter() - self._start) * 1000, 2)
        payload = {
            "event": "medauth_request_telemetry",
            "trace_id": self.trace_id,
            "actor_role": self.actor_role,
            "provider": self.provider,
            "status": self.status,
            "guardrail_triggered": self.guardrail_triggered,
            "tools_called": self.tools_called,
            "citation_count": len(self.citations),
            "citations": self.citations,
            "total_latency_ms": total_ms,
            "span_latency_ms": self.timings_ms,
        }
        logger.info(json.dumps(payload))
        if _LANGFUSE is not None:
            try:
                _LANGFUSE.flush()
            except Exception:
                pass
        return payload
