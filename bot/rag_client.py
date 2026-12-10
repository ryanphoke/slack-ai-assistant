"""Client for the RAG backend's streaming /api/ask endpoint.

The backend answers with Server-Sent Events, one JSON object per ``data:`` line:

    {"type": "rewrite", "query": "..."}                follow-ups only: what was searched for
    {"type": "sources", "sources": [{"n": 1, "document": ..., "title": ..., "location": ...}]}
    {"type": "block"}                                   a new text block starts
    {"type": "delta", "text": "..."}                    answer text
    {"type": "citation", "source": 0, "cited_text": ""} the current block cites sources[0]
    {"type": "notice", "message": "..."}
    {"type": "error", "message": "..."}
    {"type": "done", "status": "answered" | "no_answer" | "not_found" | "refused", ...}

``Answer`` folds those events into one object the Slack layer can render at any
point, so the same code draws the streaming preview and the final message.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

import httpx

# The backend's fixed replies. Both mean "the documents don't cover this".
BACKEND_NO_ANSWER = "I couldn't find an answer to that in the provided documents."
NOT_FOUND_STATUSES = {"not_found", "no_answer"}


class RagError(RuntimeError):
    """The backend could not produce an answer (unreachable, API error, ...)."""


@dataclass
class Segment:
    text: str = ""
    citations: list[int] = field(default_factory=list)  # 0-based indexes into sources


@dataclass
class Answer:
    question: str
    sources: list[dict] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    search_query: str | None = None  # set for follow-ups: the standalone question searched for
    status: str | None = None  # set by the "done" event
    error: str | None = None
    done: dict = field(default_factory=dict)

    # -- folding events ----------------------------------------------------
    def apply(self, ev: dict) -> None:
        kind = ev.get("type")
        if kind == "rewrite":
            self.search_query = ev.get("query")
        elif kind == "sources":
            self.sources = ev.get("sources", [])
        elif kind == "block":
            self.segments.append(Segment())
        elif kind == "delta":
            self._current().text += ev.get("text", "")
        elif kind == "citation":
            src = ev.get("source")
            if isinstance(src, int) and 0 <= src < len(self.sources):
                self._current().citations.append(src)
        elif kind == "error":
            self.error = ev.get("message") or "Unknown backend error"
            self.status = "error"
        elif kind == "done":
            self.done = ev
            self.status = ev.get("status")

    def _current(self) -> Segment:
        if not self.segments:
            self.segments.append(Segment())
        return self.segments[-1]

    # -- views -------------------------------------------------------------
    @property
    def text(self) -> str:
        return "".join(s.text for s in self.segments).strip()

    @property
    def cited(self) -> list[int]:
        """Source indexes cited anywhere in the answer, in source order."""
        return sorted({i for s in self.segments for i in s.citations})

    @property
    def finished(self) -> bool:
        return self.status is not None

    @property
    def not_found(self) -> bool:
        return self.status in NOT_FOUND_STATUSES

    @property
    def related_hint(self) -> str:
        """For ``no_answer``, Claude may add one sentence naming related topics the
        documents do cover. Return it (without the fixed refusal sentence)."""
        if self.status != "no_answer":
            return ""
        text = self.text.replace("’", "'")
        if text.startswith(BACKEND_NO_ANSWER):
            text = text[len(BACKEND_NO_ANSWER) :]
        return text.strip()


def parse_sse(lines: Iterable[str]) -> Iterator[dict]:
    """Yield the JSON payload of each SSE event. Multi-line ``data:`` fields are
    joined as the SSE spec says; comments and other fields are ignored."""
    data: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line:
            if data:
                yield json.loads("\n".join(data))
                data = []
            continue
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
    if data:
        yield json.loads("\n".join(data))


class RagClient:
    def __init__(self, base_url: str, timeout: float = 120.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(timeout, connect=10.0),
            transport=transport,
        )

    def stream(self, question: str, history: list[dict] | None = None) -> Iterator[dict]:
        payload: dict = {"question": question}
        if history:
            payload["history"] = history
        try:
            with self._http.stream("POST", "/api/ask", json=payload) as r:
                if r.status_code != 200:
                    r.read()
                    raise RagError(f"backend returned HTTP {r.status_code}: {r.text[:300]}")
                yield from parse_sse(r.iter_lines())
        except httpx.HTTPError as e:
            raise RagError(f"could not reach the docs backend: {e}") from e

    def ask(self, question: str, on_event: Callable[[Answer], None] | None = None,
            history: list[dict] | None = None) -> Answer:
        """Ask a question; ``on_event`` is called with the partial answer after
        every event, so callers can render progress. ``history`` is earlier
        turns of the conversation ([{"question", "answer"}], oldest first)."""
        answer = Answer(question=question)
        for ev in self.stream(question, history):
            answer.apply(ev)
            if on_event:
                on_event(answer)
        if not answer.finished:
            raise RagError("the docs backend closed the stream before finishing")
        return answer

    def health(self) -> dict:
        return self._http.get("/api/health").raise_for_status().json()
