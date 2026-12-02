from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from posixpath import normpath
from xml.etree.ElementTree import Element, ParseError
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from metabot.errors import MetadataReadError


@dataclass
class DocumentInfo:
    format: str
    title: str | None = None
    author: str | None = None
    created_at: str | None = None
    modified_at: str | None = None


def clean_text(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    return None


def pdf_date(read: Callable[[], datetime | None]) -> str | None:
    try:
        value = read()
    except (ValueError, OverflowError):
        return None
    return value.isoformat() if value is not None else None


def read_pdf(path: Path) -> DocumentInfo:
    try:
        with path.open("rb") as stream:
            reader = PdfReader(stream)
            if reader.is_encrypted:
                raise MetadataReadError("PDF зашифрован. Сохранены базовые поля.")
            meta = reader.metadata
            if meta is None:
                return DocumentInfo("PDF")
            return DocumentInfo(
                format="PDF",
                title=clean_text(meta.title),
                author=clean_text(meta.author),
                created_at=pdf_date(lambda: meta.creation_date),
                modified_at=pdf_date(lambda: meta.modification_date),
            )
    except (PyPdfError, OSError, ValueError, KeyError, TypeError) as error:
        raise MetadataReadError("Не удалось прочитать метаданные PDF.") from error


def xml_part(package: ZipFile, name: str) -> Element:
    # Читаем только служебные XML. Изображения и текст Word не нужны.
    if package.getinfo(name).file_size > 2 * 1024 * 1024:
        raise MetadataReadError("Служебный XML документа слишком велик для чтения.")
    return fromstring(package.read(name), forbid_dtd=True)


def docx_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.strip()).isoformat()
    except ValueError:
        return None


def looks_like_docx(path: Path) -> bool:
    try:
        with ZipFile(path) as package:
            return "word/document.xml" in package.namelist() and "[Content_Types].xml" in package.namelist()
    except (BadZipFile, OSError):
        return False


def read_docx(path: Path) -> DocumentInfo:
    try:
        with ZipFile(path) as package:
            types = xml_part(package, "[Content_Types].xml")
            word_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
            if not any(part.get("ContentType") == word_type
                       and part.get("PartName", "").lstrip("/") in package.namelist()
                       for part in types):
                raise MetadataReadError("Не найден основной документ DOCX.")

            # Адрес свойств задаёт связь в пакете. Сам файл свойств необязателен.
            for relation in xml_part(package, "_rels/.rels"):
                if relation.get("Type", "").endswith("/metadata/core-properties"):
                    if relation.get("TargetMode") == "External":
                        raise MetadataReadError("Свойства DOCX находятся вне документа.")
                    name = normpath(relation.attrib["Target"].lstrip("/"))
                    core = xml_part(package, name)
                    return DocumentInfo(
                        format="DOCX",
                        title=clean_text(core.findtext("{http://purl.org/dc/elements/1.1/}title")),
                        author=clean_text(core.findtext("{http://purl.org/dc/elements/1.1/}creator")),
                        created_at=docx_date(core.findtext("{http://purl.org/dc/terms/}created")),
                        modified_at=docx_date(core.findtext("{http://purl.org/dc/terms/}modified")),
                    )
            return DocumentInfo("DOCX")
    except (BadZipFile, KeyError, OSError, ParseError, DefusedXmlException, RuntimeError, ValueError, ZlibError) as error:
        raise MetadataReadError("Не удалось прочитать метаданные DOCX.") from error
