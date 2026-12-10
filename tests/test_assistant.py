import time

from bot.assistant import HELP_TEXT, clean_question, vote_for
from bot.formatting import NOT_FOUND_TEXT

from .conftest import ANSWERED, NOT_FOUND, make_assistant, rag_returning, sse

MENTION = {"type": "app_mention", "channel": "C1", "user": "U9", "ts": "100.0001",
           "text": "<@UBOT> how many vacation days do new hires get?"}


def test_clean_question():
    assert clean_question("<@U123ABC> hi  <@W9|bob>  there") == "hi there"
    assert clean_question("see <https://x.io|x.io> &amp; <mailto:a@b.c>") == "see x.io & mailto:a@b.c"
    assert clean_question("<@U1>") == ""


def test_vote_for():
    assert vote_for("+1") == 1 and vote_for("thumbsup::skin-tone-4") == 1
    assert vote_for("-1") == -1 and vote_for("thumbsdown") == -1
    assert vote_for("tada") is None


def test_mention_gets_threaded_cited_answer(slack, store, links):
    bot = make_assistant(rag_returning(ANSWERED), store, links)
    bot.handle_question(slack, MENTION, team_id="T1")

    # Placeholder posted in a thread under the question, then edited into the answer.
    assert slack.posts[0]["thread_ts"] == "100.0001"
    assert "Searching" in slack.posts[0]["text"]
    final = slack.updates[-1]
    assert final["ts"] == "200.0001"
    assert "*15 days*" in final["blocks"][0]["text"]["text"]
    assert "*Sources*" in final["blocks"][1]["text"]["text"]

    row = store.answers[("C1", "200.0001")]
    assert row["question"] == "how many vacation days do new hires get?"
    assert row["status"] == "answered" and row["user_id"] == "U9" and row["thread_ts"] == "100.0001"
    assert row["citations"][0]["url"].endswith("Employee_Handbook.md#vacation-pto")
    assert row["total_ms"] == 4200


def test_question_inside_thread_stays_in_that_thread(slack, store, links):
    bot = make_assistant(rag_returning(ANSWERED), store, links)
    bot.handle_question(slack, {**MENTION, "ts": "150.0", "thread_ts": "90.0"})
    assert slack.posts[0]["thread_ts"] == "90.0"


def test_dm_reply_is_not_threaded(slack, store, links):
    bot = make_assistant(rag_returning(ANSWERED), store, links)
    bot.handle_question(slack, {**MENTION, "channel": "D1", "text": "pto?"}, threaded=False)
    assert slack.posts[0]["thread_ts"] is None


def test_empty_mention_gets_help(slack, store, links):
    bot = make_assistant(rag_returning(ANSWERED), store, links)
    bot.handle_question(slack, {**MENTION, "text": "<@UBOT>"})
    assert slack.posts == [{"channel": "C1", "thread_ts": "100.0001", "text": HELP_TEXT}]
    assert not store.answers


def test_not_found_is_said_plainly_and_logged(slack, store, links):
    bot = make_assistant(rag_returning(NOT_FOUND), store, links)
    bot.handle_question(slack, MENTION)
    assert slack.updates[-1]["text"] == NOT_FOUND_TEXT
    assert store.answers[("C1", "200.0001")]["status"] == "not_found"


def test_backend_down_replaces_placeholder_with_apology(slack, store, links):
    bot = make_assistant(rag_returning(status=502, body=b"bad gateway"), store, links)
    bot.handle_question(slack, MENTION)
    assert ":warning:" in slack.updates[-1]["blocks"][0]["text"]["text"]
    row = store.answers[("C1", "200.0001")]
    assert row["status"] == "error" and "502" in row["answer"]


def test_duplicate_event_answered_once(slack, store, links):
    bot = make_assistant(rag_returning(ANSWERED), store, links)
    bot.handle_question(slack, MENTION)
    bot.handle_question(slack, MENTION)
    assert len(slack.posts) == 1


def test_store_failure_does_not_break_answering(slack, links):
    class Broken:
        def record_answer(self, **row):
            raise RuntimeError("db down")

    bot = make_assistant(rag_returning(ANSWERED), Broken(), links)
    bot.handle_question(slack, MENTION)
    assert "*Sources*" in slack.updates[-1]["blocks"][1]["text"]["text"]


def test_streaming_edits_placeholder(slack, store, links, monkeypatch):
    clock = iter(range(0, 1000, 5))  # every event is 5 s after the last
    monkeypatch.setattr(time, "monotonic", lambda: next(clock))
    bot = make_assistant(rag_returning(ANSWERED), store, links, stream_update_seconds=1)
    bot.handle_question(slack, MENTION)
    previews = [u for u in slack.updates[:-1] if "Writing" in str(u["blocks"])]
    assert previews, "expected at least one streaming preview edit"
    assert "Writing" not in str(slack.updates[-1]["blocks"])


# -- Feedback ---------------------------------------------------------------

def reaction(name: str, user: str = "U9", item_user: str = "UBOT", ts: str = "200.0001") -> dict:
    return {"type": "reaction_added", "user": user, "reaction": name, "item_user": item_user,
            "item": {"type": "message", "channel": "C1", "ts": ts}}


def test_thumbs_up_and_down_logged_and_removed(slack, store, links):
    bot = make_assistant(rag_returning(ANSWERED), store, links)
    bot.handle_question(slack, MENTION)

    bot.handle_reaction(reaction("+1"), "UBOT", added=True)
    bot.handle_reaction(reaction("-1::skin-tone-2", user="U7"), "UBOT", added=True)
    assert store.votes == {("C1", "200.0001", "U9", 1), ("C1", "200.0001", "U7", -1)}

    bot.handle_reaction(reaction("+1"), "UBOT", added=False)
    assert store.votes == {("C1", "200.0001", "U7", -1)}


def test_irrelevant_reactions_ignored(slack, store, links):
    bot = make_assistant(rag_returning(ANSWERED), store, links)
    bot.handle_question(slack, MENTION)
    bot.handle_reaction(reaction("tada"), "UBOT", added=True)                  # not a vote
    bot.handle_reaction(reaction("+1", item_user="U5"), "UBOT", added=True)    # someone else's message
    bot.handle_reaction(reaction("+1", user="UBOT"), "UBOT", added=True)       # the bot itself
    bot.handle_reaction(reaction("+1", ts="999.0"), "UBOT", added=True)        # not a logged answer
    assert store.votes == set()


def test_sse_helper_roundtrip():
    assert sse({"a": 1}) == b'data: {"a": 1}\n\n'
