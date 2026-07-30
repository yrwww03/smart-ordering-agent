from __future__ import annotations

from typing import Self

from pydantic import BaseModel, Field, model_validator


class ReservationCreateInput(BaseModel):
    """创建预约工具前使用的结构化输入参数。"""

    # 到店总人数是预约最基本的信息，至少要有 1 位客人。
    num_people: int = Field(ge=1, description="到店总人数，至少为 1")

    # 儿童人数属于总人数的一部分；没有儿童时，Agent 应传入 0。
    num_children: int = Field(
        ge=0,
        description="到店总人数中包含的儿童人数，没有儿童则为 0",
    )

    # 第一版先用字符串承接模型提取出的明确时间，后续步骤再单独做格式和未来时间校验。
    arrival_time: str = Field(
        min_length=1,
        description="到店时间，第一版要求非空，建议格式为 YYYY-MM-DD HH:mm:ss",
    )

    # 以下字段不是创建预约的硬性条件，但用户提供后需要完整传递到业务层。
    seat_preference: str | None = Field(
        default=None,
        description="座位偏好，例如靠窗、安静、包间",
    )
    main_dish_preference: str | None = Field(
        default=None,
        description="主菜偏好，例如不辣的鱼类、牛肉、素菜",
    )
    other_comments: str | None = Field(
        default=None,
        description="其他备注需求，例如儿童餐具、生日布置",
    )

    @model_validator(mode="after")
    def validate_party_size(self) -> Self:
        """确保儿童人数不会超过到店总人数。"""

        if self.num_children > self.num_people:
            raise ValueError("儿童人数不能超过到店总人数")
        return self


class ReservationDraftUpdateInput(BaseModel):
    """更新预约草稿工具使用的结构化输入参数。"""

    # 草稿更新是多轮对话场景：用户可能本轮只补充“人数”或只修改“座位”，
    # 所以这里所有字段都是可选字段；未传入的字段会在业务层保留旧草稿值。
    num_people: int | None = Field(
        default=None,
        ge=1,
        description="到店总人数，可选；如果用户本轮没有提到则不传",
    )
    num_children: int | None = Field(
        default=None,
        ge=0,
        description="儿童人数，可选；没有儿童时应传 0，未提到则不传",
    )
    arrival_time: str | None = Field(
        default=None,
        description=(
            "到店时间，可选；建议格式为 YYYY-MM-DD HH:mm:ss。"
            "如果只能确定到分钟，例如 YYYY-MM-DD HH:mm，工具会自动补齐为 :00 秒"
        ),
    )
    seat_preference: str | None = Field(
        default=None,
        description="座位偏好，可选，例如靠窗、安静位置、包间",
    )
    main_dish_preference: str | None = Field(
        default=None,
        description="主菜偏好，可选，例如想吃鱼、牛肉、不吃辣",
    )
    other_comments: str | None = Field(
        default=None,
        description="其他备注，可选，例如需要儿童椅、生日布置",
    )

    @model_validator(mode="after")
    def validate_partial_party_size(self) -> Self:
        """当总人数和儿童人数都已知时，儿童人数不能超过总人数。"""

        # 多轮草稿更新允许只传其中一个人数；只有两个字段同时存在时，
        # 才能判断它们之间的大小关系。
        if (
            self.num_people is not None
            and self.num_children is not None
            and self.num_children > self.num_people
        ):
            raise ValueError("儿童人数不能超过到店总人数")
        return self
