from datetime import UTC, datetime
from pathlib import Path
from shutil import copyfile

import pytest

from metabot.metadata import FileCard, extract_metadata
from metabot.storage import init_db, save_card


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture(scope="session")
def example_history(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("examples") / "history.sqlite3"
    init_db(path)
    examples = ("report.pdf", "empty-report.pdf", "report.docx", "empty-report.docx", "review.docx", "sample.xyz")
    uploaded = datetime(2026, 12, 10, tzinfo=UTC)
    for user, names in ((1, examples), (2, ("report.pdf",))):
        for number, name in enumerate(names, 1):
            if name == "sample.xyz":
                # Так этот файл был сохранён в истории до подключения ExifTool.
                card = FileCard(name, (EXAMPLES / name).stat().st_size)
            else:
                card = extract_metadata(EXAMPLES / name, name)
            save_card(path, user_id=user, chat_id=user, message_id=number, uploaded_at=uploaded, card=card)
    return path


@pytest.fixture
def history_db(tmp_path: Path, example_history: Path) -> Path:
    return copyfile(example_history, tmp_path / "history.sqlite3")
