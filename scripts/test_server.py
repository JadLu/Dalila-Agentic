"""Server-level checks: token auth, per-user thread isolation, and history that
survives a server restart. Seeds thread state directly, so no LLM call is made.

    python scripts/test_server.py
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TMP = tempfile.mkdtemp()
os.environ["ACCESS_TOKENS"] = "alice-token,bob-token"
os.environ["CHECKPOINT_DB"] = str(Path(TMP) / "checkpoints.db")
os.environ.setdefault("OPENAI_API_KEY", "sk-test")

from fastapi.testclient import TestClient  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402

from app import server  # noqa: E402

ALICE = {"Authorization": "Bearer alice-token"}
BOB = {"Authorization": "Bearer bob-token"}
THREAD = "11111111-2222-3333-4444-555555555555"


def check(label: str, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        raise SystemExit(1)


def main() -> None:
    with TestClient(server.app) as client:
        check("health is open", client.get("/api/health").status_code == 200)
        check("history needs a token", client.get("/api/history", params={"thread_id": THREAD}).status_code == 401)
        check(
            "wrong token rejected",
            client.get("/api/history", params={"thread_id": THREAD}, headers={"Authorization": "Bearer nope"}).status_code == 401,
        )
        check("chat needs a token", client.post("/api/chat", json={"message": "hi"}).status_code == 401)
        check(
            "bad thread id rejected",
            client.get("/api/history", params={"thread_id": "../x"}, headers=ALICE).status_code == 400,
        )
        # Seed on the client's own event loop, where the checkpointer lives.
        client.portal.call(_seed_async)

        got = client.get("/api/history", params={"thread_id": THREAD}, headers=ALICE).json()["messages"]
        check("tool traffic and empty AI turns are hidden", [m["role"] for m in got] == ["user", "assistant", "user"])
        check("file body collapsed to intro text", got[2]["content"] == "Build this" and "secret" not in str(got))
        check(
            "another user sees nothing",
            client.get("/api/history", params={"thread_id": THREAD}, headers=BOB).json()["messages"] == [],
        )

    # Restart: a fresh app lifespan must read the same thread back from disk.
    with TestClient(server.app) as client:
        got = client.get("/api/history", params={"thread_id": THREAD}, headers=ALICE).json()["messages"]
        check("history survives a server restart", len(got) == 3 and got[1]["content"] == "Hi there")


async def _seed_async() -> None:
    user = server.current_user("Bearer alice-token")
    config = server.thread_config(user, THREAD)
    bundle = "Build this\n\n### File: spec.md\n\nsecret spec body"
    await server.get_graph().aupdate_state(
        config,
        as_node="supervisor",
        values={
            "messages": [
                HumanMessage(content="hello"),
                AIMessage(content="", tool_calls=[{"name": "t", "args": {}, "id": "1"}]),
                ToolMessage(content='{"raw": "registry json"}', tool_call_id="1"),
                AIMessage(content="Hi there"),
                HumanMessage(content=bundle),
            ]
        },
    )


if __name__ == "__main__":
    main()
