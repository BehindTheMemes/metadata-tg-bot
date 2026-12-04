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