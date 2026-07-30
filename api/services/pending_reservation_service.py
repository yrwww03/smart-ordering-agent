from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pymysql

from agent.database.mysql import create_mysql_connection


PENDING_RESERVATION_SELECT_FIELDS = """
    id,
    num_people,
    num_children,
    arrival_time,
    seat_preference,
    main_dish_preference,
    other_comments,
    status,
    created_at,
    updated_at
""".strip()


def _format_datetime_value(value: Any) -> Any:
    """把数据库 datetime/date 转成前端稳定展示的字符串，其他值保持原样。"""

    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return value


def _normalize_pending_reservation_row(row: dict[str, Any]) -> dict[str, Any]:
    """规范化待审核预约申请行，避免前端收到无法 JSON 序列化的 datetime 对象。"""

    return {
        "id": row["id"],
        "num_people": row["num_people"],
        "num_children": row["num_children"],
        "arrival_time": _format_datetime_value(row["arrival_time"]),
        "seat_preference": row.get("seat_preference"),
        "main_dish_preference": row.get("main_dish_preference"),
        "other_comments": row.get("other_comments"),
        "status": row["status"],
        "created_at": _format_datetime_value(row.get("created_at")),
        "updated_at": _format_datetime_value(row.get("updated_at")),
    }


def _normalize_review_comment(review_comment: str | None) -> str | None:
    """规范化管理员审核备注；空白字符串按未填写处理。"""

    if review_comment is None:
        return None
    normalized_comment = review_comment.strip()
    return normalized_comment or None


def _build_review_success_result(
    request_id: int,
    status_value: str,
    approved_reservation_id: int | None,
    review_comment: str | None,
    message: str,
) -> dict[str, Any]:
    """构造审核成功后的统一返回结构，供 API 和前端复用。"""

    return {
        "success": True,
        "request": {
            "id": request_id,
            "status": status_value,
            "approved_reservation_id": approved_reservation_id,
            "review_comment": review_comment,
        },
        "message": message,
    }


def _fetch_pending_request_for_update(
    cursor: Any,
    request_id: int,
) -> dict[str, Any] | None:
    """在事务中锁定待审核申请，避免同一申请被重复审核。"""

    # FOR UPDATE 会锁定当前记录直到事务结束，防止两个管理员同时通过同一申请。
    cursor.execute(
        """
        SELECT
            id,
            num_people,
            num_children,
            arrival_time,
            seat_preference,
            main_dish_preference,
            other_comments,
            status
        FROM pending_reservation_request
        WHERE id = %s
        FOR UPDATE
        """.strip(),
        [request_id],
    )
    return cursor.fetchone()


