import os
import ssl
from pathlib import Path

import certifi
from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# Load .env into os.environ so provider SDKs (OpenAI, Anthropic, …) see API keys.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_PROJECT_ROOT / ".env", override=False)

# macOS python.org builds often lack system CA certs; use certifi for all HTTPS.
os.environ.setdefault("SSL_CERT_FILE", certifi.where())
os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())


def ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=certifi.where())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    slack_bot_token: str
    slack_signing_secret: str | None = None
    # User OAuth token (xoxp) — workspace search (search:read) + cross-channel history fallback
    slack_user_token: str | None = None
    slack_team_id: str | None = None
    slack_workspace_url: str = "https://slack.com"

    # Bot-token search scans channels the bot is in (on-demand, not persisted)
    search_channel_limit: int = 25
    search_messages_per_channel: int = 100

    # PydanticAI model id, e.g. openai:gpt-4o, anthropic:claude-sonnet-4-0
    agent_model: str = "openai-chat:gpt-4o"

    openai_api_key: str | None = None
    anthropic_api_key: str | None = None

    # Request-scoped BM25 reranking of search results (no persistence)
    enable_bm25_ranking: bool = True
    bm25_top_k: int = 25

    default_search_limit: int = 50
    default_context_window: int = 10

    events_host: str = "0.0.0.0"
    events_port: int = 3000


def get_settings() -> Settings:
    settings = Settings()
    if settings.openai_api_key:
        os.environ.setdefault("OPENAI_API_KEY", settings.openai_api_key)
    if settings.anthropic_api_key:
        os.environ.setdefault("ANTHROPIC_API_KEY", settings.anthropic_api_key)
    return settings


def require_llm_credentials(model: str) -> None:
    """Fail fast with a clear message when the chosen provider has no API key."""
    provider = model.split(":", 1)[0].lower().removesuffix("-chat").removesuffix(
        "-responses"
    )
    if provider == "openai" and not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit(
            "Missing OPENAI_API_KEY. Add it to .env (uncomment OPENAI_API_KEY=sk-...) "
            "or export it in your shell."
        )
    if provider == "anthropic" and not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit(
            "Missing ANTHROPIC_API_KEY. Add it to .env or export it in your shell."
        )
