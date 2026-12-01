from pathlib import Path

import pytest

from metabot.metadata import MetadataReadError, extract_metadata, format_card, read_jpeg


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_jpeg_with_exif() -> None:
    path = EXAMPLES / "cam.jpg"
    card = extract_metadata(path, path.name)
    assert card.size_bytes == path.stat().st_size
    assert card.jpeg is not None
    assert card.jpeg.resolution == (9000, 12000)
    assert card.jpeg.camera_model == "Redmi Note 13"
    assert card.jpeg.taken_at == "2026:11:30 09:48:15"


def test_jpeg_without_exif() -> None:
    path = EXAMPLES / "no_cam.jpg"
    card = extract_metadata(path, path.name)
    assert card.jpeg is not None
    assert card.jpeg.resolution == (5596, 4061)
    assert card.jpeg.camera_model is None
    assert card.jpeg.taken_at is None
    assert card.note is None
    assert "Модель камеры: не указано" in format_card(card)


def test_unknown_format() -> None:
    card = extract_metadata(EXAMPLES / "sample.xyz", "отчёт.XYZ")
    assert card.name == "отчёт.XYZ"
    assert card.extension == ".xyz"
    assert card.size_bytes == 5
    assert card.jpeg is None
    assert card.note is None


def test_broken_jpeg_raises_custom_error() -> None:
    with pytest.raises(MetadataReadError):
        read_jpeg(EXAMPLES / "broken.jpg")


def test_broken_jpeg_keeps_basic_fields() -> None:
    path = EXAMPLES / "broken.jpg"
    card = extract_metadata(path, path.name)
    assert card.name == "broken.jpg"
    assert card.size_bytes == 10
    assert card.jpeg is None
    assert card.note == "Не удалось прочитать метаданные JPEG."
    assert card.note in format_card(card)