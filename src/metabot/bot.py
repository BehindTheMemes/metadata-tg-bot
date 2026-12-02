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

from metabot.metadata import FileCard, extract_metadata, format_card
from metabot.storage import init_db, list_files, save_card


DOWNLOAD_LIMIT = 4 * 1024 * 1024 * 1024
dp = Dispatcher()


@dp.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer("Пришли файл как документ. Я читаю EXIF у JPEG и свойства PDF и DOCX. История — /files.")


@dp.message(Command("files"))
async def history(message: Message, command: CommandObject, db_path: Path) -> None:
    if message.chat.type != "private" or message.from_user is None:
        await message.answer("Открой личный чат с ботом и отправь /files.")
        return
    argument = (command.args or "1").strip()
    if not (argument.isascii() and argument.isdigit() and len(argument) <= 9 and int(argument) >= 1):
        await message.answer("Укажи номер страницы, например /files 2.")
        return
    page = int(argument)
    try:
        items, has_more = await asyncio.to_thread(list_files, db_path, message.from_user.id, page)
    except sqlite3.Error:
        await message.answer("Не удалось открыть историю. Попробуй позже.")
        return
    if not items:
        await message.answer("История пока пуста. Пришли документ." if page == 1 else "На этой странице нет файлов.")
        return
    lines = [f"Твои файлы · страница {page}"]
    for item in items:
        name = " ".join(item.name.split())[:100]
        lines.append(f"Файл №{item.id} · {name} · {item.size_bytes} байт · {item.uploaded_at[:10]} UTC")
    if has_more:
        lines.append(f"Следующая страница: /files {page + 1}")
    await message.answer("\n".join(lines))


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
