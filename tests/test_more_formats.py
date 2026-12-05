import json
import os
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from PIL import Image, PngImagePlugin
from pypdf import PdfReader, PdfWriter

from metabot.cleaning import clean_copy
from metabot.errors import MetadataReadError
from metabot.metadata import FileCard, extract_metadata, format_card
from metabot.storage import get_card, init_db, save_card


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize("name", ["cam.jpg", "music.mp3", "report.pdf", "report.docx", "sample.xyz"])
def test_card_round_trip(tmp_path: Path, name: str) -> None:
    db = tmp_path / "db"
    init_db(db)
    original = extract_metadata(EXAMPLES / name, name)
    number = save_card(db, user_id=7, chat_id=7, message_id=1, uploaded_at=datetime.now(UTC), card=original)
    init_db(db)
    saved = get_card(db, 7, number)
    assert isinstance(saved, FileCard) and format_card(saved) == format_card(original)
    assert get_card(db, 8, number) is None


@pytest.mark.parametrize("name", ["report.pdf", "report.docx", "review.docx"])
def test_clean_document(tmp_path: Path, name: str) -> None:
    p = tmp_path / "original"
    shutil.copyfile(EXAMPLES / name, p)
    result, _ = clean_copy(p)
    doc = extract_metadata(result, result.name).document
    assert doc and doc.author is None and doc.title is None
    if result.suffix == ".pdf":
        old, new = PdfReader(p), PdfReader(result)
        assert [x.extract_text() for x in old.pages] == [x.extract_text() for x in new.pages]
        assert new.metadata is None and new.xmp_metadata is None
    else:
        with ZipFile(p) as old_zip, ZipFile(result) as new_zip:
            assert new_zip.read("word/document.xml") == old_zip.read("word/document.xml")
    assert p.read_bytes() == (EXAMPLES / name).read_bytes()


def test_protected_and_unknown_files(tmp_path: Path) -> None:
    pdf = tmp_path / "input.pdf"
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.encrypt("sample")
    writer.write(pdf)
    with pytest.raises(MetadataReadError, match="Зашифрованные"):
        clean_copy(pdf)
    z = tmp_path / "input.zip"
    with ZipFile(z, "w") as pack:
        pack.writestr("file.txt", "hello")
    with pytest.raises(MetadataReadError):
        clean_copy(z)


@pytest.mark.skipif(not shutil.which(os.getenv("METABOT_EXIFTOOL") or "exiftool"), reason="Нужен ExifTool")
@pytest.mark.parametrize("ext", ["png", "gif", "webp"])
def test_picture_tags_and_frames(tmp_path: Path, ext: str) -> None:
    p = tmp_path / "original"
    a = Image.new("RGB", (8, 4), "red")
    b = Image.new("RGB", (8, 4), "blue")
    if ext == "png":
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Author", "ExampleAuthor")
        a.save(p, format="PNG", pnginfo=metadata)
    elif ext == "gif":
        a.save(p, format="GIF", save_all=True, append_images=[b], loop=1, duration=100, comment=b"ExampleAuthor")
    else:
        exif = Image.Exif()
        exif[315] = "ExampleAuthor"
        a.save(p, format="WEBP", lossless=True, exif=exif, save_all=True, append_images=[b], duration=100)
    result, _ = clean_copy(p)
    with Image.open(p) as src, Image.open(result) as dst:
        for i in range(1 if ext == "png" else 2):
            src.seek(i)
            dst.seek(i)
            assert dst.convert("RGBA").tobytes() == src.convert("RGBA").tobytes()
        assert "Author" not in dst.info and not dst.info.get("comment") and not dst.getexif().get(315)


@pytest.mark.parametrize("kind,ext", [("text", "odt"), ("spreadsheet", "ods"), ("presentation", "odp")])
def test_odf_metadata(tmp_path: Path, kind: str, ext: str) -> None:
    p = tmp_path / "original"
    with ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument." + kind)
        z.writestr("META-INF/manifest.xml", "<manifest/>")
        z.writestr("content.xml", "<content>Example</content>")
        z.writestr("meta.xml", "<meta>ExampleAuthor</meta>")
    result, _ = clean_copy(p)
    assert result.suffix == "." + ext
    with ZipFile(result) as z:
        assert z.read("content.xml") == b"<content>Example</content>"
        assert b"ExampleAuthor" not in z.read("meta.xml")
        ElementTree.fromstring(z.read("meta.xml"))


@pytest.mark.parametrize(("main", "kind", "extension"), [
    ("xl/workbook.xml", "spreadsheetml.sheet", ".xlsx"),
    ("ppt/presentation.xml", "presentationml.presentation", ".pptx"),
])
def test_office_parts_outside_default_directory(tmp_path: Path, main: str, kind: str, extension: str) -> None:
    original = tmp_path / "upload"
    with ZipFile(original, "w") as package:
        package.writestr(main, "<main/>")
        package.writestr("props/other.xml", "<coreProperties>ExampleAuthor</coreProperties>")
        package.writestr("[Content_Types].xml", (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            f'<Override PartName="/{main}" ContentType="application/vnd.openxmlformats-officedocument.{kind}.main+xml"/>'
            '<Override PartName="/props/other.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            '</Types>'
        ))
    result, _ = clean_copy(original)
    assert result.suffix == extension
    with ZipFile(result) as output:
        assert b"ExampleAuthor" not in output.read("props/other.xml")
        assert output.read(main) == b"<main/>"


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="Нужен FFmpeg")
@pytest.mark.parametrize(("ext", "vcodec", "acodec"), [
    ("mp4", "mpeg4", "aac"), ("mov", "mpeg4", "aac"),
    ("mkv", "ffv1", "pcm_s16le"), ("webm", "libvpx", "libopus"),
])
def test_video_cleaning(tmp_path: Path, ext: str, vcodec: str, acodec: str) -> None:
    named = tmp_path / f"example.{ext}"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=32x24:d=0.25",
        "-f", "lavfi", "-i", "sine=duration=0.25", "-threads", "1",
        "-c:v", vcodec, "-c:a", acodec, "-metadata", "title=ExampleTitle",
        "-metadata", "comment=ExampleComment", "-metadata:s:v:0", "title=CameraName", str(named),
    ], check=True)
    original = named.rename(tmp_path / "original")
    before = original.read_bytes()
    result, _ = clean_copy(original)
    assert result.suffix == "." + ext and original.read_bytes() == before
    def probe(path: Path) -> bytes:
        return subprocess.check_output(["ffprobe", "-v", "error", "-show_format", "-show_streams",
                                       "-of", "json", str(path)])
    assert b"ExampleTitle" in probe(original)
    data = probe(result)
    for tag in (b"ExampleTitle", b"ExampleComment", b"CameraName"):
        assert tag not in data
    assert [s["codec_type"] for s in json.loads(data)["streams"]] == ["video", "audio"]
    def frames(path: Path) -> bytes:
        return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0",
                                       "-f", "hash", "-"])
    assert frames(result) == frames(original)
