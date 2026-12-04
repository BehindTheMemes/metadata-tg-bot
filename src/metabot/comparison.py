from collections.abc import Iterator
from pathlib import Path
import sqlite3
import json

from metabot.display import format_size
from metabot.storage import history_connection


COMPARE_HELP = "Укажи от 2 до 4 разных номеров из /files. Например: /compare 3 1."
FIELDS = (
    ("format_name", "Формат"), ("size_bytes", "Размер"),
    ("title", "Название"), ("author", "Автор"),
    ("created_at", "Дата создания"), ("modified_at", "Дата изменения"),
    ("width", "Ширина"), ("height", "Высота"),
    ("camera_model", "Модель камеры"), ("taken_at", "Дата съёмки"),
    ("note", "Примечание"),
)


def parse_numbers(arguments: str) -> list[int]:
    parts = arguments.split()
    if not 2 <= len(parts) <= 4:
        raise ValueError(COMPARE_HELP)
    numbers = []
    for part in parts:
        if not (part.isascii() and part.isdecimal() and len(part) <= 19):
            raise ValueError(COMPARE_HELP)
        number = int(part)
        if not 1 <= number <= 2**63 - 1:
            raise ValueError(COMPARE_HELP)
        numbers.append(number)
    if len(set(numbers)) != len(numbers):
        raise ValueError(COMPARE_HELP)
    return numbers


def visible(value: object) -> str:
    if value is None:
        return "не указано"
    text = " ".join(str(value).split())
    return text if len(text) <= 90 else text[:89] + "…"


def compare_files(path: Path, user_id: int, arguments: str) -> list[str]:
    numbers = parse_numbers(arguments)
    marks = ", ".join("?" for _ in numbers)
    with history_connection(path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(f"""
            SELECT file_number, name, format_label(format, extension) AS format_name,
                   size_bytes, title, author, created_at, modified_at,
                   width, height, camera_model, taken_at, note, extra_json
            FROM files WHERE user_id = ? AND file_number IN ({marks})
        """, (user_id, *numbers)).fetchall()

    by_number = {row["file_number"]: row for row in rows}
    missing = [str(n) for n in numbers if n not in by_number]
    if missing:
        raise ValueError("В твоей истории нет файлов с номерами: " + ", ".join(missing))

    lines = [f"Файл №{n} · {visible(by_number[n]['name'])}" for n in numbers]
    common: list[str] = []
    different: list[str] = []
    properties = []
    for number in numbers:
        row = by_number[number]
        fields = {label: row[key] for key, label in FIELDS}

        for label, value in json.loads(row["extra_json"]).items():
            if (
                label in {"Ширина", "Высота"}
                and value.isascii()
                and value.isdecimal()
                and len(value) <= 18
            ):
                value = int(value)
            fields[label] = value

        properties.append(fields)

    labels = dict.fromkeys(label for fields in properties for label in fields)
    for label in labels:
        values = [fields.get(label) for fields in properties]
        if all(value is None for value in values):
            continue

        shown = [visible(value) for value in values]
        if label == "Размер":
            shown = [format_size(by_number[n]["size_bytes"]) for n in numbers]
            if len(set(shown)) < len(set(values)):
                shown = [
                    f"{text} ({value} Б)"
                    for text, value in zip(shown, values, strict=True)
                ]

        if len(set(values)) == 1:
            common.append(f"{label}: {shown[0]}")
        else:
            details = [
                f"№{number}: {text}"
                for number, text in zip(numbers, shown, strict=True)
            ]
            different.append(f"{label} — " + " | ".join(details))
    lines.extend(["Совпадают", *(common or ["Нет общих значений."])])
    lines.extend(["Различаются", *(different or ["Различий по указанным полям нет."])])
    return lines


def report_pages(lines: list[str]) -> Iterator[str]:
    page = ""
    for line in lines:
        if page and len(page) + 1 + len(line) > 1800:
            yield page
            page = ""
        page = f"{page}\n{line}" if page else line
    if page:
        yield page