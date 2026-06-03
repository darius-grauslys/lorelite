"""
Retry decorator and pipeline error types.

Implements (!SpecLite, docs/specs/CONFIG.md, 6) — error handling policy.
Implements (!SpecLite, docs/specs/PIPELINE.md, 5.1) — retry wrapper semantics.
"""

import asyncio
import functools
from typing import Any, Callable


class LoreLitePipelineError(Exception):
    """Raised when the pipeline fails after all retry attempts are exhausted.

    Implements (!SpecLite, docs/specs/CONFIG.md, 6).
    """


def with_retry(
    max_retries: int,
    backoff_base_seconds: int,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator that wraps an async function with exponential backoff retries.

    Implements (!SpecLite, docs/specs/PIPELINE.md, 5.1).

    Retry delays follow ``base * (2 ** attempt_index)``, e.g. with base=8:
    8s, 16s, 32s for attempts 0, 1, 2.

    After all retries are exhausted, raises :class:`LoreLitePipelineError`.
    """

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        """Inner decorator that receives the target function.

        Implements (!SpecLite, docs/specs/PIPELINE.md, 5.1).
        """
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            """Retry wrapper with exponential backoff.

            Implements (!SpecLite, docs/specs/PIPELINE.md, 5.1).
            """
            last_exception: Exception | None = None

            for attempt in range(max_retries + 1):
                try:
                    return await func(*args, **kwargs)
                except Exception as exc:
                    last_exception = exc
                    if attempt < max_retries:
                        delay = backoff_base_seconds * (2 ** attempt)
                        await asyncio.sleep(delay)

            raise LoreLitePipelineError(
                f"Function {func.__name__!r} failed after "
                f"{max_retries} retries."
            ) from last_exception

        return wrapper

    return decorator
