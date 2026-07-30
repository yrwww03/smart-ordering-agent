"""预约申请接口的 Pydantic Schema。"""

from typing import Literal

from pydantic import BaseModel, Field


class ReservationRequestItem(BaseModel):
    """提交成功后返回给前端的待审核预约申请信息。"""

    id: int
    status: Literal["pending"]
    num_people: int
    num_children: int
    arrival_time: str
    seat_preference: str | None = None
    main_dish_preference: str | None = None
    other_comments: str | None = None


class ReservationRequestResponse(BaseModel):
    """预约申请提交成功时的统一响应结构。"""

    success: Literal[True] = True
    request: ReservationRequestItem
    message: str = Field(description="提示用户申请已提交但尚未正式确认")
