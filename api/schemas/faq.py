"""FAQ 联想接口的 Pydantic Schema。"""

from typing import List

from pydantic import BaseModel, Field


class FaqSuggestion(BaseModel):
    """FAQ 一条问答记录：问题+回答，用于联想列表渲染。"""

    id: int
    question: str = Field(description="FAQ 的问题")
    answer: str = Field(description="FAQ 的标准回答")


class FaqSuggestResponse(BaseModel):
    """FAQ 联想接口的统一返回结构。"""

    success: bool = True
    suggestions: List[FaqSuggestion]
    count: int
    message: str


class FaqSuggestParams(BaseModel):
    """用户 FAQ 查询参数模型。"""

    query: str = Field(min_length=1, description="用户当前输入")
