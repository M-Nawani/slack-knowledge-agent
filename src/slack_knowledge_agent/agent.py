from __future__ import annotations

from pydantic_ai import Agent, RunContext

from slack_knowledge_agent.deps import AgentDeps
from slack_knowledge_agent.models import (
    AgentAnswer,
    ChannelHistoryResult,
    MessageContextResult,
    SearchHit,
    ThreadResult,
)

SYSTEM_INSTRUCTIONS = """\
You are a Slack knowledge research assistant. Slack is the only source of truth.

Your job:
1. Understand the user's question.
2. Search Slack and gather evidence using the available tools.
3. Pull thread, channel history, or neighboring message context when search hits are insufficient.
4. Compare conflicting statements when they appear.
5. Answer only from retrieved evidence.

Rules:
- Workspace search uses a user token (search:read) and can find messages in any public channel that user can access, even if the bot is only in other channels.
- Thread and history tools try the bot token first, then the user token if the bot is not in that channel.
- Never invent Slack messages, decisions, ownership, or facts.
- Perform multiple retrieval steps when needed before answering.
- If evidence is insufficient, set insufficient_evidence=true and say so clearly in summary.
- Every source in your answer must come from tool results.
- Cite channels, authors, dates, and permalinks in sources.
- confidence=High only when multiple consistent sources support the answer.
- confidence=Low when evidence is thin or conflicting.

Retrieval strategy (preferred):
1. slack_search_messages with focused queries.
2. Inspect hits — open threads or nearby context when needed.
3. slack_get_thread / slack_get_channel_history / slack_get_message_context for depth.
4. Synthesize AgentAnswer: summary, sources, and confidence only.
"""

slack_agent: Agent[AgentDeps, AgentAnswer] = Agent(
    deps_type=AgentDeps,
    output_type=AgentAnswer,
    instructions=SYSTEM_INSTRUCTIONS,
    retries=2,
)


@slack_agent.instructions
async def inject_runtime_config(ctx: RunContext[AgentDeps]) -> str:
    return (
        f"Workspace URL for links: {ctx.deps.settings.slack_workspace_url}. "
        "Message ids for context tools use format channel_id:message_ts."
    )


@slack_agent.tool
async def slack_search_messages(
    ctx: RunContext[AgentDeps],
    query: str,
    limit: int = 50,
) -> list[SearchHit]:
    """Workspace-wide message search (requires SLACK_USER_TOKEN with search:read). Falls back to bot-member public channels only if no user token."""
    ctx.deps.last_search_query = query
    return await ctx.deps.retrieval.search_messages(
        query=query,
        limit=limit,
    )


@slack_agent.tool
async def slack_get_thread(
    ctx: RunContext[AgentDeps],
    thread_ts: str,
    channel_id: str,
) -> ThreadResult:
    """Retrieve a full thread (root + replies). channel_id comes from search hits."""
    return await ctx.deps.retrieval.get_thread(
        thread_ts=thread_ts,
        channel_id=channel_id,
    )


@slack_agent.tool
async def slack_get_channel_history(
    ctx: RunContext[AgentDeps],
    channel_id: str,
    start_ts: str,
    end_ts: str,
) -> ChannelHistoryResult:
    """Retrieve channel messages in a time window for surrounding discussion context."""
    return await ctx.deps.retrieval.get_channel_history(
        channel_id=channel_id,
        start_ts=start_ts,
        end_ts=end_ts,
    )


@slack_agent.tool
async def slack_get_message_context(
    ctx: RunContext[AgentDeps],
    message_id: str,
    before: int = 10,
    after: int = 10,
) -> MessageContextResult:
    """Retrieve messages before/after a specific message (channel_id:message_ts)."""
    return await ctx.deps.retrieval.get_message_context(
        message_id=message_id,
        before=before,
        after=after,
    )
