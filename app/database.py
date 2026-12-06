"""
SQLite persistence layer for MedAuth FDE Agent.

Implements:
- Parameterized SQL queries (prevents SQL injection).
- Role-aware data access (separating receptionist intake/benefit lookups
  from restricted clinician notes).
- POPIA-aligned audit logging for every tool invocation and access attempt.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator

DEFAULT_DB_PATH = os.getenv("MEDAUTH_DB_PATH", "medauth.db")


@contextmanager
def get_connection(db_path: str = DEFAULT_DB_PATH) -> Generator[sqlite3.Connection, None, None]:
    """Yield a SQLite connection with row factory and foreign keys enabled."""
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str = DEFAULT_DB_PATH, seed: bool = True) -> None:
    """Create database tables and optionally populate synthetic seed records."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS patients (
                patient_id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                intake_status TEXT NOT NULL CHECK (intake_status IN ('verified', 'pending_id', 'incomplete')),
                chronic_medication TEXT,
                clinical_notes TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS medical_aid_benefits (
                member_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                scheme_name TEXT NOT NULL,
                plan_option TEXT NOT NULL,
                coverage_status TEXT NOT NULL CHECK (coverage_status IN ('active', 'suspended', 'exhausted')),
                available_funds_zar REAL NOT NULL,
                pre_auth_required INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (patient_id) REFERENCES patients(patient_id)
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                actor_role TEXT NOT NULL,
                action TEXT NOT NULL,
                target_id TEXT,
                status TEXT NOT NULL,
                details TEXT
            );
            """
        )

        if seed:
            _seed_data(conn)


def _seed_data(conn: sqlite3.Connection) -> None:
    """Insert deterministic synthetic records if the database is empty."""
    existing = conn.execute("SELECT COUNT(*) FROM patients;").fetchone()[0]
    if existing > 0:
        return

    now = datetime.now(timezone.utc).isoformat()

    patients = [
        (
            "PAT-001",
            "Thabo Mokoena",
            "verified",
            "Metformin 500mg (Refill due 2026-12-15)",
            "Type 2 diabetes follow-up; HbA1c stable at 6.8%. Continue current regimen.",
            now,
        ),
        (
            "PAT-002",
            "Lerato Ndlovu",
            "pending_id",
            "None",
            "Initial intake assessment for acute workplace burnout; scheduled for follow-up.",
            now,
        ),
        (
            "PAT-003",
            "Pieter van der Merwe",
            "verified",
            "Atorvastatin 20mg (Active)",
            "Hyperlipidemia management; blood pressure within target range.",
            now,
        ),
        (
            "PAT-004",
            "Zanele Khumalo",
            "incomplete",
            "Salbutamol Inhaler (PRN)",
            "Mild intermittent asthma; awaiting signed POPIA consent form before consult.",
            now,
        ),
    ]

    benefits = [
        ("GEMS-1042", "PAT-001", "GEMS", "Emerald", "active", 14500.00, 0),
        ("DISC-8821", "PAT-002", "Discovery Health", "Classic Saver", "active", 6200.50, 1),
        ("BON-3309", "PAT-003", "Bonitas", "BonFit Select", "exhausted", 0.00, 1),
        ("GEMS-5510", "PAT-004", "GEMS", "Beryl", "suspended", 0.00, 1),
    ]

    conn.executemany(
        """
        INSERT INTO patients (
            patient_id, full_name, intake_status, chronic_medication, clinical_notes, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?);
        """,
        patients,
    )

    conn.executemany(
        """
        INSERT INTO medical_aid_benefits (
            member_id, patient_id, scheme_name, plan_option,
            coverage_status, available_funds_zar, pre_auth_required
        ) VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        benefits,
    )


def query_medical_aid_benefit(
    member_id: str,
    scheme_name: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    """Fetch medical aid coverage details by member ID (and optional scheme name)."""
    normalized_member = member_id.strip().upper()
    with get_connection(db_path) as conn:
        if scheme_name:
            row = conn.execute(
                """
                SELECT m.member_id, m.patient_id, p.full_name, m.scheme_name,
                       m.plan_option, m.coverage_status, m.available_funds_zar,
                       m.pre_auth_required
                FROM medical_aid_benefits m
                JOIN patients p ON m.patient_id = p.patient_id
                WHERE UPPER(m.member_id) = ? AND LOWER(m.scheme_name) = LOWER(?);
                """,
                (normalized_member, scheme_name.strip()),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT m.member_id, m.patient_id, p.full_name, m.scheme_name,
                       m.plan_option, m.coverage_status, m.available_funds_zar,
                       m.pre_auth_required
                FROM medical_aid_benefits m
                JOIN patients p ON m.patient_id = p.patient_id
                WHERE UPPER(m.member_id) = ?;
                """,
                (normalized_member,),
            ).fetchone()

    if not row:
        return None

    result = dict(row)
    result["pre_auth_required"] = bool(result["pre_auth_required"])
    return result


def query_patient_intake(
    patient_id: str,
    include_clinical_notes: bool = False,
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    """
    Fetch patient intake status.
    Excludes `clinical_notes` unless explicitly authorized by the caller.
    """
    normalized_id = patient_id.strip().upper()
    columns = (
        "patient_id, full_name, intake_status, chronic_medication, clinical_notes, updated_at"
        if include_clinical_notes
        else "patient_id, full_name, intake_status, chronic_medication, updated_at"
    )

    with get_connection(db_path) as conn:
        row = conn.execute(
            f"SELECT {columns} FROM patients WHERE UPPER(patient_id) = ?;",
            (normalized_id,),
        ).fetchone()

    return dict(row) if row else None


def insert_audit_log(
    actor_role: str,
    action: str,
    status: str,
    target_id: str | None = None,
    details: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> int:
    """Record an immutable POPIA audit event and return the new log ID."""
    timestamp = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO audit_logs (timestamp, actor_role, action, target_id, status, details)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (timestamp, actor_role, action, target_id, status, details),
        )
        return int(cursor.lastrowid)


if __name__ == "__main__":
    init_db()
    print("Database initialized and seeded:", query_medical_aid_benefit("GEMS-1042"))