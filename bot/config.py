"""Runtime configuration, read from environment variables (see .env.example)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Slack ------------------------------------------------------------
    slack_bot_token: str = ""  # xoxb-...  (OAuth & Permissions)
    slack_app_token: str = ""  # xapp-...  (Basic Information > App-Level Tokens, connections:write)

    # --- RAG backend (rag-document-assistant) -----------------------------
    rag_api_url: str = "http://localhost:8000"
    rag_timeout_seconds: float = 120.0

    # --- Feedback store (same Postgres as the backend, separate tables) ---
    database_url: str = "postgresql://rag:rag@localhost:5433/rag"

    # --- Citations ----------------------------------------------------------
    # Where a cited document can be opened. The document's file name is appended,
    # e.g. https://github.com/you/repo/blob/main/data/docs/ + Expense_Policy.md.
    # Per-document overrides (Confluence, Notion, Google Drive...) go in
    # DOC_LINKS_FILE, a JSON object of {"file name": "url"}.
    docs_base_url: str = "https://github.com/ryanphoke/slack-ai-assistant/blob/main/data/docs/"
    doc_links_file: str = "data/doc_links.json"

    # --- Answer behaviour -------------------------------------------------
    # An "answered" reply that cites nothing is treated as not found: the bot
    # only posts answers it can tie to a document.
    require_citations: bool = True
    # Edit the placeholder message as the answer streams in (seconds between edits;
    # chat.update allows roughly one call per second per channel). 0 disables.
    stream_update_seconds: float = 1.2


@lru_cache
def get_settings() -> Settings:
    return Settings()
