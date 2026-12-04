import json
import subprocess

from pathlib import Path
from struct import error as StructError

from PIL import Image, ImageOps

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
    "-format_whitelist", ",".join(AUDIO_FORMATS),
]

SUPPORTED = "Очистка доступна для JPEG, MP3, M4A, FLAC, Ogg и WAV."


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
            "Для очистки аудио нужны FFmpeg и ffprobe на компьютере бота."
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
        if stream.read(3) == b"\xff\xd8\xff":
            target = source.with_name("clean.jpg")
            clean_jpeg(source, target)
            return target, "Копия JPEG без EXIF."

    raw = run_media([
        "ffprobe", *INPUT_OPTIONS,
        "-show_entries",
        "format=format_name:stream=codec_type,codec_name:stream_disposition=attached_pic",
        "-of", "json",
        "-i", str(source),
    ])

    info = json.loads(raw)
    streams = info.get("streams", [])
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    names = info.get("format", {}).get("format_name", "").split(",")
    suffix = next((AUDIO_FORMATS[name] for name in names if name in AUDIO_FORMATS), None)

    if not audio or suffix is None:
        raise MetadataReadError(SUPPORTED)

    for stream_info in streams:
        if stream_info.get("codec_type") == "audio":
            continue
        if (
            stream_info.get("codec_type") == "video"
            and stream_info.get("disposition", {}).get("attached_pic")
        ):
            continue
        raise MetadataReadError(
            "В файле есть дополнительные дорожки. Очистка этой копии недоступна."
        )

    if suffix == ".ogg" and all(s.get("codec_name") == "opus" for s in audio):
        suffix = ".opus"

    target = source.with_name("clean" + suffix)
    run_media([
        "ffmpeg", "-nostdin", "-n", *INPUT_OPTIONS,
        "-i", str(source),
        "-map", "0:a",
        "-c:a", "copy",
        "-map_metadata", "-1",
        "-map_metadata:s", "-1",
        "-map_chapters", "-1",
        "-fflags", "+bitexact",
        str(target),
    ])
    return target, "Аудиокопия без исходных описательных тегов, глав и обложки."