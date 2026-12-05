import asyncio
import os
import re
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, FSInputFile, Audio, Document, Video, Voice
from aiohttp import ClientError

from metabot.cleaning import SUPPORTED, clean_copy
from metabot.comparison import compare_files, report_pages
from metabot.errors import MetadataReadError
from metabot.display import cleaned_name, format_size
from metabot.filters import FileFilter, parse_options
from metabot.metadata import FileCard, extract_metadata, format_card
from metabot.stats import FormatStats, format_stats
from metabot.storage import (
    PAGE_SIZE, HistoryItem, get_card, finish_history_clear, init_db, list_files, prepare_history_clear, save_card,
)


DOWNLOAD_LIMIT = 20 * 1024 * 1024
DOWNLOAD_LIMIT_MESSAGE = "Файл превышает лимит скачивания Telegram Bot API (20 МБ)."
dp = Dispatcher()
FILTER_HELP = (
    "Поиск по своим файлам. Условия можно сочетать. Размер — в байтах.\n"
    "/filter format=pdf author=DemoTeam max_size=100000\n"
    '/filter author="Учебная группа"\n'
    '/filter author="" — файлы без автора\n'
    "/filter format=docx modified=2026-01-15\n"
    "/filter created=2026-01-01..2026-01-31 min_size=1000\n"
    "Поддерживаются открытые границы дат. Для следующей страницы добавь page=2.\n"
    "/stats принимает те же условия."
)


@dp.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer(
        "Пришли файл как документ: я покажу его размер и доступные встроенные свойства.\n"
        "/files — история, /filter — поиск, /stats — статистика.\n"
        "/file 12 — открыть карточку по личному номеру.\n"
        "/compare 1 2 — сравнить файлы по личным номерам.\n"
        "/clean — получить очищенную копию файла. Ответь этой командой на своё вложение.\n"
        "/clear_history — очистить историю."
    )


def file_lines(items: list[HistoryItem]) -> list[str]:
    lines = []
    for item in items:
        name = " ".join(item.name.split())[:100]
        lines.append(
            f"Файл №{item.id} · {name} · {format_size(item.size_bytes)} · "
            f"{item.uploaded_at[:10]} UTC · /file_{item.id}"
        )
    return lines


def stats_text(groups: list[FormatStats], page: int) -> str:
    start = (page - 1) * PAGE_SIZE
    current = groups[start:start + PAGE_SIZE]
    if not current:
        return "На этой странице нет форматов."
    count = sum(group.count for group in groups)
    total = sum(group.total_bytes for group in groups)
    lines = [f"Файлов: {count} · общий размер: {format_size(total)}"]
    for group in current:
        label = " ".join(group.format.split())[:100]
        lines.append(
            f"{label} · файлов: {group.count} · сумма: {format_size(group.total_bytes)}"
        )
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


class ClearChoice(CallbackData, prefix="clear_history"):
    token: str
    delete: bool


@dp.message(Command("clear_history"))
async def ask_to_clear_history(message: Message, db_path: Path) -> None:
    if message.chat.type != "private" or message.from_user is None:
        await message.answer("Открой личный чат с ботом и отправь /clear_history.")
        return
    try:
        request = await asyncio.to_thread(prepare_history_clear, db_path, message.from_user.id)
    except sqlite3.Error:
        await message.answer("Не удалось открыть историю. Попробуй позже.")
        return
    if request is None:
        await message.answer("История уже пуста.")
        return
    token, count = request
    buttons = [
        InlineKeyboardButton(text=label, callback_data=ClearChoice(token=token, delete=delete).pack())
        for label, delete in (("Очистить", True), ("Отмена", False))
    ]
    await message.answer(
        f"Записей к удалению: {count}. Очистить их из твоей истории? Сообщения в чате сохранятся.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[buttons]),
    )


@dp.callback_query(ClearChoice.filter())
async def complete_history_clear(query: CallbackQuery, callback_data: ClearChoice, db_path: Path) -> None:
    message = query.message
    if not isinstance(message, Message) or message.chat.type != "private" or message.chat.id != query.from_user.id:
        await query.answer("Открой свою историю в личном чате.")
        return
    try:
        removed = await asyncio.to_thread(
            finish_history_clear, db_path, query.from_user.id, callback_data.token, delete=callback_data.delete,
        )
    except sqlite3.Error:
        await query.answer("Не удалось открыть историю. Попробуй ещё раз.")
        return
    if removed is None:
        await query.answer("Этот запрос уже недействителен.")
        return
    await query.answer()
    text = f"Удалено записей: {removed}." if callback_data.delete else "Очистка отменена."
    await message.edit_text(text)

@dp.message(Command("file", re.compile(r"^file_[0-9]{1,19}$")))
async def show_file(message: Message, command: CommandObject, db_path: Path) -> None:
    if message.chat.type != "private" or message.from_user is None:
        await message.answer("Открой личный чат с ботом для просмотра файла.")
        return
    arg = (command.args or "").strip()
    if command.command.startswith("file_"):
        arg = "" if arg else command.command.removeprefix("file_")
    if not (arg.isascii() and arg.isdecimal() and len(arg) <= 19 and 1 <= int(arg) < 2**63):
        await message.answer("Укажи личный номер из /files. Например: /file 12.")
        return
    number = int(arg)
    try:
        card = await asyncio.to_thread(get_card, db_path, message.from_user.id, number)
    except sqlite3.Error:
        await message.answer("Не удалось открыть историю. Попробуй позже.")
        return
    if card is None:
        await message.answer("Такого номера в твоей истории нет.")
        return
    for page in report_pages([f"Файл №{number}", *format_card(card).splitlines()]):
        await message.answer(page)


