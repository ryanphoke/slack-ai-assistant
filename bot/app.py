"""Slack Bolt app (Socket Mode): wires Slack events to the Assistant.

Run with ``python -m bot.app``. Socket Mode opens an outbound WebSocket to
Slack, so no public URL, tunnel or TLS certificate is needed.
"""

from __future__ import annotations

import logging
import sys
import time

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from .assistant import Assistant
from .config import Settings, get_settings
from .links import DocLinks
from .rag_client import RagClient
from .storage import get_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("bot")


def build_assistant(s: Settings) -> Assistant:
    store = get_store(s.database_url) if s.database_url else None
    if store is None:
        log.warning("DATABASE_URL is empty: answers and feedback will not be logged")
    return Assistant(
        rag=RagClient(s.rag_api_url, timeout=s.rag_timeout_seconds),
        store=store,
        links=DocLinks.from_settings(s.docs_base_url, s.doc_links_file),
        require_citations=s.require_citations,
        stream_update_seconds=s.stream_update_seconds,
    )


def build_app(s: Settings, assistant: Assistant, **app_kwargs) -> App:
    app = App(**(app_kwargs or {"token": s.slack_bot_token}))

    @app.event("app_mention")
    def on_mention(event, client, context):
        assistant.handle_question(client, event, team_id=context.get("team_id"), threaded=True)

    @app.event("message")
    def on_message(event, client, context):
        # Ignore edits, joins and bot posts (including the bot's own).
        if event.get("subtype") or event.get("bot_id"):
            return
        team_id = context.get("team_id")
        if event.get("channel_type") == "im":
            assistant.handle_question(client, event, team_id=team_id, threaded=False)
            return
        # In channels, a reply in a thread the bot already answered in is a
        # follow-up, with or without an @mention. Everything else in channels is
        # ignored: new questions arrive as app_mention events.
        bot_mention = f"<@{context.get('bot_user_id')}>"
        if bot_mention in event.get("text", ""):
            return  # handled by on_mention
        if assistant.is_bot_thread(event["channel"], event.get("thread_ts")):
            assistant.handle_question(client, event, team_id=team_id, threaded=True)

    @app.event("reaction_added")
    def on_reaction_added(event, context):
        assistant.handle_reaction(event, context.get("bot_user_id"), added=True)

    @app.event("reaction_removed")
    def on_reaction_removed(event, context):
        assistant.handle_reaction(event, context.get("bot_user_id"), added=False)

    return app


def wait_for_backend(rag: RagClient, attempts: int = 60) -> None:
    """The backend indexes the docs on first start; wait so early questions work."""
    for i in range(attempts):
        try:
            h = rag.health()
            if h.get("ingest") in ("done", "idle", None) and h.get("chunks", 0) > 0:
                log.info("RAG backend ready: %s chunks indexed", h["chunks"])
                return
            log.info("Waiting for the RAG backend to finish indexing (%s)…", h.get("ingest"))
        except Exception as e:  # noqa: BLE001
            if i == 0 or i % 6 == 0:
                log.info("Waiting for the RAG backend at %s (%s)", rag._http.base_url, e)
        time.sleep(5)
    log.warning("RAG backend not ready; starting anyway")


def main() -> None:
    s = get_settings()
    missing = [n for n, v in (("SLACK_BOT_TOKEN", s.slack_bot_token),
                              ("SLACK_APP_TOKEN", s.slack_app_token)) if not v]
    if missing:
        sys.exit(f"Missing {', '.join(missing)}. Copy .env.example to .env and see the README.")
    assistant = build_assistant(s)
    wait_for_backend(assistant.rag)
    app = build_app(s, assistant)
    log.info("Connecting to Slack (Socket Mode)…")
    SocketModeHandler(app, s.slack_app_token).start()


if __name__ == "__main__":
    main()
