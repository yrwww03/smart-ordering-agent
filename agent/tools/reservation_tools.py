from __future__ import annotations

from datetime import datetime
from typing import Any

import pymysql

from agent.database.mysql import create_mysql_connection
from agent.schemas.reservation import ReservationCreateInput


# 兼容旧导入路径：已有草稿或学习代码如果仍从 tools 导入输入模型，暂时不会立刻失效。
# 本文件从 Step 02 开始承接预约工具业务逻辑。
__all__ = [
    "ReservationCreateInput",
    "build_create_reservation_request_query",
    "create_reservation_request",
    "validate_arrival_time",
]


ARRIVAL_TIME_ERROR_MESSAGES = {
    "MISSING_ARRIVAL_TIME": "请选择到店时间",
    "INVALID_ARRIVAL_TIME_FORMAT": "到店时间格式不正确，请重新选择到店时间",
    "ARRIVAL_TIME_NOT_IN_FUTURE": "到店时间必须晚于当前时间，请重新选择",
}


def validate_arrival_time(
    arrival_time: str,
    now: datetime | None = None,
) -> tuple[bool, str | None]:
    """校验预约到店时间是否存在、格式正确且晚于当前时间。"""

    # 到店时间来自前端时间选择框或 Agent 参数；业务层仍然要兜底去除空白。
    normalized_arrival_time = arrival_time.strip()
    if not normalized_arrival_time:
        return False, "MISSING_ARRIVAL_TIME"

    try:
        # 第一版只接受前端约定格式，避免多格式解析让工具行为变得不可预测。
        parsed_arrival_time = datetime.strptime(
            normalized_arrival_time,
            "%Y-%m-%d %H:%M:%S",
        )
    except ValueError:
        return False, "INVALID_ARRIVAL_TIME_FORMAT"

    # 测试可以传入固定 now；正式运行时使用当前本地时间。
    reference_time = now or datetime.now()
    if parsed_arrival_time <= reference_time:
        return False, "ARRIVAL_TIME_NOT_IN_FUTURE"

    return True, None


def build_create_reservation_request_query(
    reservation_input: ReservationCreateInput,
) -> tuple[str, list[Any]]:
    """把预约输入模型转换为待审核申请表的参数化 INSERT SQL 和参数列表。"""

    # Agent 只提交待审核申请，不直接写正式 reservation_order。
    # status 使用数据库默认值 pending；审核相关字段由管理员流程后续维护。
    sql = """
        INSERT INTO pending_reservation_request (
            num_people,
            num_children,
            arrival_time,
            seat_preference,
            main_dish_preference,
            other_comments
        ) VALUES (%s, %s, %s, %s, %s, %s)
    """.strip()

    # 用户或 Agent 提供的值只进入 params，不直接拼接到 SQL 字符串中。
    params = [
        reservation_input.num_people,
        reservation_input.num_children,
        reservation_input.arrival_time,
        reservation_input.seat_preference,
        reservation_input.main_dish_preference,
        reservation_input.other_comments,
    ]

    return sql, params


def create_reservation_request(
    reservation_input: ReservationCreateInput,
) -> dict[str, Any]:
    """提交待审核预约申请，并返回 Agent 可理解的统一业务结果。"""

    # 时间属于预约核心业务规则；不合法时直接返回，不再连接数据库。
    is_valid_arrival_time, arrival_time_error_code = validate_arrival_time(
        reservation_input.arrival_time,
    )
    if not is_valid_arrival_time:
        return {
            "success": False,
            "request": None,
            "error_code": arrival_time_error_code,
            "message": ARRIVAL_TIME_ERROR_MESSAGES[arrival_time_error_code],
        }

    sql, params = build_create_reservation_request_query(reservation_input)
    connection = None
    cursor = None

    try:
        # 连接工厂复用项目 .env；写入类操作显式开启事务，避免异常时留下半成品。
        connection = create_mysql_connection()
        cursor = connection.cursor()
        connection.begin()
        cursor.execute(sql, params)
        connection.commit()
        request_id = cursor.lastrowid
    except (pymysql.MySQLError, RuntimeError):
        # 数据库或配置异常只返回固定中文业务错误，不向 Agent 暴露底层连接细节。
        if connection is not None:
            connection.rollback()
        return {
            "success": False,
            "request": None,
            "error_code": "DATABASE_ERROR",
            "message": "预约申请提交暂时不可用，请稍后重试",
        }
    finally:
        # 无论成功还是失败，都关闭已经创建的数据库资源。
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    request = {
        "id": request_id,
        "status": "pending",
        "num_people": reservation_input.num_people,
        "num_children": reservation_input.num_children,
        "arrival_time": reservation_input.arrival_time,
        "seat_preference": reservation_input.seat_preference,
        "main_dish_preference": reservation_input.main_dish_preference,
        "other_comments": reservation_input.other_comments,
    }

    return {
        "success": True,
        "request": request,
        "message": "预约申请已提交，等待工作人员确认",
    }
