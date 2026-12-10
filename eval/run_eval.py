"""End-to-end eval: ask every question in questions.json through the bot's real
pipeline (backend retrieval + Claude + the bot's answer/"not found" rules) and
report outcome accuracy, citation accuracy, latency and cost.

    docker compose run --rm -T bot python eval/run_eval.py > docs/eval_results.md

Progress goes to stderr and the Markdown report to stdout (or to --out).

Each question is either in scope ("answered", with the document the answer must
cite) or out of scope ("not_found"). Some carry earlier turns of a thread, to
test follow-up questions. This calls Claude for most questions (about a cent each).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.config import get_settings  # noqa: E402
from bot.formatting import final_message  # noqa: E402
from bot.links import DocLinks  # noqa: E402
from bot.rag_client import RagClient  # noqa: E402


def pct(n: int, d: int) -> str:
    return f"{n}/{d}" if d else "-"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--questions", default=str(Path(__file__).with_name("questions.json")))
    p.add_argument("--out", help="write a Markdown report here")
    args = p.parse_args()

    s = get_settings()
    rag = RagClient(s.rag_api_url, timeout=s.rag_timeout_seconds)
    links = DocLinks(s.docs_base_url)
    cases = json.loads(Path(args.questions).read_text(encoding="utf-8"))

    rows = []
    for c in cases:
        a = rag.ask(c["question"], history=c.get("history"))
        _, _, outcome = final_message(a, links, s.require_citations)
        cited = sorted({a.sources[i]["document"] for i in a.cited}) if outcome == "answered" else []
        ok = outcome == c["expect"] and (c["expect"] != "answered" or c["doc"] in cited)
        rows.append({**c, "outcome": outcome, "cited": cited, "ok": ok,
                     "ms": a.done.get("total_ms") or 0, "cost": float(a.done.get("cost_usd") or 0),
                     "read_as": a.search_query, "model": a.done.get("model")})
        mark = "PASS" if ok else "FAIL"
        print(f"{mark}  {outcome:<9} {rows[-1]['ms']:>5} ms  ${rows[-1]['cost']:.4f}  {c['question']}",
              file=sys.stderr)

    def group(pred):
        g = [r for r in rows if pred(r)]
        return g, sum(r["ok"] for r in g)

    single_in, single_in_ok = group(lambda r: r["expect"] == "answered" and not r.get("history"))
    out_scope, out_ok = group(lambda r: r["expect"] == "not_found" and not r.get("history"))
    follow, follow_ok = group(lambda r: bool(r.get("history")))
    answered = [r for r in rows if r["outcome"] == "answered"]
    refused = [r for r in rows if r["outcome"] == "not_found"]
    ans_ms = [r["ms"] for r in answered]
    total_cost = sum(r["cost"] for r in rows)

    models = sorted({r["model"] for r in rows if r["model"]})
    lines = [
        "# Slack assistant eval",
        "",
        f"{len(rows)} questions through the bot's real pipeline "
        f"(answer model: {', '.join(f'`{m}`' for m in models) or 'none called'}). "
        "Questions: [eval/questions.json](../eval/questions.json).",
        "",
        "| Metric | Result |",
        "|---|---|",
        "| In-scope questions answered and citing the right document | "
        f"**{pct(single_in_ok, len(single_in))}** |",
        "| Out-of-scope questions refused (\"couldn't find that in our docs\") | "
        f"**{pct(out_ok, len(out_scope))}** |",
        f"| Follow-up questions in a thread handled correctly | **{pct(follow_ok, len(follow))}** |",
        f"| Median time to a full answer | "
        f"{f'{statistics.median(ans_ms) / 1000:.1f} s' if ans_ms else '-'} |",
        f"| Mean cost per answered question | "
        f"{f'{100 * statistics.mean(r['cost'] for r in answered):.1f}¢' if answered else '-'} |",
        f"| Refusals that never called Claude (relevance gate) | "
        f"{sum(r['cost'] == 0 for r in refused)}/{len(refused)} |",
        f"| Total cost of this run | ${total_cost:.2f} |",
        "",
        "| | Question | Expected | Got | Cited | Time | Cost |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        q = r["question"] + (f"<br>*follow-up, read as:* {r['read_as']}" if r.get("history") else "")
        exp = r["expect"] + (f" ({r['doc']})" if r["expect"] == "answered" else "")
        lines.append(f"| {'✅' if r['ok'] else '❌'} | {q} | {exp} | {r['outcome']} | "
                     f"{', '.join(r['cited']) or '-'} | {r['ms'] / 1000:.1f} s | ${r['cost']:.4f} |")
    report = "\n".join(lines)
    if args.out:
        Path(args.out).write_text(report + "\n", encoding="utf-8")
    else:
        print(report)
    sys.exit(0 if all(r["ok"] for r in rows) else 1)


if __name__ == "__main__":
    main()
