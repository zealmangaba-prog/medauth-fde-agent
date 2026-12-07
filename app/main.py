"""
FastAPI REST API entrypoint for MedAuth FDE Agent.

Exposes:
- GET  /health           : Liveness & active LLM provider check.
- POST /v1/agent/query   : Role-authenticated medical aid & intake agent endpoint.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.agent import run_agent
from app.database import DEFAULT_DB_PATH, init_db, insert_audit_log
from app.tools import ActorRole
from app.ui import CHAT_HTML

load_dotenv()


def _load_api_key_roles() -> dict[str, ActorRole]:
    """
    Map API keys to RBAC roles from environment variables.
    Falls back to local development keys so tests and local runs work out of the box.
    """
    receptionist_key = os.getenv("RECEPTIONIST_API_KEY", "test-rec-123")
    clinician_key = os.getenv("CLINICIAN_API_KEY", "test-clin-456")
    return {
        receptionist_key: "receptionist",
        clinician_key: "clinician",
    }


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize and seed SQLite tables on application startup."""
    init_db(DEFAULT_DB_PATH, seed=True)

    from pathlib import Path as _Path
    from app.rag import init_rag_tables as _init_rag, ingest_benefit_guide_pdf as _ingest_pdf
    _db = globals().get("DB_PATH") or globals().get("DEFAULT_DB_PATH", "medauth.db")
    _init_rag(_db)
    import sqlite3 as _sqlite3
    with _sqlite3.connect(_db) as _c:
        _existing = _c.execute("SELECT COUNT(*) FROM scheme_guide_chunks;").fetchone()[0]
    _guides = _Path("data/guides")
    if _existing == 0 and _guides.exists():
        for _pdf in sorted(_guides.glob("*.pdf")):
            _scheme = "Discovery Health" if "discovery" in _pdf.name.lower() else "GEMS"
            _ingest_pdf(_pdf, scheme_name=_scheme, db_path=_db)

    yield


app = FastAPI(
    title="MedAuth FDE Agent",
    description="Role-aware medical aid benefit verification and clinical intake AI agent.",
    version="1.0.0",
    lifespan=lifespan,
)


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000, description="Natural language user prompt.")
    provider: str | None = Field(
        default=None,
        description="Optional override: 'ollama' or 'gemini'. Defaults to LLM_PROVIDER env var.",
    )


class ToolCallTrace(BaseModel):
    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


class QueryResponse(BaseModel):
    role: ActorRole
    provider: str
    answer: str
    guardrail_triggered: str | None = None
    tool_calls: list[ToolCallTrace] = Field(default_factory=list)


def authenticate_role(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> ActorRole:
    """Validate X-API-Key header and resolve the caller's RBAC role."""
    key_map = _load_api_key_roles()
    if not x_api_key or x_api_key not in key_map:
        insert_audit_log(
            actor_role="anonymous",
            action="authenticate_role",
            status="unauthorized",
            details="Missing or invalid X-API-Key header",
            db_path=DEFAULT_DB_PATH,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )
    return key_map[x_api_key]


@app.get("/health")
def health_check() -> dict[str, str]:
    """Return service status and configured default LLM provider."""
    return {
        "status": "ok",
        "default_provider": os.getenv("LLM_PROVIDER", "ollama"),
    }


@app.post("/v1/agent/query", response_model=QueryResponse)
def query_agent(
    payload: QueryRequest,
    role: ActorRole = Depends(authenticate_role),
) -> QueryResponse:
    """Execute a role-authenticated query against the MedAuth tool-calling agent."""
    try:
        result = run_agent(
            user_query=payload.query,
            actor_role=role,
            db_path=DEFAULT_DB_PATH,
            provider=payload.provider,
        )
    except httpx.ConnectError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Local Ollama server is unreachable. Start Ollama (`ollama serve`) or set provider='gemini'.",
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return QueryResponse(
        role=role,
        provider=result.provider,
        answer=result.answer,
        guardrail_triggered=result.guardrail_triggered,
        tool_calls=[ToolCallTrace(**tc) for tc in result.tool_calls],
    )

class DemoChatRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000)
    role: ActorRole = Field(default="receptionist")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def chat_ui() -> HTMLResponse:
    """Serve the interactive clinical chat interface."""
    return HTMLResponse(content=CHAT_HTML)


@app.post("/v1/demo/chat", response_model=QueryResponse, include_in_schema=False)
def demo_chat(payload: DemoChatRequest) -> QueryResponse:
    """Public sandbox endpoint backing the web chat UI."""
    try:
        result = run_agent(
            user_query=payload.query,
            actor_role=payload.role,
            db_path=DEFAULT_DB_PATH,
            provider=None,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return QueryResponse(
        role=payload.role,
        provider=result.provider,
        answer=result.answer,
        guardrail_triggered=result.guardrail_triggered,
        tool_calls=[ToolCallTrace(**tc) for tc in result.tool_calls],
    )