def _reject_missing_or_reviewed_request(
    pending_request: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """检查申请是否存在且仍处于 pending 状态；不合法时返回业务错误。"""

    if pending_request is None:
        return {
            "success": False,
            "request": None,
            "error_code": "RESERVATION_REQUEST_NOT_FOUND",
            "message": "未找到对应的待审核预约申请",
        }
    if pending_request.get("status") != "pending":
        return {
            "success": False,
            "request": None,
            "error_code": "RESERVATION_REQUEST_ALREADY_REVIEWED",
            "message": "该预约申请已经审核过，不能重复操作",
        }
    return None


def approve_pending_reservation_request(
    request_id: int,
    review_comment: str | None = None,
) -> dict[str, Any]:
    """审核通过待审核预约申请，并生成一条正式预约记录。"""

    normalized_comment = _normalize_review_comment(review_comment)
    connection = None
    cursor = None

    try:
        connection = create_mysql_connection()
        cursor = connection.cursor()
        connection.begin()

        pending_request = _fetch_pending_request_for_update(cursor, request_id)
        business_error = _reject_missing_or_reviewed_request(pending_request)
        if business_error is not None:
            connection.rollback()
            return business_error

        # 通过审核时，pending 表里的申请信息会复制到正式预约表。
        cursor.execute(
            """
            INSERT INTO reservation_order (
                num_people,
                num_children,
                arrival_time,
                seat_preference,
                main_dish_preference,
                other_comments
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """.strip(),
            [
                pending_request["num_people"],
                pending_request["num_children"],
                pending_request["arrival_time"],
                pending_request.get("seat_preference"),
                pending_request.get("main_dish_preference"),
                pending_request.get("other_comments"),
            ],
        )
        approved_reservation_id = cursor.lastrowid

        # 回写 pending 记录，建立“待审核申请 -> 正式预约”的对应关系。
        cursor.execute(
            """
            UPDATE pending_reservation_request
            SET
                status = %s,
                approved_reservation_id = %s,
                review_comment = %s
            WHERE id = %s
            """.strip(),
            [
                "approved",
                approved_reservation_id,
                normalized_comment,
                request_id,
            ],
        )
        connection.commit()
    except (pymysql.MySQLError, RuntimeError):
        if connection is not None:
            connection.rollback()
        return {
            "success": False,
            "request": None,
            "error_code": "DATABASE_ERROR",
            "message": "预约审核暂时不可用，请稍后重试",
        }
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    return _build_review_success_result(
        request_id=request_id,
        status_value="approved",
        approved_reservation_id=approved_reservation_id,
        review_comment=normalized_comment,
        message="预约申请已通过，已生成正式预约",
    )


def reject_pending_reservation_request(
    request_id: int,
    review_comment: str | None = None,
) -> dict[str, Any]:
    """审核拒绝待审核预约申请；拒绝不会生成正式预约记录。"""

    normalized_comment = _normalize_review_comment(review_comment)
    connection = None
    cursor = None

    try:
        connection = create_mysql_connection()
        cursor = connection.cursor()
        connection.begin()

        pending_request = _fetch_pending_request_for_update(cursor, request_id)
        business_error = _reject_missing_or_reviewed_request(pending_request)
        if business_error is not None:
            connection.rollback()
            return business_error

        # 拒绝只更新 pending 状态和备注，不写入 reservation_order。
        cursor.execute(
            """
            UPDATE pending_reservation_request
            SET
                status = %s,
                approved_reservation_id = %s,
                review_comment = %s
            WHERE id = %s
            """.strip(),
            [
                "rejected",
                None,
                normalized_comment,
                request_id,
            ],
        )
        connection.commit()
    except (pymysql.MySQLError, RuntimeError):
        if connection is not None:
            connection.rollback()
        return {
            "success": False,
            "request": None,
            "error_code": "DATABASE_ERROR",
            "message": "预约审核暂时不可用，请稍后重试",
        }
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    return _build_review_success_result(
        request_id=request_id,
        status_value="rejected",
        approved_reservation_id=None,
        review_comment=normalized_comment,
        message="预约申请已拒绝",
    )


def build_list_pending_reservation_requests_query(
    limit: int = 20,
    status_filter: str = "pending",
) -> tuple[str, list[Any]]:
    """生成预约申请列表查询 SQL，可按审核状态筛选。"""

    # status_filter 来自 FastAPI 的固定枚举值；all 表示管理员想查看所有审核状态。
    params: list[Any] = []
    where_clause = ""
    if status_filter != "all":
        where_clause = "WHERE status = %s "
        params.append(status_filter)

    # 只把状态值放进 params，SQL 结构由代码控制，避免把外部输入拼进 SQL。
    sql = (
        f"SELECT {PENDING_RESERVATION_SELECT_FIELDS} "
        "FROM pending_reservation_request "
        f"{where_clause}"
        "ORDER BY created_at DESC, id DESC "
        "LIMIT %s"
    )
    params.append(limit)
    return sql, params


def list_pending_reservation_requests(
    limit: int = 20,
    status_filter: str = "pending",
) -> dict[str, Any]:
    """查询 Agent 已提交的预约申请，供前端右侧预订信息区域展示。"""

    sql, params = build_list_pending_reservation_requests_query(
        limit=limit,
        status_filter=status_filter,
    )
    connection = None
    cursor = None

    try:
        # 查询函数是同步 PyMySQL IO；FastAPI 路由层会把它放入线程池执行。
        connection = create_mysql_connection()
        cursor = connection.cursor()
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    except (pymysql.MySQLError, RuntimeError):
        # 对外只返回固定中文错误，不暴露 SQL、连接信息或数据库底层异常。
        return {
            "success": False,
            "items": [],
            "count": 0,
            "error_code": "DATABASE_ERROR",
            "message": "预约申请列表暂时不可用，请稍后重试",
        }
    finally:
        # 无论成功或失败，都释放游标和连接，避免本地调试时连接堆积。
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    items = [_normalize_pending_reservation_row(row) for row in rows]
    return {
        "success": True,
        "items": items,
        "count": len(items),
        "message": f"查询到 {len(items)} 条预约申请",
    }
