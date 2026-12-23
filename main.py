"""Entry point: python main.py"""
import asyncio
import logging
import sys

from aiogram import Bot

from studio.app import App
from studio.bot import build_dispatcher
from studio.config import Config
from studio.worker import Worker

log = logging.getLogger("anime-studio")


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = Config.from_env()
    if not cfg.bot_token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set. Get a token from @BotFather and add it to the environment.")
    app = App(cfg)
    bot = Bot(token=cfg.bot_token)
    worker = Worker(app, bot)
    dp = build_dispatcher(app, worker)
    task = asyncio.create_task(worker.run())
    log.info("Anime Studio AI started")
    try:
        await dp.start_polling(bot)
    finally:
        task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
