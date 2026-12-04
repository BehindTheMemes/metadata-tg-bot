from pathlib import Path

import pytest

from metabot.comparison import compare_files, parse_numbers, report_pages


def test_report_uses_personal_numbers_and_command_order(history_db: Path) -> None:
    lines = compare_files(history_db, 1, "2 1")
    assert lines[:2] == ["Файл №2 · empty-report.pdf", "Файл №1 · report.pdf"]
    same = lines.index("Совпадают")
    diff = lines.index("Различаются")
    assert "Формат: PDF" in lines[same:diff]
    assert any(s.startswith("Автор — №2: не указано | №1: ") for s in lines[diff:])
    assert all("Модель камеры" not in line for line in lines)
    assert compare_files(history_db, 1, "3 2 1")[0] == "Файл №3 · report.docx"


def test_other_users_file_is_missing(history_db: Path) -> None:
    with pytest.raises(ValueError, match="нет файлов с номерами: 2"):
        compare_files(history_db, 2, "1 2")


@pytest.mark.parametrize("args", ["", "1", "1 1", "0 2", "a 2", "1 2 3 4 5", "1 9223372036854775808"])
def test_bad_numbers(args: str) -> None:
    with pytest.raises(ValueError, match="/compare"):
        parse_numbers(args)


def test_paging_preserves_every_line() -> None:
    lines = ["я" * 400 for _ in range(12)]
    pages = list(report_pages(lines))
    assert len(pages) > 1
    assert all(len(page) <= 1800 for page in pages)
    assert "\n".join(pages).splitlines() == lines