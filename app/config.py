import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

MODEL_NAME = os.getenv("OPENAI_MODEL", "gpt-4o")

# Comma-separated list of per-user access tokens. Empty disables auth, which is
# what you want for a local run; set it on any shared deployment.
ACCESS_TOKENS = {t.strip() for t in os.getenv("ACCESS_TOKENS", "").split(",") if t.strip()}

# SQLite file holding every conversation thread. Point it at a mounted volume
# in production (e.g. /data/checkpoints.db) or threads vanish on each deploy.
# Railway exposes an attached volume's mount path itself, so a volume alone is
# enough there; CHECKPOINT_DB still wins when set.
_VOLUME = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
CHECKPOINT_DB = os.getenv("CHECKPOINT_DB") or str(
    Path(_VOLUME) / "checkpoints.db" if _VOLUME else PROJECT_ROOT / "data" / "checkpoints.db"
)
ON_RAILWAY = bool(os.getenv("RAILWAY_ENVIRONMENT"))
PERSISTENT_STORAGE = bool(os.getenv("CHECKPOINT_DB") or _VOLUME)


def require_api_key() -> str:
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        raise RuntimeError(
            "OPENAI_API_KEY is missing. Copy .env.example to .env and add your key."
        )
    return key


def get_llm(temperature: float = 0.1, **kwargs) -> ChatOpenAI:
    require_api_key()
    return ChatOpenAI(model=MODEL_NAME, temperature=temperature, **kwargs)
