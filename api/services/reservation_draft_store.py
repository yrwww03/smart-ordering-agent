"""聊天式预约申请流程使用的内存草稿状态。"""

from __future__ import annotations

from dataclasses import dataclass, replace

from agent.schemas.reservation import ReservationCreateInput


@dataclass(frozen=True)
class ReservationDraft:
    """当前聊天中正在收集的预约申请草稿。"""

    num_people: int | None = None
    num_children: int | None = None
    arrival_time: str | None = None
    seat_preference: str | None = None
    main_dish_preference: str | None = None
    other_comments: str | None = None
    awaiting_confirmation: bool = False


# 第一版只服务本地单用户学习流程；服务重启或多用户并发时不保证持久和隔离。
_current_reservation_draft: ReservationDraft = ReservationDraft()


def get_reservation_draft() -> ReservationDraft:
    """读取当前预约草稿；没有草稿时返回空草稿。"""

    return _current_reservation_draft


def save_reservation_draft(draft: ReservationDraft) -> ReservationDraft:
    """保存当前预约草稿，并返回保存后的草稿。"""

    global _current_reservation_draft
    _current_reservation_draft = draft
    return _current_reservation_draft


def clear_reservation_draft() -> ReservationDraft:
    """清空当前预约草稿，通常用于提交成功、取消或重新开始。"""

    return save_reservation_draft(ReservationDraft())


def is_reservation_draft_complete(draft: ReservationDraft) -> bool:
    """判断草稿是否具备提交预约申请所需的最小必填信息。"""

    if draft.num_people is None or draft.num_people < 1:
        return False
    if draft.num_children is None or draft.num_children < 0:
        return False
    if draft.num_children > draft.num_people:
        return False
    if draft.arrival_time is None or not draft.arrival_time.strip():
        return False
    return True


def mark_reservation_draft_waiting_confirmation(
    draft: ReservationDraft,
) -> ReservationDraft:
    """标记草稿已展示给用户，正在等待用户明确确认。"""

    return replace(draft, awaiting_confirmation=True)


def _display_optional_text(value: str | None) -> str:
    """把可选字段转换为适合聊天摘要展示的文本。"""

    if value is None or not value.strip():
        return "无"
    return value.strip()


def build_reservation_draft_summary(draft: ReservationDraft) -> str:
    """生成给用户确认的预约申请草稿摘要。"""

    num_people_text = draft.num_people if draft.num_people is not None else "未填写"
    num_children_text = (
        draft.num_children if draft.num_children is not None else "未填写"
    )
    arrival_time_text = _display_optional_text(draft.arrival_time)

    return (
        "我为您整理了预约申请草稿：\n\n"
        f"到店人数：{num_people_text} 人\n"
        f"儿童人数：{num_children_text} 人\n"
        f"到店时间：{arrival_time_text}\n"
        f"座位偏好：{_display_optional_text(draft.seat_preference)}\n"
        f"主菜偏好：{_display_optional_text(draft.main_dish_preference)}\n"
        f"其他备注：{_display_optional_text(draft.other_comments)}\n\n"
        "请确认是否提交这份预约申请。提交后将等待工作人员审核，"
        "不代表正式预约已成功。"
    )


def build_reservation_draft_context(draft: ReservationDraft | None = None) -> str:
    """生成放入 SystemMessage 的当前预约草稿状态说明。"""

    # 不传 draft 时读取当前内存草稿，方便 Agent 每轮调用前注入最新业务状态。
    current_draft = draft or get_reservation_draft()
    waiting_confirmation_text = "是" if current_draft.awaiting_confirmation else "否"
    num_people_text = (
        str(current_draft.num_people)
        if current_draft.num_people is not None
        else "未填写"
    )
    num_children_text = (
        str(current_draft.num_children)
        if current_draft.num_children is not None
        else "未填写"
    )

    return (
        "# 当前预约草稿状态\n"
        f"- 到店人数：{num_people_text}\n"
        f"- 儿童人数：{num_children_text}\n"
        f"- 到店时间：{_display_optional_text(current_draft.arrival_time)}\n"
        f"- 座位偏好：{_display_optional_text(current_draft.seat_preference)}\n"
        f"- 主菜偏好：{_display_optional_text(current_draft.main_dish_preference)}\n"
        f"- 其他备注：{_display_optional_text(current_draft.other_comments)}\n"
        f"- 是否等待用户确认：{waiting_confirmation_text}"
    )


def to_reservation_create_input(draft: ReservationDraft) -> ReservationCreateInput:
    """把完整草稿转换为预约申请业务层输入模型。"""

    if not is_reservation_draft_complete(draft):
        raise ValueError("预约草稿信息不完整，不能提交申请")

    return ReservationCreateInput(
        num_people=draft.num_people,
        num_children=draft.num_children,
        arrival_time=draft.arrival_time,
        seat_preference=draft.seat_preference,
        main_dish_preference=draft.main_dish_preference,
        other_comments=draft.other_comments,
    )
