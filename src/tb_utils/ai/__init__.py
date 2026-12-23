"""The one way any service talks to an AI model: ``get_ai_client(redis).generate(...)``.

Which model answers is a setting (``AI_MODELS``), never code. See :mod:`tb_utils.ai.config`.
"""

from tb_utils.ai.client import AiClient, AiResult, ai_unavailable, get_ai_client
from tb_utils.ai.config import AiConfig, AiPurposeEnum, AiTarget

__all__ = [
    "AiClient",
    "AiConfig",
    "AiPurposeEnum",
    "AiResult",
    "AiTarget",
    "ai_unavailable",
    "get_ai_client",
]
