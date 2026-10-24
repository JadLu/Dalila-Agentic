"""Server-level checks: the access gate, anonymous sessions and per-session
thread isolation, deletion, retention (Postgres), limits, and history that
survives a server restart. Seeds thread state directly, so no LLM call is made.

    python scripts/test_server.py                                   # SQLite chat store
    TEST_CHAT_DATABASE_URL=postgresql://… python scripts/test_server.py   # Postgres
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402

fixtures.require_marketplace(components=False)  # the live marketplace

TMP = tempfile.mkdtemp()
os.environ["ACCESS_TOKENS"] = "team-token"
os.environ["CHECKPOINT_DB"] = str(Path(TMP) / "checkpoints.db")
os.environ["CHAT_DATABASE_URL"] = os.getenv("TEST_CHAT_DATABASE_URL", "")
os.environ["SESSION_PEPPER"] = "test-pepper"
os.environ["SESSIONS_PER_HOUR"] = "6"
os.environ.setdefault("OPENAI_API_KEY", "sk-test")

from fastapi.testclient import TestClient  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402

from app import server, sessions  # noqa: E402

GATE = {"Authorization": "Bearer team-token"}
THREAD = "11111111-2222-3333-4444-555555555555"
OTHER_THREAD = "99999999-2222-3333-4444-555555555555"
POSTGRES = bool(os.environ["CHAT_DATABASE_URL"])


def check(label: str, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        raise SystemExit(1)


def history(client, headers, thread=THREAD):
    return client.get("/api/history", params={"thread_id": thread}, headers=headers)


def main() -> None:
    with TestClient(server.app) as client:
        health = client.get("/api/health").json()
        check("health is open and reports the stores", health["flows"] == "ok"
              and health["chat_store"] == ("postgres" if POSTGRES else "sqlite"))
        check("no secrets in health", "SUPABASE" not in str(health) and "postgresql://" not in str(health))

        check("session needs the access token", client.post("/api/session").status_code == 401)
        alice_s = client.post("/api/session", headers=GATE).json()["session"]
        bob_s = client.post("/api/session", headers=GATE).json()["session"]
        ALICE = {**GATE, "X-Dalila-Session": alice_s}
        BOB = {**GATE, "X-Dalila-Session": bob_s}
        check("two sessions differ", alice_s != bob_s and alice_s.startswith("s1."))

        check("history needs the access token", history(client, {"X-Dalila-Session": alice_s}).status_code == 401)
        check("token without a session rejected", history(client, GATE).status_code == 401)
        forged = alice_s[:-4] + ("0000" if not alice_s.endswith("0000") else "1111")
        check("forged session rejected", history(client, {**GATE, "X-Dalila-Session": forged}).status_code == 401)
        check("made-up session rejected",
              history(client, {**GATE, "X-Dalila-Session": "s1." + "A" * 43 + ".abc"}).status_code == 401)
        check("chat needs a session", client.post("/api/chat", json={"message": "hi"}, headers=GATE).status_code == 401)
        check("bad thread id rejected", history(client, ALICE, "../x").status_code == 400)

        alice, bob = sessions.owner_key(alice_s), sessions.owner_key(bob_s)
        client.portal.call(_seed_async, alice, THREAD)
        client.portal.call(_seed_async, alice, OTHER_THREAD)
        client.portal.call(_seed_async, bob, THREAD)

        got = history(client, ALICE).json()["messages"]
        check("tool traffic and empty AI turns are hidden", [m["role"] for m in got] == ["user", "assistant", "user"])
        check("file body collapsed to intro text", got[2]["content"] == "Build this" and "secret" not in str(got))
        client.portal.call(_seed_async, bob, "bob-only", "bob's private words")
        check("same access token, other session: sees nothing of the other",
              history(client, ALICE, "bob-only").json()["messages"] == [])

        check("delete one thread", client.delete("/api/history", params={"thread_id": THREAD}, headers=ALICE).status_code == 200
              and history(client, ALICE).json()["messages"] == [])
        check("…the other session's thread with the same id is untouched", len(history(client, BOB).json()["messages"]) == 3)
        res = client.delete("/api/session", headers=ALICE).json()
        check("delete session erases all its threads", res["deleted"] == 1
              and history(client, ALICE, OTHER_THREAD).json()["messages"] == [])
        check("…and none of the other session's", len(history(client, BOB).json()["messages"]) == 3)

        files = [("files", (f"f{i}.txt", b"x", "text/plain")) for i in range(server.MAX_FILES + 1)]
        check("too many files refused", client.post("/api/upload", files=files, headers=BOB).status_code == 413)
        big = [("files", ("big.txt", b"x" * (server.MAX_FILE_BYTES + 1), "text/plain"))]
        check("oversized file refused", client.post("/api/upload", files=big, headers=BOB).status_code == 413)

        codes = [client.post("/api/session", headers=GATE).status_code for _ in range(6)]
        check("new sessions per address are limited", codes[-1] == 429 and codes[0] == 200)

        if POSTGRES:
            client.portal.call(_seed_async, alice, "old-thread")
            client.portal.call(_age_async, f"{alice}:old-thread")
            purged = client.portal.call(server._purge_expired, server._state["checkpointer"])
            check("retention purge deletes an idle thread", purged >= 1
                  and history(client, ALICE, "old-thread").json()["messages"] == [])
            check("…and keeps a recent one", len(history(client, BOB).json()["messages"]) == 3)

    limiter = sessions.RateLimiter(2, 60)
    check("rate limiter: 2 allowed, third refused", [limiter.allow("k") for _ in range(3)] == [True, True, False])

    # Restart: a fresh app lifespan must read the same thread back.
    with TestClient(server.app) as client:
        got = history(client, BOB).json()["messages"]
        check("history survives a server restart", len(got) == 3 and got[1]["content"] == "Hi there")
        if POSTGRES:
            client.delete("/api/session", headers=BOB)


async def _seed_async(owner: str, thread: str, first: str = "hello") -> None:
    config = server.thread_config(owner, thread)
    bundle = "Build this\n\n### File: spec.md\n\nsecret spec body"
    await server.get_graph().aupdate_state(
        config,
        as_node="supervisor",
        values={
            "messages": [
                HumanMessage(content=first),
                AIMessage(content="", tool_calls=[{"name": "t", "args": {}, "id": "1"}]),
                ToolMessage(content='{"raw": "registry json"}', tool_call_id="1"),
                AIMessage(content="Hi there"),
                HumanMessage(content=bundle),
            ]
        },
    )


async def _age_async(thread_key: str) -> None:
    saver = server._state["checkpointer"]
    async with saver.conn.connection() as conn:
        await conn.execute(
            "UPDATE checkpoints SET checkpoint = jsonb_set(checkpoint, '{ts}', to_jsonb((now() - interval '400 days')::text)) "
            "WHERE thread_id = %s", (thread_key,))


if __name__ == "__main__":
    main()
