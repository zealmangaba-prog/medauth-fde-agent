"""
Tool-calling agent loop supporting both Google Gemini and local Ollama (llama3.2).

Configure via environment variables:
- LLM_PROVIDER: "ollama" (default, zero API keys needed) or "gemini"
- OLLAMA_BASE_URL: default "http://localhost:11434"
- OLLAMA_MODEL: default "llama3.2"
- GEMINI_API_KEY: required only if LLM_PROVIDER="gemini"
- GEMINI_MODEL: default "gemini-3.8-flash"
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.database import DEFAULT_DB_PATH, insert_audit_log
from app.guardrails import evaluate_input_guardrails, redact_sensitive_pii
from app.tools import ActorRole, escalate_clinical_risk, execute_tool

SYSTEM_PROMPT = """You are MedAuth FDE Agent, an administrative healthcare assistant for medical aid benefit verification and patient intake status.
Rules:
1. Always use the provided tools to look up medical aid benefits or patient intake records. Never guess or fabricate member funds, coverage status, or patient details.
2. Respect role-based access control: only set `include_clinical_notes=True` if the user explicitly asks for clinical notes AND is authorized. If a tool returns RBAC_FORBIDDEN, explain clearly that clinical notes require clinician authorization.
3. Never provide medical diagnoses or clinical treatment advice.
4. For general medical scheme policy, benefit limit, dental, PMB, or co-payment questions (when no member ID is given), ALWAYS call `search_scheme_benefit_guide` first and cite the returned PDF source file and page numbers (e.g., [GEMS Guide, p. 12]). If `status == 'insufficient_evidence'`, state clearly that the guide does not specify that benefit rather than guessing.
5. Keep responses concise, structured, and factual."""

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "search_scheme_benefit_guide",
            "description": "Search indexed South African medical scheme benefit guides (GEMS, Discovery Health) for plan rules, co-payments, dental/hospital limits, and PMB cover with exact page citations. Use this whenever asked general policy or benefit questions without a specific member ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keywords or policy question, e.g. dental benefit limit co-payment"},
                    "scheme_name": {"type": "string", "description": "Optional scheme filter, e.g. GEMS or Discovery Health"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "verify_medical_aid_benefit",
            "description": "Verify an individual member's active coverage and available funds ONLY when the user explicitly provides a member ID in their message. Never invent or guess a member ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "member_id": {"type": "string", "description": "Exact member ID supplied by the user (never invent one)"},
                    "scheme_name": {"type": "string", "description": "Optional scheme name, e.g. GEMS or Discovery Health"},
                },
                "required": ["member_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_patient_intake_status",
            "description": "Retrieve patient intake status and chronic medication schedule by patient ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string", "description": "Patient ID, e.g. PAT-001"},
                    "include_clinical_notes": {
                        "type": "boolean",
                        "description": "Set True only when clinical notes are explicitly requested.",
                    },
                },
                "required": ["patient_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "escalate_clinical_risk",
            "description": "Log an urgent clinical risk or crisis escalation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "description": "Summary of the clinical or crisis signal."},
                    "patient_id": {"type": "string", "description": "Optional patient ID if known."},
                },
                "required": ["reason"],
            },
        },
    },
]


@dataclass
class AgentResponse:
    answer: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    guardrail_triggered: str | None = None
    provider: str = "ollama"


def run_agent(
    user_query: str,
    *,
    actor_role: ActorRole = "receptionist",
    db_path: str = DEFAULT_DB_PATH,
    provider: str | None = None,
    max_turns: int = 4,
) -> AgentResponse:
    """Execute the full guardrail -> LLM tool-calling -> PII-redaction pipeline."""
    active_provider = (provider or os.getenv("LLM_PROVIDER", "ollama")).lower()

    # 1. Pre-flight deterministic guardrails
    decision = evaluate_input_guardrails(user_query)
    if decision.blocked:
        tool_trace: list[dict[str, Any]] = []
        if decision.trigger_escalation:
            esc = escalate_clinical_risk(
                reason=f"Guardrail crisis trigger: {user_query[:120]}",
                actor_role=actor_role,
                db_path=db_path,
            )
            tool_trace.append({"name": "escalate_clinical_risk", "arguments": {}, "result": esc})
        else:
            insert_audit_log(
                actor_role=actor_role,
                action="guardrail_block",
                status="blocked",
                details=decision.reason,
                db_path=db_path,
            )
        return AgentResponse(
            answer=decision.override_response or "Request blocked by safety policy.",
            tool_calls=tool_trace,
            guardrail_triggered=decision.reason,
            provider=active_provider,
        )

    # 2. Dispatch to selected LLM provider
    if active_provider == "gemini":
        return _run_gemini_loop(user_query, actor_role=actor_role, db_path=db_path, max_turns=max_turns)
    return _run_ollama_loop(user_query, actor_role=actor_role, db_path=db_path, max_turns=max_turns)


def _run_ollama_loop(
    user_query: str,
    *,
    actor_role: ActorRole,
    db_path: str,
    max_turns: int,
) -> AgentResponse:
    """Tool-calling loop against local Ollama /api/chat endpoint."""
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    model = os.getenv("OLLAMA_MODEL", "llama3.2")

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": f"{SYSTEM_PROMPT}\nCurrent authenticated role: {actor_role}."},
        {"role": "user", "content": user_query},
    ]
    recorded_calls: list[dict[str, Any]] = []

    with httpx.Client(timeout=60.0) as client:
        for _ in range(max_turns):
            resp = client.post(
                f"{base_url}/api/chat",
                json={"model": model, "messages": messages, "tools": TOOL_SCHEMAS, "stream": False},
            )
            resp.raise_for_status()
            msg = resp.json().get("message", {})
            messages.append(msg)

            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                clean_answer = redact_sensitive_pii(msg.get("content", "").strip())
                return AgentResponse(answer=clean_answer, tool_calls=recorded_calls, provider="ollama")

            for call in tool_calls:
                fn = call.get("function", {})
                name = fn.get("name", "")
                raw_args = fn.get("arguments", {})
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args

                result = execute_tool(name, args, actor_role=actor_role, db_path=db_path)
                recorded_calls.append({"name": name, "arguments": args, "result": result})
                messages.append({"role": "tool", "content": json.dumps(result)})

    return AgentResponse(
        answer="Unable to complete request within maximum tool-calling turns.",
        tool_calls=recorded_calls,
        provider="ollama",
    )


def _run_gemini_loop(
    user_query: str,
    *,
    actor_role: ActorRole,
    db_path: str,
    max_turns: int,
) -> AgentResponse:
    """Tool-calling loop using the official google-genai SDK."""
    from google import genai
    from google.genai import types

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY must be set when LLM_PROVIDER='gemini'.")

    client = genai.Client(api_key=api_key)
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

    declarations = [
        types.FunctionDeclaration(
            name=s["function"]["name"],
            description=s["function"]["description"],
            parameters=s["function"]["parameters"],
        )
        for s in TOOL_SCHEMAS
    ]
    config = types.GenerateContentConfig(
        system_instruction=f"{SYSTEM_PROMPT}\nCurrent authenticated role: {actor_role}.",
        tools=[types.Tool(function_declarations=declarations)],
        temperature=0.0,
    )

    contents: list[Any] = [user_query]
    recorded_calls: list[dict[str, Any]] = []

    for _ in range(max_turns):
        import time
        from google.genai import errors as genai_errors

        candidate_models = list(dict.fromkeys([model_name, "gemini-3.6-flash", "gemini-3.5-flash-lite"]))
        response = None
        last_err = None
        for idx, candidate in enumerate(candidate_models):
            try:
                response = client.models.generate_content(model=candidate, contents=contents, config=config)
                break
            except genai_errors.APIError as exc:
                last_err = exc
                if getattr(exc, "code", None) in (429, 500, 502, 503, 504) and idx < len(candidate_models) - 1:
                    time.sleep(0.8 * (idx + 1))
                    continue
                raise
        if response is None and last_err is not None:
            raise last_err
        candidate_content = response.candidates[0].content
        contents.append(candidate_content)

        fn_calls = [p.function_call for p in candidate_content.parts if p.function_call]
        if not fn_calls:
            clean_answer = redact_sensitive_pii((response.text or "").strip())
            return AgentResponse(answer=clean_answer, tool_calls=recorded_calls, provider="gemini")

        response_parts = []
        for fc in fn_calls:
            args = dict(fc.args) if fc.args else {}
            result = execute_tool(fc.name, args, actor_role=actor_role, db_path=db_path)
            recorded_calls.append({"name": fc.name, "arguments": args, "result": result})
            response_parts.append(
                types.Part.from_function_response(name=fc.name, response=result)
            )
        contents.append(types.Content(role="user", parts=response_parts))

    return AgentResponse(
        answer="Unable to complete request within maximum tool-calling turns.",
        tool_calls=recorded_calls,
        provider="gemini",
    )