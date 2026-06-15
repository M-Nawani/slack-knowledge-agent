from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from slack_sdk.errors import SlackApiError
from slack_sdk.web.async_client import AsyncWebClient

from slack_knowledge_agent.config import Settings, ssl_context
from slack_knowledge_agent.models import (
    ChannelHistoryResult,
    MessageContextResult,
    SearchHit,
    SlackMessageRef,
    ThreadResult,
)
from slack_knowledge_agent.retrieval.ranking import _tokenize, rank_search_hits
from slack_knowledge_agent.slack_auth import is_history_access_error, workspace_search_enabled

_SLACK_TAG_RE = re.compile(r"<[^>]+>")
T = TypeVar("T")


def sanitize_slack_text(text: str) -> str:
    return _SLACK_TAG_RE.sub(" ", text).replace("\n", " ").strip()


def parse_message_id(message_id: str) -> tuple[str, str]:
    if ":" in message_id:
        channel_id, ts = message_id.split(":", 1)
        return channel_id, ts
    raise ValueError(
        "message_id must be channel_id:message_ts (e.g. C01234567:1710000000.123456)"
    )


class SlackRetrievalClient:
    """
    Dual-token retrieval:
    - User token (xoxp): workspace search + history in channels the user can see
    - Bot token (xoxb): history/threads when the bot is a channel member
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        ssl = ssl_context()
        self._bot = AsyncWebClient(token=settings.slack_bot_token, ssl=ssl)
        self._user: AsyncWebClient | None = (
            AsyncWebClient(token=settings.slack_user_token, ssl=ssl)
            if workspace_search_enabled(settings)
            else None
        )
        self._channel_names: dict[str, str] = {}
        self._user_names: dict[str, str] = {}

    @property
    def workspace_search_enabled(self) -> bool:
        return self._user is not None

    async def search_messages(
        self,
        query: str,
        limit: int = 50,
        *,
        rerank: bool | None = None,
    ) -> list[SearchHit]:
        if self._user:
            try:
                hits = await self._search_via_slack_api(query, limit)
            except SlackApiError as exc:
                err = exc.response.get("error", "")
                if err == "not_allowed_token_type":
                    hits = await self._search_via_bot_channels(query, limit)
                else:
                    raise
        else:
            hits = await self._search_via_bot_channels(query, limit)

        use_ranking = (
            rerank if rerank is not None else self._settings.enable_bm25_ranking
        )
        if use_ranking and hits:
            top_k = min(self._settings.bm25_top_k, limit, len(hits))
            hits = rank_search_hits(query, hits, top_k)

        return hits[:limit]

    async def _search_via_slack_api(self, query: str, limit: int) -> list[SearchHit]:
        assert self._user is not None
        count = min(max(limit, 1), 100)
        response = await self._user.search_messages(
            query=query,
            count=count,
            sort="timestamp",
            sort_dir="desc",
        )
        hits: list[SearchHit] = []
        for match in response.get("messages", {}).get("matches", []):
            hit = await self._match_to_search_hit(match)
            if hit:
                hits.append(hit)
        return hits

    async def _search_via_bot_channels(
        self, query: str, limit: int
    ) -> list[SearchHit]:
        terms = _tokenize(query)
        candidates: list[SearchHit] = []

        for channel_id, channel_name in await self._list_bot_public_channels():
            try:
                response = await self._bot.conversations_history(
                    channel=channel_id,
                    limit=self._settings.search_messages_per_channel,
                )
            except SlackApiError:
                continue

            for msg in response.get("messages", []):
                ref = await self._raw_to_ref(msg, channel_id, channel_name)
                if not ref:
                    continue
                if terms and not any(t in ref.text.lower() for t in terms):
                    continue
                candidates.append(SearchHit(**ref.model_dump()))

        if not candidates:
            return []

        ranked = rank_search_hits(
            query, candidates, max(limit, self._settings.bm25_top_k)
        )
        return ranked[:limit]

    async def _list_bot_public_channels(self) -> list[tuple[str, str]]:
        channels: list[tuple[str, str]] = []
        cursor: str | None = None
        cap = self._settings.search_channel_limit

        while len(channels) < cap:
            kwargs: dict[str, Any] = {
                "types": "public_channel",
                "exclude_archived": True,
                "limit": min(200, cap - len(channels)),
            }
            if cursor:
                kwargs["cursor"] = cursor
            response = await self._bot.conversations_list(**kwargs)
            for ch in response.get("channels", []):
                if not ch.get("is_member"):
                    continue
                cid = ch.get("id")
                if not cid:
                    continue
                name = await self._resolve_channel_name(cid, ch.get("name"))
                channels.append((cid, name))
                if len(channels) >= cap:
                    break
            cursor = response.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break

        return channels

    async def get_thread(self, thread_ts: str, channel_id: str) -> ThreadResult:
        channel_name = await self._resolve_channel_name(channel_id)

        async def fetch(client: AsyncWebClient) -> dict[str, Any]:
            return await client.conversations_replies(
                channel=channel_id,
                ts=thread_ts,
                limit=200,
            )

        response = await self._call_history_api(fetch)
        messages = response.get("messages", [])
        if not messages:
            raise ValueError(f"No thread found for ts={thread_ts} in channel={channel_id}")

        refs = [
            ref
            for msg in messages
            if (ref := await self._raw_to_ref(msg, channel_id, channel_name))
        ]
        return ThreadResult(
            channel_id=channel_id,
            channel=channel_name,
            root_message=refs[0],
            replies=refs[1:],
        )

    async def get_channel_history(
        self,
        channel_id: str,
        start_ts: str,
        end_ts: str,
        limit: int = 200,
    ) -> ChannelHistoryResult:
        channel_name = await self._resolve_channel_name(channel_id)
        collected: list[SlackMessageRef] = []
        cursor: str | None = None

        while len(collected) < limit:

            async def fetch(
                client: AsyncWebClient, _cursor: str | None = cursor
            ) -> dict[str, Any]:
                page_limit = min(200, limit - len(collected))
                kwargs: dict[str, Any] = {
                    "channel": channel_id,
                    "oldest": start_ts,
                    "latest": end_ts,
                    "limit": page_limit,
                    "inclusive": True,
                }
                if _cursor:
                    kwargs["cursor"] = _cursor
                return await client.conversations_history(**kwargs)

            response = await self._call_history_api(fetch)
            for msg in response.get("messages", []):
                ref = await self._raw_to_ref(msg, channel_id, channel_name)
                if ref:
                    collected.append(ref)
            cursor = response.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break

        collected.sort(key=lambda m: float(m.timestamp))
        return ChannelHistoryResult(
            channel_id=channel_id,
            channel=channel_name,
            start_ts=start_ts,
            end_ts=end_ts,
            messages=collected[:limit],
        )

    async def get_message_context(
        self,
        message_id: str,
        before: int = 10,
        after: int = 10,
    ) -> MessageContextResult:
        channel_id, ts = parse_message_id(message_id)
        channel_name = await self._resolve_channel_name(channel_id)
        window = before + after + 1

        async def fetch(client: AsyncWebClient) -> dict[str, Any]:
            return await client.conversations_history(
                channel=channel_id,
                latest=ts,
                inclusive=True,
                limit=window,
            )

        history = await self._call_history_api(fetch)
        messages = list(reversed(history.get("messages", [])))
        if not messages:
            raise ValueError(f"Message not found: {message_id}")

        refs = [
            ref
            for msg in messages
            if (ref := await self._raw_to_ref(msg, channel_id, channel_name))
        ]
        anchor_idx = next(
            (i for i, ref in enumerate(refs) if ref.timestamp == ts),
            len(refs) - 1,
        )
        anchor = refs[anchor_idx]
        return MessageContextResult(
            channel_id=channel_id,
            channel=channel_name,
            anchor=anchor,
            before=refs[max(0, anchor_idx - before) : anchor_idx],
            after=refs[anchor_idx + 1 : anchor_idx + 1 + after],
        )

    async def _call_history_api(
        self,
        fn: Callable[[AsyncWebClient], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """Prefer bot token; fall back to user token for cross-channel context."""
        try:
            return await fn(self._bot)
        except SlackApiError as exc:
            if self._user and is_history_access_error(exc):
                return await fn(self._user)
            raise

    async def _match_to_search_hit(self, match: dict[str, Any]) -> SearchHit | None:
        channel_info = match.get("channel") or {}
        channel_id = channel_info.get("id")
        if not channel_id:
            return None

        channel_name = await self._resolve_channel_name(
            channel_id,
            channel_info.get("name"),
        )
        ts = match.get("ts") or ""
        text = sanitize_slack_text(match.get("text") or "")
        if not ts or not text:
            return None

        user_id = match.get("user") or match.get("username")
        author = await self._resolve_user_name(user_id, match.get("username"))
        thread_ts = match.get("thread_ts") or (
            ts if match.get("reply_count") else None
        )
        permalink = match.get("permalink") or self._permalink(channel_id, ts)

        return SearchHit(
            channel_id=channel_id,
            channel=channel_name,
            author=author,
            timestamp=ts,
            text=text,
            thread_ts=thread_ts,
            message_link=permalink,
        )

    async def _raw_to_ref(
        self,
        msg: dict[str, Any],
        channel_id: str,
        channel_name: str,
    ) -> SlackMessageRef | None:
        ts = msg.get("ts") or ""
        text = sanitize_slack_text(msg.get("text") or "")
        if not ts or not text:
            return None

        user_id = msg.get("user") or msg.get("bot_id")
        author = await self._resolve_user_name(user_id, msg.get("username"))
        return SlackMessageRef(
            channel_id=channel_id,
            channel=channel_name,
            author=author,
            timestamp=ts,
            text=text,
            thread_ts=msg.get("thread_ts"),
            message_link=self._permalink(channel_id, ts),
        )

    async def _resolve_channel_name(
        self,
        channel_id: str,
        hint: str | None = None,
    ) -> str:
        if hint:
            name = hint if hint.startswith("#") else f"#{hint}"
            self._channel_names[channel_id] = name
            return name
        if channel_id in self._channel_names:
            return self._channel_names[channel_id]

        for client in (self._bot, self._user):
            if not client:
                continue
            try:
                info = await client.conversations_info(channel=channel_id)
                raw = info.get("channel", {}).get("name") or channel_id
                name = raw if raw.startswith("#") else f"#{raw}"
                self._channel_names[channel_id] = name
                return name
            except SlackApiError:
                continue

        name = f"#channel-{channel_id}"
        self._channel_names[channel_id] = name
        return name

    async def _resolve_user_name(
        self,
        user_id: str | None,
        fallback: str | None = None,
    ) -> str:
        if fallback and not (user_id and user_id.startswith("U")):
            return fallback
        if not user_id:
            return fallback or "unknown"
        if user_id in self._user_names:
            return self._user_names[user_id]
        if not user_id.startswith("U"):
            return user_id

        for client in (self._user, self._bot):
            if not client:
                continue
            try:
                info = await client.users_info(user=user_id)
                profile = info.get("user", {})
                display = (
                    profile.get("profile", {}).get("display_name")
                    or profile.get("real_name")
                    or profile.get("name")
                    or user_id
                )
                self._user_names[user_id] = display
                return display
            except SlackApiError:
                continue

        return fallback or user_id

    def _permalink(self, channel_id: str, ts: str) -> str:
        base = self._settings.slack_workspace_url.rstrip("/")
        ts_link = ts.replace(".", "")
        if self._settings.slack_team_id:
            return (
                f"{base}/archives/{channel_id}/p{ts_link}"
                f"?thread_ts={ts}&cid={channel_id}"
            )
        return f"{base}/archives/{channel_id}/p{ts_link}"

    async def aclose(self) -> None:
        await asyncio.sleep(0)
