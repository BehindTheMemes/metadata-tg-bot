import asyncio
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message
from aiohttp import ClientError

from metabot.filters import FileFilter, parse_options
from metabot.metadata import FileCard, extract_metadata, format_card
from metabot.stats import FormatStats, format_stats
from metabot.storage import PAGE_SIZE, HistoryItem, init_db, list_files, save_card


DOWNLOAD_LIMIT = 4 * 1024 * 1024 * 1024
dp = Dispatcher()
FILTER_HELP = (
    "Поиск по своим файлам. Условия можно сочетать. Размер — в байтах.\n"
    "/filter format=pdf author=SergeyT max_size=100000\n"
    '/filter author="Хирьянова К.А."\n'
    '/filter author="" — файлы без автора\n'
    "/filter format=docx modified=2026-12-03\n"
    "/filter created=2026-11-01..2026-12-01 min_size=1000\n"
    "Поддерживаются открытые границы дат. Для следующей страницы добавь page=2.\n"
    "/stats принимает те же условия."
)


@dp.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer(
        "Пришли файл как документ. Я читаю EXIF у JPEG и свойства PDF и DOCX.\n"
        "/files — история, /filter — поиск, /stats — статистика."
    )


def file_lines(items: list[HistoryItem]) -> list[str]:
    lines = []
    for item in items:
        name = " ".join(item.name.split())[:100]
        lines.append(f"Файл №{item.id} · {name} · {item.size_bytes} байт · {item.uploaded_at[:10]} UTC")
    return lines


def stats_text(groups: list[FormatStats], page: int) -> str:
    start = (page - 1) * PAGE_SIZE
    current = groups[start:start + PAGE_SIZE]
    if not current:
        return "На этой странице нет форматов."
    count = sum(group.count for group in groups)
    total = sum(group.total_bytes for group in groups)
    lines = [f"Файлов: {count} · общий размер: {total:,} Б".replace(",", " ")]
    for group in current:
        label = " ".join(group.format.split())[:100]
        size = f"{group.total_bytes:,}".replace(",", " ")
        mean = f"{group.mean_bytes:,.2f}".replace(",", " ").replace(".", ",")
        lines.append(f"{label} · файлов: {group.count} · сумма: {size} Б · среднее: {mean} Б")
    if start + PAGE_SIZE < len(groups):
        lines.append(f"Следующая страница: повтори команду с page={page + 1}.")
    return "\n".join(lines)


def history_report(path: Path, user_id: int, action: str, filters: FileFilter, page: int) -> str:
    if action == "stats":
        groups = format_stats(path, user_id, filters)
        if groups:
            return stats_text(groups, page)
    else:
        items, has_more = list_files(path, user_id, page, filters=filters)
        if items:
            title = "Твои файлы" if action == "files" else "Результаты поиска"
            lines = [f"{title} · страница {page}", *file_lines(items)]
            if has_more:
                next_page = f"/files {page + 1}" if action == "files" else f"повтори команду с page={page + 1}."
                lines.append(f"Следующая страница: {next_page}")
            return "\n".join(lines)
    if page > 1:
        return "На этой странице нет файлов."
    if filters == FileFilter():
        return "История пока пуста. Пришли документ."
    return "По этим условиям файлов нет."


@dp.message(Command("files", "filter", "stats"))
async def history(message: Message, command: CommandObject, db_path: Path) -> None:
    action = command.command
    if message.chat.type != "private" or message.from_user is None:
        await message.answer(f"Открой личный чат с ботом и отправь /{action}.")
        return
    arguments = (command.args or "").strip()
    user_id = message.from_user.id
    if action == "files":
        argument = arguments or "1"
        if not (argument.isascii() and argument.isdigit() and len(argument) <= 9 and int(argument) >= 1):
            await message.answer("Укажи номер страницы, например /files 2.")
            return
        filters, page = FileFilter(), int(argument)
    else:
        if action == "filter" and not arguments:
            await message.answer(FILTER_HELP)
            return
        try:
            filters, page = parse_options(arguments)
        except ValueError as error:
            await message.answer(str(error))
            return

    try:
        text = await asyncio.to_thread(history_report, db_path, user_id, action, filters, page)
    except sqlite3.Error:
        text = "Не удалось открыть историю. Попробуй позже."
    await message.answer(text)


@dp.message(F.document)
async def handle_document(message: Message, bot: Bot, db_path: Path) -> None:
    document = message.document
    if document is None:
        return
    name = document.file_name or "без имени"
    if document.file_size is not None and document.file_size > DOWNLOAD_LIMIT:
        card = FileCard(name, document.file_size, note="Файл превышает лимит скачивания 4 ГБ.")
    else:
        try:
            with TemporaryDirectory() as folder:
                path = Path(folder) / "upload"
                await bot.download(document, destination=path)
                card = await asyncio.to_thread(extract_metadata, path, name)
        except (TelegramAPIError, ClientError, OSError) as error:
            note = "Не удалось получить или открыть файл. Попробуй отправить его ещё раз."
            if isinstance(error, TelegramBadRequest) and "file is too big" in error.message.lower():
                note = "Telegram отклонил скачивание из-за размера файла. Доступны базовые поля."
            if document.file_size is None:
                await message.answer(note)
                return
            card = FileCard(name, document.file_size, note=note)
    reply = format_card(card)
    if message.from_user is not None and message.sender_chat is None:
        try:
            file_number = await asyncio.to_thread(
                save_card, db_path, user_id=message.from_user.id, chat_id=message.chat.id,
                message_id=message.message_id, uploaded_at=message.date, card=card,
            )
            reply = f"Файл №{file_number}\n{reply}"
        except sqlite3.Error:
            reply += "\nНе удалось сохранить сведения о файле в историю."
    await message.answer(reply)


@dp.message()
async def explain_upload(message: Message) -> None:
    await message.answer("Выбери скрепку → Файл и отправь оригинал как документ.")


async def main() -> None:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("Задай BOT_TOKEN в терминале перед запуском.")
    db_path = Path("metabot.sqlite3").resolve()
    init_db(db_path)
    bot = Bot(token=token)
    print("Бот запущен. Для остановки нажми Ctrl+C.")
    await dp.start_polling(bot, db_path=db_path)


if __name__ == "__main__":
    asyncio.run(main())
