"""Ask the backend a question and print what the bot would post, without Slack.

    python -m bot.ask "How many vacation days do new hires get?"
    python -m bot.ask --json "..."      # the Block Kit payload, for the Block Kit Builder
"""

from __future__ import annotations

import argparse
import json

from .config import get_settings
from .formatting import final_message
from .links import DocLinks
from .rag_client import RagClient


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("question")
    p.add_argument("--json", action="store_true", help="print Block Kit JSON")
    args = p.parse_args()

    s = get_settings()
    answer = RagClient(s.rag_api_url, timeout=s.rag_timeout_seconds).ask(args.question)
    links = DocLinks.from_settings(s.docs_base_url, s.doc_links_file)
    _text, blocks, outcome = final_message(answer, links, s.require_citations)
    if args.json:
        print(json.dumps({"blocks": blocks}, indent=2, ensure_ascii=False))
        return
    print(f"[{outcome} / backend: {answer.status}]\n")
    for b in blocks:
        if b["type"] == "section":
            print(b["text"]["text"], end="\n\n")
        elif b["type"] == "context":
            print("  " + " ".join(e["text"] for e in b["elements"]), end="\n\n")


if __name__ == "__main__":
    main()
