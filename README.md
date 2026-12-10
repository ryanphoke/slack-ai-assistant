# Slack AI Assistant for Company Docs (RAG with Citations)

[![CI](https://github.com/ryanphoke/slack-ai-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/ryanphoke/slack-ai-assistant/actions/workflows/ci.yml)

Your team asks questions in Slack, and the bot answers in a thread from your company docs. Each answer links to the exact document and section it came from. If the docs don't cover a question, the bot says *"I couldn't find that in our docs"* instead of guessing.

![Asking the docs assistant a question in Slack and getting a cited answer](docs/demo.gif)

| Right answer, right source | Refuses what the docs don't cover | Follow-ups in a thread | Speed and cost |
|---|---|---|---|
| **12/12** in-scope questions answered, citing the correct document | **8/8** off-topic questions refused, 7 of them before any LLM call | **4/4** handled ("what about in Tokyo?") | **1.9 s** median answer · **about 1¢** per answer with `claude-opus-5-5` |

From a 24-question run through the real pipeline ([eval/run_eval.py](eval/run_eval.py)); full results in [docs/eval_results.md](docs/eval_results.md). The run cost $0.18.

**Stack:** Slack Bolt for Python (Socket Mode) · FastAPI + PostgreSQL/pgvector RAG backend ([rag-document-assistant](https://github.com/ryanphoke/rag-document-assistant)) · Claude API with built-in citations · Docker Compose · GitHub Actions

---

## Features

- **Ask in Slack.** @mention the bot in any channel it's been added to, or send it a direct message.
- **Threaded replies.** Channel answers go into a thread under the question, so channels stay readable.
- **Follow-up questions.** Reply in the bot's thread, with no @mention needed, and it answers in context: after a question about the home office stipend, *"and is there one every year?"* is understood as being about the stipend. The backend rewrites the follow-up into a standalone question for search, and shows how it read it (*"Read as: Is there a home office stipend every year?"*) so a misreading is easy to spot. Answers still have to cite the docs; earlier answers in the thread are context, never a source. In a DM, messages within 15 minutes of each other count as one conversation.
- **Citations that link to the source.** Each claim ends with a numbered marker, like `[1]`, that links straight to the cited document, down to the Markdown heading or PDF page. A *Sources* list follows the answer.
- **Live answers.** The bot posts *"Searching the docs…"* right away, then edits that message as the answer streams in, so nobody stares at a silent channel for five seconds.
- **No guessing.** There are three layers:
  1. The backend's **relevance gate** skips the LLM call entirely when no passage is similar enough to the question.
  2. Claude is told to answer **only from the retrieved passages**, and to reply with a fixed sentence when they don't contain the answer.
  3. The bot **refuses any answer that cites nothing**, as a final check.

  In every case the user sees the same plain reply: *"I couldn't find that in our docs, so I won't guess."*

  <img src="docs/screenshots/not-found.png" alt="The bot replying &quot;I couldn't find that in our docs, so I won't guess&quot; to a question about the dress code" width="345">
- **👍 / 👎 feedback.** Reactions on the bot's answers are logged to Postgres next to the question, the answer and the cited sources. Removing a reaction removes the vote. `python -m bot.report` lists the helpful rate, recent thumbs-down answers, and questions the docs couldn't answer, which is a to-do list for your documentation.
- **No public URL needed.** Socket Mode connects out to Slack over a WebSocket, so the bot runs on a laptop or behind a firewall with no tunnel and no TLS setup.

## How it works

```mermaid
flowchart LR
  U[Slack user] -- "@docs-assistant question / DM" --> S[Slack]
  S -- Socket Mode event --> B[Bolt bot]
  B -- "1. placeholder in thread" --> S
  B -- "2. POST /api/ask (SSE)" --> R[RAG backend<br/>FastAPI]
  R -- hybrid search --> PG[(Postgres + pgvector)]
  R -- passages as search_result blocks --> C[Claude API<br/>citations on]
  R -- "text, citations, status" --> B
  B -- "3. chat.update: answer + [n] links + Sources" --> S
  U -- "👍 / 👎 reaction" --> S -- reaction event --> B -- feedback --> PG
```

1. The bot receives an `app_mention`, a direct message, or a reply in one of its own threads over Socket Mode, and posts a placeholder reply in a thread.
2. It sends the question to the RAG backend's streaming `/api/ask` endpoint, along with the earlier questions and answers from the thread, which it reads from its own log. If there is history, the backend first rewrites the question into a standalone search query. It then runs hybrid search (vector plus BM25 keyword), drops passages below the similarity threshold, and sends the rest to Claude as `search_result` blocks with citations enabled. The earlier turns go along too, as conversation context.
3. The bot folds the stream into an answer, converts Claude's Markdown to Slack `mrkdwn`, turns each citation into a numbered link (`DOCS_BASE_URL` + file name + `#heading` or `#page=N`), and edits the placeholder into the final message.
4. Each reply is stored in `slack_answers`, keyed by its Slack message timestamp. When someone adds or removes a 👍 or 👎 on that message, `reaction_added` and `reaction_removed` events update `slack_feedback`.

The backend is [rag-document-assistant](https://github.com/ryanphoke/rag-document-assistant), included as a git submodule; the bot only calls its HTTP API. Follow-up support (the optional `history` field on `/api/ask`) was added to the backend for this project; requests without it behave exactly as before. The backend's README covers retrieval and its own evals (20/20 retrieval, 99% of claims supported).

## Quick start

You need Docker, a Slack workspace where you can install apps, and a Claude API key.

```bash
git clone --recurse-submodules https://github.com/ryanphoke/slack-ai-assistant.git
cd slack-ai-assistant
cp .env.example .env     # then fill in the tokens (see Slack app setup below)
docker compose up --build
```

The first build takes a few minutes, because the backend image includes PyTorch and the embedding model. On first start the backend indexes `data/docs/`. The bot waits for indexing to finish, then logs `Connecting to Slack (Socket Mode)…`. Now ask it something in Slack.

If you cloned without `--recurse-submodules`, run `git submodule update --init` first.

## Slack app setup

This takes about five minutes. The included manifest sets every scope and event for you.

1. Go to **https://api.slack.com/apps** and click **Create New App** > **From an app manifest**.
2. Pick your workspace, then paste the contents of [`slack-app-manifest.yml`](slack-app-manifest.yml) (YAML tab) and click **Create**.
3. **App-level token (Socket Mode).** Go to **Basic Information** > **App-Level Tokens** > **Generate Token and Scopes**. Name it `socket`, add the scope `connections:write`, and click **Generate**. Copy the `xapp-…` token into `.env` as `SLACK_APP_TOKEN`.
4. **Install the app.** Go to **Install App** > **Install to Workspace** and click **Allow**. Copy the **Bot User OAuth Token** (`xoxb-…`) into `.env` as `SLACK_BOT_TOKEN`.
5. **Claude key.** Put your key from https://console.anthropic.com in `.env` as `ANTHROPIC_API_KEY`.
6. Start the stack (`docker compose up --build`).
7. **Try it.**
   - In a channel, type `/invite @docs-assistant`, then ask `@docs-assistant how much is the home office stipend?`
   - Or open the app under **Apps** in the Slack sidebar and send it a direct message.

What the manifest sets up, if you'd rather configure the app by hand:

| Setting | Value |
|---|---|
| Socket Mode | Enabled |
| Bot token scopes | `app_mentions:read`, `channels:history`, `groups:history`, `chat:write`, `im:history`, `im:read`, `im:write`, `reactions:read` |
| Bot events | `app_mention`, `message.channels`, `message.groups`, `message.im`, `reaction_added`, `reaction_removed` |
| App Home | Messages tab on, with "Allow users to send messages" checked |

`channels:history` and `groups:history` let the bot see replies in its own threads, so follow-ups don't need an @mention. It ignores every other channel message. Drop those two scopes and events if you'd rather have it respond only to @mentions.

If the bot doesn't respond:
- Check `docker compose logs bot`. A missing scope shows up there as `missing_scope`.
- After changing scopes or events (for example after updating to a newer manifest), reinstall the app (**Install App** > **Reinstall**).
- In channels, the bot must be a member of the channel. It answers @mentions and replies in threads it has already answered in.
- If DMs say *"Sending messages to this app has been turned off"*, enable the Messages tab under **App Home**.

## Using your own documents

Put PDFs or Markdown files in `data/docs/`, then index them:

```bash
docker compose exec backend python -m app.ingest           # add new and changed files
docker compose exec backend python -m app.ingest --reset   # rebuild the index from scratch
```

The demo documents describe **Brightwater Labs, a fictional company**: an employee handbook, an expense and travel policy, an IT and security policy, an onboarding guide and an on-call runbook. All of the details in them are made up.

**Citation links.** By default, a citation links to `DOCS_BASE_URL` + the file name, which suits docs kept in a Git repository: Markdown citations jump to the heading, and PDF citations to the page. If your docs live elsewhere, map file names to URLs in `data/doc_links.json`:

```json
{
  "Expense_and_Travel_Policy.md": "https://yourco.atlassian.net/wiki/spaces/FIN/pages/123/Expenses",
  "Employee_Handbook.md": "https://www.notion.so/yourco/Handbook-abc123"
}
```

## Feedback report

```bash
docker compose exec bot python -m bot.report
```

Real output from the demo workspace after a first round of testing:

```
Slack assistant feedback
========================
Questions:  15  (answered 11, not in docs 4, errors 0)
Votes:      +2 / -0  (100% helpful)

Not in the docs (candidates for new documentation):
  2026-12-10  Do we get holiday bonuses?
  2026-12-10  What are we having for lunch today?
  2026-12-10  What’s our dress code?
  2026-12-10  What’s our dress code?
```

Thumbs-down answers are listed with the documents they cited, so you can tell a retrieval miss from a gap in the docs. Questions the docs couldn't answer are a ready-made to-do list for documentation. Asked twice? Probably worth writing down.

The raw data is in two tables, `slack_answers` and `slack_feedback`. Answers record the question, the status, the cited documents with their links, the model, the cost and the latency. You can query them in the same database as the backend:

```bash
docker compose exec db psql -U rag -c "SELECT question, status, citations FROM slack_answers ORDER BY created_at DESC LIMIT 5"
```

## Configuration

All settings are environment variables, set in `.env`. See [.env.example](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `SLACK_BOT_TOKEN` | – | Bot User OAuth Token (`xoxb-…`) |
| `SLACK_APP_TOKEN` | – | App-level token with `connections:write` (`xapp-…`) |
| `ANTHROPIC_API_KEY` | – | Used by the backend to call Claude |
| `DOCS_BASE_URL` | this repo's `data/docs/` on GitHub | Base URL for citation links |
| `REQUIRE_CITATIONS` | `true` | Treat an answer that cites nothing as "not found" |
| `STREAM_UPDATE_SECONDS` | `1.2` | Seconds between live edits while an answer streams in; `0` posts only the final answer |
| `MIN_SIMILARITY` | `0.60` | Backend relevance gate. Raise it for a stricter "not found" |
| `CLAUDE_MODEL` / `CLAUDE_EFFORT` | `claude-opus-5-5` / `low` | The model the backend answers with |
| `BACKEND_PORT` / `DB_PORT` | `8000` / `5433` | Host ports, if those are already in use (for example by the standalone RAG demo) |

## Development

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt pytest ruff
pytest -q          # 53 tests, no network: fake Slack client + scripted SSE backend
ruff check .
```

To rerun the end-to-end eval behind the numbers at the top (it calls Claude, about 20¢ a run):

```bash
docker compose run --rm -T bot python eval/run_eval.py > docs/eval_results.md
```

To see what the bot would post, without Slack (the backend must be running):

```bash
python -m bot.ask "How much is the home office stipend?"
python -m bot.ask --json "..."    # Block Kit JSON; paste it into Slack's Block Kit Builder
```

The bot can also run outside Docker against the dockerized backend. Set `RAG_API_URL=http://localhost:8000` and `DATABASE_URL=postgresql://rag:rag@localhost:5433/rag`, then run `python -m bot.app`.

CI runs two jobs:
- **Lint and unit tests.**
- **Integration.** CI builds the full stack, indexes the docs, and checks that an off-topic question gets "I couldn't find that in our docs" through the real bot pipeline. The relevance gate stops that question before Claude, so CI needs no API key.

### Project layout

```
bot/
  app.py          Bolt wiring: events -> Assistant (Socket Mode entry point)
  assistant.py    question and reaction handling (threading, placeholder, logging)
  rag_client.py   streaming client for the backend's /api/ask (SSE)
  formatting.py   Markdown -> Slack mrkdwn, citation links, Block Kit messages
  links.py        cited source -> URL (base URL + anchor, or per-doc override)
  storage.py      slack_answers / slack_feedback tables
  ask.py          CLI: print the Slack message for a question
  report.py       CLI: feedback report
data/docs/        demo documents (fictional company)
eval/             end-to-end eval: questions + runner
rag-document-assistant/   RAG backend (git submodule)
slack-app-manifest.yml    one-paste Slack app configuration
```

## Deploying

Socket Mode makes hosting simple: the bot only makes **outbound** connections, to Slack and to the backend. There's no public URL, inbound port, TLS certificate or load balancer to set up.

- **A small VM** (for example a $5–10/month droplet or Lightsail instance; idle, the whole stack uses about 500 MB of memory, and 2 GB leaves room for indexing): install Docker, copy `.env`, and run `docker compose up -d`. The `restart: unless-stopped` policy brings the bot back after a reboot. Close every inbound port except SSH; the backend's port 8000 doesn't need to be public either.
- **A platform such as Railway, Render or Fly.io:** deploy `bot` as a worker (no HTTP port) and the backend as a private service, with a managed Postgres that has the `pgvector` extension.
- **Behind a company firewall:** it works as-is, as long as outbound HTTPS to `slack.com` and `api.anthropic.com` is allowed.

For production use, also back up the Postgres volume (it holds the index and the feedback log), and use a separate Slack app per environment so test messages don't land in the real workspace.

## Limitations and next steps

What this version deliberately doesn't do, and what it would take:

- **Everyone sees every document.** There is no per-channel or per-team access control, so this suits company-wide docs such as handbooks and policies. Restricting HR or finance docs to certain channels would mean tagging documents with an audience at ingest time and filtering retrieval by the channel the question came from.
- **Documents are re-indexed by hand.** Nothing syncs from Confluence, Notion or Google Drive yet. The next step is a scheduled job that pulls changed pages through those APIs and runs the existing ingest. Unchanged files are already skipped by hash.
- **One workspace, one process.** The bot runs with a single bot token, which is right for an internal tool. Offering it to many companies would need Slack's OAuth install flow, a token store per workspace, and separate document sets per customer.
- **Follow-ups see the bot's own Q&A, not the whole thread.** If people discuss something among themselves in the thread and then ask the bot, it only knows its earlier questions and answers. It also answers every reply in its threads, including ones meant for a colleague; teams that mind can drop the `channels:history` scope and @mention the bot for follow-ups.
- **Answers are in English and text only.** Scanned PDFs (images without a text layer) aren't indexed, and tables in PDFs lose their layout.

## Recording the demo GIF

1. Start the stack. In Slack, use a clean channel such as `#ask-the-docs`, with the sidebar collapsed and the window about 1000 × 700.
2. Record the window with a screen recorder that exports GIFs, such as [ScreenToGif](https://www.screentogif.com/) (Windows), [Kap](https://getkap.co/) (macOS) or Peek (Linux).
3. Ask `@docs-assistant How many vacation days do I get, and can I carry them over?`. Show the thread opening, the answer streaming in, the `[1]` citation, and the *Sources* list. Click a source to show it opening the document at the right heading.
4. Optionally, ask something the docs don't cover, like `@docs-assistant what's our dress code?`, to show the "couldn't find that" reply. Then add a 👍 to the first answer.
5. Trim the recording to about 20 seconds at 10–15 fps and save it as `docs/demo.gif`.

Good demo questions for the sample docs:
- How much is the home office stipend?
- What's the hotel limit in London?
- I lost my security key, what do I do?
- How fast do I need to acknowledge an on-call page?
- Can I use AI tools with customer data?

## License

MIT
