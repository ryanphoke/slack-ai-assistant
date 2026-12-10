"""Print a feedback report: answer quality votes and questions the docs couldn't answer.

    python -m bot.report
"""

from __future__ import annotations

from .config import get_settings
from .storage import get_store


def main() -> None:
    store = get_store(get_settings().database_url)
    s = store.summary()
    votes = s["thumbs_up"] + s["thumbs_down"]
    rate = f"{100 * s['thumbs_up'] / votes:.0f}% helpful" if votes else "no votes yet"
    print("Slack assistant feedback")
    print("========================")
    print(f"Questions:  {s['questions']}  (answered {s['answered']}, "
          f"not in docs {s['not_found']}, errors {s['errors']})")
    print(f"Votes:      +{s['thumbs_up']} / -{s['thumbs_down']}  ({rate})")

    down = store.recent_downvotes()
    if down:
        print("\nRecent thumbs-down (review these answers):")
        for r in down:
            docs = ", ".join(sorted({c["title"] for c in r["citations"] if c.get("title")})) or "-"
            print(f"  {r['created_at']:%Y-%m-%d}  -{r['downvotes']}  [{r['status']}] "
                  f"{r['question']}\n      cited: {docs}")

    gaps = store.unanswered()
    if gaps:
        print("\nNot in the docs (candidates for new documentation):")
        for r in gaps:
            print(f"  {r['created_at']:%Y-%m-%d}  {r['question']}")


if __name__ == "__main__":
    main()
