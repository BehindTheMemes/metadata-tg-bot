import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.types import Document, FSInputFile, Update
from PIL import Image

from metabot.bot import dp
from metabot.storage import init_db, list_files


def test_clean_by_reply_and_caption(tmp_path: Path) -> None:
    asyncio.run(check_upload(tmp_path / "history.sqlite3"))


async def check_upload(path: Path) -> None:
    init_db(path)
    sent_paths: list[Path] = []
    user = {"id": 17, "first_name": "Ученик", "is_bot": False}
    chat = {"id": 17, "type": "private"}
    doc = {"file_id": "photo", "file_unique_id": "unique", "file_name": "пример.jpg"}

    async def download(document: Document, *, destination: Path) -> None:
        assert document.file_id == "photo"
        tags = Image.Exif()
        tags[272] = "Demo Camera"
        Image.new("RGB", (10, 6)).save(destination, format="JPEG", exif=tags)

    async def send_copy(file: FSInputFile, *, caption: str) -> None:
        result = Path(file.path)
        assert file.filename == "пример_cleaned.jpg" and "без EXIF" in caption
        with Image.open(result) as img:
            assert img.size == (10, 6) and not img.getexif()
        sent_paths.append(result)

    original = {"message_id": 1, "date": 1796202000, "from": user, "chat": chat, "document": doc}
    cases = (
        {"text": "/clean", "reply_to_message": original},
        {"caption": "/clean", "document": doc},
    )
    async with Bot("123456:offline") as bot:
        with (patch.object(bot, "download", side_effect=download),
              patch("aiogram.types.Message.answer_document", new=AsyncMock(side_effect=send_copy))):
            for number, content in enumerate(cases, 2):
                update = Update.model_validate({"update_id": number, "message": {
                    "message_id": number, "date": 1796202000, "from": user, "chat": chat, **content,
                }})
                await dp.feed_update(bot, update, db_path=path)
    assert len(sent_paths) == 2
    assert all(not result.parent.exists() for result in sent_paths)
    assert list_files(path, 17) == ([], False)