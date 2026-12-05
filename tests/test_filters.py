from datetime import UTC, datetime
from pathlib import Path

import pytest

from metabot.filters import parse_options
from metabot.metadata import FileCard
from metabot.storage import PAGE_SIZE, list_files, save_card


@pytest.mark.parametrize(("args", "expected"), [
    ("format=.PDF author=sergeyt max_size=100000", ["report.pdf"]),
    ("format=pdf min_size=77271 max_size=77271", ["report.pdf"]),
    ("format=pdf min_size=77272", ["empty-report.pdf"]),
    ('author="хирьянова к.а."', ["review.docx"]),
    ('format=docx author=""', ["empty-report.docx"]),
    ("format=docx modified=2026-12-03", ["review.docx"]),
    ("format=pdf created=2026-12-03", ["empty-report.pdf", "report.pdf"]),
    ("format=docx created=2026-11-04..2026-11-30", ["review.docx", "empty-report.docx"]),
    ("format=docx created=..2026-11-04 modified=2026-12-03..", ["review.docx"]),
    ("created=2026-12-10", []),  # день загрузки в тестовой БД
    ("format=xyz", ["sample.xyz"]),
    ("format=xyz modified=2026-01-01..", []),
    ("max_size=0", []),
])
def test_find_files(history_db: Path, args: str, expected: list[str]) -> None:
    filters, page = parse_options(args)
    items, more = list_files(history_db, 1, page, filters=filters)
    assert [item.name for item in items] == expected
    assert not more


@pytest.mark.parametrize("arguments", [
    "format", "type=docx", "format=", "author=Bob author=Ann", 'author="незакрыто',
    "min_size=-1", "min_size=200 max_size=100", "min_size=9223372036854775808",
    "created=2026-02-30", "modified=20261203", "created=..", "created=2026-12-03..2026-12-01",
    "page=0", "page=два",
])
def test_invalid_filter(arguments: str) -> None:
    with pytest.raises(ValueError):
        parse_options(arguments)


def test_filter_keeps_owner_number_and_treats_author_as_text(history_db: Path) -> None:
    filters, _ = parse_options("format=pdf")
    items, _ = list_files(history_db, 2, filters=filters)
    assert [(item.id, item.name) for item in items] == [(1, "report.pdf")]
    filters, _ = parse_options('author="O\'Brien"')
    assert list_files(history_db, 1, filters=filters) == ([], False)


def test_filtered_pages(history_db: Path) -> None:
    for index in range(PAGE_SIZE + 1):
        save_card(history_db, user_id=3, chat_id=3, message_id=index + 1, uploaded_at=datetime.now(UTC),
                  card=FileCard(f"{index}.txt", index))
    most_recent = save_card(history_db, user_id=3, chat_id=3, message_id=100, uploaded_at=datetime.now(UTC),
                           card=FileCard("other.pdf", 1))
    first_unfiltered, more = list_files(history_db, 3)
    assert more and first_unfiltered[0].id == most_recent
    filters, _ = parse_options("format=txt")
    first, more = list_files(history_db, 3, filters=filters)
    second, end = list_files(history_db, 3, 2, filters=filters)
    assert more and not end
    assert [(item.id, item.name) for item in first + second] == [
        (i + 1, f"{i}.txt") for i in range(PAGE_SIZE, -1, -1)
    ]
    assert len(first) == PAGE_SIZE
