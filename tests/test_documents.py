from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from pypdf import PdfWriter

from metabot.documents import DocumentInfo
from metabot.metadata import extract_metadata, format_card


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("report.pdf", DocumentInfo(
            "PDF", "Отчёт", "SergeyT", "2026-12-03T00:51:24+05:00", "2026-12-03T01:18:45+05:00",
        )),
        ("report.docx", DocumentInfo(
            "DOCX", "Отчёт", "SergeyT", "2026-12-01T14:20:00+00:00", "2026-12-01T15:06:00+00:00",
        )),
        ("empty-report.pdf", DocumentInfo(
            "PDF", None, None, "2026-12-03T00:27:04+05:00", "2026-12-03T00:27:04+05:00",
        )),
        ("empty-report.docx", DocumentInfo(
            "DOCX", None, None, "2026-11-30T17:57:00+00:00", "2026-11-30T19:45:00+00:00",
        )),
    ],
)
def test_document_properties(name: str, expected: DocumentInfo) -> None:
    card = extract_metadata(EXAMPLES / name, name)
    assert card.note is None
    assert card.document == expected
    lines = format_card(card).splitlines()
    assert f"Название: {expected.title or 'не указано'}" in lines
    assert f"Автор: {expected.author or 'не указано'}" in lines
    assert f"Дата создания: {expected.created_at}" in lines
    assert f"Дата изменения: {expected.modified_at}" in lines


def test_pdf_without_document_properties(tmp_path: Path) -> None:
    path = tmp_path / "no-metadata.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.metadata = None
    writer.write(path)
    card = extract_metadata(path, path.name)
    assert card.note is None
    assert card.document == DocumentInfo("PDF")
    lines = format_card(card).splitlines()
    assert "Дата создания: не указано" in lines
    assert "Дата изменения: не указано" in lines


@pytest.mark.parametrize("extension", ["pdf", "docx"])
def test_broken_document(extension: str) -> None:
    card = extract_metadata(EXAMPLES / "sample.xyz", f"broken.{extension}")
    assert card.note and extension.upper() in card.note
    assert card.document is None
    assert card.size_bytes == 5


def test_encrypted_pdf(tmp_path: Path) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("test")
    path = tmp_path / "locked.pdf"
    writer.write(path)
    card = extract_metadata(path, path.name)
    assert card.note and "зашифрован" in card.note
    assert card.document is None


def test_invalid_pdf_date_preserves_author(tmp_path: Path) -> None:
    path = tmp_path / "file"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_metadata({"/CreationDate": "unknown", "/Author": "Иван"})
    writer.write(path)
    card = extract_metadata(path, "без расширения")
    assert card.document is not None
    assert card.document.created_at is None
    assert card.document.author == "Иван"


def test_docx_without_properties_part(tmp_path: Path) -> None:
    path = tmp_path / "missing.docx"
    with ZipFile(EXAMPLES / "report.docx") as src, ZipFile(path, "w") as dst:
        for name in src.namelist():
            if name == "docProps/core.xml":
                continue
            data = src.read(name)
            if name == "_rels/.rels":
                root = ElementTree.fromstring(data)
                for node in list(root):
                    if node.get("Target") == "docProps/core.xml":
                        root.remove(node)
                data = ElementTree.tostring(root)
            dst.writestr(name, data)
    card = extract_metadata(path, path.name)
    assert card.document == DocumentInfo("DOCX") and card.note is None
    assert "Дата создания: не указано" in format_card(card).splitlines()


def test_extensionless_docx_and_ordinary_zip(tmp_path: Path) -> None:
    card = extract_metadata(EXAMPLES / "report.docx", "отчёт")
    assert card.document and card.document.format == "DOCX" and card.extension == ""
    path = tmp_path / "images.zip"
    with ZipFile(path, "w") as package:
        package.writestr("cat.txt", "meow")
    card = extract_metadata(path, path.name)
    assert card.document is None or card.document.format == "ZIP"
    assert card.note is None