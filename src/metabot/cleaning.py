import json
import subprocess
from pathlib import Path
from struct import error as StructError

from PIL import Image, ImageOps

from metabot.clean_formats import clean_package, clean_pdf, clean_picture
from metabot.errors import MetadataReadError


def clean_jpeg(source: Path, target: Path) -> None:
    try:
        with Image.open(source, formats=["JPEG"]) as image:
            if image.format != "JPEG":
                raise MetadataReadError("Очистка доступна для обычного JPEG.")
            ImageOps.exif_transpose(image, in_place=True)
            image.info.clear()
            with target.open("xb") as output:
                image.save(output, format="JPEG", quality=90)
    except FileExistsError:
        raise
    except (OSError, ValueError, SyntaxError, StructError, Image.DecompressionBombError) as error:
        raise MetadataReadError("Не удалось обработать JPEG. Проверь, что документ открывается как JPEG.") from error

AUDIO_FORMATS = {
    "mp3": ".mp3",
    "mov": ".m4a",
    "flac": ".flac",
    "ogg": ".ogg",
    "wav": ".wav",
}

INPUT_OPTIONS = [
    "-v", "error",
    "-protocol_whitelist", "file",
    "-format_whitelist", ",".join((*AUDIO_FORMATS, "matroska")),
]

SUPPORTED = "Очистка доступна для JPEG, PNG, WebP, GIF, PDF, DOCX, XLSX, PPTX, ODT, ODS, ODP, MP3, M4A, FLAC, Ogg/Opus, WAV, MP4, MOV, MKV и WebM."


def run_media(args: list[str]) -> bytes:
    try:
        result = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=90,
        )
    except FileNotFoundError as error:
        raise MetadataReadError(
            "Для очистки аудио и видео нужны FFmpeg и ffprobe на компьютере бота."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise MetadataReadError("Обработка заняла слишком много времени.") from error
    except subprocess.CalledProcessError as error:
        raise MetadataReadError(
            "Формат не поддерживается или файл повреждён. " + SUPPORTED
        ) from error

    return result.stdout


def clean_copy(source: Path) -> tuple[Path, str]:
    with source.open("rb") as stream:
        header = stream.read(128)

    if header.startswith(b"\xff\xd8\xff"):
        target = source.with_name("clean.jpg")
        clean_jpeg(source, target)
        return target, "Копия JPEG без EXIF."
    if header.startswith(b"%PDF-"):
        return clean_pdf(source)
    if header.startswith(b"PK\x03\x04"):
        return clean_package(source)
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return clean_picture(source, ".png")
    if header.startswith((b"GIF87a", b"GIF89a")):
        return clean_picture(source, ".gif")
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return clean_picture(source, ".webp")

    raw = run_media([
        "ffprobe", *INPUT_OPTIONS,
        "-show_entries",
        "format=format_name:format_tags=major_brand:stream=codec_type,codec_name:stream_disposition=attached_pic",
        "-of", "json",
        "-i", str(source),
    ])

    info = json.loads(raw)
    streams = info.get("streams", [])
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    names = info.get("format", {}).get("format_name", "").split(",")
    video = any(s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
                for s in streams)
    if video:
        if "mov" in names:
            brand = info["format"].get("tags", {}).get("major_brand", "").strip()
            suffix = ".mov" if brand == "qt" else ".mp4"
        elif "matroska" in names:
            # FFprobe groups WebM and Matroska together. EBML declares the document type.
            suffix = ".webm" if b"\x42\x82\x84webm" in header else ".mkv"
        else:
            raise MetadataReadError(SUPPORTED)
        if any(s.get("codec_type") not in {"video", "audio", "subtitle"} or
               s.get("disposition", {}).get("attached_pic") for s in streams):
            raise MetadataReadError("У этого видео есть вложения или служебные дорожки. Очистка пропущена.")
        mapping = "0"
        caption = "Удалены описательные теги контейнера и дорожек, а также главы. Видео и звук скопированы без перекодирования."
    else:
        extension = next((AUDIO_FORMATS[name] for name in names if name in AUDIO_FORMATS), None)
        if not audio or extension is None:
            raise MetadataReadError(SUPPORTED)
        if any(s.get("codec_type") != "audio" and not s.get("disposition", {}).get("attached_pic")
               for s in streams):
            raise MetadataReadError("В файле есть дополнительные дорожки. Очистка этой копии недоступна.")
        suffix = extension
        if suffix == ".ogg" and all(s.get("codec_name") == "opus" for s in audio):
            suffix = ".opus"
        mapping = "0:a"
        caption = "Аудиокопия без исходных описательных тегов, глав и обложки."

    target = source.with_name("clean" + suffix)
    run_media([
        "ffmpeg", "-nostdin", "-n", *INPUT_OPTIONS,
        "-i", str(source),
        "-map", mapping,
        "-c", "copy",
        "-map_metadata", "-1",
        "-map_metadata:s", "-1",
        "-map_chapters", "-1",
        "-fflags", "+bitexact",
        str(target),
    ])
    return target, caption
