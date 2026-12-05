import json
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from metabot.filters import FileFilter, format_label
from metabot.documents import DocumentInfo
from metabot.metadata import FileCard, JpegInfo


PAGE_SIZE = 10


@dataclass
class HistoryItem:
    """id — номер файла в истории конкретного пользователя."""

    id: int
    name: str
    size_bytes: int
    uploaded_at: str


def init_db(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        # DDL и перенос старых записей должны завершиться одной транзакцией.
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                file_number INTEGER NOT NULL CHECK (file_number > 0),
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                uploaded_at TEXT NOT NULL,
                name TEXT NOT NULL,
                extension TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                format TEXT,
                width INTEGER, height INTEGER, camera_model TEXT, taken_at TEXT,
                title TEXT, author TEXT, created_at TEXT, modified_at TEXT,
                note TEXT,
                extra_json TEXT NOT NULL DEFAULT '{}',
                UNIQUE (user_id, chat_id, message_id)
            )
        """)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(files)")}
        if "file_number" not in columns:
            connection.execute("""
                ALTER TABLE files ADD COLUMN file_number INTEGER NOT NULL DEFAULT 1 CHECK (file_number > 0)
            """)
            connection.execute("""
                WITH numbered AS (
                    SELECT id, ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY id) AS number
                    FROM files
                )
                UPDATE files SET file_number = (
                    SELECT number FROM numbered WHERE numbered.id = files.id
                )
            """)
        if "extra_json" not in columns:
            connection.execute(
                "ALTER TABLE files ADD COLUMN extra_json TEXT NOT NULL DEFAULT '{}'"
            )
        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS files_owner_number ON files(user_id, file_number)
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS history_clear_requests (
                user_id INTEGER PRIMARY KEY, token TEXT NOT NULL, last_id INTEGER NOT NULL
            )
        """)


def prepare_history_clear(path: Path, user_id: int) -> tuple[str, int] | None:
    """Запомнить, какие записи уже существовали в момент выдачи кнопок."""
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        count, last_id = connection.execute(
            "SELECT COUNT(*), MAX(id) FROM files WHERE user_id = ?", (user_id,)
        ).fetchone()
        if not count:
            return None
        token = secrets.token_hex(12)
        connection.execute("""
            INSERT INTO history_clear_requests (user_id, token, last_id) VALUES (?, ?, ?)
            ON CONFLICT (user_id) DO UPDATE SET token = excluded.token, last_id = excluded.last_id
        """, (user_id, token, last_id))
        return token, count


def finish_history_clear(path: Path, user_id: int, token: str, *, delete: bool) -> int | None:
    """Вернуть число удалённых записей. None означает устаревший или чужой запрос."""
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        request = connection.execute(
            "SELECT last_id FROM history_clear_requests WHERE user_id = ? AND token = ?",
            (user_id, token),
        ).fetchone()
        if request is None:
            return None
        connection.execute("DELETE FROM history_clear_requests WHERE user_id = ?", (user_id,))
        if not delete:
            return 0
        result = connection.execute(
            "DELETE FROM files WHERE user_id = ? AND id <= ?", (user_id, request[0])
        )
        return result.rowcount


