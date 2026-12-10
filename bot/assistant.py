"""The bot's behaviour, independent of how Slack events arrive.

Kept apart from the Bolt wiring in ``app.py`` so it can be tested with a fake
Slack client and a fake backend.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict

from .formatting import final_message, progress_message, searching_message
from .links import DocLinks
from .rag_client import Answer, RagClient, RagError
from .storage import Store

log = logging.getLogger(__name__)

HELP_TEXT = (
    "Hi! Ask me a question about our docs, like "
    "_\"How many vacation days do new hires get?\"_. "
    "I'll answer in a thread with links to the documents I used, "
    "and if the docs don't cover it I'll say so instead of guessing."
)

# A top-level DM counts as a follow-up of the previous one within this window.
DM_CONTEXT_MINUTES = 15

UP_REACTIONS = {"+1", "thumbsup"}
DOWN_REACTIONS = {"-1", "thumbsdown"}

_MENTION = re.compile(r"<@[UW][A-Z0-9]+(?:\|[^>]*)?>")


def clean_question(text: str) -> str:
    """Drop @-mentions and Slack's link wrapping (<https://x|x> -> x)."""
    text = _MENTION.sub(" ", text or "")
    text = re.sub(r"<(?:https?|mailto):[^|>]+\|([^>]+)>", r"\1", text)
    text = re.sub(r"<((?:https?|mailto):[^>]+)>", r"\1", text)
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    return " ".join(text.split())


def vote_for(reaction: str) -> int | None:
    base = reaction.split("::", 1)[0]  # "+1::skin-tone-3" -> "+1"
    if base in UP_REACTIONS:
        return 1
    if base in DOWN_REACTIONS:
        return -1
    return None


class _Seen:
    """Small LRU of handled message ids, so a redelivered event isn't answered twice."""

    def __init__(self, size: int = 1000) -> None:
        self._items: OrderedDict[str, None] = OrderedDict()
        self._size = size
        self._lock = threading.Lock()

    def add(self, key: str) -> bool:
        with self._lock:
            if key in self._items:
                return False
            self._items[key] = None
            if len(self._items) > self._size:
                self._items.popitem(last=False)
            return True


