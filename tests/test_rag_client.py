import httpx
import pytest

from bot.rag_client import Answer, RagError, parse_sse

from .conftest import ANSWERED, NO_ANSWER, rag_returning


def test_parse_sse_handles_multiline_data_and_comments():
    lines = [": keep-alive", "data: {\"a\":", "data: 1}", "", "data: {\"b\": 2}", ""]
    assert list(parse_sse(lines)) == [{"a": 1}, {"b": 2}]


def test_parse_sse_flushes_last_event_without_blank_line():
    assert list(parse_sse(['data: {"x": 1}'])) == [{"x": 1}]


def test_ask_folds_events_into_answer():
    answer = rag_returning(ANSWERED).ask("pto?")
    assert answer.status == "answered"
    assert answer.text.startswith("New hires get **15 days**")
    assert [s.citations for s in answer.segments] == [[0], [0]]
    assert answer.cited == [0]
    assert answer.done["total_ms"] == 4200


def test_on_event_sees_partial_answers():
    seen = []
    rag_returning(ANSWERED).ask("pto?", on_event=lambda a: seen.append(a.text))
    assert "" in seen and any("15 days" in t for t in seen)


def test_citation_with_bad_index_is_ignored():
    a = Answer("q")
    a.apply({"type": "sources", "sources": [{}]})
    a.apply({"type": "citation", "source": 5})
    assert a.cited == []


def test_no_answer_keeps_related_hint():
    answer = rag_returning(NO_ANSWER).ask("parental leave?")
    assert answer.not_found
    assert answer.related_hint == "The documents do cover vacation and sick leave."


def test_http_error_status_raises():
    with pytest.raises(RagError, match="HTTP 422"):
        rag_returning(status=422, body=b'{"detail": "bad"}').ask("x")


def test_connection_error_raises():
    with pytest.raises(RagError, match="could not reach"):
        rag_returning(error=httpx.ConnectError("refused")).ask("x")


def test_stream_ending_early_raises():
    with pytest.raises(RagError, match="before finishing"):
        rag_returning(ANSWERED[:3]).ask("x")


def test_error_event_sets_error_status():
    answer = rag_returning([{"type": "error", "message": "Claude API error"}]).ask("x")
    assert answer.status == "error" and answer.error == "Claude API error"
