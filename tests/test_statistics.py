from datetime import UTC, datetime
from pathlib import Path

from metabot.filters import parse_options
from metabot.metadata import FileCard, JpegInfo
from metabot.stats import FormatStats, format_stats
from metabot.storage import PAGE_SIZE, save_card


def test_statistics_from_user_examples(history_db: Path) -> None:
    assert format_stats(history_db, 1) == [
        FormatStats("DOCX", 3, 2353148, 2353148 / 3),
        FormatStats("PDF", 2, 328128, 164064.0),
        FormatStats("XYZ", 1, 5, 5.0),
    ]
    assert format_stats(history_db, 2) == [FormatStats("PDF", 1, 77271, 77271.0)]
    assert format_stats(history_db, 3) == []


def test_statistics_with_combined_filters(history_db: Path) -> None:
    filters, _ = parse_options("format=docx modified=2026-12-03")
    assert format_stats(history_db, 1, filters) == [FormatStats("DOCX", 1, 651186, 651186.0)]
    assert format_stats(history_db, 2, filters) == []


def test_statistics_cover_all_pages_and_handle_missing_format(history_db: Path) -> None:
    cards = [FileCard("photo.bin", 8, jpeg=JpegInfo((1, 1), None, None)), FileCard("photo.JPG", 4), FileCard("без имени", 0)]
    cards += [FileCard("a.txt", 2) for _ in range(PAGE_SIZE + 1)]
    for number, card in enumerate(cards, 1):
        save_card(history_db, user_id=4, chat_id=4, message_id=number, uploaded_at=datetime.now(UTC), card=card)
    assert format_stats(history_db, 4) == [
        FormatStats("JPEG", 2, 12, 6),
        FormatStats("TXT", PAGE_SIZE + 1, 2 * (PAGE_SIZE + 1), 2),
        FormatStats("Без расширения", 1, 0, 0),
    ]
    filters, _ = parse_options('format="без расширения"')
    assert format_stats(history_db, 4, filters) == [FormatStats("Без расширения", 1, 0, 0)]
