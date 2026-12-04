import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from metabot.metadata import FileCard, extract_metadata
from metabot.storage import PAGE_SIZE, init_db, list_files, save_card


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
UPLOADED_AT = datetime(2026, 12, 3, 12, tzinfo=UTC)


def read_example(name: str) -> FileCard:
    return extract_metadata(EXAMPLES / name, name)


@pytest.mark.parametrize(
    ("extension", "report_dates", "empty_dates"),
    [
        ("pdf",
         ("2026-12-03T00:51:24+05:00", "2026-12-03T01:18:45+05:00"),
         ("2026-12-03T00:27:04+05:00", "2026-12-03T00:27:04+05:00")),
        ("docx",
         ("2026-12-01T14:20:00+00:00", "2026-12-01T15:06:00+00:00"),
         ("2026-11-30T17:57:00+00:00", "2026-11-30T19:45:00+00:00")),
    ],
)
def test_restart_isolation_and_separate_dates(
    tmp_path: Path, extension: str, report_dates: tuple[str, str], empty_dates: tuple[str, str]
) -> None:
    db = tmp_path / "metabot.sqlite3"
    init_db(db)
    assert list_files(db, 1) == ([], False)

    report = read_example(f"report.{extension}")
    empty = read_example(f"empty-report.{extension}")
    report_id = save_card(db, user_id=1, chat_id=1, message_id=1, uploaded_at=UPLOADED_AT, card=report)
    empty_id = save_card(db, user_id=2, chat_id=2, message_id=1, uploaded_at=UPLOADED_AT, card=empty)

    init_db(db)
    assert report_id == empty_id == 1
    for user_id, file_id, card in [(1, report_id, report), (2, empty_id, empty)]:
        items, more = list_files(db, user_id)
        assert not more
        assert [(item.id, item.name) for item in items] == [(file_id, card.name)]
        assert items[0].size_bytes == (EXAMPLES / card.name).stat().st_size
        assert items[0].uploaded_at == UPLOADED_AT.isoformat()

    with closing(sqlite3.connect(db)) as conn:
        rows = conn.execute("""
            SELECT file_number, format, title, author, created_at, modified_at, taken_at
            FROM files ORDER BY user_id
        """).fetchall()
    assert rows == [
        (report_id, extension.upper(), "Отчёт", "SergeyT", *report_dates, None),
        (empty_id, extension.upper(), None, None, *empty_dates, None),
    ]


def test_retries_keep_id_and_can_complete_partial_card(tmp_path: Path) -> None:
    db = tmp_path / "metabot.sqlite3"
    init_db(db)
    full = read_example("report.pdf")
    partial = FileCard(full.name, full.size_bytes, note="Не удалось скачать")
    identifiers = [
        save_card(db, user_id=1, chat_id=1, message_id=3, uploaded_at=UPLOADED_AT, card=card)
        for card in (partial, full, partial)
    ]
    assert len(set(identifiers)) == 1
    with closing(sqlite3.connect(db)) as conn:
        rows = conn.execute("SELECT file_number, name, title, author, note FROM files").fetchall()
    assert rows == [(identifiers[0], "report.pdf", "Отчёт", "SergeyT", None)]


def test_history_pages(tmp_path: Path) -> None:
    db = tmp_path / "metabot.sqlite3"
    init_db(db)
    cards = [read_example(name) for name in ("report.pdf", "empty-report.pdf", "report.docx", "empty-report.docx")]
    sent = []
    for index in range(PAGE_SIZE + 1):
        card = cards[index % len(cards)]
        file_id = save_card(db, user_id=7, chat_id=7, message_id=index + 1, uploaded_at=UPLOADED_AT, card=card)
        sent.append((file_id, card.name))

    first, has_next = list_files(db, 7)
    second, has_another = list_files(db, 7, 2)
    newest_first = list(reversed(sent))
    assert has_next and not has_another
    assert [(row.id, row.name) for row in first] == newest_first[:PAGE_SIZE]
    assert [(row.id, row.name) for row in second] == newest_first[PAGE_SIZE:]


def test_existing_history_gets_personal_numbers(tmp_path: Path) -> None:
    db = tmp_path / "metabot.sqlite3"
    owners = [10, 10, 10, 10, 20, 10, 20]
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""
            CREATE TABLE files (
                id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL, uploaded_at TEXT NOT NULL, name TEXT NOT NULL,
                extension TEXT NOT NULL, size_bytes INTEGER NOT NULL, format TEXT,
                width INTEGER, height INTEGER, camera_model TEXT, taken_at TEXT,
                title TEXT, author TEXT, created_at TEXT, modified_at TEXT, note TEXT,
                UNIQUE (user_id, chat_id, message_id)
            )
        """)
        conn.executemany("""
            INSERT INTO files (user_id, chat_id, message_id, uploaded_at, name, extension, size_bytes, author)
            VALUES (?, ?, ?, ?, 'report.pdf', '.pdf', 1234, 'SergeyT')
        """, [(owner, owner, i, UPLOADED_AT.isoformat()) for i, owner in enumerate(owners, 1)])
        original_rows = conn.execute("SELECT * FROM files ORDER BY id").fetchall()

    init_db(db)
    init_db(db)
    with closing(sqlite3.connect(db)) as conn:
        rows = conn.execute("SELECT * FROM files ORDER BY id").fetchall()
        # Миграция добавляет столбец в конец и сохраняет все прежние значения.
        assert [row[:-2] for row in rows] == original_rows
        assert [row[-2] for row in rows] == [1, 2, 3, 4, 1, 5, 2]
        assert all(row[-1] == "{}" for row in rows)

    assert [item.id for item in list_files(db, 20)[0]] == [2, 1]
    card = read_example("report.pdf")
    assert save_card(db, user_id=20, chat_id=20, message_id=5, uploaded_at=UPLOADED_AT, card=card) == 1
    assert save_card(db, user_id=20, chat_id=20, message_id=8, uploaded_at=UPLOADED_AT, card=card) == 3
    assert save_card(db, user_id=10, chat_id=10, message_id=9, uploaded_at=UPLOADED_AT, card=card) == 6


def test_concurrent_uploads_and_retries_get_stable_numbers(tmp_path: Path) -> None:
    db = tmp_path / "metabot.sqlite3"
    init_db(db)
    card = read_example("report.docx")

    def upload(message: tuple[int, int]) -> int:
        owner, message_id = message
        return save_card(db, user_id=owner, chat_id=owner, message_id=message_id,
                         uploaded_at=UPLOADED_AT, card=card)

    messages = [(owner, num) for num in range(1, 6) for owner in (10, 20)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        numbers = list(pool.map(upload, messages + messages))
    assert numbers[:len(messages)] == numbers[len(messages):]
    for owner in (10, 20):
        assert [item.id for item in list_files(db, owner)[0]] == [5, 4, 3, 2, 1]
