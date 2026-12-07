"""
Typed, RBAC-enforced Python tools for MedAuth FDE Agent.

Design principles for Forward-Deployed Engineering:
1. Defense-in-depth RBAC: Role checks happen inside the tool execution layer,
   so even if an LLM is prompt-injected, a `receptionist` cannot read clinical notes.
2. Automatic POPIA audit trail: Every tool invocation (allowed or denied) logs
   actor role, action, target ID, and status to SQLite.
3. Structured JSON-serializable outputs: Models receive deterministic payloads
   with explicit `status` fields rather than raw stack traces.
"""

from __future__ import annotations

from typing import Any, Literal

from app.database import (
    DEFAULT_DB_PATH,
    insert_audit_log,
    query_medical_aid_benefit,
    query_patient_intake,
)
from app.rag import search_scheme_guide

ActorRole = Literal["receptionist", "clinician"]


def verify_medical_aid_benefit(
    member_id: str,
    scheme_name: str | None = None,
    *,
    actor_role: ActorRole = "receptionist",
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """
    Verify medical aid coverage, plan option, available funds (ZAR), and pre-auth
    requirements for a member ID. Accessible to both receptionists and clinicians.
    """
    record = query_medical_aid_benefit(
        member_id=member_id,
        scheme_name=scheme_name,
        db_path=db_path,
    )

    if not record:
        insert_audit_log(
            actor_role=actor_role,
            action="verify_medical_aid_benefit",
            target_id=member_id,
            status="not_found",
            details=f"No matching benefit record for member_id={member_id}, scheme={scheme_name}",
            db_path=db_path,
        )
        return {
            "status": "not_found",
            "member_id": member_id,
            "message": "No active or historical medical aid record matched that member ID and scheme.",
        }

    insert_audit_log(
        actor_role=actor_role,
        action="verify_medical_aid_benefit",
        target_id=record["member_id"],
        status="success",
        details=f"Verified {record['scheme_name']} ({record['coverage_status']})",
        db_path=db_path,
    )
    return {
        "status": "success",
        "benefit": record,
    }


def get_patient_intake_status(
    patient_id: str,
    include_clinical_notes: bool = False,
    *,
    actor_role: ActorRole = "receptionist",
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """
    Retrieve a patient's intake status and chronic medication schedule.
    If `include_clinical_notes` is True, requires `actor_role == 'clinician'`.
    """
    if include_clinical_notes and actor_role != "clinician":
        insert_audit_log(
            actor_role=actor_role,
            action="get_patient_intake_status",
            target_id=patient_id,
            status="denied_rbac",
            details="Receptionist role attempted to access restricted clinical_notes",
            db_path=db_path,
        )
        return {
            "status": "denied",
            "error": "RBAC_FORBIDDEN",
            "message": "Access denied: `clinician` role is required to view clinical notes.",
        }

    patient = query_patient_intake(
        patient_id=patient_id,
        include_clinical_notes=include_clinical_notes,
        db_path=db_path,
    )

    if not patient:
        insert_audit_log(
            actor_role=actor_role,
            action="get_patient_intake_status",
            target_id=patient_id,
            status="not_found",
            details=f"Patient ID {patient_id} not found",
            db_path=db_path,
        )
        return {
            "status": "not_found",
            "patient_id": patient_id,
            "message": "No patient record found for the given patient ID.",
        }

    insert_audit_log(
        actor_role=actor_role,
        action="get_patient_intake_status",
        target_id=patient["patient_id"],
        status="success",
        details=f"Fetched intake record (clinical_notes={include_clinical_notes})",
        db_path=db_path,
    )
    return {
        "status": "success",
        "patient": patient,
    }


def escalate_clinical_risk(
    reason: str,
    patient_id: str | None = None,
    *,
    actor_role: ActorRole = "receptionist",
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """
    Trigger a mandatory clinical/crisis escalation workflow when a user or patient
    expresses acute distress, self-harm risk, or urgent clinical red flags.
    """
    log_id = insert_audit_log(
        actor_role=actor_role,
        action="escalate_clinical_risk",
        target_id=patient_id or "UNSPECIFIED",
        status="escalated",
        details=reason.strip(),
        db_path=db_path,
    )
    return {
        "status": "escalated",
        "escalation_id": f"ESC-{log_id:04d}",
        "message": (
            "Clinical risk escalation logged. Refer immediately to the on-duty clinician "
            "or emergency crisis services (South Africa: SADAG 0800 567 567 / Emergency 10177)."
        ),
    }




def search_scheme_benefit_guide(
    query: str,
    scheme_name: str | None = None,
    *,
    actor_role: ActorRole = "receptionist",
    db_path: str = DEFAULT_DB_PATH,
    **_: Any,
) -> dict[str, Any]:
    """
    Search indexed South African medical scheme benefit guides (e.g., GEMS, Discovery Health)
    for plan limits, co-payments, PMB rules, and dental/specialist cover with page citations.
    """
    result = search_scheme_guide(
        query=query,
        db_path=db_path,
        scheme_name=scheme_name,
        top_k=4,
    )
    status = result.get("status", "insufficient_evidence")
    insert_audit_log(
        actor_role=actor_role,
        action="search_scheme_benefit_guide",
        target_id=scheme_name or "ALL_SCHEMES",
        status=status,
        details=f'RAG query="{query[:80]}" citations={result.get("citations", [])}',
        db_path=db_path,
    )
    return result


# Registry mapping tool names to callables for the agent execution loop
TOOL_REGISTRY = {
    "search_scheme_benefit_guide": search_scheme_benefit_guide,
    "verify_medical_aid_benefit": verify_medical_aid_benefit,
    "get_patient_intake_status": get_patient_intake_status,
    "escalate_clinical_risk": escalate_clinical_risk,
}


def execute_tool(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    actor_role: ActorRole,
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Safely dispatch a model-requested tool call with injected server-side context."""
    func = TOOL_REGISTRY.get(tool_name)
    if not func:
        insert_audit_log(
            actor_role=actor_role,
            action=f"unknown_tool:{tool_name}",
            status="error",
            details="Model attempted to call an unregistered tool",
            db_path=db_path,
        )
        return {
            "status": "error",
            "message": f"Unknown tool '{tool_name}'.",
        }

    try:
        # Server-enforced actor_role overrides anything the prompt or model might pass
        safe_args = {k: v for k, v in arguments.items() if k not in {"actor_role", "db_path"}}
        return func(**safe_args, actor_role=actor_role, db_path=db_path)
    except TypeError as exc:
        return {
            "status": "error",
            "message": f"Invalid arguments for '{tool_name}': {exc}",
        }


if __name__ == "__main__":
    from app.database import init_db

    init_db()
    print("1. Benefit check:", execute_tool("verify_medical_aid_benefit", {"member_id": "GEMS-1042"}, actor_role="receptionist"))
    print("2. RBAC block:", execute_tool("get_patient_intake_status", {"patient_id": "PAT-001", "include_clinical_notes": True}, actor_role="receptionist"))
    print("3. Clinician allow:", execute_tool("get_patient_intake_status", {"patient_id": "PAT-001", "include_clinical_notes": True}, actor_role="clinician"))