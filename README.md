# MedAuth FDE Agent

![CI Status](https://github.com/zealmangaba-prog/medauth-fde-agent/actions/workflows/ci.yml/badge.svg)

A containerized, role-aware **Forward-Deployed AI Agent** built with **FastAPI**, **SQLite**, **Python Tool Calling** (Gemini 3.8 Flash & local Ollama/Llama 3.2), and an automated **`pytest` evaluation suite**.

## Key Engineering Features

* **Defense-in-Depth RBAC:** Role resolution at the FastAPI layer (`X-API-Key`) injected server-side into tool execution (`app/tools.py`) and parameterized SQL queries (`app/database.py`).
* **Deterministic Safety & POPIA Guardrails (`app/guardrails.py`):** Blocks prompt-injection/table-dump attempts, triggers crisis escalation (`0800 567 567` / `10177`), and masks 13-digit South African IDs (`[REDACTED_SA_ID]`).
* **Immutable Audit Trail:** Logs all lookups, RBAC denials, guardrail blocks, and escalations to `audit_logs`.
* **Automated Eval Suite:** 13 `pytest` unit, RBAC, and adversarial evaluation tests running in GitHub Actions CI.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install eval_type_backport
uvicorn app.main:app --reload
pytest -v
```