def save_card(path: Path, *, user_id: int, chat_id: int, message_id: int,
              uploaded_at: datetime, card: FileCard) -> int:
    """Сохранить карточку и вернуть личный номер файла."""
    jpeg, doc = card.jpeg, card.document
    width, height = jpeg.resolution if jpeg else (None, None)
    file_format = doc.format if doc else None
    if jpeg:
        file_format = "JPEG"
    fields = (
        user_id, chat_id, message_id, uploaded_at.astimezone(UTC).isoformat(),
        card.name, card.extension, card.size_bytes, file_format,
        width, height, jpeg.camera_model if jpeg else None, jpeg.taken_at if jpeg else None,
        doc.title if doc else None, doc.author if doc else None,
        doc.created_at if doc else None, doc.modified_at if doc else None, card.note, json.dumps(card.extra, ensure_ascii=False), user_id,
    )
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("""
            INSERT INTO files (
                user_id, chat_id, message_id, uploaded_at, name, extension, size_bytes,
                format, width, height, camera_model, taken_at, title, author,
                created_at, modified_at, note, extra_json, file_number
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                (SELECT COALESCE(MAX(file_number), 0) + 1 FROM files WHERE user_id = ?)
            )
            ON CONFLICT (user_id, chat_id, message_id) DO UPDATE SET
                format = excluded.format, width = excluded.width, height = excluded.height,
                camera_model = excluded.camera_model, taken_at = excluded.taken_at,
                title = excluded.title, author = excluded.author,
                created_at = excluded.created_at, modified_at = excluded.modified_at,
                note = excluded.note, extra_json = excluded.extra_json
            WHERE files.note IS NOT NULL AND excluded.note IS NULL
        """, fields)
        row = connection.execute("""
            SELECT file_number FROM files WHERE user_id = ? AND chat_id = ? AND message_id = ?
        """, (user_id, chat_id, message_id)).fetchone()
        return int(row[0])


@contextmanager
def history_connection(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(path)) as connection:
        connection.create_function("format_label", 2, format_label, deterministic=True)
        connection.create_function("casefold", 1, str.casefold, deterministic=True)
        yield connection


def history_conditions(user_id: int, filters: FileFilter) -> tuple[str, list[str | int]]:
    clauses = ["user_id = ?"]
    values: list[str | int] = [user_id]
    if filters.format is not None:
        clauses.append("casefold(format_label(format, extension)) = ?")
        values.append(format_label(None, filters.format).casefold())
    if filters.author is not None:
        clauses.append("casefold(COALESCE(author, '')) = ?")
        values.append(filters.author.casefold())
    if filters.min_size is not None:
        clauses.append("size_bytes >= ?")
        values.append(filters.min_size)
    if filters.max_size is not None:
        clauses.append("size_bytes <= ?")
        values.append(filters.max_size)
    for field, bounds in (("created_at", filters.created), ("modified_at", filters.modified)):
        if bounds is None:
            continue
        start, end = bounds
        # Первые 10 символов — календарный день в часовом поясе документа.
        if start is not None:
            clauses.append(f"substr({field}, 1, 10) >= ?")
            values.append(start)
        if end is not None:
            clauses.append(f"substr({field}, 1, 10) <= ?")
            values.append(end)
    return " AND ".join(clauses), values


def list_files(path: Path, user_id: int, page: int = 1, *,
               filters: FileFilter = FileFilter()) -> tuple[list[HistoryItem], bool]:
    if page < 1:
        raise ValueError("Номер страницы должен быть положительным.")
    where, values = history_conditions(user_id, filters)
    with history_connection(path) as connection:
        rows = connection.execute(f"""
            SELECT file_number, name, size_bytes, uploaded_at
            FROM files WHERE {where}
            ORDER BY file_number DESC LIMIT ? OFFSET ?
        """, [*values, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE]).fetchall()
    items = [HistoryItem(*row) for row in rows[:PAGE_SIZE]]
    return items, len(rows) > PAGE_SIZE



def get_card(path: Path, user_id: int, number: int) -> FileCard | None:
    with history_connection(path) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM files WHERE user_id = ? AND file_number = ?",
            (user_id, number),
        ).fetchone()
    if row is None:
        return None

    card = FileCard(row["name"], row["size_bytes"], note=row["note"],
                    extra=json.loads(row["extra_json"]))
    if row["format"] == "JPEG" and row["width"] is not None and row["height"] is not None:
        card.jpeg = JpegInfo((row["width"], row["height"]), row["camera_model"], row["taken_at"])
    elif row["format"]:
        card.document = DocumentInfo(row["format"], row["title"], row["author"],
                                     row["created_at"], row["modified_at"])
    return card
