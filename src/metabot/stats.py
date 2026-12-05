from dataclasses import dataclass
from pathlib import Path

from metabot.filters import FileFilter
from metabot.storage import history_conditions, history_connection


@dataclass(frozen=True)
class FormatStats:
    format: str
    count: int
    total_bytes: int


def format_stats(path: Path, user_id: int, filters: FileFilter = FileFilter()) -> list[FormatStats]:
    where, values = history_conditions(user_id, filters)
    with history_connection(path) as connection:
        rows = connection.execute(f"""
            SELECT format_label(format, extension), size_bytes
            FROM files WHERE {where}
        """, values).fetchall()
    if not rows:
        return []
    # pandas нужен только для непустого статистического отчёта.
    import pandas as pd

    frame = pd.DataFrame.from_records(rows, columns=["format", "size_bytes"])
    grouped = frame.groupby("format", as_index=False).agg(
        count=("size_bytes", "size"),
        total_bytes=("size_bytes", "sum"),
    )
    return [
        FormatStats(str(label), int(count), int(total))
        for label, count, total in grouped.itertuples(index=False, name=None)
    ]
