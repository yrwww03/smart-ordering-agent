from __future__ import annotations

from dataclasses import asdict, replace
import re
from typing import Any

from agent.schemas.reservation import ReservationDraftUpdateInput
from api.services.reservation_draft_store import (
    ReservationDraft,
    build_reservation_draft_summary,
    get_reservation_draft,
    is_reservation_draft_complete,
    mark_reservation_draft_waiting_confirmation,
    save_reservation_draft,
)


REQUIRED_FIELD_LABELS = {
    "num_people": "到店人数",
    "num_children": "儿童人数",
    "arrival_time": "到店时间",
}


def _debug_reservation_draft(message: str) -> None:
    """打印预约草稿工具调试日志。

    当前项目是学习 Agent 数据流，所以这里直接输出到后端控制台。
    后续生产化时应改为 logging，并通过环境变量控制是否开启。
    """

    print(f"[预约草稿DEBUG] {message}")


def _format_draft_for_debug(draft: ReservationDraft) -> str:
    """把草稿对象压缩成一行日志，方便观察草稿状态如何变化。"""

    return (
        f"num_people={draft.num_people}, "
        f"num_children={draft.num_children}, "
        f"arrival_time={draft.arrival_time!r}, "
        f"seat_preference={draft.seat_preference!r}, "
        f"main_dish_preference={draft.main_dish_preference!r}, "
        f"other_comments={draft.other_comments!r}, "
        f"awaiting_confirmation={draft.awaiting_confirmation}"
    )


def _normalize_optional_text(value: str | None) -> str | None:
    """把空白字符串规整为 None，避免草稿里保存没有业务意义的空文本。"""

    if value is None:
        return None
    normalized = value.strip()
    return normalized if normalized else None


def _normalize_arrival_time_text(value: str | None) -> str | None:
    """规整到店时间文本；分钟级时间自动补齐秒。"""

    normalized = _normalize_optional_text(value)
    if normalized is None:
        return None

    # 真实模型联调中常返回 YYYY-MM-DD HH:mm。
    # 提交层要求 YYYY-MM-DD HH:mm:ss，所以这里仅补齐秒，不做复杂自然语言时间解析。
    if re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", normalized):
        return f"{normalized}:00"
    return normalized


def _merge_reservation_draft(
    current_draft: ReservationDraft,
    update_input: ReservationDraftUpdateInput,
) -> ReservationDraft:
    """把模型本轮抽取出的字段合并到当前预约草稿。"""

    # Pydantic 的 model_fields_set 只包含本轮真正传入的字段。
    # 因此“未传入”代表保留旧值；“传入了具体值”才覆盖旧草稿。
    updated_fields: dict[str, Any] = {
        "awaiting_confirmation": False,
    }
    provided_fields = update_input.model_fields_set

    if "num_people" in provided_fields:
        updated_fields["num_people"] = update_input.num_people
    if "num_children" in provided_fields:
        updated_fields["num_children"] = update_input.num_children
    if "arrival_time" in provided_fields:
        updated_fields["arrival_time"] = _normalize_arrival_time_text(
            update_input.arrival_time
        )
    if "seat_preference" in provided_fields:
        updated_fields["seat_preference"] = _normalize_optional_text(
            update_input.seat_preference
        )
    if "main_dish_preference" in provided_fields:
        updated_fields["main_dish_preference"] = _normalize_optional_text(
            update_input.main_dish_preference
        )
    if "other_comments" in provided_fields:
        updated_fields["other_comments"] = _normalize_optional_text(
            update_input.other_comments
        )

    # 用户只要发起了草稿更新，就说明旧的“等待确认”摘要已经不再可信，
    # 必须把 awaiting_confirmation 重置为 False，避免下一句“确认”误提交旧草稿。
    return replace(current_draft, **updated_fields)


def _get_missing_required_fields(draft: ReservationDraft) -> list[str]:
    """返回当前草稿仍缺少的关键必填字段名。"""

    missing_fields: list[str] = []
    if draft.num_people is None or draft.num_people < 1:
        missing_fields.append("num_people")
    if draft.num_children is None or draft.num_children < 0:
        missing_fields.append("num_children")
    if draft.arrival_time is None or not draft.arrival_time.strip():
        missing_fields.append("arrival_time")
    return missing_fields


def _build_missing_fields_message(missing_fields: list[str]) -> str:
    """把缺失字段名转换为用户能看懂的中文追问提示。"""

    labels = [REQUIRED_FIELD_LABELS[field] for field in missing_fields]
    return "还需要补充" + "和".join(labels)


def update_reservation_draft(
    update_input: ReservationDraftUpdateInput,
) -> dict[str, Any]:
    """更新当前聊天里的临时预约草稿，并返回下一步对话提示。"""

    _debug_reservation_draft(
        "工具入口：模型调用 update_reservation_draft，"
        f"本轮传入字段={sorted(update_input.model_fields_set)}"
    )
    current_draft = get_reservation_draft()
    _debug_reservation_draft(f"合并前草稿：{_format_draft_for_debug(current_draft)}")

    merged_draft = _merge_reservation_draft(current_draft, update_input)
    _debug_reservation_draft(f"合并后草稿：{_format_draft_for_debug(merged_draft)}")

    if not is_reservation_draft_complete(merged_draft):
        # 草稿不完整时只保存合并结果，不进入等待确认状态。
        saved_draft = save_reservation_draft(merged_draft)
        missing_fields = _get_missing_required_fields(saved_draft)
        _debug_reservation_draft(
            "草稿尚不完整，保存但不进入等待确认；"
            f"missing_fields={missing_fields}；"
            f"保存后草稿={_format_draft_for_debug(saved_draft)}"
        )
        return {
            "success": True,
            "draft_complete": False,
            "draft": asdict(saved_draft),
            "missing_fields": missing_fields,
            "message": _build_missing_fields_message(missing_fields),
        }

    # 草稿完整时，先标记为等待确认，再保存起来。
    # 这样用户下一轮输入“确认”时，/chat 的确认拦截才能判断当前确实处于确认流程。
    waiting_draft = mark_reservation_draft_waiting_confirmation(merged_draft)
    saved_draft = save_reservation_draft(waiting_draft)
    _debug_reservation_draft(
        "草稿已完整，标记 awaiting_confirmation=True；"
        f"保存后草稿={_format_draft_for_debug(saved_draft)}"
    )
    return {
        "success": True,
        "draft_complete": True,
        "draft": asdict(saved_draft),
        "missing_fields": [],
        "message": build_reservation_draft_summary(saved_draft),
    }
