from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from metabot.filters import FileFilter
from metabot.storage import history_conditions, history_connection


@dataclass(frozen=True)
class FormatStats:
    format: str
    count: int
    total_bytes: int
    mean_bytes: float


def format_stats(path: Path, user_id: int, filters: FileFilter = FileFilter()) -> list[FormatStats]:
    where, values = history_conditions(user_id, filters)
    with history_connection(path) as connection:
        rows = connection.execute(f"""
            SELECT format_label(format, extension), size_bytes
            FROM files WHERE {where}
        """, values).fetchall()
    if not rows:
        return []
    frame = pd.DataFrame.from_records(rows, columns=["format", "size_bytes"])
    grouped = frame.groupby("format", as_index=False).agg(
        count=("size_bytes", "size"),
        total_bytes=("size_bytes", "sum"),
        mean_bytes=("size_bytes", "mean"),
    )
    return [
        FormatStats(str(label), int(count), int(total), float(mean))
        for label, count, total, mean in grouped.itertuples(index=False, name=None)
    ]
