"""Format agent output and parse Slack mention text."""

from __future__ import annotations

import re

from slack_knowledge_agent.models import AgentAnswer

_MENTION_RE = re.compile(r"<@[^>]+>")


def extract_question_from_mention(text: str) -> str:
    return _MENTION_RE.sub(" ", text).replace("\n", " ").strip()


def format_answer_for_slack(answer: AgentAnswer) -> str:
    lines = [f"*Summary*\n{answer.summary}", "", "*Sources*"]
    if answer.sources:
        for i, src in enumerate(answer.sources, 1):
            lines.append(
                f"{i}. *{src.channel}* — {src.author} ({src.date})\n"
                f"   <{src.thread_url}|View thread>\n"
                f"   _{src.excerpt}_"
            )
    else:
        lines.append("_No sources cited._")
    lines.extend(["", f"*Confidence:* {answer.confidence.value}"])
    if answer.insufficient_evidence:
        lines.append(
            "\n_I could not find enough evidence in Slack to answer confidently._"
        )
    text = "\n".join(lines)
    return text[:39000]  # Slack message limit safety margin
