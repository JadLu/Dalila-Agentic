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

# The error monitor (app/agents/monitor.py): triages failing lint passes and
# writes them to Supabase. Kept out of AGENT_MODELS so /api/health never mentions
# it. ERROR_LOG=off stops recording (tests that must not write).
MONITOR_MODEL = os.getenv("MODEL_MONITOR") or MODEL_NAME
ERROR_LOG = os.getenv("ERROR_LOG", "on").strip().lower()

# How sure (0-100) the clarifier must be of the spec before a flow is built;
# below it, Dalila asks questions first. 0 builds immediately (used by the
# pipeline tests).
CLARIFY_THRESHOLD = int(os.getenv("CLARIFY_THRESHOLD", "90"))

# Model families that only accept the default temperature: sending any other
# value (even 0) is a 400 error, so the parameter must be left out entirely.
FIXED_TEMPERATURE_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")

# Comma-separated service tokens: who may use this server at all. A token shipped
# inside the extension is not a secret, so it is a gate, not an identity; who
# owns a conversation is the session (below). Empty opens the API (local only).
ACCESS_TOKENS = {t.strip() for t in os.getenv("ACCESS_TOKENS", "").split(",") if t.strip()}

# Conversation threads. Production: a Postgres database of its own (Railway),
# never the marketplace's. Without it (local runs only) threads go to a SQLite
# file; a Railway volume's mount path is used when one is attached.
CHAT_DATABASE_URL = os.getenv("CHAT_DATABASE_URL", "").strip()
_VOLUME = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
CHECKPOINT_DB = os.getenv("CHECKPOINT_DB") or str(
    Path(_VOLUME) / "checkpoints.db" if _VOLUME else PROJECT_ROOT / "data" / "checkpoints.db"
)
ON_RAILWAY = bool(os.getenv("RAILWAY_ENVIRONMENT"))
PERSISTENT_STORAGE = bool(CHAT_DATABASE_URL or os.getenv("CHECKPOINT_DB") or _VOLUME)
# Threads untouched for this many days are deleted (Postgres store).
CHAT_RETENTION_DAYS = int(os.getenv("CHAT_RETENTION_DAYS", "30"))

# Users have no account: a conversation belongs to an anonymous session secret
# the server signs with this pepper (app/sessions.py). Required on Railway;
# changing it invalidates every session, and with it access to old threads.
# Generate with: python -c "import secrets; print(secrets.token_urlsafe(48))"
SESSION_PEPPER = os.getenv("SESSION_PEPPER", "")

# Abuse limits (every chat turn spends OpenAI credit). Per process.
CHAT_PER_MINUTE = int(os.getenv("CHAT_PER_MINUTE", "20"))
CHAT_PER_DAY = int(os.getenv("CHAT_PER_DAY", "400"))
IP_PER_MINUTE = int(os.getenv("IP_PER_MINUTE", "60"))
SESSIONS_PER_HOUR = int(os.getenv("SESSIONS_PER_HOUR", "20"))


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
