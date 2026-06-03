"""Shared LLM factory for LoreLite pipeline nodes.

Implements (!SpecLite, docs/specs/CONFIG.md, 5) — LLM settings.
Implements (!SpecLite, docs/specs/CONFIG.md, 5.5) — events_model helper.
Implements (!SpecLite, docs/specs/CONFIG.md, 5.6) — integration_model helper.
"""

import logging
import sys

from langchain_core.callbacks.base import BaseCallbackHandler
from langchain_openai import ChatOpenAI

from lorelite.config import LoreLiteConfig

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Logging callback — logs every prompt sent and every response received
# ---------------------------------------------------------------------------

_MAX_LOG_LEN = 800  # characters — keep logs readable


def _trunc(text: str, limit: int = _MAX_LOG_LEN) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [{len(text) - limit} more chars]"


class LoreLiteLLMCallback(BaseCallbackHandler):
    """LangChain callback that logs prompts and streams responses token-by-token."""

    def on_chat_model_start(self, serialized, messages, **kwargs) -> None:
        """Log the prompt then open a streaming output block on stdout."""
        # messages is a list[list[BaseMessage]] — one inner list per call
        for idx, msg_list in enumerate(messages):
            total_chars = sum(len(m.content) for m in msg_list)
            logger.info(
                "LLM PROMPT  batch=%d messages=%d total_chars=%d",
                idx + 1,
                len(msg_list),
                total_chars,
            )
            for m in msg_list:
                role = getattr(m, "type", "message")
                logger.info("  [%s] %s", role.upper(), _trunc(m.content))
        # Visual marker — tokens follow immediately after this on the same line
        sys.stdout.write(">>> ")
        sys.stdout.flush()

    def on_llm_new_token(self, token: str, **kwargs) -> None:
        """Write each token directly to stdout as it arrives from the stream."""
        sys.stdout.write(token)
        sys.stdout.flush()

    def on_llm_end(self, response, **kwargs) -> None:
        """Close the streaming block; log only char count (content already visible)."""
        sys.stdout.write("\n")
        sys.stdout.flush()
        for idx, gen in enumerate(response.generations):
            text = gen[0].text if gen else ""
            logger.info(
                "LLM RESPONSE batch=%d chars=%d (streamed above)",
                idx + 1,
                len(text),
            )

    def on_llm_error(self, error, **kwargs) -> None:
        """Log LLM errors."""
        logger.error("LLM ERROR: %s", error)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def build_llm(
    config: LoreLiteConfig,
    *,
    temperature: float | None = None,
    model: str | None = None,
) -> ChatOpenAI:
    """Construct a ChatOpenAI instance from LoreLiteConfig.

    *api_key* is read from ``LORELITE_API_KEY`` (preferred) or
    ``OPENAI_API_KEY`` environment variables — it is **not** stored in
    the config file to prevent credential leakage.

    *base_url* is an optional override for OpenAI-compatible endpoints
    such as OpenRouter, Ollama, or local inference servers.

    Args:
        config: LoreLiteConfig containing model, temperature, and base_url.
        temperature: Optional temperature override. If None, uses config value.
        model: Optional model identifier override. If None, uses config["model"].

    Implements (!SpecLite, docs/specs/CONFIG.md, 5.1).
    Implements (!SpecLite, docs/specs/CONFIG.md, 5.2).
    """
    import os

    api_key = os.environ.get("LORELITE_API_KEY") or os.environ.get("OPENAI_API_KEY")

    effective_temp = temperature if temperature is not None else config["temperature"]
    effective_model = model if model else config["model"]

    kwargs: dict = {
        "model": effective_model,
        "temperature": effective_temp,
        "max_tokens": config.get("max_tokens", 16384),
        "timeout": config.get("request_timeout", 300),
    }

    if api_key is not None:
        kwargs["api_key"] = api_key

    base_url = config.get("base_url")
    if base_url:
        kwargs["base_url"] = base_url

    logger.info(
        "Building LLM: model=%s temp=%.2f base_url=%s max_tokens=%d timeout=%ds",
        kwargs["model"],
        effective_temp,
        base_url or "(default)",
        kwargs["max_tokens"],
        kwargs["timeout"],
    )

    return ChatOpenAI(
        **kwargs,
        streaming=True,
        callbacks=[LoreLiteLLMCallback()],
    )


def build_events_llm(
    config: LoreLiteConfig,
    *,
    temperature: float | None = None,
) -> ChatOpenAI:
    """Build an LLM instance using the configured events_model.

    Uses ``config["events_model"]`` when set; falls back to ``config["model"]``.
    Intended for cheap/fast fan-out event generators (Phase 3.3b–3.3d).

    Implements (!SpecLite, docs/specs/CONFIG.md, 5.5).
    """
    m = config.get("events_model") or config["model"]
    return build_llm(config, temperature=temperature, model=m)


def build_integration_llm(
    config: LoreLiteConfig,
    *,
    temperature: float | None = None,
) -> ChatOpenAI:
    """Build an LLM instance using the configured integration_model.

    Uses ``config["integration_model"]`` when set; falls back to ``config["model"]``.
    Intended for the per-step integration agent (Phase 3.3f) which reconciles
    disjoint timelines and writes all character files for the step.

    Implements (!SpecLite, docs/specs/CONFIG.md, 5.6).
    """
    m = config.get("integration_model") or config["model"]
    return build_llm(config, temperature=temperature, model=m)
