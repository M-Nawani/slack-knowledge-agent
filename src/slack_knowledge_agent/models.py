from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class Confidence(str, Enum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class SlackMessageRef(BaseModel):
    """Minimal message reference used across retrieval tools."""

    channel_id: str
    channel: str = Field(description="Human-readable channel name, e.g. #security")
    author: str
    timestamp: str = Field(description="Slack message ts")
    text: str
    thread_ts: str | None = None
    message_link: str


class SearchHit(SlackMessageRef):
    """Single result from slack_search_messages."""


class ThreadResult(BaseModel):
    channel_id: str
    channel: str
    root_message: SlackMessageRef
    replies: list[SlackMessageRef]


class ChannelHistoryResult(BaseModel):
    channel_id: str
    channel: str
    start_ts: str
    end_ts: str
    messages: list[SlackMessageRef]


class MessageContextResult(BaseModel):
    channel_id: str
    channel: str
    anchor: SlackMessageRef
    before: list[SlackMessageRef]
    after: list[SlackMessageRef]


class Citation(BaseModel):
    channel: str
    author: str
    date: str = Field(description="ISO date or human-readable date from message")
    thread_url: str
    excerpt: str = Field(description="Short quote supporting the answer")


class AgentAnswer(BaseModel):
    """Structured final response from the agent."""

    summary: str = Field(
        description="Direct answer grounded in retrieved Slack messages"
    )
    sources: list[Citation]
    confidence: Confidence
    insufficient_evidence: bool = Field(
        default=False,
        description="True when Slack did not contain enough evidence to answer confidently",
    )

    def format_for_display(self) -> str:
        lines = [
            "## Summary",
            "",
            self.summary,
            "",
            "## Sources",
            "",
        ]
        if self.sources:
            for i, src in enumerate(self.sources, 1):
                lines.extend(
                    [
                        f"**{i}. {src.channel}** — {src.author} ({src.date})",
                        f"   {src.thread_url}",
                        f"   > {src.excerpt}",
                        "",
                    ]
                )
        else:
            lines.append("_No sources cited._")
        lines.extend(["## Confidence", "", str(self.confidence.value)])
        if self.insufficient_evidence:
            lines.extend(
                [
                    "",
                    "_I could not find enough evidence in Slack to answer confidently._",
                ]
            )
        return "\n".join(lines)


def ts_to_date(ts: str) -> str:
    try:
        return datetime.utcfromtimestamp(float(ts)).strftime("%Y-%m-%d")
    except (ValueError, OSError):
        return ts
