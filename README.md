# Slack Knowledge Agent

Agentic Slack knowledge assistant built with **PydanticAI**. Slack is the source of truth — no vector DB, no persistent knowledge store.

## Architecture

```
User Question
     │
     ▼
PydanticAI Agent (orchestration + tool calling + structured output)
     │
     ├── slack_search_messages      → User token (search:read) — whole workspace
     ├── slack_get_thread           → Bot token, then user token if bot not in channel
     ├── slack_get_channel_history  → Bot token, then user token if bot not in channel
     └── slack_get_message_context  → Bot token, then user token if bot not in channel
     │
     ▼
On-demand Slack API retrieval (dual token)
     │
     ▼ (optional, request-scoped)
BM25 / overlap reranking (in-memory, discarded after run)
     │
     ▼
AgentAnswer (summary, sources, confidence)
```

## Setup

```bash
cd slack-tool
python -m venv .venv
source .venv/bin/activate
pip install -e ".[ranking]"
cp .env.example .env
# Edit .env with SLACK_BOT_TOKEN, model keys, etc.
```

### Dual-token setup (cross-channel search)

| Token | Env var | Purpose |
|-------|---------|---------|
| Bot `xoxb-` | `SLACK_BOT_TOKEN` | Thread/history when bot is in channel; `@mention` replies later |
| User `xoxp-` | `SLACK_USER_TOKEN` | **Workspace search** — find `#sales` while bot only lives in `#engineering` |

**Bot Token Scopes** (Company Knowledge Bot):

- `channels:history`, `channels:read`
- `users:read` (recommended)
- `chat:write`, `app_mentions:read` — required for `@mention` replies

**User Token Scopes**:

- `search:read` — required for `search.messages`
- `channels:history`, `channels:read` — read threads/context in channels the user can see (even if bot is not invited)

After adding scopes: **Install App → Reinstall to Workspace**, then copy both tokens into `.env`.

```env
SLACK_BOT_TOKEN=xoxb-...
SLACK_USER_TOKEN=xoxp-...
```

Verify tokens:

```bash
slack-agent --verify-slack
```

The installing user must be able to see target public channels in Slack (normal membership rules).

## Usage

### CLI

```bash
slack-agent "Who owns the SOC2 audit?"
```

### Slack UI (`@mention` via Events API + ngrok)

1. **Slack app → Event Subscriptions** → Enable  
   - Request URL: `https://<your-ngrok-host>/slack/events`  
   - Subscribe to bot event: **`app_mention`**

2. **Basic Information** → copy **Signing Secret** → `.env`:
   ```env
   SLACK_SIGNING_SECRET=...
   ```

3. **Terminal A** — run the events server:
   ```bash
   source .venv/bin/activate
   pip install -e .
   slack-agent-server
   ```

4. **Terminal B** — expose port 3000:
   ```bash
   ngrok http 3000
   ```

5. Paste the ngrok HTTPS URL + `/slack/events` into Slack (Slack sends `url_verification` challenge automatically).

6. In a public channel: `/invite @Company Knowledge Bot` then:
   ```
   @Company Knowledge Bot who owns the SOC2 audit?
   ```

The bot replies in the **thread** with Summary, Sources, and Confidence (same agent as CLI; no vector DB).

Or from Python:

```python
import asyncio
from slack_knowledge_agent.main import ask

answer = asyncio.run(ask("Who owns the SOC2 audit?"))
print(answer.format_for_display())
```

## Project layout

```
src/slack_knowledge_agent/
├── agent.py              # PydanticAI agent + tools
├── models.py             # SearchHit, ThreadResult, AgentAnswer, …
├── deps.py               # Dependency injection
├── config.py             # Settings from env
├── slack_auth.py         # Token checks + auth.test helper
├── retrieval/
│   ├── client.py         # Slack API retrieval layer
│   └── ranking.py        # Request-scoped BM25 (optional)
├── main.py               # CLI entrypoint
├── server.py             # FastAPI Events API (ngrok)
├── slack_events.py       # app_mention handler
└── slack_verify.py       # Request signature verification
```

## Adding tools later

```python
@slack_agent.tool
async def jira_search(ctx: RunContext[AgentDeps], query: str) -> list[dict]:
    ...
```

Keep retrieval tool-driven; inject clients via `AgentDeps`.
