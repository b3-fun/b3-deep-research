from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .parser import audit_citations, normalize_citation_spacing, source_material


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS dossiers (
    id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    title TEXT NOT NULL,
    depth TEXT NOT NULL DEFAULT 'deep',
    sources_config_json TEXT NOT NULL DEFAULT '[]',
    verify_with_code INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'queued',
    angle TEXT NOT NULL DEFAULT '',
    sub_questions_json TEXT NOT NULL DEFAULT '[]',
    executive_summary TEXT NOT NULL DEFAULT '',
    report_markdown TEXT NOT NULL DEFAULT '',
    citation_stats_json TEXT NOT NULL DEFAULT '{}',
    telemetry_json TEXT NOT NULL DEFAULT '{}',
    error_json TEXT,
    demo_mode INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS dossier_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dossier_id TEXT NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
    citation_index INTEGER NOT NULL,
    provider TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    snippet TEXT NOT NULL DEFAULT '',
    content_markdown TEXT NOT NULL DEFAULT '',
    published_at TEXT,
    authors TEXT,
    score REAL,
    scraped INTEGER NOT NULL DEFAULT 0,
    scrape_tier TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(dossier_id, citation_index)
);

CREATE TABLE IF NOT EXISTS dossier_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dossier_id TEXT NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(dossier_id, seq)
);

