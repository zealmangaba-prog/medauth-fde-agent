# MedAuth FDE Agent

## Live Production Demo

[![Live Web Chat Demo](https://img.shields.io/badge/Live_Demo-Clinical_Web_Chat-0f766e?logo=fastapi)](https://medauth-fde-agent.onrender.com)
[![Swagger API Docs](https://img.shields.io/badge/API_Docs-Swagger_UI-blue?logo=swagger)](https://medauth-fde-agent.onrender.com/docs)
[![Docker](https://img.shields.io/badge/Docker-Pre--Indexed_SQLite_FTS5-2496ED?logo=docker&logoColor=white)](https://github.com/zealmangaba-prog/medauth-fde-agent)

* **Interactive Web Chat UI:** [https://medauth-fde-agent.onrender.com](https://medauth-fde-agent.onrender.com) *(One-click Receptionist vs. Clinician role switcher & audit traces)*
* **Developer API Docs:** [https://medauth-fde-agent.onrender.com/docs](https://medauth-fde-agent.onrender.com/docs) *(Note: Render free-tier instances spin down after inactivity; allow ~30–50s for initial cold-start wake-up).*
* **Key Capabilities Verified in Production:**
  * **Cited Medical Scheme RAG (`SQLite FTS5`):** Retrieves South African scheme rules (GEMS & Discovery Health 2026 benefit guides) with mandatory source-file and page-number citations.
  * **Defense-in-Depth RBAC & POPIA Guardrails:** Enforces `receptionist` vs. `clinician` role boundaries at the Python tool-execution layer, redacts PII, and logs immutable audit trails.
  * **Resilient Multi-Model Routing:** Supports Gemini (`gemini-3.8-flash` with automatic fallback) and local Ollama (`llama3.2`) tool-calling loops.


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
