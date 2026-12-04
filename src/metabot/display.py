from decimal import Decimal
from pathlib import PureWindowsPath


def format_size(byte_count: int) -> str:
    """Показать размер в десятичных единицах: 1 КБ = 1000 Б."""
    size = Decimal(byte_count)
    units = ("Б", "КБ", "МБ", "ГБ", "ТБ", "ПБ", "ЭБ")
    index = 0

    while index + 1 < len(units) and round(size, 2) >= 1000:
        size /= 1000
        index += 1

    number = f"{size:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{number} {units[index]}"


def cleaned_name(original: str | None, output_suffix: str = ".jpg") -> str:
    path = PureWindowsPath(original or "")
    stem = "".join(
        char for char in path.stem
        if char.isprintable() and char not in '<>:"|?*'
    ).strip(" .")
    stem = stem.encode("utf-8")[:220].decode("utf-8", errors="ignore") or "file"

    aliases = {
        ".jpg": {".jpg", ".jpeg", ".jpe", ".jfif"},
        ".opus": {".opus", ".ogg"},
    }
    allowed = aliases.get(output_suffix, {output_suffix})
    suffix = path.suffix if path.suffix.lower() in allowed else output_suffix
    return f"{stem}_cleaned{suffix}"