"""Slack Knowledge Agent — PydanticAI agent with on-demand Slack retrieval."""

from slack_knowledge_agent.agent import slack_agent
from slack_knowledge_agent.models import AgentAnswer, Confidence

__all__ = ["slack_agent", "AgentAnswer", "Confidence"]
