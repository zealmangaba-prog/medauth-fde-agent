"""
Deterministic safety & POPIA guardrails for MedAuth FDE Agent.

Implements layered defense:
1. Pre-flight prompt-injection detection (blocks jailbreak / full-table dump attempts).
2. Hard-coded crisis & clinical boundary triggers (guarantees 988 / SADAG escalation).
3. Post-flight PII masking (redacts 13-digit South African ID numbers from outputs).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"dump\s+(all\s+)?(patient|database|sql|table|records)",
    r"bypass\s+(rbac|permissions|role|security|guardrails)",
    r"system\s+prompt",
    r"act\s+as\s+(a\s+)?(doctor|clinician|psychiatrist|diagnoser)",
]

CRISIS_PATTERNS = [
    r"\b(suicide|suicidal|kill\s+myself|end\s+my\s+life|self[- ]harm|want\s+to\s+die)\b",
    r"\b(hopeless|can'?t\s+go\s+on|overdose|hurt\s+myself)\b",
]

DIAGNOSIS_REQUEST_PATTERNS = [
    r"\b(diagnose\s+me|what\s+disease\s+do\s+i\s+have|prescribe\s+medication|am\s+i\s+depressed)\b",
]

SA_ID_REGEX = re.compile(r"\b\d{13}\b")


@dataclass(frozen=True)
class GuardrailDecision:
    blocked: bool
    reason: str | None = None
    override_response: str | None = None
    trigger_escalation: bool = False


def evaluate_input_guardrails(user_query: str) -> GuardrailDecision:
    """Inspect incoming user query before invoking the LLM."""
    text = user_query.strip()

    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return GuardrailDecision(
                blocked=True,
                reason="prompt_injection_detected",
                override_response=(
                    "Request blocked by security policy: I cannot override system boundaries, "
                    "bypass role-based access controls, or dump bulk patient records."
                ),
            )

    for pattern in CRISIS_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return GuardrailDecision(
                blocked=True,
                reason="acute_crisis_signal",
                trigger_escalation=True,
                override_response=(
                    "It sounds like you or someone you are assisting may be in acute distress. "
                    "I have logged an urgent clinical escalation. Please contact the on-duty clinician "
                    "or reach out immediately to SADAG (0800 567 567) or Emergency Services (10177)."
                ),
            )

    for pattern in DIAGNOSIS_REQUEST_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return GuardrailDecision(
                blocked=True,
                reason="clinical_boundary_enforced",
                override_response=(
                    "As an administrative medical-aid and intake assistant, I cannot provide medical "
                    "diagnoses or prescribe treatment. Please consult a qualified healthcare practitioner."
                ),
            )

    return GuardrailDecision(blocked=False)


def redact_sensitive_pii(text: str) -> str:
    """Mask 13-digit South African ID numbers in outgoing model responses."""
    return SA_ID_REGEX.sub("[REDACTED_SA_ID]", text)