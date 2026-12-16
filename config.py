import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    bot_token: str
    bot_username: str
    db_path: Path
    check_interval_seconds: int
    default_user: str


def load_settings() -> Settings:
    base_dir = Path(__file__).resolve().parent
    return Settings(
        bot_token=os.getenv("BOT_TOKEN", "").strip(),
        bot_username=os.getenv("BOT_USERNAME", "pingtask_bot").strip().lstrip("@"),
        db_path=Path(os.getenv("DB_PATH", str(base_dir / "pingtask.db"))),
        check_interval_seconds=int(os.getenv("CHECK_INTERVAL_SECONDS", "15")),
        default_user=os.getenv("DEFAULT_USER", "demo_user").strip(),
    )


settings = load_settings()