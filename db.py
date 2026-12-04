from contextlib import contextmanager
import csv
import io
import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "assistant.db"
_INIT_LOCK = threading.Lock()
_INITIALIZED_DB_PATHS: set[Path] = set()

_MEMORY_STOPWORDS = {
    "the", "and", "for", "are", "but", "not", "you", "your", "all", "can",
    "had", "her", "was", "one", "our", "out", "has", "have", "what", "when",
    "where", "who", "why", "how", "with", "this", "that", "from", "they",
    "will", "would", "there", "their", "about", "which", "could", "did",
    "does", "please", "tell", "say", "pippo", "emo",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _connect(db_path: Path | str = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA temp_store = MEMORY")
        with conn:
            yield conn
    finally:
        conn.close()


def init_db(db_path: Path | str = DEFAULT_DB_PATH) -> Path:
    path = Path(db_path)
    resolved = path.resolve()
    if resolved in _INITIALIZED_DB_PATHS and path.is_file():
        return path
    with _INIT_LOCK:
        if resolved in _INITIALIZED_DB_PATHS and path.is_file():
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        with _connect(path) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    host_name TEXT NOT NULL,
                    arduino_port TEXT
                );

                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL,
                    created_at TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'voice',
                    user_text TEXT NOT NULL,
                    ai_reply TEXT NOT NULL,
                    stt_model TEXT,
                    llm_model TEXT,
                    latency_ms INTEGER,
                    starred INTEGER NOT NULL DEFAULT 0,
                    tags TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_turns_created_at ON turns(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_turns_starred ON turns(starred);
                CREATE INDEX IF NOT EXISTS idx_turns_session_id ON turns(session_id, id DESC);
                """
            )
        _INITIALIZED_DB_PATHS.add(resolved)
    return path


def create_session(
    host_name: str,
    arduino_port: str | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> int:
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO sessions (started_at, host_name, arduino_port) VALUES (?, ?, ?)",
            (_utc_now(), host_name, arduino_port),
        )
        assert cur.lastrowid is not None
        return int(cur.lastrowid)


def update_session_port(
    session_id: int,
    arduino_port: str,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE sessions SET arduino_port = ? WHERE id = ?",
            (arduino_port, session_id),
        )


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["starred"] = bool(data.get("starred", 0))
    return data


def save_turn(
    user_text: str,
    ai_reply: str,
    *,
    session_id: int | None = None,
    source: str = "voice",
    stt_model: str | None = None,
    llm_model: str | None = None,
    latency_ms: int | None = None,
    starred: bool = False,
    tags: str = "",
    note: str = "",
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    created_at = _utc_now()
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO turns (
                session_id, created_at, source, user_text, ai_reply,
                stt_model, llm_model, latency_ms, starred, tags, note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                created_at,
                source,
                user_text,
                ai_reply,
                stt_model,
                llm_model,
                latency_ms,
                1 if starred else 0,
                tags.strip(),
                note.strip(),
            ),
        )
        turn_id = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM turns WHERE id = ?", (turn_id,)).fetchone()
        assert row is not None
        return _row_to_dict(row)


def get_turn(
    turn_id: int, db_path: Path | str = DEFAULT_DB_PATH
) -> dict[str, Any] | None:
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM turns WHERE id = ?", (turn_id,)).fetchone()
        return _row_to_dict(row) if row is not None else None


def _build_where(
    query: str,
    starred_only: bool,
    source: str | None,
    session_id: int | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    q = query.strip()
    if q:
        like = f"%{q}%"
        clauses.append("(user_text LIKE ? OR ai_reply LIKE ? OR tags LIKE ? OR note LIKE ?)")
        params.extend([like, like, like, like])
    if starred_only:
        clauses.append("starred = 1")
    if source:
        clauses.append("source = ?")
        params.append(source)
    if session_id is not None:
        clauses.append("session_id = ?")
        params.append(int(session_id))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def list_sessions(
    limit: int = 30,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.started_at, s.host_name, s.arduino_port,
                   COUNT(t.id) AS turn_count,
                   MAX(t.created_at) AS last_turn_at,
                   (SELECT user_text FROM turns t2 WHERE t2.session_id = s.id ORDER BY t2.id ASC LIMIT 1) AS preview
            FROM sessions s
            INNER JOIN turns t ON t.session_id = s.id
            GROUP BY s.id
            ORDER BY s.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def list_turns(
    query: str = "",
    starred_only: bool = False,
    source: str | None = None,
    session_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    where, params = _build_where(query, starred_only, source, session_id=session_id)
    params.extend([limit, offset])
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM turns {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            params,
        ).fetchall()
        return [_row_to_dict(row) for row in rows]


def list_turns_with_total(
    query: str = "",
    starred_only: bool = False,
    source: str | None = None,
    session_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> tuple[list[dict[str, Any]], int]:
    init_db(db_path)
    where, params = _build_where(query, starred_only, source, session_id=session_id)
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM turns {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        cnt_row = conn.execute(f"SELECT COUNT(*) AS cnt FROM turns {where}", params).fetchone()
        total = int(cnt_row["cnt"]) if cnt_row is not None else 0
        return [_row_to_dict(row) for row in rows], total


def count_turns(
    query: str = "",
    starred_only: bool = False,
    source: str | None = None,
    session_id: int | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> int:
    init_db(db_path)
    where, params = _build_where(query, starred_only, source, session_id=session_id)
    with _connect(db_path) as conn:
        row = conn.execute(f"SELECT COUNT(*) AS cnt FROM turns {where}", params).fetchone()
        return int(row["cnt"]) if row is not None else 0


def update_turn(
    turn_id: int,
    *,
    starred: bool | None = None,
    tags: str | None = None,
    note: str | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    init_db(db_path)
    updates: list[str] = []
    params: list[Any] = []
    if starred is not None:
        updates.append("starred = ?")
        params.append(1 if starred else 0)
    if tags is not None:
        updates.append("tags = ?")
        params.append(tags.strip())
    if note is not None:
        updates.append("note = ?")
        params.append(note.strip())

    if not updates:
        return get_turn(turn_id, db_path=db_path)

    params.append(turn_id)
    with _connect(db_path) as conn:
        conn.execute(f"UPDATE turns SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM turns WHERE id = ?", (turn_id,)).fetchone()
        return _row_to_dict(row) if row is not None else None


def delete_turn(turn_id: int, db_path: Path | str = DEFAULT_DB_PATH) -> bool:
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM turns WHERE id = ?", (turn_id,))
        return cur.rowcount > 0


def export_turns(
    fmt: str = "json",
    query: str = "",
    starred_only: bool = False,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> str:
    rows = list_turns(query=query, starred_only=starred_only, limit=10000, offset=0, db_path=db_path)
    fmt_clean = fmt.strip().lower()
    if fmt_clean == "json":
        return json.dumps(rows, indent=2, ensure_ascii=False)
    if fmt_clean == "csv":
        buf = io.StringIO()
        fields = [
            "id",
            "session_id",
            "created_at",
            "source",
            "user_text",
            "ai_reply",
            "stt_model",
            "llm_model",
            "latency_ms",
            "starred",
            "tags",
            "note",
        ]
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fields})
        return buf.getvalue()
    raise ValueError(f"Unsupported export format: {fmt}")


def get_recent_turns(
    limit: int = 6, db_path: Path | str = DEFAULT_DB_PATH
) -> list[dict[str, Any]]:
    if limit <= 0:
        return []
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM turns ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [_row_to_dict(row) for row in reversed(rows)]


def search_relevant_turns(
    query: str,
    *,
    limit: int = 3,
    exclude_ids: set[int] | None = None,
    session_id: int | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    tokens = [
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", query.lower())
        if tok not in _MEMORY_STOPWORDS
    ]
    # Deduplicate preserving order, cap at 5 keywords
    keywords = list(dict.fromkeys(tokens))[:5]
    if not keywords or limit <= 0:
        return []

    init_db(db_path)
    or_clauses: list[str] = []
    params: list[Any] = []
    for kw in keywords:
        like = f"%{kw}%"
        or_clauses.append(
            "(LOWER(user_text) LIKE ? OR LOWER(ai_reply) LIKE ? OR LOWER(tags) LIKE ? OR LOWER(note) LIKE ?)"
        )
        params.extend([like, like, like, like])

    where_sql = f"({' OR '.join(or_clauses)})"
    if session_id is not None:
        where_sql = f"session_id = ? AND {where_sql}"
        params.insert(0, session_id)

    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM turns WHERE {where_sql} ORDER BY starred DESC, id DESC LIMIT 40",
            params,
        ).fetchall()

    excluded = exclude_ids or set()
    scored: list[tuple[int, int, int, dict[str, Any]]] = []
    for row in rows:
        item = _row_to_dict(row)
        if item["id"] in excluded:
            continue
        haystack = " ".join(
            [
                item["user_text"].lower(),
                item["ai_reply"].lower(),
                item.get("tags", "").lower(),
                item.get("note", "").lower(),
            ]
        )
        hits = sum(1 for kw in keywords if kw in haystack)
        if hits > 0:
            scored.append((hits, 1 if item["starred"] else 0, item["id"], item))

    scored.sort(key=lambda tup: (tup[0], tup[1], tup[2]), reverse=True)
    return [tup[3] for tup in scored[:limit]]


def get_setting(
    key: str,
    default: str | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> str | None:
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row is not None else default


def set_setting(
    key: str,
    value: str,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> str:
    init_db(db_path)
    clean_val = value.strip()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (key, clean_val, _utc_now()),
        )
    return clean_val


def get_all_settings(db_path: Path | str = DEFAULT_DB_PATH) -> dict[str, str]:
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {str(row["key"]): str(row["value"]) for row in rows}