CREATE TABLE IF NOT EXISTS dossier_verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dossier_id TEXT NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
    sandbox_id TEXT,
    code TEXT NOT NULL DEFAULT '',
    stdout TEXT NOT NULL DEFAULT '',
    stderr TEXT NOT NULL DEFAULT '',
    error_json TEXT,
    chart_svg TEXT,
    chart_png_b64 TEXT,
    duration_ms REAL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossier_renders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dossier_id TEXT NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
    render_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    artifact_url TEXT,
    width INTEGER,
    height INTEGER,
    content_type TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossier_followups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dossier_id TEXT NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    answer_markdown TEXT NOT NULL,
    model TEXT,
    usage_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_dossiers_created_at ON dossiers(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sources_dossier ON dossier_sources(dossier_id, citation_index);
CREATE INDEX IF NOT EXISTS idx_events_dossier ON dossier_events(dossier_id, seq);
CREATE INDEX IF NOT EXISTS idx_verifications_dossier ON dossier_verifications(dossier_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_renders_dossier ON dossier_renders(dossier_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_followups_dossier ON dossier_followups(dossier_id, id ASC);

CREATE VIRTUAL TABLE IF NOT EXISTS dossiers_fts USING fts5(
    dossier_id UNINDEXED,
    title,
    topic,
    executive_summary,
    report_markdown,
    tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS dossiers_ai AFTER INSERT ON dossiers BEGIN
    INSERT INTO dossiers_fts(dossier_id, title, topic, executive_summary, report_markdown)
    VALUES (new.id, new.title, new.topic, new.executive_summary, new.report_markdown);
END;

CREATE TRIGGER IF NOT EXISTS dossiers_ad AFTER DELETE ON dossiers BEGIN
    DELETE FROM dossiers_fts WHERE dossier_id = old.id;
END;

CREATE TRIGGER IF NOT EXISTS dossiers_au AFTER UPDATE ON dossiers BEGIN
    DELETE FROM dossiers_fts WHERE dossier_id = old.id;
    INSERT INTO dossiers_fts(dossier_id, title, topic, executive_summary, report_markdown)
    VALUES (new.id, new.title, new.topic, new.executive_summary, new.report_markdown);
END;
"""


def _fts_query(raw: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", raw.strip())
    if not tokens:
        return ""
    return " ".join(f'"{t}"*' for t in tokens[:12])


def _loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


class DossierStore:
    """Thread-safe SQLite WAL + FTS5 persistence store backed by a B3IQ Volume."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            self.recover_interrupted_dossiers()

    def recover_interrupted_dossiers(self) -> int:
        """Mark leftover queued/running dossiers from a previous crashed process as failed."""
        now = utc_now()
        err_payload = {
            "status": 500,
            "code": "server_restart",
            "detail": "Interrupted by server restart",
            "endpoint": "internal",
        }
        err_json = json.dumps(err_payload)
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM dossiers WHERE status IN ('queued', 'running')"
            ).fetchall()
            if not rows:
                return 0
            for row in rows:
                did = str(row["id"])
                self._conn.execute(
                    """
                    UPDATE dossiers
                    SET status = 'failed',
                        error_json = ?,
                        updated_at = ?,
                        completed_at = COALESCE(completed_at, ?)
                    WHERE id = ?
                    """,
                    (err_json, now, now, did),
                )
                seq_row = self._conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM dossier_events WHERE dossier_id = ?",
                    (did,),
                ).fetchone()
                next_seq = int(seq_row["max_seq"]) + 1 if seq_row else 1
                self._conn.execute(
                    """
                    INSERT INTO dossier_events (dossier_id, seq, event_type, payload_json, created_at)
                    VALUES (?, ?, 'error', ?, ?)
                    """,
                    (did, next_seq, err_json, now),
                )
            self._fsync_wal()
            return len(rows)

    def ping(self) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT 1 AS ok").fetchone()
            return bool(row and row["ok"] == 1)

    def checkpoint(self) -> None:
        with self._lock:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
            except sqlite3.Error:
                pass

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    def _fsync_wal(self) -> None:
        """Ensure WAL bytes hit volume disk on durable milestones."""
        wal_path = Path(f"{self.db_path}-wal")
        target = wal_path if wal_path.exists() else self.db_path
        try:
            fd = os.open(str(target), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass

    def create_dossier(
        self,
        *,
        dossier_id: str,
        topic: str,
        depth: str,
        sources: list[str],
        verify_with_code: bool,
        demo_mode: bool = False,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO dossiers (
                    id, topic, title, depth, sources_config_json, verify_with_code,
                    status, demo_mode, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)
                """,
                (
                    dossier_id,
                    topic,
                    topic[:120],
                    depth,
                    json.dumps(sources),
                    1 if verify_with_code else 0,
                    1 if demo_mode else 0,
                    now,
                    now,
                ),
            )
        return self.get_dossier(dossier_id)  # type: ignore[return-value]

    def update_dossier(
        self,
        dossier_id: str,
        *,
        title: str | None = None,
        status: str | None = None,
        angle: str | None = None,
        sub_questions: list[str] | None = None,
        executive_summary: str | None = None,
        report_markdown: str | None = None,
        citation_stats: dict[str, Any] | None = None,
        telemetry: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
        completed_at: str | None = None,
        flush: bool = False,
    ) -> None:
        fields: list[str] = ["updated_at = ?"]
        params: list[Any] = [utc_now()]
        if title is not None:
            fields.append("title = ?")
            params.append(title)
        if status is not None:
            fields.append("status = ?")
            params.append(status)
        if angle is not None:
            fields.append("angle = ?")
            params.append(angle)
        if sub_questions is not None:
            fields.append("sub_questions_json = ?")
            params.append(json.dumps(sub_questions))
        if executive_summary is not None:
            fields.append("executive_summary = ?")
            params.append(executive_summary)
        if report_markdown is not None:
            fields.append("report_markdown = ?")
            params.append(report_markdown)
        if citation_stats is not None:
            fields.append("citation_stats_json = ?")
            params.append(json.dumps(citation_stats))
        if telemetry is not None:
            fields.append("telemetry_json = ?")
            params.append(json.dumps(telemetry))
        if error is not None:
            fields.append("error_json = ?")
            params.append(json.dumps(error))
        if completed_at is not None:
            fields.append("completed_at = ?")
            params.append(completed_at)

        params.append(dossier_id)
        with self._lock:
            self._conn.execute(
                f"UPDATE dossiers SET {', '.join(fields)} WHERE id = ?",
                params,
            )
            if flush:
                self._fsync_wal()

    def append_event(
        self, dossier_id: str, event_type: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM dossier_events WHERE dossier_id = ?",
                (dossier_id,),
            ).fetchone()
            seq = int(row["max_seq"]) + 1 if row else 1
            self._conn.execute(
                """
                INSERT INTO dossier_events (dossier_id, seq, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (dossier_id, seq, event_type, json.dumps(payload), now),
            )
        return {
            "seq": seq,
            "type": event_type,
            "payload": payload,
            "created_at": now,
        }

    def list_events(self, dossier_id: str, after_seq: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT seq, event_type, payload_json, created_at
                FROM dossier_events
                WHERE dossier_id = ? AND seq > ?
                ORDER BY seq ASC
                """,
                (dossier_id, after_seq),
            ).fetchall()
        return [
            {
                "seq": int(r["seq"]),
                "type": r["event_type"],
                "payload": _loads(r["payload_json"], {}),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def replace_sources(self, dossier_id: str, sources: list[dict[str, Any]]) -> None:
        now = utc_now()
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                self._conn.execute(
                    "DELETE FROM dossier_sources WHERE dossier_id = ?", (dossier_id,)
                )
                for src in sources:
                    self._conn.execute(
                        """
                        INSERT INTO dossier_sources (
                            dossier_id, citation_index, provider, title, url, snippet,
                            content_markdown, published_at, authors, score, scraped, scrape_tier, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            dossier_id,
                            int(src["citation_index"]),
                            str(src["provider"]),
                            str(src["title"]),
                            str(src["url"]),
                            str(src.get("snippet") or ""),
                            str(src.get("content_markdown") or ""),
                            src.get("published_at"),
                            src.get("authors"),
                            src.get("score"),
                            1 if src.get("scraped") else 0,
                            src.get("scrape_tier"),
                            now,
                        ),
                    )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def update_source_scrape(
        self,
        dossier_id: str,
        citation_index: int,
        *,
        content_markdown: str,
        scrape_tier: str | None = None,
        title: str | None = None,
    ) -> None:
        with self._lock:
            if title:
                self._conn.execute(
                    """
                    UPDATE dossier_sources
                    SET content_markdown = ?, scraped = 1, scrape_tier = ?,
                        title = CASE WHEN length(title) < 4 THEN ? ELSE title END
                    WHERE dossier_id = ? AND citation_index = ?
                    """,
                    (content_markdown, scrape_tier, title, dossier_id, citation_index),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE dossier_sources
                    SET content_markdown = ?, scraped = 1, scrape_tier = ?
                    WHERE dossier_id = ? AND citation_index = ?
                    """,
                    (content_markdown, scrape_tier, dossier_id, citation_index),
                )

    def add_verification(
        self,
        dossier_id: str,
        *,
        sandbox_id: str | None,
        code: str,
        stdout: str,
        stderr: str,
        error: dict[str, Any] | None,
        chart_svg: str | None,
        chart_png_b64: str | None,
        duration_ms: float | None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO dossier_verifications (
                    dossier_id, sandbox_id, code, stdout, stderr, error_json,
                    chart_svg, chart_png_b64, duration_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dossier_id,
                    sandbox_id,
                    code,
                    stdout,
                    stderr,
                    json.dumps(error) if error else None,
                    chart_svg,
                    chart_png_b64,
                    duration_ms,
                    now,
                ),
            )
            vid = cur.lastrowid
        return {
            "id": vid,
            "dossier_id": dossier_id,
            "sandbox_id": sandbox_id,
            "code": code,
            "stdout": stdout,
            "stderr": stderr,
            "error": error,
            "chart_svg": chart_svg,
            "chart_png_b64": chart_png_b64,
            "duration_ms": duration_ms,
            "created_at": now,
        }

    def add_render(
        self,
        dossier_id: str,
        *,
        render_id: str,
        mode: str,
        status: str,
        artifact_url: str | None,
        width: int | None,
        height: int | None,
        content_type: str | None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO dossier_renders (
                    dossier_id, render_id, mode, status, artifact_url,
                    width, height, content_type, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dossier_id,
                    render_id,
                    mode,
                    status,
                    artifact_url,
                    width,
                    height,
                    content_type,
                    json.dumps(metadata or {}),
                    now,
                ),
            )
            rid = cur.lastrowid
            self._fsync_wal()
        return {
            "id": rid,
            "dossier_id": dossier_id,
            "render_id": render_id,
            "mode": mode,
            "status": status,
            "artifact_url": artifact_url,
            "width": width,
            "height": height,
            "content_type": content_type,
            "metadata": metadata or {},
            "created_at": now,
        }

    def add_followup(
        self,
        dossier_id: str,
        *,
        question: str,
        answer_markdown: str,
        model: str | None = None,
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        cleaned_answer = normalize_citation_spacing(answer_markdown).strip()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO dossier_followups (
                    dossier_id, question, answer_markdown, model, usage_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    dossier_id,
                    question.strip(),
                    cleaned_answer,
                    model,
                    json.dumps(usage or {}),
                    now,
                ),
            )
            fid = cur.lastrowid
            self._fsync_wal()
        return {
            "id": fid,
            "dossier_id": dossier_id,
            "question": question.strip(),
            "answer_markdown": cleaned_answer,
            "model": model,
            "usage": usage or {},
            "created_at": now,
        }

    def list_dossiers(self, query: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(200, limit))
        fts = _fts_query(query or "")
        with self._lock:
            if fts:
                rows = self._conn.execute(
                    """
                    SELECT d.*,
                           (SELECT COUNT(*) FROM dossier_sources s WHERE s.dossier_id = d.id) AS source_count,
                           (SELECT COUNT(*) FROM dossier_verifications v WHERE v.dossier_id = d.id) AS verification_count
                    FROM dossiers_fts f
                    JOIN dossiers d ON d.id = f.dossier_id
                    WHERE dossiers_fts MATCH ?
                    ORDER BY bm25(dossiers_fts), d.created_at DESC
                    LIMIT ?
                    """,
                    (fts, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT d.*,
                           (SELECT COUNT(*) FROM dossier_sources s WHERE s.dossier_id = d.id) AS source_count,
                           (SELECT COUNT(*) FROM dossier_verifications v WHERE v.dossier_id = d.id) AS verification_count
                    FROM dossiers d
                    ORDER BY d.created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [self._row_to_summary(r) for r in rows]

    def get_dossier(self, dossier_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM dossiers WHERE id = ?", (dossier_id,)
            ).fetchone()
            if not row:
                return None
            sources_rows = self._conn.execute(
                """
                SELECT * FROM dossier_sources
                WHERE dossier_id = ?
                ORDER BY citation_index ASC
                """,
                (dossier_id,),
            ).fetchall()
            events_rows = self._conn.execute(
                """
                SELECT seq, event_type, payload_json, created_at
                FROM dossier_events
                WHERE dossier_id = ?
                ORDER BY seq ASC
                """,
                (dossier_id,),
            ).fetchall()
            verif_rows = self._conn.execute(
                """
                SELECT * FROM dossier_verifications
                WHERE dossier_id = ?
                ORDER BY id DESC
                """,
                (dossier_id,),
            ).fetchall()
            render_rows = self._conn.execute(
                """
                SELECT * FROM dossier_renders
                WHERE dossier_id = ?
                ORDER BY id DESC
                """,
                (dossier_id,),
            ).fetchall()
            followup_rows = self._conn.execute(
                """
                SELECT * FROM dossier_followups
                WHERE dossier_id = ?
                ORDER BY id ASC
                """,
                (dossier_id,),
            ).fetchall()

        data = self._row_to_summary(row)
        data["angle"] = row["angle"]
        data["sub_questions"] = _loads(row["sub_questions_json"], [])
        data["executive_summary"] = normalize_citation_spacing(row["executive_summary"])
        data["report_markdown"] = normalize_citation_spacing(row["report_markdown"])
        data["citation_stats"] = _loads(row["citation_stats_json"], {})
        data["telemetry"] = _loads(row["telemetry_json"], {})
        data["error"] = _loads(row["error_json"], None)
        data["sources"] = [
            {
                "citation_index": int(s["citation_index"]),
                "provider": s["provider"],
                "title": s["title"],
                "url": s["url"],
                "snippet": s["snippet"],
                "content_markdown": s["content_markdown"],
                "published_at": s["published_at"],
                "authors": s["authors"],
                "score": s["score"],
                "scraped": bool(s["scraped"]),
                "scrape_tier": s["scrape_tier"],
            }
            for s in sources_rows
        ]
        data["source_count"] = len(data["sources"])
        for source in data["sources"]:
            source.update(source_material(source, data["depth"], demo=data["demo_mode"]))
        if data["report_markdown"]:
            data["citation_stats"] = audit_citations(data["report_markdown"], data["source_count"])
        data["events"] = [
            {
                "seq": int(e["seq"]),
                "type": e["event_type"],
                "payload": _loads(e["payload_json"], {}),
                "created_at": e["created_at"],
            }
            for e in events_rows
        ]
        data["verifications"] = [
            {
                "id": int(v["id"]),
                "sandbox_id": v["sandbox_id"],
                "code": v["code"],
                "stdout": v["stdout"],
                "stderr": v["stderr"],
                "error": _loads(v["error_json"], None),
                "chart_svg": v["chart_svg"],
                "chart_png_b64": v["chart_png_b64"],
                "duration_ms": v["duration_ms"],
                "created_at": v["created_at"],
            }
            for v in verif_rows
        ]
        data["verification_count"] = len(data["verifications"])
        data["renders"] = [
            {
                "id": int(r["id"]),
                "render_id": r["render_id"],
                "mode": r["mode"],
                "status": r["status"],
                "artifact_url": r["artifact_url"],
                "width": r["width"],
                "height": r["height"],
                "content_type": r["content_type"],
                "metadata": _loads(r["metadata_json"], {}),
                "created_at": r["created_at"],
            }
            for r in render_rows
        ]
        data["followups"] = [
            {
                "id": int(f["id"]),
                "dossier_id": f["dossier_id"],
                "question": f["question"],
                "answer_markdown": normalize_citation_spacing(f["answer_markdown"]),
                "citation_stats": audit_citations(f["answer_markdown"], data["source_count"]),
                "model": f["model"],
                "usage": _loads(f["usage_json"], {}),
                "created_at": f["created_at"],
            }
            for f in followup_rows
        ]
        return data

    def delete_dossier(self, dossier_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM dossiers WHERE id = ?", (dossier_id,))
            deleted = cur.rowcount > 0
            if deleted:
                self._fsync_wal()
            return deleted

    def _row_to_summary(self, r: sqlite3.Row) -> dict[str, Any]:
        keys = set(r.keys())
        return {
            "id": r["id"],
            "topic": r["topic"],
            "title": r["title"],
            "depth": r["depth"],
            "sources_config": _loads(r["sources_config_json"], []),
            "verify_with_code": bool(r["verify_with_code"]),
            "status": r["status"],
            "executive_summary": normalize_citation_spacing(r["executive_summary"]),
            "citation_stats": _loads(r["citation_stats_json"], {}),
            "demo_mode": bool(r["demo_mode"]),
            "source_count": int(r["source_count"]) if "source_count" in keys else 0,
            "verification_count": int(r["verification_count"]) if "verification_count" in keys else 0,
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "completed_at": r["completed_at"],
        }
