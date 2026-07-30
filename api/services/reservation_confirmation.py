"""预约草稿确认后的确定性提交流程。"""

from agent.tools.reservation_tools import create_reservation_request
from api.services.reservation_draft_store import (
    clear_reservation_draft,
    get_reservation_draft,
    is_reservation_draft_complete,
    to_reservation_create_input,
)


CONFIRMATION_MESSAGES = {
    "确认",
    "确认提交",
    "可以",
    "没问题",
    "提交",
    "提交申请",
}


def _debug_reservation_confirmation(message: str) -> None:
    """打印预约确认流程调试日志。

    当前是学习阶段，所以直接输出到后端控制台。
    后续如果做生产化，应替换为 logging，并通过环境变量控制开关。
    """

    print(f"[预约确认DEBUG] {message}")


def _format_draft_for_debug() -> str:
    """把当前内存草稿整理成一行日志，方便排查确认流程断点。"""

    draft = get_reservation_draft()
    return (
        f"num_people={draft.num_people}, "
        f"num_children={draft.num_children}, "
        f"arrival_time={draft.arrival_time!r}, "
        f"seat_preference={draft.seat_preference!r}, "
        f"main_dish_preference={draft.main_dish_preference!r}, "
        f"other_comments={draft.other_comments!r}, "
        f"awaiting_confirmation={draft.awaiting_confirmation}"
    )


def is_reservation_confirmation_message(message: str) -> bool:
    """判断用户消息是否是明确提交预约申请的确认词。"""

    return message.strip() in CONFIRMATION_MESSAGES


def submit_confirmed_reservation_draft(message: str) -> dict:
    """在用户明确确认时，把等待确认的预约草稿提交为 pending 申请。"""

    normalized_message = message.strip()
    _debug_reservation_confirmation(
        f"收到聊天消息：{normalized_message!r}；开始判断是否为预约确认词"
    )

    if not is_reservation_confirmation_message(message):
        _debug_reservation_confirmation(
            "未命中确认词集合，当前消息交回普通 Agent 流程处理；不会写入数据库"
        )
        return {"handled": False}

    _debug_reservation_confirmation(
        f"命中确认词：{normalized_message!r}；读取当前内存预约草稿"
    )
    draft = get_reservation_draft()
    _debug_reservation_confirmation(f"当前草稿状态：{_format_draft_for_debug()}")

    if not draft.awaiting_confirmation:
        _debug_reservation_confirmation(
            "草稿 awaiting_confirmation=False，说明当前没有等待用户确认的完整草稿；停止提交"
        )
        return {
            "handled": True,
            "success": False,
            "message": "当前没有等待确认的预约申请草稿",
        }

    if not is_reservation_draft_complete(draft):
        _debug_reservation_confirmation(
            "草稿 awaiting_confirmation=True，但必填字段不完整；停止提交"
        )
        return {
            "handled": True,
            "success": False,
            "message": "预约申请信息还不完整，请先补充人数和到店时间",
        }

    _debug_reservation_confirmation(
        "草稿完整且正在等待确认；开始转换为 ReservationCreateInput"
    )
    reservation_input = to_reservation_create_input(draft)
    _debug_reservation_confirmation(
        "即将调用 create_reservation_request 写入 pending_reservation_request："
        f"num_people={reservation_input.num_people}, "
        f"num_children={reservation_input.num_children}, "
        f"arrival_time={reservation_input.arrival_time!r}"
    )
    result = create_reservation_request(reservation_input)
    _debug_reservation_confirmation(
        "create_reservation_request 返回："
        f"success={result.get('success')}, "
        f"error_code={result.get('error_code')}, "
        f"message={result.get('message')!r}"
    )

    if result.get("success") is not True:
        _debug_reservation_confirmation(
            "写入 pending_reservation_request 失败；保留草稿，方便用户修改或重试"
        )
        return {
            "handled": True,
            "success": False,
            "message": str(result.get("message") or "预约申请提交失败，请稍后重试"),
        }

    request = result["request"]
    request_id = request["id"]
    _debug_reservation_confirmation(
        f"写入 pending_reservation_request 成功，申请 id={request_id}；开始清空内存草稿"
    )
    clear_reservation_draft()
    _debug_reservation_confirmation("内存草稿已清空；返回聊天框提交成功提示")
    return {
        "handled": True,
        "success": True,
        "message": (
            f"预约申请已提交，申请编号为 {request_id}，当前状态为待工作人员审核。"
            "请注意，这还不是正式预约成功。"
        ),
    }
