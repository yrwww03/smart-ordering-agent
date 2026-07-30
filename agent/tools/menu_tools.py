from decimal import Decimal
from typing import Any

import pymysql

from agent.database.mysql import create_mysql_connection
from agent.schemas.menu import MenuSearchInput


# 明确列出 Agent 回复用户时需要的菜品字段，避免 SELECT * 返回无关数据。
# is_available 不作为返回字段，它只在 WHERE 条件中负责过滤不可供应菜品。
MENU_SELECT_FIELDS = """
    id,
    dish_name,
    price,
    description,
    category,
    spice_level,
    flavor,
    main_ingredients,
    cooking_method,
    is_vegetarian,
    allergens,
    is_featured
""".strip()


def build_search_menu_query(
    search_input: MenuSearchInput,
) -> tuple[str, list[Any]]:
    """把菜单查询模型转换为参数化 SQL 和参数列表。"""

    # 所有菜单查询都只返回当前可供应的菜品，避免 Agent 推荐下架菜品。
    conditions = ["is_available = %s"]
    params: list[Any] = [1]

    # 菜名使用模糊查询，分类使用精确查询。
    if search_input.dish_name:
        conditions.append("dish_name LIKE %s")
        params.append(f"%{search_input.dish_name}%")
    if search_input.category:
        conditions.append("category = %s")
        params.append(search_input.category)

    # 价格和辣度代表用户可接受的最高值，因此使用小于等于条件。
    if search_input.max_price is not None:
        conditions.append("price <= %s")
        params.append(search_input.max_price)
    if search_input.spice_level_max is not None:
        conditions.append("spice_level <= %s")
        params.append(search_input.spice_level_max)

    # 布尔值显式转换成 menu_items 表中 tinyint 使用的 0 或 1。
    if search_input.is_vegetarian is not None:
        conditions.append("is_vegetarian = %s")
        params.append(int(search_input.is_vegetarian))

    # 口味、烹饪方式和主要食材都使用关键词模糊匹配。
    if search_input.flavor:
        conditions.append("flavor LIKE %s")
        params.append(f"%{search_input.flavor}%")
    if search_input.cooking_method:
        conditions.append("cooking_method LIKE %s")
        params.append(f"%{search_input.cooking_method}%")
    if search_input.ingredient:
        conditions.append("main_ingredients LIKE %s")
        params.append(f"%{search_input.ingredient}%")

    # 每个过敏原都生成独立的排除条件；空文本不会进入 SQL。
    for allergen in search_input.exclude_allergens:
        normalized_allergen = allergen.strip()
        if not normalized_allergen:
            continue
        conditions.append("COALESCE(allergens, '') NOT LIKE %s")
        params.append(f"%{normalized_allergen}%")

    if search_input.is_featured is not None:
        conditions.append("is_featured = %s")
        params.append(int(search_input.is_featured))

    # SQL 字段和运算符由固定代码生成，用户输入只进入 params 参数列表。
    where_clause = " AND ".join(conditions)
    sql = (
        f"SELECT {MENU_SELECT_FIELDS} "
        f"FROM menu_items WHERE {where_clause} "
        "ORDER BY is_featured DESC, id ASC LIMIT %s"
    )
    params.append(search_input.limit)

    return sql, params


def build_list_menu_query(limit: int = 50) -> tuple[str, list[Any]]:
    """构建页面菜单列表使用的参数化 SQL。"""

    # 菜单列表是普通前端展示接口，只展示当前可供应菜品，不经过大模型推荐。
    sql = (
        f"SELECT {MENU_SELECT_FIELDS} "
        "FROM menu_items WHERE is_available = %s "
        "ORDER BY is_featured DESC, id ASC LIMIT %s"
    )

    # limit 由 FastAPI/Pydantic 层约束范围，这里仍然作为 SQL 参数传入。
    return sql, [1, limit]


def _normalize_menu_item(item: dict[str, Any]) -> dict[str, Any]:
    """把数据库菜品记录转换为 Agent 可安全使用的 JSON 兼容结构。"""

    # 复制记录，避免修改字典游标返回的原始对象。
    normalized_item = dict(item)

    # MySQL DECIMAL 对应 Python Decimal；工具返回前转换为 JSON 数字。
    price = normalized_item.get("price")
    if isinstance(price, Decimal):
        normalized_item["price"] = float(price)

    # tinyint 的 0/1 转换为布尔值；NULL 保持 None，避免把未知值误写成 False。
    for field_name in ("is_vegetarian", "is_featured"):
        field_value = normalized_item.get(field_name)
        if field_value is not None:
            normalized_item[field_name] = bool(field_value)

    return normalized_item


def search_menu(search_input: MenuSearchInput) -> dict[str, Any]:
    """根据结构化菜单条件查询当前可供应的菜品。"""

    # SQL 构造与数据库执行分开，继续保持用户值只存在于参数列表中。
    sql, params = build_search_menu_query(search_input)
    connection = None
    cursor = None

    try:
        # 连接工厂自动读取项目 .env；DictCursor 返回字段名到值的字典。
        connection = create_mysql_connection()
        cursor = connection.cursor()
        cursor.execute(sql, params)
        items = [_normalize_menu_item(item) for item in cursor.fetchall()]
    except (pymysql.MySQLError, RuntimeError):
        # Agent 只接收固定业务错误，不能看到数据库连接或配置细节。
        return {
            "success": False,
            "items": [],
            "count": 0,
            "message": "菜单查询暂时不可用，请稍后重试",
        }
    finally:
        # 无论查询成功还是失败，都关闭已经创建的数据库资源。
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    count = len(items)
    message = (
        f"查询到 {count} 道符合条件的菜品"
        if count
        else "没有查询到符合条件且当前可供应的菜品"
    )
    return {
        "success": True,
        "items": items,
        "count": count,
        "message": message,
    }


def list_available_menu_items(limit: int = 50) -> dict[str, Any]:
    """查询前端菜单列表需要展示的当前可供应菜品。"""

    # 页面菜单列表和 Agent 推荐工具分开：这里默认最多 50 条，不复用 search_menu 的 limit=1。
    sql, params = build_list_menu_query(limit=limit)
    connection = None
    cursor = None

    try:
        # 该接口是普通后端读接口，仍然使用统一 MySQL 连接工厂和字典游标。
        connection = create_mysql_connection()
        cursor = connection.cursor()
        cursor.execute(sql, params)
        menu_items = [_normalize_menu_item(item) for item in cursor.fetchall()]
    except (pymysql.MySQLError, RuntimeError):
        # 对前端返回固定中文错误，不泄露数据库地址、用户或底层异常。
        return {
            "success": False,
            "menu_items": [],
            "count": 0,
            "message": "菜单列表暂时不可用，请稍后重试",
        }
    finally:
        # 成功和失败都要释放资源，避免开发时频繁刷新菜单导致连接泄漏。
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    count = len(menu_items)
    return {
        "success": True,
        "menu_items": menu_items,
        "count": count,
        "message": f"返回 {count} 道当前可供应菜品",
    }
