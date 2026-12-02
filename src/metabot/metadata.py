from dataclasses import dataclass
from pathlib import Path
from struct import error as StructError

from PIL import ExifTags, Image

from metabot.documents import DocumentInfo, looks_like_docx, read_docx, read_pdf
from metabot.errors import MetadataReadError as MetadataReadError


JPEG_EXTENSIONS = {".jpg", ".jpeg", ".jpe", ".jfif"}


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
    document: DocumentInfo | None = None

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
        header = source.read(5)

    try:
        if header.startswith(b"\xff\xd8\xff"):
            card.jpeg = read_jpeg(path)
        elif header == b"%PDF-" or card.extension == ".pdf":
            card.document = read_pdf(path)
        elif card.extension == ".docx" or (header.startswith(b"PK\x03\x04") and looks_like_docx(path)):
            card.document = read_docx(path)
        elif card.extension in JPEG_EXTENSIONS:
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
    if card.document is not None:
        document = card.document
        lines.append(f"Формат: {document.format}")
        for label, value in (
            ("Название", document.title), ("Автор", document.author),
            ("Дата создания", document.created_at), ("Дата изменения", document.modified_at),
        ):
            lines.append(f"{label}: {(value or 'не указано')[:250]}")
    if card.note:
        lines.append(card.note)
    return "\n".join(lines)
