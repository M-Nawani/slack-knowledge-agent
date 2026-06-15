"""Handle Slack Events API payloads (app_mention)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import OrderedDict

from slack_sdk.errors import SlackApiError
from slack_sdk.web.async_client import AsyncWebClient

from slack_knowledge_agent.config import Settings, get_settings, ssl_context
from slack_knowledge_agent.main import ask
from slack_knowledge_agent.slack_format import (
    extract_question_from_mention,
    format_answer_for_slack,
)

logger = logging.getLogger(__name__)

# Dedupe retries Slack may send for the same event_id
_SEEN_EVENTS: OrderedDict[str, None] = OrderedDict()
_SEEN_MAX = 500


def _mark_event_seen(event_id: str | None) -> bool:
    if not event_id:
        return True
    if event_id in _SEEN_EVENTS:
        return False
    _SEEN_EVENTS[event_id] = None
    while len(_SEEN_EVENTS) > _SEEN_MAX:
        _SEEN_EVENTS.popitem(last=False)
    return True


class SlackEventHandler:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._slack = AsyncWebClient(
            token=self._settings.slack_bot_token,
            ssl=ssl_context(),
        )

    async def handle_payload(self, payload: dict) -> str | None:
        """
        Process a parsed Events API body.
        Returns challenge string for url_verification, else None.
        """
        if payload.get("type") == "url_verification":
            return str(payload.get("challenge", ""))

        if payload.get("type") != "event_callback":
            return None

        event_id = payload.get("event_id")
        if not _mark_event_seen(event_id):
            logger.info("Skipping duplicate event_id=%s", event_id)
            return None

        event = payload.get("event") or {}
        if event.get("type") != "app_mention":
            return None
        if event.get("bot_id") or event.get("subtype") == "bot_message":
            return None

        channel = event.get("channel")
        event_ts = event.get("ts")
        thread_ts = event.get("thread_ts") or event_ts
        text = event.get("text") or ""

        if not channel or not thread_ts:
            logger.warning("app_mention missing channel/thread: %s", event)
            return None

        question = extract_question_from_mention(text)
        asyncio.create_task(
            self._respond_to_mention(channel, thread_ts, question),
            name=f"mention-{channel}-{thread_ts}",
        )
        return None

    async def _respond_to_mention(
        self, channel: str, thread_ts: str, question: str
    ) -> None:
        if not question:
            await self._post(
                channel,
                thread_ts,
                "Ask a question in your mention, e.g. "
                "`@Company Knowledge Bot who owns the SOC2 audit?`",
            )
            return

        await self._post(channel, thread_ts, "_Searching Slack…_")

        try:
            answer = await ask(question, settings=self._settings)
            body = format_answer_for_slack(answer)
        except Exception:
            logger.exception("Agent run failed for channel=%s", channel)
            body = (
                "Sorry, I hit an error while searching Slack. "
                "Check server logs and try again."
            )

        await self._post(channel, thread_ts, body)

    async def _post(self, channel: str, thread_ts: str, text: str) -> None:
        try:
            await self._slack.chat_postMessage(
                channel=channel,
                thread_ts=thread_ts,
                text=text,
                unfurl_links=False,
            )
        except SlackApiError:
            logger.exception("chat.postMessage failed channel=%s", channel)
