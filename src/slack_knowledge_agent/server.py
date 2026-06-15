"""HTTP server for Slack Events API (use with ngrok)."""

from __future__ import annotations

import json
import logging

from fastapi import FastAPI, Request, Response

from slack_knowledge_agent.config import get_settings
from slack_knowledge_agent.slack_auth import check_slack_setup
from slack_knowledge_agent.slack_events import SlackEventHandler
from slack_knowledge_agent.slack_verify import verify_slack_signature

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Slack Knowledge Agent Events")
_settings = get_settings()
_handler = SlackEventHandler(settings=_settings)


def _require_signing_secret() -> str:
    secret = _settings.slack_signing_secret
    if not secret:
        raise RuntimeError(
            "SLACK_SIGNING_SECRET is required. "
            "Slack app → Basic Information → App Credentials."
        )
    return secret


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/slack/events")
async def slack_events(request: Request) -> Response:
    raw_body = await request.body()
    timestamp = request.headers.get("x-slack-request-timestamp")
    signature = request.headers.get("x-slack-signature")

    if not verify_slack_signature(
        raw_body,
        timestamp,
        signature,
        _require_signing_secret(),
    ):
        logger.warning("Invalid Slack signature")
        return Response(status_code=401, content="Invalid signature")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except json.JSONDecodeError:
        return Response(status_code=400, content="Invalid JSON")

    challenge = await _handler.handle_payload(payload)
    if challenge is not None:
        return Response(content=challenge, media_type="text/plain")

    return Response(content="OK", media_type="text/plain")


def run_server() -> None:
    import uvicorn

    _require_signing_secret()
    for warning in check_slack_setup(_settings):
        logger.warning(warning)

    uvicorn.run(
        "slack_knowledge_agent.server:app",
        host=_settings.events_host,
        port=_settings.events_port,
        reload=False,
    )


if __name__ == "__main__":
    run_server()
