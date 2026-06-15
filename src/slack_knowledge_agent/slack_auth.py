"""Slack token validation and setup hints."""

from __future__ import annotations

import asyncio

from slack_sdk.errors import SlackApiError
from slack_sdk.web.async_client import AsyncWebClient

from slack_knowledge_agent.config import Settings, ssl_context

_HISTORY_ERRORS = frozenset(
    {"not_in_channel", "channel_not_found", "missing_scope", "method_not_supported_for_channel_type"}
)


def workspace_search_enabled(settings: Settings) -> bool:
    return bool(settings.slack_user_token and settings.slack_user_token.strip())


def check_slack_setup(settings: Settings) -> list[str]:
    """Return human-readable warnings (empty if fully configured for cross-channel search)."""
    messages: list[str] = []
    if not workspace_search_enabled(settings):
        messages.append(
            "SLACK_USER_TOKEN is not set. Search is limited to public channels where "
            "the bot is a member. Add a User OAuth Token (xoxp) with search:read for "
            "workspace-wide search (e.g. find #sales content while bot is only in #engineering)."
        )
    return messages


async def verify_tokens(settings: Settings) -> dict[str, str]:
    """auth.test both tokens; returns labels for logging."""
    ssl = ssl_context()
    results: dict[str, str] = {}

    async def _test(label: str, token: str | None) -> None:
        if not token:
            return
        try:
            client = AsyncWebClient(token=token, ssl=ssl)
            resp = await client.auth_test()
            team = resp.get("team", "?")
            user = resp.get("user", resp.get("user_id", "?"))
            results[label] = f"ok ({team} as {user})"
        except SlackApiError as exc:
            results[label] = f"failed: {exc.response.get('error', exc)}"
        except Exception as exc:
            results[label] = f"failed: {exc}"

    await _test("bot", settings.slack_bot_token)
    await _test("user", settings.slack_user_token)
    return results


def run_verify_tokens(settings: Settings) -> dict[str, str]:
    return asyncio.run(verify_tokens(settings))


def is_history_access_error(exc: SlackApiError) -> bool:
    return exc.response.get("error") in _HISTORY_ERRORS
