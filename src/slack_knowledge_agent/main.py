from __future__ import annotations

import argparse
import asyncio
import sys

from pydantic_ai import Agent

from slack_knowledge_agent.agent import slack_agent
from slack_knowledge_agent.config import Settings, get_settings, require_llm_credentials
from slack_knowledge_agent.slack_auth import check_slack_setup, run_verify_tokens
from slack_knowledge_agent.deps import AgentDeps
from slack_knowledge_agent.models import AgentAnswer
from slack_knowledge_agent.retrieval.client import SlackRetrievalClient


def build_agent(settings: Settings | None = None) -> Agent[AgentDeps, AgentAnswer]:
    settings = settings or get_settings()
    return slack_agent


async def ask(question: str, settings: Settings | None = None) -> AgentAnswer:
    settings = settings or get_settings()
    retrieval = SlackRetrievalClient(settings)
    deps = AgentDeps(retrieval=retrieval, settings=settings)
    agent = build_agent(settings)
    result = await agent.run(
        question,
        deps=deps,
        model=settings.agent_model,
    )
    return result.output


def cli() -> None:
    parser = argparse.ArgumentParser(
        description="Slack Knowledge Agent — evidence-backed answers from Slack"
    )
    parser.add_argument("question", nargs="?", help="Question to ask Slack")
    parser.add_argument(
        "--model",
        help="Override agent model (e.g. openai-chat:gpt-4o)",
    )
    parser.add_argument(
        "--verify-slack",
        action="store_true",
        help="Run auth.test on bot and user tokens, then exit",
    )
    args = parser.parse_args()

    if not args.question:
        parser.print_help()
        sys.exit(1)

    settings = get_settings()
    if args.model:
        settings = settings.model_copy(update={"agent_model": args.model})

    if args.verify_slack:
        for label, status in run_verify_tokens(settings).items():
            print(f"{label}: {status}")
        sys.exit(0)

    for warning in check_slack_setup(settings):
        print(f"Warning: {warning}", file=sys.stderr)

    require_llm_credentials(settings.agent_model)

    answer = asyncio.run(ask(args.question, settings=settings))
    print(answer.format_for_display())


if __name__ == "__main__":
    cli()
