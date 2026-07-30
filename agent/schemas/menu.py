from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class MenuSearchInput(BaseModel):
    """查询可供应菜品时使用的参数。"""

    # 禁止 Agent 传入未声明的参数，避免错误参数继续流入 SQL 查询层。
    model_config = ConfigDict(extra="forbid")

    # 菜名和分类直接对应 menu_items 表中的同名字段。
    dish_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="菜品名称，可用于模糊查询",
    )
    category: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description="菜品分类，例如川菜、鲁菜、素食",
    )

    # 价格和辣度表示用户可接受的上限，后续会转换成 <= 查询条件。
    max_price: Decimal | None = Field(
        default=None,
        ge=0,
        description="用户可接受的最高价格",
    )
    spice_level_max: int | None = Field(
        default=None,
        ge=0,
        le=3,
        description="最高可接受辣度：0=不辣，1=微辣，2=中辣，3=重辣",
    )

    # None 表示不限制，True/False 只在用户明确提出素食要求时使用。
    is_vegetarian: bool | None = Field(
        default=None,
        description=(
            "素食筛选：未指定时不限制；"
            "true=只查询素食菜品；false=只查询非素食菜品"
        ),
    )

    # 口味和食材用于后续的关键词匹配查询。
    flavor: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="口味关键词，例如清淡、酸甜",
    )

    # 烹饪方式后续使用关键词模糊匹配；长度与数据库 varchar(50) 保持一致。
    cooking_method: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description="烹饪方式关键词，例如清蒸、红烧、爆炒",
    )

    ingredient: str | None = Field(
        default=None,
        min_length=1,
        description="希望包含的食材",
    )

    # 过敏原列表会在后续 SQL 步骤中转换成多个排除条件。
    exclude_allergens: list[str] = Field(
        default_factory=list,
        description="需要避开的过敏原",
    )

    # None 表示不限制，True/False 只在用户明确提出特色菜要求时使用。
    is_featured: bool | None = Field(
        default=None,
        description=(
            "特色菜筛选：未指定时不限制；"
            "true=只查询特色菜；false=只查询非特色菜"
        ),
    )

    # 用户未指定数量时只返回一道；明确指定时最多允许返回二十道。
    limit: int = Field(
        default=1,
        ge=1,
        le=20,
        description="用户希望查询或推荐的菜品数量，默认1道，最多20道",
    )
