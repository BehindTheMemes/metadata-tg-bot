import asyncio
from pathlib import Path
from shutil import copyfile
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.types import Document, Update

from metabot.bot import dp
from metabot.storage import init_db


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_history_through_telegram_handlers(tmp_path: Path) -> None:
    asyncio.run(check_history(tmp_path / "test.sqlite3"))


async def check_history(db_path: Path) -> None:
    init_db(db_path)
    downloads: list[Path] = []
    answers = AsyncMock()

    async def download(document: Document, *, destination: Path) -> None:
        downloads.append(destination)
        copyfile(EXAMPLES / document.file_id, destination)

    async with Bot("123456:offline") as bot:
        async def send(user_id: int, sequence: int, *, file: str = "", text: str = "",
                       group: bool = False) -> str:
            content: dict[str, object] = {
                "message_id": sequence, "date": 1796202000,
                "from": {"id": user_id, "first_name": "Ученик", "is_bot": False},
                "chat": {"id": -42 if group else user_id, "type": "group" if group else "private"},
            }
            if file:
                content["document"] = {
                    "file_id": file, "file_unique_id": file, "file_name": file,
                    "file_size": (EXAMPLES / file).stat().st_size,
                }
            else:
                content["text"] = text
            update = Update.model_validate({"update_id": sequence, "message": content})
            answers.reset_mock()
            await dp.feed_update(bot, update, db_path=db_path)
            answers.assert_awaited_once()
            assert answers.await_args is not None
            return str(answers.await_args.args[0])

        with patch.object(bot, "download", side_effect=download), patch("aiogram.types.Message.answer", answers):
            for sequence, name in enumerate(["cam.jpg", "report.pdf", "report.docx", "sample.xyz"], 1):
                reply = await send(1, sequence, file=name)
                assert reply.splitlines()[0] == f"Файл №{sequence}"
                assert not downloads[-1].parent.exists()
            assert (await send(1, 2, file="report.pdf")).splitlines()[0] == "Файл №2"
            assert "пуста" in await send(2, 5, text="/files")
            assert (await send(2, 6, file="empty-report.docx")).splitlines()[0] == "Файл №1"
            assert (await send(2, 7, file="empty-report.pdf")).splitlines()[0] == "Файл №2"

            init_db(db_path)
            history = await send(1, 8, text="/files")
            for number, name in enumerate(("cam.jpg", "report.pdf", "report.docx", "sample.xyz"), 1):
                assert f"Файл №{number} · {name} · " in history
            second_history = await send(2, 9, text="/files")
            for number, name in enumerate(("empty-report.docx", "empty-report.pdf"), 1):
                assert f"Файл №{number} · {name} · " in second_history
                assert f" · {name} · " not in history
            for name in ("report.docx", "report.pdf"):
                assert f" · {name} · " not in second_history
            assert "личный чат" in await send(1, 10, text="/files", group=True)
            assert "номер страницы" in await send(1, 11, text="/files -1")
