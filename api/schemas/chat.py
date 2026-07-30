"""单次 Agent 对话接口使用的 Pydantic 数据结构。"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ChatHistoryMessage(BaseModel):
    """前端传回的最近一条聊天历史消息。"""

    role: Literal["user", "assistant"]
    content: str = Field(description="历史消息内容，必须是非空文本")

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        """清理历史消息内容，避免把空白历史传给模型。"""

        normalized_content = value.strip()
        if not normalized_content:
            raise ValueError("history.content 必须是非空字符串")
        return normalized_content


class ChatRequest(BaseModel):
    """接收用户本次发送的自然语言问题。"""

    message: str = Field(description="用户本次发送的非空自然语言问题")
    history: list[ChatHistoryMessage] = Field(
        default_factory=list,
        max_length=8,
        description="最近聊天历史，不包含本轮 message，最多8条",
    )

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        """去除首尾空白，并在调用模型前拒绝空问题。"""

        normalized_message = value.strip()
        if not normalized_message:
            raise ValueError("message 必须是非空字符串")
        return normalized_message


class ChatResponse(BaseModel):
    """返回 Agent 生成的最终自然语言回答。"""

    # Literal 固定成功标志，避免成功响应被错误构造成 success=false。
    success: Literal[True] = True
    answer: str


class ChatErrorResponse(BaseModel):
    """返回可以安全展示给用户的中文异常信息。"""

    # 失败响应只暴露已清理的异常类别和公开提示，不携带底层异常堆栈。
    success: Literal[False] = False
    error: str
    message: str