class Assistant:
    def __init__(self, rag: RagClient, store: Store | None, links: DocLinks,
                 require_citations: bool = True, stream_update_seconds: float = 1.2) -> None:
        self.rag = rag
        self.store = store
        self.links = links
        self.require_citations = require_citations
        self.stream_update_seconds = stream_update_seconds
        self._seen = _Seen()

    # ------------------------------------------------------------------
    # Questions
    # ------------------------------------------------------------------
    def handle_question(self, client, event: dict, team_id: str | None = None,
                        threaded: bool = True) -> None:
        """Answer a mention or DM. ``client`` is a slack_sdk WebClient."""
        channel = event["channel"]
        if not self._seen.add(f"{channel}:{event['ts']}"):
            return
        # Threads keep channels tidy: answer under the question (or in the thread
        # it was asked in). In a DM, a top-level question gets a top-level reply.
        thread_ts = event.get("thread_ts") or (event["ts"] if threaded else None)
        question = clean_question(event.get("text", ""))

        if not question:
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=HELP_TEXT)
            return

        history = self._history(channel, event.get("thread_ts"), threaded)

        text, blocks = searching_message()
        placeholder = client.chat_postMessage(
            channel=channel, thread_ts=thread_ts, text=text, blocks=blocks
        )
        message_ts = placeholder["ts"]

        last_update = [time.monotonic()]
        last_len = [0]

        def on_event(partial: Answer) -> None:
            if self.stream_update_seconds <= 0 or partial.finished:
                return
            now = time.monotonic()
            if now - last_update[0] < self.stream_update_seconds or len(partial.text) == last_len[0]:
                return
            last_update[0], last_len[0] = now, len(partial.text)
            t, b = progress_message(partial, self.links)
            try:
                client.chat_update(channel=channel, ts=message_ts, text=t, blocks=b)
            except Exception:  # noqa: BLE001 - a missed preview edit is harmless
                log.debug("progress update failed", exc_info=True)

        try:
            answer = self.rag.ask(question, on_event=on_event, history=history)
        except RagError as e:
            log.warning("RAG backend error: %s", e)
            answer = Answer(question=question, status="error", error=str(e))
        except Exception as e:  # noqa: BLE001 - always replace the placeholder
            log.exception("Unexpected error answering %r", question)
            answer = Answer(question=question, status="error", error=str(e))

        if answer.error:
            log.warning("Answer failed: %s", answer.error)
        text, blocks, outcome = final_message(answer, self.links, self.require_citations)
        client.chat_update(channel=channel, ts=message_ts, text=text, blocks=blocks)
        log.info("%s: %r (%s)", outcome, question, answer.status)

        self._record(
            team_id=team_id, channel_id=channel, message_ts=message_ts, thread_ts=thread_ts,
            user_id=event.get("user"), question=question,
            answer=answer.text if outcome == "answered" else (answer.error or answer.text or None),
            status=outcome, backend_status=answer.status,
            citations=[
                {"document": s.get("document"), "title": s.get("title"),
                 "location": s.get("location"), "url": self.links.url(s)}
                for s in (answer.sources[i] for i in answer.cited)
            ] if outcome == "answered" else [],
            model=answer.done.get("model"), cost_usd=answer.done.get("cost_usd"),
            total_ms=answer.done.get("total_ms"), search_query=answer.search_query,
        )

    def _history(self, channel: str, thread_ts: str | None, threaded: bool) -> list[dict]:
        """Earlier answered turns this question may follow up on: the thread it was
        asked in, or for a top-level DM, the last few minutes of that DM."""
        if self.store is None or (threaded and not thread_ts):
            return []  # a new top-level question in a channel starts fresh
        try:
            if thread_ts:
                rows = self.store.history(channel, thread_ts)
            else:
                rows = self.store.history(channel, None, since_minutes=DM_CONTEXT_MINUTES)
        except Exception:  # noqa: BLE001 - answer without context rather than fail
            log.exception("Could not load conversation history")
            return []
        return [{"question": r["question"], "answer": r["answer"]} for r in rows]

    def is_bot_thread(self, channel: str, thread_ts: str | None) -> bool:
        """True if the bot has answered in this thread, so un-mentioned replies
        there are follow-up questions for it."""
        if not thread_ts or self.store is None:
            return False
        try:
            return self.store.bot_in_thread(channel, thread_ts)
        except Exception:  # noqa: BLE001
            log.exception("Could not check thread")
            return False

    def _record(self, **row) -> None:
        if self.store is None:
            return
        try:
            self.store.record_answer(**row)
        except Exception:  # noqa: BLE001 - logging must never break answering
            log.exception("Could not record answer")

    # ------------------------------------------------------------------
    # Feedback
    # ------------------------------------------------------------------
    def handle_reaction(self, event: dict, bot_user_id: str | None, added: bool) -> None:
        item = event.get("item") or {}
        if item.get("type") != "message":
            return
        # Only reactions on the bot's own replies, and not the bot's own reactions.
        if bot_user_id and event.get("item_user") != bot_user_id:
            return
        if event.get("user") == bot_user_id:
            return
        vote = vote_for(event.get("reaction", ""))
        if vote is None or self.store is None:
            return
        try:
            if added:
                ok = self.store.add_feedback(item["channel"], item["ts"], event["user"],
                                             vote, event["reaction"])
            else:
                ok = self.store.remove_feedback(item["channel"], item["ts"], event["user"], vote)
        except Exception:  # noqa: BLE001
            log.exception("Could not record feedback")
            return
        if ok:
            log.info("feedback %s %+d on %s from %s", "added" if added else "removed",
                     vote, item["ts"], event["user"])
