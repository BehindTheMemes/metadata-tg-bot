import shlex
from dataclasses import dataclass
from datetime import date


DateRange = tuple[str | None, str | None]
OPTION_NAMES = {"format", "author", "min_size", "max_size", "created", "modified", "page"}


@dataclass(frozen=True)
class FileFilter:
    format: str | None = None
    author: str | None = None
    min_size: int | None = None
    max_size: int | None = None
    created: DateRange | None = None
    modified: DateRange | None = None


def format_label(detected: str | None, extension: str) -> str:
    value = (detected or extension).strip().lstrip(".").upper()
    if value in {"JPG", "JPE", "JFIF"}:
        return "JPEG"
    return value or "Без расширения"


def parse_day(value: str) -> str:
    try:
        result = date.fromisoformat(value).isoformat()
    except ValueError:
        result = ""
    if not result or result != value:
        raise ValueError("Дата должна существовать и иметь вид ГГГГ-ММ-ДД.")
    return result


def date_range(value: str) -> DateRange:
    left, separator, right = value.partition("..")
    if not separator:
        day = parse_day(value)
        return day, day
    start = parse_day(left) if left else None
    end = parse_day(right) if right else None
    if start is None and end is None:
        raise ValueError("Укажи хотя бы одну границу диапазона дат.")
    if start and end and start > end:
        raise ValueError("Начальная дата позже конечной.")
    return start, end


def number(value: str, key: str, low: int, high: int) -> int:
    digits = value.lstrip("0") or "0"
    if value.isascii() and value.isdecimal() and len(digits) <= len(str(high)):
        parsed = int(digits)
        if low <= parsed <= high:
            return parsed
    raise ValueError(f"Параметр {key} должен быть целым числом от {low} до {high}.")


def parse_options(arguments: str) -> tuple[FileFilter, int]:
    try:
        tokens = shlex.split(arguments)
    except ValueError as error:
        raise ValueError('Проверь кавычки. Пример: author="Учебная группа"') from error
    options: dict[str, str] = {}
    for token in tokens:
        key, separator, value = token.partition("=")
        key = key.lower()
        if not separator or key not in OPTION_NAMES:
            raise ValueError("Используй параметры вида ключ=значение. Подсказка: /filter")
        if key in options:
            raise ValueError(f"Параметр {key} указан дважды.")
        if not value.strip() and key != "author":
            raise ValueError(f"У параметра {key} пропущено значение.")
        options[key] = value.strip()

    minimum = number(options["min_size"], "min_size", 0, 2**63 - 1) if "min_size" in options else None
    maximum = number(options["max_size"], "max_size", 0, 2**63 - 1) if "max_size" in options else None
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("min_size превышает max_size.")
    criteria = FileFilter(
        format=options.get("format"),
        author=options.get("author"),
        min_size=minimum,
        max_size=maximum,
        created=date_range(options["created"]) if "created" in options else None,
        modified=date_range(options["modified"]) if "modified" in options else None,
    )
    page = number(options.get("page", "1"), "page", 1, 999_999_999)
    return criteria, page
