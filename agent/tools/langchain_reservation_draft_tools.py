from typing import Any

from langchain_core.tools import tool

from agent.schemas.reservation import ReservationDraftUpdateInput
from agent.tools.reservation_draft_tools import update_reservation_draft


UPDATE_RESERVATION_DRAFT_TOOL_DESCRIPTION = (
    "用于在预约对话中保存或修改当前预约申请草稿。"
    "该工具只更新临时草稿，不提交预约申请，不写入数据库。"
    "当草稿完整时，工具会返回预约申请草稿摘要，并要求用户明确确认。"
    "用户确认后，由后端确认流程提交待审核预约申请。"
)


@tool(
    "update_reservation_draft",
    args_schema=ReservationDraftUpdateInput,
    description=UPDATE_RESERVATION_DRAFT_TOOL_DESCRIPTION,
)
def update_reservation_draft_tool(**tool_arguments: Any) -> dict[str, Any]:
    """把 LangChain 展开的草稿字段参数转交给草稿更新业务函数。"""

    # LangChain 会根据 Pydantic Schema 把模型生成的 JSON 参数展开成关键字参数；
    # 这里重新构造 ReservationDraftUpdateInput，让 Pydantic 负责类型和范围校验。
    update_input = ReservationDraftUpdateInput(**tool_arguments)

    # 注册层只做参数适配和结果透传；真正的草稿合并、缺失字段判断、
    # 等待确认状态保存都由 update_reservation_draft() 负责。
    return update_reservation_draft(update_input)
