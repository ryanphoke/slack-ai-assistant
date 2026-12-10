from bot.formatting import (
    NOT_FOUND_TEXT,
    _split,
    final_message,
    markdown_to_mrkdwn,
    progress_message,
)
from bot.links import DocLinks, github_anchor
from bot.rag_client import Answer

from .conftest import ANSWERED, BASE, EXPENSES, NO_ANSWER, NOT_FOUND, PTO


def build(events) -> Answer:
    a = Answer("q")
    for ev in events:
        a.apply(ev)
    return a


# -- Markdown -> mrkdwn -------------------------------------------------------

def test_bold_italic_strike():
    assert markdown_to_mrkdwn("**bold** and *it* and ~~gone~~") == "*bold* and _it_ and ~gone~"


def test_links_and_escaping():
    assert markdown_to_mrkdwn("a < b & [docs](https://x.io/a_b)") == "a &lt; b &amp; <https://x.io/a_b|docs>"


def test_headings_bullets_and_quotes():
    md = "## Steps\n- one\n  - nested\n* two\n> quoted"
    assert markdown_to_mrkdwn(md) == "*Steps*\n• one\n    ◦ nested\n• two\n> quoted"


def test_code_is_left_alone():
    md = "Run `a**b**c` then:\n```\nx = **y**\n```"
    assert markdown_to_mrkdwn(md) == "Run `a**b**c` then:\n```\nx = **y**\n```"


def test_split_respects_limit_and_paragraphs():
    text = "\n\n".join(["word " * 100] * 20)
    parts = _split(text, 1000)
    assert all(len(p) <= 1000 for p in parts)
    assert "".join(parts).replace(" ", "") == text.replace("\n", "").replace(" ", "")


# -- Links --------------------------------------------------------------------

def test_github_anchor():
    assert github_anchor("Meals & Per Diem") == "meals--per-diem"
    assert github_anchor("Vacation (PTO)") == "vacation-pto"


def test_doc_urls():
    links = DocLinks(BASE, {"Expense_Policy.md": "https://wiki.example.com/expenses"})
    assert links.url(PTO) == BASE + "Employee_Handbook.md#vacation-pto"
    assert links.url(EXPENSES) == "https://wiki.example.com/expenses"
    pdf = {"document": "Security Policy.pdf", "page_start": 4}
    assert links.url(pdf) == BASE + "Security%20Policy.pdf#page=4"
    assert DocLinks("").url(PTO) is None


# -- Messages -----------------------------------------------------------------

def test_answer_has_linked_markers_and_sources(links):
    text, blocks, outcome = final_message(build(ANSWERED), links)
    assert outcome == "answered"
    url = BASE + "Employee_Handbook.md#vacation-pto"
    body = blocks[0]["text"]["text"]
    # Bold converted, marker hugs the sentence, duplicate adjacent markers collapsed.
    assert body.startswith(f"New hires get *15 days* of PTO a year<{url}|[1]>, accrued monthly.")
    assert body.endswith(f"• Unused days roll over (up to 5)<{url}|[1]>")
    sources = blocks[1]["text"]["text"]
    assert sources == f"*Sources*\n1. <{url}|Employee Handbook · Time Off &gt; Vacation (PTO)>"
    footer = blocks[2]["elements"][0]["text"]
    assert ":+1:" in footer and "4.2 s" in footer


def cited(*parts) -> Answer:
    """Answer from (text, [source indexes]) spans."""
    events = [{"type": "sources", "sources": [PTO, EXPENSES]}]
    for text, srcs in parts:
        events += [{"type": "block"}, {"type": "delta", "text": text}]
        events += [{"type": "citation", "source": s} for s in srcs]
    return build([*events, {"type": "done", "status": "answered"}])


def test_repeated_marker_on_same_line_is_merged(links):
    a = cited(("Stipend is $1,000. Then $300 a year.", [0]), (" Submit receipts.", [0]))
    body = final_message(a, links)[1][0]["text"]["text"]
    assert body.count("[1]") == 1 and body.endswith("Submit receipts.<" + links.url(PTO) + "|[1]>")


def test_markers_kept_across_lines_and_different_sources(links):
    bullets = cited(("- Stipend is $1,000.", [0]), ("\n- Annual $300.", [0]))
    assert final_message(bullets, links)[1][0]["text"]["text"].count("[1]") == 2
    mixed = cited(("Stipend is $1,000.", [0]), (" Meals $75.", [1]), (" More.", [0]))
    assert final_message(mixed, links)[1][0]["text"]["text"].count("|[1]>") == 2


def test_sources_renumbered_in_citation_order(links):
    events = [
        {"type": "sources", "sources": [PTO, EXPENSES]},
        {"type": "block"}, {"type": "delta", "text": "Meals are capped"},
        {"type": "citation", "source": 1},
        {"type": "block"}, {"type": "delta", "text": " and PTO is 15 days."},
        {"type": "citation", "source": 0},
        {"type": "done", "status": "answered"},
    ]
    _, blocks, _ = final_message(build(events), links)
    assert "|[1]>" in blocks[0]["text"]["text"].split("and PTO")[0]
    lines = blocks[1]["text"]["text"].splitlines()
    assert "Expense &amp; Travel Policy" in lines[1] and "Employee Handbook" in lines[2]


def test_not_found(links):
    text, blocks, outcome = final_message(build(NOT_FOUND), links)
    assert outcome == "not_found" and text == NOT_FOUND_TEXT
    assert NOT_FOUND_TEXT in blocks[0]["text"]["text"]
    assert not any("Sources" in b.get("text", {}).get("text", "") for b in blocks)


def test_no_answer_shows_related_topics(links):
    _, blocks, outcome = final_message(build(NO_ANSWER), links)
    assert outcome == "not_found"
    assert blocks[1]["elements"][0]["text"] == "The documents do cover vacation and sick leave."


def test_uncited_answer_is_treated_as_not_found(links):
    events = [{"type": "sources", "sources": [PTO]}, {"type": "block"},
              {"type": "delta", "text": "Probably 20 days."}, {"type": "done", "status": "answered"}]
    assert final_message(build(events), links)[2] == "not_found"
    assert final_message(build(events), links, require_citations=False)[2] == "answered"


def test_error(links):
    a = Answer("q", status="error", error="boom")
    text, blocks, outcome = final_message(a, links)
    assert outcome == "error" and ":warning:" in blocks[0]["text"]["text"]
    assert "boom" not in text  # internal errors are logged, not shown


def test_progress_message(links):
    assert "Searching" in progress_message(build(ANSWERED[:2]), links)[0]
    _, blocks = progress_message(build(ANSWERED[:4]), links)
    assert "*15 days*" in blocks[0]["text"]["text"]
    assert "Writing" in blocks[-1]["elements"][0]["text"]
