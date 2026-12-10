"""Render an Answer as Slack Block Kit.

Claude writes standard Markdown; Slack's ``mrkdwn`` is a different dialect
(``*bold*``, ``_italic_``, ``<url|text>`` links, no headings), so the answer is
converted here. Citation markers become numbered links straight to the cited
document, and a "Sources" list follows the answer.
"""

from __future__ import annotations

import re

from .links import DocLinks
from .rag_client import Answer

NOT_FOUND_TEXT = "I couldn't find that in our docs, so I won't guess."
ERROR_TEXT = "Sorry, I couldn't get an answer from the docs service just now. Please try again in a minute."
SEARCHING_TEXT = ":mag: Searching the docs…"
FEEDBACK_HINT = "React with :+1: or :-1: to rate this answer"

SECTION_LIMIT = 3000  # max characters in one section block's text
FALLBACK_LIMIT = 3500  # notification text

# Private-use characters mark citation positions while the Markdown is converted.
_CITE_OPEN, _CITE_CLOSE = "", ""
_CITE_RE = re.compile(f"{_CITE_OPEN}(\\d+){_CITE_CLOSE}")


# ---------------------------------------------------------------------------
# Markdown -> mrkdwn
# ---------------------------------------------------------------------------


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _inline(text: str) -> str:
    """Convert inline Markdown (outside code) to mrkdwn. ``text`` is already escaped."""
    links: list[str] = []

    def keep_link(m: re.Match) -> str:
        links.append(f"<{m.group(2)}|{m.group(1)}>")
        return f"{len(links) - 1}"

    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", keep_link, text)
    # Bold first, parked on a placeholder so the italic rule can't see it.
    text = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", "\\1", text)
    text = re.sub(r"__(?=\S)(.+?)(?<=\S)__", "\\1", text)
    text = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"_\1_", text)
    text = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"~\1~", text)
    text = text.replace("", "*")
    return re.sub("(\\d+)", lambda m: links[int(m.group(1))], text)