@dp.message(Command("compare"))
async def compare(message: Message, command: CommandObject, db_path: Path) -> None:
    if message.chat.type != "private" or message.from_user is None:
        await message.answer("Для сравнения открой личный чат с ботом.")
        return
    try:
        lines = await asyncio.to_thread(compare_files, db_path, message.from_user.id, command.args or "")
    except ValueError as error:
        await message.answer(str(error))
        return
    except sqlite3.Error:
        await message.answer("Не удалось открыть историю. Попробуй позже.")
        return
    for page in report_pages(lines):
        await message.answer(page)


# Крупный JPEG при декодировании занимает в памяти больше места, чем на диске.
clean_lock = asyncio.Lock()


def attachment(message: Message) -> Document | Audio | Video | Voice | None:
    return message.document or message.audio or message.video or message.voice


def upload_name(item: Document | Audio | Video | Voice) -> str:
    if isinstance(item, (Document, Audio, Video)) and item.file_name:
        return item.file_name

    suffixes = {
        "video/mp4": ".mp4",
        "video/quicktime": ".mov",
        "video/webm": ".webm",
        "video/x-matroska": ".mkv",
        "audio/mpeg": ".mp3",
        "audio/mp4": ".m4a",
        "audio/x-m4a": ".m4a",
        "audio/ogg": ".ogg",
        "audio/flac": ".flac",
        "audio/wav": ".wav",
    }
    mime = (item.mime_type or "").lower().split(";", 1)[0]
    base = "аудио" if isinstance(item, (Audio, Voice)) else "без имени"
    if isinstance(item, Video):
        base = "видео"
    return base + suffixes.get(mime, "")


@dp.message(Command("clean"))
async def clean(message: Message, bot: Bot) -> None:
    if message.chat.type != "private" or message.from_user is None:
        await message.answer("Для очистки открой личный чат с ботом.")
        return

    item = attachment(message)

    if item is None:
        reply = message.reply_to_message
        if reply and reply.from_user and reply.from_user.id == message.from_user.id:
            item = attachment(reply)

    if item is None:
        await message.answer(
            "Ответь /clean на свой файл или пришли его с подписью /clean. "
            + SUPPORTED
        )
        return

    if item.file_size is not None and item.file_size > DOWNLOAD_LIMIT:
        await message.answer(f"{DOWNLOAD_LIMIT_MESSAGE} Для очистки пришли файл меньшего размера.")
        return

    try:
        with TemporaryDirectory() as folder:
            source = Path(folder) / "original"
            await bot.download(item, destination=source)

            async with clean_lock:
                target, caption = await asyncio.to_thread(clean_copy, source)

            original = item.file_name if isinstance(item, (Document, Audio, Video)) else None
            filename = cleaned_name(original, target.suffix)
            await message.answer_document(
                FSInputFile(target, filename=filename),
                caption=caption,
            )
    except MetadataReadError as error:
        await message.answer(str(error))
    except (TelegramAPIError, ClientError, OSError) as error:
        if isinstance(error, TelegramBadRequest) and "file is too big" in error.message.lower():
            await message.answer(f"{DOWNLOAD_LIMIT_MESSAGE} Для очистки пришли файл меньшего размера.")
        else:
            await message.answer("Не удалось скачать файл или отправить копию. Попробуй ещё раз.")

@dp.message(F.document | F.audio | F.video | F.voice)
async def handle_document(message: Message, bot: Bot, db_path: Path) -> None:
    document = attachment(message)
    if document is None:
        return

    name = upload_name(document)
    if document.file_size is not None and document.file_size > DOWNLOAD_LIMIT:
        card = FileCard(name, document.file_size, note=f"{DOWNLOAD_LIMIT_MESSAGE} Доступны только базовые сведения.")
    else:
        try:
            with TemporaryDirectory() as folder:
                suffix = Path(name).suffix.lower()
                if not (suffix[1:].isascii() and suffix[1:].isalnum() and len(suffix) <= 12):
                    suffix = ""
                path = Path(folder) / ("upload" + suffix)
                await bot.download(document, destination=path)
                card = await asyncio.to_thread(extract_metadata, path, name)
        except (TelegramAPIError, ClientError, OSError) as error:
            note = "Не удалось получить или открыть файл. Попробуй отправить его ещё раз."
            if isinstance(error, TelegramBadRequest) and "file is too big" in error.message.lower():
                note = DOWNLOAD_LIMIT_MESSAGE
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
    for page in report_pages(reply.splitlines()):
        await message.answer(page)


@dp.message()
async def explain_upload(message: Message) -> None:
    await message.answer(
        "Пришли документ или медиафайл. "
        "Для фотографий выбери «Файл», чтобы сохранить оригинал."
    )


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
