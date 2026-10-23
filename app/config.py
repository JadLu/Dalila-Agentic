import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

MODEL_NAME = os.getenv("OPENAI_MODEL", "gpt-4o")

# One model per agent. The conversational agents stay on MODEL_NAME; planning and
# matching carry the hard reasoning (a wrong plan or IR ruins the whole flow), so
# they get the stronger model. Override any of them with MODEL_<AGENT>.
STRONG_MODEL = "gpt-6-sol"
AGENT_MODELS = {
    "supervisor": os.getenv("MODEL_SUPERVISOR") or MODEL_NAME,
    "converse": os.getenv("MODEL_CONVERSE") or MODEL_NAME,
    "clarifier": os.getenv("MODEL_CLARIFIER") or STRONG_MODEL,
    "planner": os.getenv("MODEL_PLANNER") or STRONG_MODEL,
    "matcher": os.getenv("MODEL_MATCHER") or STRONG_MODEL,
    "reply": os.getenv("MODEL_REPLY") or MODEL_NAME,
}

# How sure (0-100) the clarifier must be of the spec before a flow is built;
# below it, Dalila asks questions first. 0 builds immediately (used by the
# pipeline tests).
CLARIFY_THRESHOLD = int(os.getenv("CLARIFY_THRESHOLD", "90"))

# Model families that only accept the default temperature: sending any other
# value (even 0) is a 400 error, so the parameter must be left out entirely.
FIXED_TEMPERATURE_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")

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


def get_llm(agent: str, temperature: float = 0.1, **kwargs) -> ChatOpenAI:
    require_api_key()
    model = AGENT_MODELS[agent]
    if not model.startswith(FIXED_TEMPERATURE_PREFIXES):
        kwargs["temperature"] = temperature
    return ChatOpenAI(model=model, **kwargs)
