"""
Page-aware PDF ingestion and SQLite FTS5 BM25 retrieval for South African
medical scheme benefit guides with strict page-level source citations.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from pypdf import PdfReader


def init_rag_tables(db_path: str) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scheme_guide_chunks (
                chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
                scheme_name TEXT NOT NULL,
                source_file TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                content TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS scheme_guide_fts USING fts5(
                scheme_name,
                source_file,
                content,
                content='scheme_guide_chunks',
                content_rowid='chunk_id'
            );
            """
        )


def ingest_benefit_guide_pdf(
    pdf_path: str | Path,
    scheme_name: str,
    db_path: str,
    chunk_size: int = 900,
    overlap: int = 150,
) -> int:
    """Extract text page-by-page from a scheme benefit guide PDF and index with page citations."""
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"Benefit guide PDF not found: {path}")

    init_rag_tables(db_path)
    reader = PdfReader(str(path))
    inserted = 0

    with sqlite3.connect(db_path) as conn:
        conn.execute("DELETE FROM scheme_guide_chunks WHERE source_file = ?;", (path.name,))
        conn.execute("INSERT INTO scheme_guide_fts(scheme_guide_fts) VALUES('rebuild');")

        for page_idx, page in enumerate(reader.pages, start=1):
            try:
                extracted = page.extract_text() or ""
            except RecursionError:
                # Fallback for PDFs with deeply nested XObject/form streams
                raw_bytes = page.get_contents().get_data() if page.get_contents() else b""
                extracted = " ".join(re.findall(rb"\(([^()]{2,})\)", raw_bytes)).decode("latin-1", errors="ignore")
            except Exception:
                extracted = ""
            raw_text = re.sub(r"\s+", " ", extracted).strip()
            if not raw_text:
                continue

            start = 0
            while start < len(raw_text):
                snippet = raw_text[start : start + chunk_size].strip()
                if snippet:
                    cur = conn.execute(
                        """
                        INSERT INTO scheme_guide_chunks (scheme_name, source_file, page_number, content)
                        VALUES (?, ?, ?, ?);
                        """,
                        (scheme_name, path.name, page_idx, snippet),
                    )
                    conn.execute(
                        """
                        INSERT INTO scheme_guide_fts (rowid, scheme_name, source_file, content)
                        VALUES (?, ?, ?, ?);
                        """,
                        (cur.lastrowid, scheme_name, path.name, snippet),
                    )
                    inserted += 1
                start += max(1, chunk_size - overlap)

    return inserted


def search_scheme_guide(
    query: str,
    db_path: str,
    scheme_name: str | None = None,
    top_k: int = 4,
) -> dict[str, Any]:
    """Retrieve top-k BM25-ranked passages with mandatory page citations."""
    init_rag_tables(db_path)
    with sqlite3.connect(db_path) as _conn:
        _count = _conn.execute("SELECT COUNT(*) FROM scheme_guide_chunks;").fetchone()[0]
    if _count == 0:
        _guides_dir = Path(__file__).resolve().parent.parent / "data" / "guides"
        if _guides_dir.exists():
            for _pdf in sorted(_guides_dir.glob("*.pdf")):
                _scheme = "Discovery Health" if "discovery" in _pdf.name.lower() else "GEMS"
                ingest_benefit_guide_pdf(_pdf, scheme_name=_scheme, db_path=db_path)
    tokens = re.findall(r"[A-Za-z0-9\-]+", query)
    if not tokens:
        return {"status": "insufficient_evidence", "citations": [], "passages": []}

    fts_query = " OR ".join(f'"{t}"' for t in tokens[:10])
    sql = """
        SELECT c.scheme_name, c.source_file, c.page_number, c.content, bm25(scheme_guide_fts) AS rank
        FROM scheme_guide_fts
        JOIN scheme_guide_chunks c ON c.chunk_id = scheme_guide_fts.rowid
        WHERE scheme_guide_fts MATCH ?
    """
    params: list[Any] = [fts_query]
    if scheme_name:
        sql += " AND LOWER(c.scheme_name) LIKE ?"
        params.append(f"%{scheme_name.lower()}%")
    sql += " ORDER BY rank LIMIT ?;"
    params.append(top_k)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, params).fetchall()

    if not rows:
        return {
            "status": "insufficient_evidence",
            "message": "No matching benefit rules found in indexed scheme guides.",
            "citations": [],
            "passages": [],
        }

    passages = []
    citations = []
    for r in rows:
        cite = f"{r['scheme_name']} ({r['source_file']}, p. {r['page_number']})"
        citations.append(cite)
        passages.append({"citation": cite, "excerpt": r["content"]})

    return {
        "status": "ok",
        "citations": list(dict.fromkeys(citations)),
        "passages": passages,
    }
