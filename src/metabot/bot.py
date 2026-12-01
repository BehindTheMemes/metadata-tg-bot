import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandStart
from aiogram.types import Message
from aiohttp import ClientError

from metabot.metadata import FileCard, extract_metadata, format_card


DOWNLOAD_LIMIT = 4 * 1024 * 1024 * 1024
dp = Dispatcher()


@dp.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer("Пришли файл как документ. Для JPEG я также прочитаю разрешение и EXIF.")


@dp.message(F.document)
async def handle_document(message: Message, bot: Bot) -> None:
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
                card = extract_metadata(path, name)
        except (TelegramAPIError, ClientError, OSError):
            note = "Не удалось получить или открыть файл. Попробуй отправить его ещё раз."
            if document.file_size is None:
                await message.answer(note)
                return
            card = FileCard(name, document.file_size, note=note)
    await message.answer(format_card(card))


@dp.message()
async def explain_upload(message: Message) -> None:
    await message.answer("Выбери скрепку → Файл и отправь оригинал как документ.")


async def main() -> None:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("Задай BOT_TOKEN в терминале перед запуском.")
    bot = Bot(token=token)
    print("Бот запущен. Для остановки нажми Ctrl+C.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())