def markdown_to_mrkdwn(md: str) -> str:
    out: list[str] = []
    in_fence = False
    for line in md.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append("```")
            continue
        if in_fence:
            out.append(_escape(line))
            continue
        # Inline code spans are left as they are (escaped only).
        parts = re.split(r"(`[^`\n]+`)", line)
        converted = "".join(
            _escape(p) if p.startswith("`") and p.endswith("`") and len(p) > 1 else _inline(_escape(p))
            for p in parts
        )
        if m := re.match(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$", converted):
            converted = f"*{m.group(1).strip('*')}*"
        elif m := re.match(r"^(\s*)[-*+]\s+(.*)$", converted):
            depth = len(m.group(1).expandtabs(4)) // 2
            converted = "    " * depth + ("• " if depth == 0 else "◦ ") + m.group(2)
        elif re.match(r"^\s*([-*_])(\s*\1){2,}\s*$", converted):
            converted = "──────────"
        elif converted.startswith("&gt; "):
            converted = ">" + converted[4:]  # block quote: Slack needs a literal ">"
        out.append(converted)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


# ---------------------------------------------------------------------------
# Citations
# ---------------------------------------------------------------------------


def _with_markers(answer: Answer) -> str:
    """Answer Markdown with a citation token after each cited span (before any
    trailing whitespace, so markers hug the sentence they support).

    Claude cites per span, so two sentences from the same source often arrive as
    two spans: "A.[1] B.[1]". When the next cited span on the same line cites
    the same sources, the marker is left to that span: "A. B.[1]"."""
    segs = answer.segments
    pieces = []
    for i, seg in enumerate(segs):
        nums = sorted(set(seg.citations))
        if nums:
            # Text between this marker and the next span's marker.
            between = seg.text[len(seg.text.rstrip()) :]
            for later in segs[i + 1 :]:
                if later.citations:
                    between += later.text.rstrip()
                    if "\n" not in between and sorted(set(later.citations)) == nums:
                        nums = []  # same sources, same line: the later marker covers both
                    break
                between += later.text
        if not nums:
            pieces.append(seg.text)
            continue
        body = seg.text.rstrip()
        tail = seg.text[len(body) :]
        markers = "".join(f"{_CITE_OPEN}{i}{_CITE_CLOSE}" for i in nums)
        pieces.append(body + markers + tail)
    return "".join(pieces).strip()


def _source_label(src: dict) -> str:
    title = src.get("title") or src.get("document") or "Untitled"
    loc = src.get("location")
    return f"{title} · {loc}" if loc else title


def render_answer_text(answer: Answer, links: DocLinks) -> tuple[str, list[tuple[int, dict]]]:
    """Return (mrkdwn answer with linked [n] markers, [(n, source), ...] cited).

    Sources are renumbered 1..k in order of first citation, so the reader sees
    [1], [2], [3] rather than the backend's retrieval ranks."""
    md = _with_markers(answer)
    order: dict[int, int] = {}
    for m in _CITE_RE.finditer(md):
        order.setdefault(int(m.group(1)), len(order) + 1)
    text = markdown_to_mrkdwn(md)

    def marker(m: re.Match) -> str:
        idx = int(m.group(1))
        n = order[idx]
        url = links.url(answer.sources[idx])
        return f"<{url}|[{n}]>" if url else f"[{n}]"

    # Collapse "[1][1]" when two adjacent segments cite the same source.
    text = re.sub(f"({_CITE_OPEN}\\d+{_CITE_CLOSE})(?:\\1)+", r"\1", text)
    text = _CITE_RE.sub(marker, text)
    cited = sorted(((n, answer.sources[i]) for i, n in order.items()), key=lambda t: t[0])
    return text, cited


def sources_mrkdwn(cited: list[tuple[int, dict]], links: DocLinks) -> str:
    lines = ["*Sources*"]
    for n, src in cited:
        label = _escape(_source_label(src))
        url = links.url(src)
        lines.append(f"{n}. <{url}|{label}>" if url else f"{n}. {label}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


def _split(text: str, limit: int = SECTION_LIMIT) -> list[str]:
    """Split on paragraph (then line) boundaries into pieces of at most ``limit``."""
    chunks: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n\n", 0, limit)
        if cut <= 0:
            cut = rest.rfind("\n", 0, limit)
        if cut <= 0:
            cut = rest.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        chunks.append(rest)
    return chunks


def _sections(text: str) -> list[dict]:
    return [{"type": "section", "text": {"type": "mrkdwn", "text": t}} for t in _split(text)]


def _context(text: str) -> dict:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}


def _fmt_seconds(ms: int | None) -> str:
    return f"{ms / 1000:.1f} s" if ms else ""


def searching_message() -> tuple[str, list[dict]]:
    return "Searching the docs…", [_context(SEARCHING_TEXT)]


def progress_message(answer: Answer, links: DocLinks) -> tuple[str, list[dict]]:
    """What the placeholder shows while the answer streams in."""
    if not answer.text:
        return searching_message()
    text, _ = render_answer_text(answer, links)
    return text[:FALLBACK_LIMIT], [*_sections(text), _context(":hourglass_flowing_sand: Writing…")]


def final_message(answer: Answer, links: DocLinks, require_citations: bool = True
                  ) -> tuple[str, list[dict], str]:
    """Return (fallback text, blocks, outcome). Outcome is what gets logged:
    answered | not_found | error."""
    if answer.status in ("error", "refused") or answer.error:
        return ERROR_TEXT, [*_sections(f":warning: {ERROR_TEXT}")], "error"

    text, cited = render_answer_text(answer, links)
    if answer.not_found or not text or (require_citations and not cited):
        blocks = _sections(f":mag: {NOT_FOUND_TEXT}")
        hint = answer.related_hint
        if hint:
            blocks.append(_context(markdown_to_mrkdwn(hint)))
        blocks.append(_context(FEEDBACK_HINT))
        return NOT_FOUND_TEXT, blocks, "not_found"

    footer = FEEDBACK_HINT
    if took := _fmt_seconds(answer.done.get("total_ms")):
        footer += f" · answered in {took}"
    if answer.search_query and answer.search_query.strip() != answer.question.strip():
        # Follow-up: show how the question was read, so a wrong reading is easy to spot.
        footer += f"\n:link: Read as: _{_escape(answer.search_query)}_"
    blocks = [
        *_sections(text),
        *_sections(sources_mrkdwn(cited, links)),
        _context(footer),
    ]
    return text[:FALLBACK_LIMIT], blocks, "answered"
