from dataclasses import dataclass, field

from slack_knowledge_agent.config import Settings
from slack_knowledge_agent.retrieval.client import SlackRetrievalClient


@dataclass
class AgentDeps:
    """Injected dependencies for the PydanticAI agent and its tools."""

    retrieval: SlackRetrievalClient
    settings: Settings
    # Last search query for optional request-scoped BM25 reranking
    last_search_query: str | None = field(default=None)
