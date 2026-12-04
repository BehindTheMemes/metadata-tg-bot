import os
import shutil
import wave
from datetime import UTC, datetime
from pathlib import Path
from subprocess import TimeoutExpired
from unittest.mock import patch

import pytest
from PIL import Image

from metabot.bot import file_lines
from metabot.comparison import compare_files
from metabot.display import cleaned_name, format_size
from metabot.filters import FileFilter
from metabot.metadata import FileCard, extract_metadata, format_card
from metabot.stats import format_stats
from metabot.storage import HistoryItem, init_db, list_files, save_card


@pytest.mark.parametrize(("size", "expected"), [
    (0, "0 Б"),
    (999, "999 Б"),
    (1000, "1 КБ"),
    (1536, "1,54 КБ"),
    (1_000_000, "1 МБ"),
    (1_500_000_000, "1,5 ГБ"),
])
def test_sizes_everywhere(size: int, expected: str) -> None:
    assert format_size(size) == expected
    assert f"Размер: {expected}" in format_card(FileCard("f", size))
    item = HistoryItem(1, "f", size, "2026-12-01")
    assert f" · {expected} · " in file_lines([item])[0]


@pytest.mark.parametrize(("source", "expected"), [
    ("Отчёт.лето.jpeg", "Отчёт.лето_cleaned.jpeg"),
    (r"C:\folder\photo.JPG", "photo_cleaned.JPG"),
    ("../album/summer.png", "summer_cleaned.jpg"),
    ("без расширения", "без расширения_cleaned.jpg"),
    (None, "file_cleaned.jpg"),
])
def test_copy_name(source: str | None, expected: str) -> None:
    assert cleaned_name(source) == expected


def test_sizes_stay_exact_in_comparison(history_db: Path) -> None:
    for number, size in enumerate([1_000_000, 1_000_001], 1):
        save_card(
            history_db, user_id=8, chat_id=8, message_id=number,
            uploaded_at=datetime.now(UTC), card=FileCard("sample", size),
        )

    lines = compare_files(history_db, 8, "1 2")
    assert "Размер — №1: 1 МБ (1000000 Б) | №2: 1 МБ (1000001 Б)" in lines


def test_missing_tool_preserves_basic_info(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("METABOT_EXIFTOOL", str(tmp_path / "missing-exiftool"))
    source = tmp_path / "sample.bin"
    source.write_bytes(bytes([0, 255, 18]))

    card = extract_metadata(source, source.name)
    assert (card.name, card.size_bytes, card.document, card.extra) == (
        "sample.bin", 3, None, {},
    )


def test_tool_timeout_keeps_basic_fields(tmp_path: Path) -> None:
    source = tmp_path / "upload"
    source.write_bytes(b"data")

    with patch("metabot.extra.subprocess.run", side_effect=TimeoutExpired("exiftool", 15)):
        card = extract_metadata(source, "test.bin")

    assert card.size_bytes == 4
    assert card.note and "свойств" in card.note


@pytest.mark.skipif(
    not shutil.which(os.getenv("METABOT_EXIFTOOL") or "exiftool"),
    reason="Нужен ExifTool",
)
def test_real_png_and_wav(tmp_path: Path) -> None:
    db = tmp_path / "test.sqlite3"
    init_db(db)

    picture = tmp_path / "upload"
    Image.new("RGB", (3, 2)).save(picture, format="PNG")

    unknown = tmp_path / "unknown.bin"
    unknown.write_bytes(bytes(1024))
    basic = extract_metadata(unknown, unknown.name)
    assert basic.document is None and not basic.extra and basic.size_bytes == 1024

    sound = tmp_path / "audio.wav"
    with wave.open(str(sound), "wb") as stream:
        stream.setparams((1, 1, 8000, 0, "NONE", ""))
        stream.writeframes(bytes(8000))

    for number, (path, detected) in enumerate([(picture, "PNG"), (sound, "WAV")], 1):
        card = extract_metadata(path, path.name)
        assert card.document and card.document.format == detected
        if detected == "PNG":
            assert card.extra["Ширина"] == "3"
            assert card.extra["Высота"] == "2"
        else:
            assert "Частота дискретизации" in card.extra

        save_card(
            db, user_id=1, chat_id=1, message_id=number,
            uploaded_at=datetime.now(UTC), card=card,
        )

    assert list_files(db, 1, filters=FileFilter(format="png"))[0][0].name == "upload"
    assert [item.format for item in format_stats(db, 1)] == ["PNG", "WAV"]
    assert any(
        line.startswith("Частота дискретизации — ")
        for line in compare_files(db, 1, "2 1")
    )