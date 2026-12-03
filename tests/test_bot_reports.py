import asyncio
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.types import Update

from metabot.bot import dp, history_report
from metabot.filters import FileFilter
from metabot.metadata import FileCard
from metabot.storage import PAGE_SIZE, save_card


def test_private_filter_and_stats_commands(history_db: Path) -> None:
    asyncio.run(check_commands(history_db))


async def check_commands(path: Path) -> None:
    answers = AsyncMock()
    async with Bot("123456:offline") as bot:
        async def send(text: str, user: int = 1, *, group: bool = False) -> str:
            update = Update.model_validate({"update_id": 9, "message": {
                "message_id": 9, "date": 1796202000, "text": text,
                "from": {"id": user, "first_name": "Ученик", "is_bot": False},
                "chat": {"id": -17 if group else user, "type": "group" if group else "private"},
            }})
            answers.reset_mock()
            await dp.feed_update(bot, update, db_path=path)
            answers.assert_awaited_once()
            assert answers.await_args is not None
            return str(answers.await_args.args[0])

        with patch("aiogram.types.Message.answer", answers):
            assert "max_size" in await send("/filter")
            reply = await send('/filter author="Хирьянова К.А." format=docx')
            assert "Файл №5 · review.docx" in reply and "report.docx" not in reply
            assert "Файл №1 · report.pdf" in await send("/filter format=pdf", 2)
            assert "По этим условиям файлов нет" in await send("/filter format=docx", 2)
            stats = await send("/stats")
            assert "Файлов: 6 · общий размер: 2 681 281 Б" in stats
            assert "DOCX · файлов: 3 · сумма: 2 353 148 Б · среднее: 784 382,67 Б" in stats
            assert "PDF · файлов: 2 · сумма: 328 128 Б · среднее: 164 064,00 Б" in stats
            assert "DOCX" not in await send("/stats", 2)
            assert "Файлов: 1" in await send("/stats author=SergeyT format=pdf")
            assert "История пока пуста" in await send("/stats", 3)
            assert "По этим условиям файлов нет" in await send("/stats author=Reviewer")
            assert "странице нет" in await send("/filter format=docx page=2")
            assert "странице нет" in await send("/stats page=2")
            assert "min_size" in await send("/filter min_size=-1")
            assert "личный чат" in await send("/filter format=docx", group=True)
            assert "личный чат" in await send("/stats", group=True)


def test_stats_second_page_keeps_totals(history_db: Path) -> None:
    for index in range(PAGE_SIZE + 1):
        save_card(history_db, user_id=5, chat_id=5, message_id=index + 1, uploaded_at=datetime.now(UTC),
                  card=FileCard(f"file.f{index:02d}", 1))
    first = history_report(history_db, 5, "stats", FileFilter(), 1)
    second = history_report(history_db, 5, "stats", FileFilter(), 2)
    assert first.splitlines()[0] == second.splitlines()[0]
    assert "page=2" in first and "Следующая страница" not in second
    assert f"F{PAGE_SIZE:02d} ·" in second and f"F{PAGE_SIZE:02d} ·" not in first
