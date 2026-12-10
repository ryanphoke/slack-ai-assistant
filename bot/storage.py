"""Answer and feedback log, in the backend's Postgres (bot-owned tables).

Every reply the bot posts is stored with the Slack message it lives in, so a
reaction on that message can be traced back to the question, the answer and
the sources it cited.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Protocol

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS slack_answers (
    id          BIGSERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    team_id     TEXT,
    channel_id  TEXT NOT NULL,
    message_ts  TEXT NOT NULL,            -- the bot's reply (reactions land here)
    thread_ts   TEXT,
    user_id     TEXT,                     -- who asked
    question    TEXT NOT NULL,
    answer      TEXT,
    status      TEXT NOT NULL,            -- answered | not_found | error
    backend_status TEXT,                  -- answered | no_answer | not_found | refused | error
    citations   JSONB NOT NULL DEFAULT '[]'::jsonb,
    model       TEXT,
    cost_usd    NUMERIC(12, 6),
    total_ms    INT,
    UNIQUE (channel_id, message_ts)
);

CREATE TABLE IF NOT EXISTS slack_feedback (
    id          BIGSERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    answer_id   BIGINT NOT NULL REFERENCES slack_answers(id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL,
    vote        SMALLINT NOT NULL CHECK (vote IN (-1, 1)),
    reaction    TEXT NOT NULL,
    UNIQUE (answer_id, user_id, vote)     -- mirrors Slack: one of each reaction per person
);
"""


class Store(Protocol):
    def record_answer(self, **row) -> None: ...
    def add_feedback(self, channel_id: str, message_ts: str, user_id: str,
                     vote: int, reaction: str) -> bool: ...
    def remove_feedback(self, channel_id: str, message_ts: str, user_id: str,
                        vote: int) -> bool: ...


class PostgresStore:
    def __init__(self, database_url: str) -> None:
        self.pool = ConnectionPool(
            database_url, min_size=1, max_size=4,
            kwargs={"row_factory": dict_row, "autocommit": True}, open=False,
        )
        self.pool.open(wait=True, timeout=60)
        with self.pool.connection() as conn:
            conn.execute(SCHEMA)

    def record_answer(self, **row) -> None:
        row["citations"] = Jsonb(row.get("citations") or [])
        cols = ", ".join(row)
        vals = ", ".join(f"%({k})s" for k in row)
        updates = ", ".join(f"{k} = EXCLUDED.{k}" for k in row if k not in ("channel_id", "message_ts"))
        with self.pool.connection() as conn:
            conn.execute(
                f"""INSERT INTO slack_answers ({cols}) VALUES ({vals})
                    ON CONFLICT (channel_id, message_ts) DO UPDATE SET {updates}""",
                row,
            )

    def add_feedback(self, channel_id, message_ts, user_id, vote, reaction) -> bool:
        """Returns False if the message is not one of the bot's logged answers."""
        with self.pool.connection() as conn:
            cur = conn.execute(
                """INSERT INTO slack_feedback (answer_id, user_id, vote, reaction)
                   SELECT id, %s, %s, %s FROM slack_answers
                   WHERE channel_id = %s AND message_ts = %s
                   ON CONFLICT (answer_id, user_id, vote) DO NOTHING""",
                (user_id, vote, reaction, channel_id, message_ts),
            )
            return cur.rowcount > 0

    def remove_feedback(self, channel_id, message_ts, user_id, vote) -> bool:
        with self.pool.connection() as conn:
            cur = conn.execute(
                """DELETE FROM slack_feedback f USING slack_answers a
                   WHERE f.answer_id = a.id AND a.channel_id = %s AND a.message_ts = %s
                     AND f.user_id = %s AND f.vote = %s""",
                (channel_id, message_ts, user_id, vote),
            )
            return cur.rowcount > 0

    # -- reporting ---------------------------------------------------------
    def summary(self) -> dict:
        with self.pool.connection() as conn:
            return conn.execute(
                """SELECT count(*)                                     AS questions,
                          count(*) FILTER (WHERE a.status = 'answered')  AS answered,
                          count(*) FILTER (WHERE a.status = 'not_found') AS not_found,
                          count(*) FILTER (WHERE a.status = 'error')     AS errors,
                          coalesce(sum(f.up), 0)::int                  AS thumbs_up,
                          coalesce(sum(f.down), 0)::int                AS thumbs_down
                   FROM slack_answers a
                   LEFT JOIN (SELECT answer_id,
                                     count(*) FILTER (WHERE vote = 1)  AS up,
                                     count(*) FILTER (WHERE vote = -1) AS down
                              FROM slack_feedback GROUP BY answer_id) f ON f.answer_id = a.id"""
            ).fetchone()

    def recent_downvotes(self, limit: int = 20) -> list[dict]:
        with self.pool.connection() as conn:
            return conn.execute(
                """SELECT a.created_at, a.question, a.status, a.citations,
                          count(f.id) AS downvotes
                   FROM slack_answers a JOIN slack_feedback f ON f.answer_id = a.id
                   WHERE f.vote = -1
                   GROUP BY a.id ORDER BY max(f.created_at) DESC LIMIT %s""",
                (limit,),
            ).fetchall()

    def unanswered(self, limit: int = 20) -> list[dict]:
        with self.pool.connection() as conn:
            return conn.execute(
                """SELECT created_at, question FROM slack_answers
                   WHERE status = 'not_found' ORDER BY created_at DESC LIMIT %s""",
                (limit,),
            ).fetchall()


@lru_cache
def get_store(database_url: str) -> PostgresStore:
    return PostgresStore(database_url)
