import asyncio
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, Update
from mypy.dmypy_util import send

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

        acknowledgements, edits = AsyncMock(), AsyncMock()

        async def click(data: str, user: int = 1, *, group: bool = False) -> str | None:
            update = Update.model_validate({"update_id": 10, "callback_query": {
                "id": "q", "chat_instance": "test", "data": data,
                "from": {"id": user, "first_name": "Ученик", "is_bot": False},
                "message": {"message_id": 15, "date": 1796202000,
                            "chat": {"id": -17 if group else user, "type": "group" if group else "private"}},
            }})
            acknowledgements.reset_mock()
            edits.reset_mock()
            await dp.feed_update(bot, update, db_path=path)
            acknowledgements.assert_awaited_once()
            return str(edits.await_args.args[0]) if edits.await_args else None

        def choice(label: str) -> str:
            assert answers.await_args is not None
            markup = answers.await_args.kwargs["reply_markup"]
            assert isinstance(markup, InlineKeyboardMarkup)
            for row in markup.inline_keyboard:
                for button in row:
                    if button.text == label and button.callback_data:
                        return button.callback_data
            raise AssertionError(f"Нет кнопки {label}")

        with (patch("aiogram.types.Message.answer", answers),
              patch("aiogram.types.CallbackQuery.answer", acknowledgements),
              patch("aiogram.types.Message.edit_text", edits)):
            assert "Файл №2 · empty-report.pdf" in await send("/compare 2 1")
            assert "нет файлов с номерами: 2" in await send("/compare 1 2", 2)
            assert "личный чат" in await send("/compare 1 2", group=True)
            assert "/compare" in await send("/compare")
            assert "Ответь /clean" in await send("/clean")
            card = await send("/file 3")
            assert "Файл №3" in card and "Имя файла: report.docx" in card
            assert await send("/file_3") == card
            history = await send("/files")
            assert all(f"/file_{n}" in history for n in range(1, 7))
            assert "нет" in await send("/file_3", 2)
            assert "личный чат" in await send("/file_3", group=True)
            assert "Автор:" in card and "Формат: DOCX" in card
            assert "нет" in await send("/file 3", 2)
            assert "личный чат" in await send("/file 3", group=True)
            assert "Укажи" in await send("/file -1")
            assert "Укажи" in await send("/file 99999999999999999999")
            help_text = await send("/filter")
            bad_quotes = await send('/filter author="текст')
            assert "max_size" in help_text and "DemoTeam" in help_text
            for text in (help_text, bad_quotes):
                assert 'author="Учебная группа"' in text
                assert "Хирьянова" not in text and "SergeyT" not in text
            reply = await send('/filter author="Хирьянова К.А." format=docx')
            assert "/file_5" in reply and "/file_1" not in reply
            assert "Файл №5 · review.docx" in reply and "report.docx" not in reply
            assert "Файл №1 · report.pdf" in await send("/filter format=pdf", 2)
            assert "По этим условиям файлов нет" in await send("/filter format=docx", 2)
            stats = await send("/stats")
            assert "Файлов: 6 · общий размер: 2,68 МБ" in stats
            assert "DOCX · файлов: 3 · сумма: 2,35 МБ" in stats
            assert "PDF · файлов: 2 · сумма: 328,13 КБ" in stats
            assert "среднее" not in stats
            assert "DOCX" not in await send("/stats", 2)
            assert "Файлов: 1" in await send("/stats author=SergeyT format=pdf")
            assert "История пока пуста" in await send("/stats", 3)
            assert "По этим условиям файлов нет" in await send("/stats author=Reviewer")
            assert "странице нет" in await send("/filter format=docx page=2")
            assert "странице нет" in await send("/stats page=2")
            assert "min_size" in await send("/filter min_size=-1")
            assert "личный чат" in await send("/filter format=docx", group=True)
            assert "личный чат" in await send("/stats", group=True)
            assert "/clear_history" in await send("/start")
            assert "личный чат" in await send("/clear_history", group=True)
            assert "История уже пуста" in await send("/clear_history", 3)
            assert "Записей к удалению: 6" in await send("/clear_history")
            cancel, confirm = choice("Отмена"), choice("Очистить")
            assert await click(confirm, 2) is None
            assert await click(confirm, group=True) is None
            assert await click(cancel) == "Очистка отменена."
            assert await click(confirm) is None
            assert "Файлов: 6" in await send("/stats")
            assert "Записей к удалению: 6" in await send("/clear_history")
            confirm = choice("Очистить")
            assert await click(confirm) == "Удалено записей: 6."
            assert await click(confirm) is None
            assert "нет" in await send("/file 3")
            assert "История пока пуста" in await send("/files")
            assert "условиям файлов нет" in await send("/filter format=docx")
            assert "История пока пуста" in await send("/stats")
            assert "Файл №1 · report.pdf" in await send("/files", 2)
            assert "Файлов: 1" in await send("/stats", 2)
            


def test_stats_second_page_keeps_totals(history_db: Path) -> None:
    for index in range(PAGE_SIZE + 1):
        save_card(history_db, user_id=5, chat_id=5, message_id=index + 1, uploaded_at=datetime.now(UTC),
                  card=FileCard(f"file.f{index:02d}", 1))
    first = history_report(history_db, 5, "stats", FileFilter(), 1)
    second = history_report(history_db, 5, "stats", FileFilter(), 2)
    assert first.splitlines()[0] == second.splitlines()[0]
    assert "page=2" in first and "Следующая страница" not in second
    assert f"F{PAGE_SIZE:02d} ·" in second and f"F{PAGE_SIZE:02d} ·" not in first
