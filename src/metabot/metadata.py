from dataclasses import dataclass
from pathlib import Path
from struct import error as StructError

from PIL import ExifTags, Image


JPEG_EXTENSIONS = {".jpg", ".jpeg", ".jpe", ".jfif"}


class MetadataReadError(Exception):
    """Не удалось прочитать метаданные предполагаемого JPEG."""


@dataclass
class JpegInfo:
    resolution: tuple[int, int]
    camera_model: str | None
    taken_at: str | None


@dataclass
class FileCard:
    name: str
    size_bytes: int
    jpeg: JpegInfo | None = None
    note: str | None = None

    @property
    def extension(self) -> str:
        return Path(self.name).suffix.lower()


def exif_text(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip(" \t\r\n\x00") or None
    return None


def read_jpeg(path: Path) -> JpegInfo:
    try:
        with Image.open(path, formats=["JPEG"]) as image:
            exif = image.getexif()
            photo_tags = exif.get_ifd(ExifTags.IFD.Exif)
            return JpegInfo(
                resolution=image.size,
                camera_model=exif_text(exif.get(ExifTags.Base.Model)),
                taken_at=exif_text(photo_tags.get(ExifTags.Base.DateTimeOriginal)),
            )
    except (OSError, ValueError, SyntaxError, StructError, Image.DecompressionBombError) as error:
        raise MetadataReadError("Не удалось прочитать метаданные JPEG.") from error


def extract_metadata(path: Path, original_name: str) -> FileCard:
    card = FileCard(name=original_name, size_bytes=path.stat().st_size)
    with path.open("rb") as source:
        header = source.read(3)

    if card.extension in JPEG_EXTENSIONS or header == b"\xff\xd8\xff":
        try:
            card.jpeg = read_jpeg(path)
        except MetadataReadError as error:
            card.note = str(error)
    return card


def format_card(card: FileCard) -> str:
    lines = [
        f"Имя файла: {card.name[:250]}",
        f"Расширение: {card.extension[:250] or 'не указано'}",
        f"Размер: {card.size_bytes} байт",
    ]
    if card.jpeg is not None:
        width, height = card.jpeg.resolution
        model = card.jpeg.camera_model or "не указано"
        taken_at = card.jpeg.taken_at or "не указано"
        lines.extend([
            f"Разрешение: {width} × {height}",
            f"Модель камеры: {model[:250]}",
            f"Дата съёмки: {taken_at[:250]}",
        ])
    if card.note:
        lines.append(card.note)
    return "\n".join(lines)