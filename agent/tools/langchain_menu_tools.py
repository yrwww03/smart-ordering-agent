from typing import Any

from langchain_core.tools import tool

from agent.schemas.menu import MenuSearchInput
from agent.tools.menu_tools import search_menu


# 工具描述会与输入 Schema 一起提供给模型，帮助模型判断何时调用。
SEARCH_MENU_TOOL_DESCRIPTION = (
    "根据菜名、分类、最高价格、最高辣度、素食、口味、食材、烹饪方式、"
    "过敏原、特色菜和返回数量，查询当前可供应菜品。"
    "用户查询菜单、确认菜品是否供应或请求菜品推荐时使用。"
)


@tool(
    "search_menu",
    args_schema=MenuSearchInput,
    description=SEARCH_MENU_TOOL_DESCRIPTION,
)
def search_menu_tool(**tool_arguments: Any) -> dict[str, Any]:
    """把 LangChain 展开的工具参数转交给现有菜单查询业务函数。"""

    # LangChain 会把 Schema 字段展开为关键字参数，因此需要重新构造输入模型。
    search_input = MenuSearchInput(**tool_arguments)

    # 数据库查询、异常处理和结果封装仍由原有业务函数负责。
    return search_menu(search_input)
