import json
import os
import subprocess
from pathlib import Path

from metabot.documents import DocumentInfo, docx_date
from metabot.errors import MetadataReadError


TAGS = {
    "MIMEType": "MIME-тип",
    "ImageWidth": "Ширина",
    "ImageHeight": "Высота",
    "BitDepth": "Глубина цвета",
    "Duration": "Длительность",
    "AudioChannels": "Аудиоканалы",
    "NumChannels": "Аудиоканалы",
    "SampleRate": "Частота дискретизации",
    "AudioSampleRate": "Частота дискретизации",
    "VideoFrameRate": "Частота кадров",
    "PageCount": "Страниц",
    "CompressorName": "Кодек",
    "Album": "Альбом",
    "Band": "Исполнитель альбома",
    "AlbumArtist": "Исполнитель альбома",
    "Track": "Номер трека",
    "Genre": "Жанр",
    "AudioBitrate": "Битрейт",
    "ChannelMode": "Режим каналов",
}

COMMON = (
    "FileType", "FileTypeExtension", "Title", "Author",
    "Artist", "Creator", "CreateDate", "ModifyDate",
    "Year", "RecordingTime",
)


def read_extra(path: Path) -> tuple[DocumentInfo | None, dict[str, str]]:
    executable = os.getenv("METABOT_EXIFTOOL") or "exiftool"
    options = ["-" + tag for tag in (*COMMON, *TAGS)]

    try:
        process = subprocess.run(
            [executable, "-j", "-charset", "filename=UTF8", *options, "--", "./" + path.name],
            cwd=path.resolve().parent,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
    except FileNotFoundError:
        return None, {}
    except (OSError, subprocess.TimeoutExpired) as error:
        raise MetadataReadError("Не удалось завершить чтение дополнительных свойств.") from error

    if process.returncode:
        return None, {}

    try:
        records = json.loads(process.stdout)
    except ValueError as error:
        raise MetadataReadError("Не удалось прочитать ответ ExifTool.") from error

    if not isinstance(records, list) or not records or not isinstance(records[0], dict):
        return None, {}

    values: dict[str, str] = {}
    for tag in (*COMMON, *TAGS):
        value = records[0].get(tag)
        if isinstance(value, list):
            value = ", ".join(str(item) for item in value if isinstance(item, (str, int, float)))
        if isinstance(value, (str, int, float)) and str(value).strip():
            values[tag] = " ".join(str(value).split())

    if "FileType" not in values:
        return None, {}

    def date_value(key: str) -> str | None:
        raw = values.get(key, "")
        if len(raw) >= 10 and raw[4] == ":" and raw[7] == ":":
            raw = raw[:10].replace(":", "-") + raw[10:]
        return docx_date(raw)

    format_name = values.get("FileTypeExtension", values["FileType"]).upper()
    properties = DocumentInfo(
        format_name,
        values.get("Title"),
        values.get("Author") or values.get("Artist") or values.get("Creator"),
        date_value("CreateDate"),
        date_value("ModifyDate"),
    )
    extra = {label: values[tag] for tag, label in TAGS.items() if tag in values}

    if values["FileType"].upper() != format_name:
        extra["Тип по содержимому"] = values["FileType"]

    if format_name == "MP3":
        year = values.get("Year") or values.get("RecordingTime", "")
        if len(year) >= 4 and year[:4].isdigit():
            extra["Год"] = year[:4]

        channels = {
            "Single Channel": "1",
            "Stereo": "2",
            "Joint Stereo": "2",
            "Dual Channel": "2",
        }
        mode = values.get("ChannelMode", "")
        if mode in channels:
            extra.setdefault("Аудиоканалы", channels[mode])

        rate = values.get("SampleRate", "")
        if rate.isdecimal():
            extra["Частота дискретизации"] = f"{rate} Гц"

    return properties, extra