import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher
import uvicorn
from fastapi import FastAPI

from api.routes import router as api_router
from bot.handlers import router as bot_router
from config import settings
from db import init_db
from services.notify_service import dispatch_due_notifications


async def deadline_loop(bot: Bot) -> None:
    while True:
        await asyncio.sleep(settings.check_interval_seconds)
        try:
            now = datetime.now()
            now_str = now.strftime("%Y-%m-%dT%H:%M")
            pre_window_str = (now + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M")
            await dispatch_due_notifications(bot=bot, now_str=now_str, pre_window_str=pre_window_str)
        except Exception as exc:
            print(f"[deadline_loop] error: {exc}")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    bot = Bot(token=settings.bot_token)
    dp = Dispatcher()
    dp.include_router(bot_router)

    polling_task = asyncio.create_task(dp.start_polling(bot))
    worker_task = asyncio.create_task(deadline_loop(bot))
    try:
        yield
    finally:
        polling_task.cancel()
        worker_task.cancel()
        await bot.session.close()


app = FastAPI(title="PingTask", lifespan=lifespan)
app.include_router(api_router)


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=False)