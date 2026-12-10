"""Shared fakes: a recording Slack client, an in-memory store and a scripted backend."""

from __future__ import annotations

import json

import httpx
import pytest

from bot.assistant import Assistant
from bot.links import DocLinks
from bot.rag_client import RagClient

BASE = "https://example.com/docs/"

PTO = {
    "n": 1, "document": "Employee_Handbook.md", "title": "Employee Handbook",
    "source_type": "markdown", "page_start": None, "page_end": None,
    "section": "Employee Handbook > Time Off > Vacation (PTO)",
    "location": "Time Off > Vacation (PTO)", "similarity": 0.81,
}
EXPENSES = {
    "n": 2, "document": "Expense_Policy.md", "title": "Expense & Travel Policy",
    "source_type": "markdown", "page_start": None, "page_end": None,
    "section": "Expense & Travel Policy > Meals & Per Diem",
    "location": "Meals & Per Diem", "similarity": 0.66,
}


def sse(*events: dict) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode()


ANSWERED = [
    {"type": "sources", "retrieval_ms": 40, "sources": [PTO, EXPENSES]},
    {"type": "block"},
    {"type": "delta", "text": "New hires get **15 days** of PTO a year"},
    {"type": "citation", "source": 0, "cited_text": "15 days"},
    {"type": "block"},
    {"type": "delta", "text": ", accrued monthly.\n\n- Unused days roll over (up to 5)"},
    {"type": "citation", "source": 0, "cited_text": "roll over"},
    {"type": "done", "status": "answered", "model": "claude-opus-5-5",
     "cost_usd": 0.021, "total_ms": 4200},
]

NOT_FOUND = [
    {"type": "sources", "retrieval_ms": 30, "sources": []},
    {"type": "block"},
    {"type": "delta", "text": "I couldn't find anything relevant to that question..."},
    {"type": "done", "status": "not_found", "cost_usd": 0, "total_ms": 60},
]

NO_ANSWER = [
    {"type": "sources", "retrieval_ms": 30, "sources": [PTO]},
    {"type": "block"},
    {"type": "delta", "text": "I couldn't find an answer to that in the provided documents. "
                              "The documents do cover vacation and sick leave."},
    {"type": "done", "status": "no_answer", "cost_usd": 0.01, "total_ms": 2000},
]


def rag_returning(events: list[dict] | None = None, status: int = 200, body: bytes | None = None,
                  error: Exception | None = None, requests: list | None = None) -> RagClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if error:
            raise error
        assert request.url.path == "/api/ask"
        if requests is not None:
            requests.append(json.loads(request.read()))
        return httpx.Response(status, content=body if body is not None else sse(*(events or [])),
                              headers={"content-type": "text/event-stream"})

    return RagClient("http://rag.test", transport=httpx.MockTransport(handler))


class FakeSlack:
    def __init__(self) -> None:
        self.posts: list[dict] = []
        self.updates: list[dict] = []

    def chat_postMessage(self, **kw):  # noqa: N802 - slack_sdk naming
        self.posts.append(kw)
        return {"ok": True, "ts": f"200.{len(self.posts):04d}", "channel": kw["channel"]}

    def chat_update(self, **kw):
        self.updates.append(kw)
        return {"ok": True}


class MemoryStore:
    def __init__(self) -> None:
        self.answers: dict[tuple[str, str], dict] = {}
        self.votes: set[tuple[str, str, str, int]] = set()

    def record_answer(self, **row) -> None:
        self.answers[(row["channel_id"], row["message_ts"])] = row

    def add_feedback(self, channel_id, message_ts, user_id, vote, reaction) -> bool:
        if (channel_id, message_ts) not in self.answers:
            return False
        key = (channel_id, message_ts, user_id, vote)
        new = key not in self.votes
        self.votes.add(key)
        return new

    def remove_feedback(self, channel_id, message_ts, user_id, vote) -> bool:
        key = (channel_id, message_ts, user_id, vote)
        if key in self.votes:
            self.votes.remove(key)
            return True
        return False

    def history(self, channel_id, thread_ts, since_minutes=None, limit=4) -> list[dict]:
        rows = [r for r in self.answers.values()
                if r["channel_id"] == channel_id and r.get("thread_ts") == thread_ts
                and r["status"] == "answered"]
        return [{"question": r["question"], "answer": r["answer"]} for r in rows][-limit:]

    def bot_in_thread(self, channel_id, thread_ts) -> bool:
        return any(r["channel_id"] == channel_id and r.get("thread_ts") == thread_ts
                   for r in self.answers.values())


@pytest.fixture
def links() -> DocLinks:
    return DocLinks(BASE)


@pytest.fixture
def slack() -> FakeSlack:
    return FakeSlack()


@pytest.fixture
def store() -> MemoryStore:
    return MemoryStore()


def make_assistant(rag: RagClient, store, links: DocLinks, **kw) -> Assistant:
    kw.setdefault("stream_update_seconds", 0)
    return Assistant(rag=rag, store=store, links=links, **kw)
