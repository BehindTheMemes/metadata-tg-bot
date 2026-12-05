import os
import subprocess
from pathlib import Path
from shutil import copyfileobj
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
from zlib import error as ZlibError

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from defusedxml.common import DefusedXmlException

from metabot.documents import xml_part
from metabot.errors import MetadataReadError


OFFICE = {
    "wordprocessingml.document": ".docx",
    "spreadsheetml.sheet": ".xlsx",
    "presentationml.presentation": ".pptx",
}
PROPS = {
    "application/vnd.openxmlformats-package.core-properties+xml":
        b'<coreProperties xmlns="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"/>',
    "application/vnd.openxmlformats-officedocument.extended-properties+xml":
        b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"/>',
    "application/vnd.openxmlformats-officedocument.custom-properties+xml":
        b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"/>',
}
ODF = {
    b"application/vnd.oasis.opendocument.text": ".odt",
    b"application/vnd.oasis.opendocument.spreadsheet": ".ods",
    b"application/vnd.oasis.opendocument.presentation": ".odp",
}
ODF_META = (
    b'<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" office:version="1.2">'
    b'<office:meta/></office:document-meta>'
)


def clean_package(source: Path) -> tuple[Path, str]:
    try:
        with ZipFile(source) as src:
            members = src.infolist()
            names = set(src.namelist())
            if len(names) != len(members) or sum(i.file_size for i in members) > 256 * 1024**2:
                raise MetadataReadError("Пакет слишком велик после распаковки или содержит дубли.")
            if any(i.flag_bits & 1 for i in members) or any(
                n.lower().startswith("_xmlsignatures/") or
                (n.lower().startswith("meta-inf/") and "signatures" in n.lower())
                for n in names
            ):
                raise MetadataReadError("Зашифрованные и подписанные пакеты пропускаются.")

            replacements: dict[str, bytes] = {}
            suffix = ""
            if "[Content_Types].xml" in names:
                parts = xml_part(src, "[Content_Types].xml")
                for part in parts:
                    kind = part.get("ContentType", "")
                    if "digital-signature" in kind:
                        raise MetadataReadError("Документ содержит цифровую подпись.")
                    name = part.get("PartName", "").lstrip("/")
                    if kind in PROPS:
                        if name not in names:
                            raise MetadataReadError("Нестандартное размещение свойств Office.")
                        replacements[name] = PROPS[kind]
                    for main, extension in OFFICE.items():
                        if name in names and kind == f"application/vnd.openxmlformats-officedocument.{main}.main+xml":
                            suffix = extension
            elif {"mimetype", "content.xml", "META-INF/manifest.xml"} <= names:
                if src.getinfo("mimetype").file_size <= 128:
                    suffix = ODF.get(src.read("mimetype"), "")
                manifest = xml_part(src, "META-INF/manifest.xml")
                if any(node.tag.endswith("}encryption-data") for node in manifest.iter()):
                    raise MetadataReadError("Документ OpenDocument зашифрован.")
                replacements["meta.xml"] = ODF_META

            if not suffix:
                raise MetadataReadError("Этот тип ZIP-пакета пока не поддерживает очистку.")
            target = source.with_name("clean" + suffix)
            with ZipFile(target, "x", compression=ZIP_DEFLATED) as dst:
                for entry in members:
                    name = entry.filename
                    if name in replacements:
                        dst.writestr(name, replacements[name])
                    elif name == "mimetype" and suffix in ODF.values():
                        dst.writestr(name, src.read(name), compress_type=entry.compress_type)
                    else:
                        with src.open(entry) as inp, dst.open(name, "w") as out:
                            copyfileobj(inp, out)
        return target, "Очищены свойства документа. Комментарии, правки и вложения сохранены."
    except (BadZipFile, KeyError, ParseError, DefusedXmlException, ZlibError, RuntimeError) as error:
        raise MetadataReadError("Не удалось прочитать пакет документа.") from error


def clean_pdf(source: Path) -> tuple[Path, str]:
    target = source.with_name("clean.pdf")
    try:
        with source.open("rb") as stream:
            reader = PdfReader(stream)
            if reader.is_encrypted:
                raise MetadataReadError("Зашифрованные PDF пропускаются.")
            fields = reader.get_fields() or {}
            if "/Perms" in reader.root_object or any(f.get("/FT") == "/Sig" for f in fields.values()):
                raise MetadataReadError("В PDF есть поле подписи. Очистка пропущена.")
            writer = PdfWriter(clone_from=reader)
            writer.metadata = None
            writer.root_object.pop("/Metadata", None)
            writer.compress_identical_objects()
            with target.open("xb") as out:
                writer.write(out)
        return target, "Удалены свойства PDF из Info и XMP на уровне документа."
    except (PyPdfError, ValueError, TypeError, KeyError) as error:
        raise MetadataReadError("Не удалось обработать PDF.") from error


def clean_picture(source: Path, suffix: str) -> tuple[Path, str]:
    target = source.with_name("clean" + suffix)
    tags = (
        "XMP:all", "IPTC:all", "GPS:all", "Artist", "Author", "Title", "Comment",
        "Description", "ImageDescription", "Copyright", "Software", "Make", "Model",
        "DateTimeOriginal", "CreateDate", "ModifyDate",
    )
    try:
        with source.open("rb") as inp, target.open("xb") as out:
            copyfileobj(inp, out)
        subprocess.run(
            [os.getenv("METABOT_EXIFTOOL") or "exiftool", "-overwrite_original",
             *["-" + tag + "=" for tag in tags], "./" + target.name],
            cwd=source.parent, capture_output=True, check=True, timeout=90,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise MetadataReadError("Не удалось очистить изображение. Проверь файл и установку ExifTool.") from error
    return target, "Удалены XMP, IPTC, EXIF GPS и распространённые описательные теги."
