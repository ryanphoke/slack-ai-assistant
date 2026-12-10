"""Bolt wiring: real Bolt event dispatch, with authorization stubbed out (no Slack calls)."""

import pytest
from slack_bolt import BoltRequest
from slack_bolt.authorization import AuthorizeResult

from bot.app import build_app
from bot.config import Settings


class RecordingAssistant:
    def __init__(self) -> None:
        self.questions: list[tuple[dict, bool]] = []
        self.reactions: list[tuple[dict, str, bool]] = []

    def handle_question(self, client, event, team_id=None, threaded=True):
        self.questions.append((event, threaded))

    def handle_reaction(self, event, bot_user_id, added):
        self.reactions.append((event, bot_user_id, added))

    def is_bot_thread(self, channel, thread_ts):
        return (channel, thread_ts) == ("C1", "50.0")


@pytest.fixture
def wired():
    assistant = RecordingAssistant()
    app = build_app(
        Settings(), assistant,
        authorize=lambda **_: AuthorizeResult(enterprise_id=None, team_id="T1",
                                              bot_token="xoxb-test", bot_user_id="UBOT",
                                              bot_id="B1"),
        signing_secret="unused", request_verification_enabled=False,
        process_before_response=True,  # run listeners inline so the test can assert
    )
    return app, assistant


def dispatch(app, event: dict):
    body = {"type": "event_callback", "team_id": "T1", "api_app_id": "A1",
            "event_id": "Ev1", "event": event}
    return app.dispatch(BoltRequest(body=body, mode="socket_mode"))


def test_mention_is_threaded(wired):
    app, a = wired
    dispatch(app, {"type": "app_mention", "channel": "C1", "user": "U1", "ts": "1.0",
                   "text": "<@UBOT> hi"})
    assert [t for _, t in a.questions] == [True]


def test_dm_is_answered_unthreaded(wired):
    app, a = wired
    dispatch(app, {"type": "message", "channel_type": "im", "channel": "D1", "user": "U1",
                   "ts": "1.0", "text": "pto?"})
    assert [t for _, t in a.questions] == [False]


@pytest.mark.parametrize("extra", [
    {"channel_type": "channel"},                          # channel chatter (mentions come separately)
    {"channel_type": "im", "subtype": "message_changed"},  # edits
    {"channel_type": "im", "bot_id": "B1"},               # bot posts, incl. our own
])
def test_other_messages_ignored(wired, extra):
    app, a = wired
    dispatch(app, {"type": "message", "channel": "D1", "user": "U1", "ts": "1.0", "text": "x", **extra})
    assert a.questions == []


def test_reactions_routed_with_bot_user_id(wired):
    app, a = wired
    item = {"type": "message", "channel": "C1", "ts": "2.0"}
    dispatch(app, {"type": "reaction_added", "user": "U1", "reaction": "+1", "item": item,
                   "item_user": "UBOT"})
    dispatch(app, {"type": "reaction_removed", "user": "U1", "reaction": "+1", "item": item,
                   "item_user": "UBOT"})
    assert [(b, added) for _, b, added in a.reactions] == [("UBOT", True), ("UBOT", False)]


def test_unmentioned_reply_in_bot_thread_is_a_follow_up(wired):
    app, a = wired
    reply = {"type": "message", "channel_type": "channel", "channel": "C1", "user": "U1",
             "ts": "60.0", "thread_ts": "50.0", "text": "what about contractors?"}
    dispatch(app, reply)
    assert [(e["ts"], t) for e, t in a.questions] == [("60.0", True)]


def test_channel_replies_elsewhere_or_with_mention_are_not_handled_here(wired):
    app, a = wired
    base = {"type": "message", "channel_type": "channel", "channel": "C1", "user": "U1",
            "ts": "61.0", "text": "hi"}
    dispatch(app, {**base, "thread_ts": "999.0"})                          # someone else's thread
    dispatch(app, {**base, "thread_ts": "50.0", "text": "<@UBOT> again"})  # app_mention handles it
    assert a.questions == []
