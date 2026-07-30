"""FastAPI 对外请求与响应数据结构。"""

from api.schemas.chat import ChatErrorResponse, ChatRequest, ChatResponse
from api.schemas.faq import FaqSuggestion, FaqSuggestParams, FaqSuggestResponse


__all__ = [
    "ChatErrorResponse",
    "ChatRequest",
    "ChatResponse",
    "FaqSuggestion",
    "FaqSuggestParams",
    "FaqSuggestResponse",
]
