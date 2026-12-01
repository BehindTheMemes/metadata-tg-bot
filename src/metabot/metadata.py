from dataclasses import dataclass
from pathlib import Path


@dataclass
class FileCard:
    name: str
    size_bytes: int

    @property
    def extension(self) -> str:
        return Path(self.name).suffix.lower()


def extract_metadata(path: Path, original_name: str) -> FileCard:
    return FileCard(name=original_name, size_bytes=path.stat().st_size)