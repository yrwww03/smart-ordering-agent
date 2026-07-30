"""FastAPI 瀵瑰鎺ュ彛灞傦細鎻愪緵鑱婂ぉ鎺ュ彛鍜屾祦寮忚亰澶樿皟鐢ㄧ┤鎬侀涓娿€�"""

import json
from typing import AsyncGenerator, Literal

from fastapi import Depends, FastAPI, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.responses import StreamingResponse

from agent.langchain_assistant import AgentExecutionError, run_single_turn
from agent.schemas.reservation import ReservationCreateInput
from agent.tools.menu_tools import list_available_menu_items
from agent.tools.reservation_tools import create_reservation_request
from api.services.faq_retriever import recommend_faq
from api.services.faq_data import FAQ_ITEMS
from api.services.pending_reservation_service import (
    approve_pending_reservation_request,
    list_pending_reservation_requests,
    reject_pending_reservation_request,
)
from api.services.reservation_confirmation import submit_confirmed_reservation_draft
from api.schemas.chat import ChatErrorResponse, ChatRequest, ChatResponse
from api.schemas.faq import (
    FaqSuggestParams,
    FaqSuggestResponse,
)
from api.schemas.reservation import ReservationRequestResponse


app = FastAPI(
    title="Smart Ordering Agent",
    version="0.1.0",
)


DEFAULT_FAQ_SUGGEST_LIMIT = 3


class ReservationReviewRequest(BaseModel):
    """管理员审核待审核预约申请时提交的请求体。"""

    review_comment: str | None = Field(
        default=None,
        description="管理员审核备注；通过时可为空，拒绝时建议填写原因",
    )


def _build_error_response(
    status_code: int,
    error: str,
    message: str,
) -> JSONResponse:
    """将统一错误字段封装为前后端一致的 JSON 返回。"""

    response_body = ChatErrorResponse(
        error=error,
        message=message,
    )
    return JSONResponse(
        status_code=status_code,
        content=response_body.model_dump(),
    )


def _format_sse_event(event_name: str, payload: dict) -> str:
    """将单条事件封装为 SSE 兼容字符串。"""

    return (
        f"event: {event_name}\n"
        f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
    )


async def _chat_stream_generator(
    message: str,
    chat_history: list[dict[str, str]] | None = None,
    debug: bool = False,
) -> AsyncGenerator[str, None]:
    """驱动 Agent，按 chunk 方式流式产出，最终发送 done/error 事件。"""

    try:
        yield _format_sse_event(
            "start",
            {
                "success": True,
                "message": "已启动智能对话，请稍候...",
            },
        )

        answer = await run_in_threadpool(
            run_single_turn,
            message,
            chat_history=chat_history or [],
            debug=debug,
        )

        if not isinstance(answer, str) or not answer.strip():
            yield _format_sse_event(
                "error",
                {
                    "success": False,
                    "error": "模型返回异常",
                    "message": "模型未返回有效内容，请稍后重试",
                },
            )
            return

        # 为了复用现有前端流式解析器，这里按小段切片输出。
        text = answer.strip()
        for idx in range(0, len(text), 20):
            chunk = text[idx : idx + 20]
            yield _format_sse_event(
                "chunk",
                {
                    "type": "chunk",
                    "content": chunk,
                },
            )

        yield _format_sse_event(
            "done",
            {
                "type": "done",
                "success": True,
                "answer": text,
            },
        )
    except AgentExecutionError as exc:
        # 业务类错误：对外只返回可展示文案，避免泄露内部细节。
        yield _format_sse_event(
            "error",
            {
                "success": False,
                "error": exc.error,
                "message": exc.public_message,
            },
        )
    except Exception:
        # 兜底异常：返回固定中文文案，避免系统细节透传给前端。
        yield _format_sse_event(
            "error",
            {
                "success": False,
                "error": "服务异常",
                "message": "服务处理出现异常，请稍后重试",
            },
        )


async def _single_answer_stream_generator(answer: str) -> AsyncGenerator[str, None]:
    """把已经确定的聊天回答包装成一次性 SSE 流。"""

    # 预约确认已经被确定性业务代码处理完成，这里只负责兼容 SSE 返回格式。
    # 这里不能再调用大模型，否则“确认”可能被模型二次解释，带来重复提交风险。
    normalized_answer = answer.strip()
    yield _format_sse_event(
        "start",
        {
            "success": True,
            "message": "已处理当前消息",
        },
    )
    yield _format_sse_event(
        "chunk",
        {
            "type": "chunk",
            "content": normalized_answer,
        },
    )
    yield _format_sse_event(
        "done",
        {
            "type": "done",
            "success": True,
            "answer": normalized_answer,
        },
    )


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(
    _request: Request,
    _exc: RequestValidationError,
) -> JSONResponse:
    """统一将验证错误转为中文提示，保持与现有前端错误格式一致。"""

    return _build_error_response(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        error="请求参数校验失败",
        message="请求参数校验失败，请检查必填字段",
    )


@app.get("/health")
async def health_check():
    """提供服务健康检查。"""

    return {"status": "ok"}


@app.post(
    "/chat",
    response_model=ChatResponse,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ChatErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ChatErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ChatErrorResponse},
    },
)
async def chat(
    request: Request,
    chat_request: ChatRequest,
) -> ChatResponse | JSONResponse | StreamingResponse:
    """支持 JSON 与 SSE 两种返回方式的聊天接口。"""

    try:
        accept_header = request.headers.get("accept", "").lower()
        wants_stream = "text/event-stream" in accept_header

        # 预约确认属于确定性写库动作，必须先于大模型处理。
        # 如果这里已经处理了用户消息，就直接把业务结果作为聊天回答返回，
        # 避免模型再次解释“确认”导致重复提交或误调用工具。
        confirmation_result = await run_in_threadpool(
            submit_confirmed_reservation_draft,
            chat_request.message,
        )
        if confirmation_result.get("handled") is True:
            # 业务失败也返回 ChatResponse(answer=...)，因为 HTTP 请求本身成功，
            # 只是聊天框需要展示“没有等待确认的草稿”等业务提示。
            answer = str(
                confirmation_result.get("message")
                or "当前预约确认请求已处理，请继续补充预约信息"
            ).strip()
            if wants_stream:
                return StreamingResponse(
                    _single_answer_stream_generator(answer),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "X-Accel-Buffering": "no",
                    },
                )
            return ChatResponse(answer=answer)

        # SSE 场景按 Accept 头切换，返回事件流，兼容前端 stream 模式。
        if wants_stream:
            event_generator = _chat_stream_generator(
                chat_request.message,
                chat_history=[
                    history_message.model_dump()
                    for history_message in chat_request.history
                ],
                # 临时学习开关：前端请求也打开 Agent 调试日志，便于观察工具调用数据流。
                # 后续不需要观察时，应改回 False，避免后端控制台输出过多细节。
                debug=True,
            )
            return StreamingResponse(
                event_generator,
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "X-Accel-Buffering": "no",
                },
            )

        # 默认 JSON 流程：执行一次性回复。
        answer = await run_in_threadpool(
            run_single_turn,
            chat_request.message,
            chat_history=[
                history_message.model_dump()
                for history_message in chat_request.history
            ],
            # 临时学习开关：普通 JSON /chat 也打印 Agent 数据流，
            # 这样从前端聊天框发送消息时能在后端控制台看到工具调用过程。
            debug=True,
        )
    except AgentExecutionError as exc:
        # Agent 执行失败，返回可读的中文提示。
        return _build_error_response(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error=exc.error,
            message=exc.public_message,
        )
    except Exception:
        # 兜底错误，避免泄露 stack 细节。
        return _build_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error="服务不可用",
            message="服务当前处理出现异常，请稍后重试",
        )

    return ChatResponse(answer=answer)


@app.get(
    "/faq/suggest",
    response_model=FaqSuggestResponse,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ChatErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ChatErrorResponse},
    },
)
async def faq_suggest(
    params: FaqSuggestParams = Depends(),
) -> FaqSuggestResponse:
    """基于 query 在本地 FAQ 库做推荐，返回前端可直接渲染的建议列表。"""

    # FAQ 结果按固定数量展示，前端不再暴露 limit 由用户传参。
    suggestions = recommend_faq(
        query=params.query,
        limit=DEFAULT_FAQ_SUGGEST_LIMIT,
        faq_items=FAQ_ITEMS,
    )
    return FaqSuggestResponse(
        success=True,
        suggestions=suggestions,
        count=len(suggestions),
        message=f"命中 {len(suggestions)} 条常见问题",
    )


@app.get(
    "/menu/list",
    response_model=None,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ChatErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ChatErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ChatErrorResponse},
    },
)
async def menu_list(
    limit: int = Query(
        default=50,
        ge=1,
        le=50,
        description="菜单列表最多返回数量，默认50，最大50",
    ),
) -> dict | JSONResponse:
    """给前端菜单列表区域使用的普通后端接口，不经过 Agent。"""

    try:
        # 菜单列表查询是同步 PyMySQL IO，放进线程池避免阻塞 FastAPI 事件循环。
        result = await run_in_threadpool(
            list_available_menu_items,
            limit=limit,
        )
    except Exception:
        # 未预期异常统一兜底，避免把堆栈或数据库细节暴露给前端。
        return _build_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error="服务不可用",
            message="服务当前处理出现异常，请稍后重试",
        )

    if result.get("success") is True:
        return result

    return _build_error_response(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        error="菜单列表获取失败",
        message=str(result.get("message") or "菜单列表暂时不可用，请稍后重试"),
    )


@app.get(
    "/reservation/pending",
    response_model=None,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ChatErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ChatErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ChatErrorResponse},
    },
)
async def pending_reservation_list(
    limit: int = Query(
        default=20,
        ge=1,
        le=20,
        description="预约申请最多返回数量，默认20，最大20",
    ),
    status_filter: Literal["pending", "approved", "rejected", "all"] = Query(
        default="pending",
        description="右侧预约列表审核状态筛选：pending待审核、approved已通过、rejected已拒绝、all全部",
    ),
) -> dict | JSONResponse:
    """给前端右侧预订信息区域使用的预约申请列表接口。"""

    try:
        # 预约申请查询是同步 PyMySQL IO，放入线程池避免阻塞 FastAPI 事件循环。
        # status_filter 由 FastAPI Literal 先校验，只允许固定状态进入 service 层。
        result = await run_in_threadpool(
            list_pending_reservation_requests,
            limit=limit,
            status_filter=status_filter,
        )
    except Exception:
        # 未预期异常统一兜底，不暴露数据库、SQL 或堆栈细节。
        return _build_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error="服务不可用",
            message="服务当前处理出现异常，请稍后重试",
        )

    if result.get("success") is True:
        return result

    return _build_error_response(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        error="预约申请查询失败",
        message=str(result.get("message") or "预约申请列表暂时不可用，请稍后重试"),
    )


def _build_reservation_review_response(result: dict) -> dict | JSONResponse:
    """把预约审核 service 结果转换为统一 HTTP 响应。"""

    if result.get("success") is True:
        return result

    error_code = str(result.get("error_code") or "RESERVATION_REVIEW_ERROR")
    message = str(result.get("message") or "预约审核失败，请稍后重试")
    status_code = (
        status.HTTP_503_SERVICE_UNAVAILABLE
        if error_code == "DATABASE_ERROR"
        else status.HTTP_400_BAD_REQUEST
    )
    return _build_error_response(
        status_code=status_code,
        error=error_code,
        message=message,
    )


@app.post(
    "/reservation/pending/{request_id}/approve",
    response_model=None,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ChatErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ChatErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ChatErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ChatErrorResponse},
    },
)
async def approve_pending_reservation_api(
    request_id: int,
    review_request: ReservationReviewRequest,
) -> dict | JSONResponse:
    """审核通过待审核预约申请，并生成正式预约记录。"""

    try:
        # 审核通过会写两个表，属于同步数据库 IO，必须放入线程池执行。
        result = await run_in_threadpool(
            approve_pending_reservation_request,
            request_id=request_id,
            review_comment=review_request.review_comment,
        )
    except Exception:
        return _build_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error="服务不可用",
            message="服务当前处理出现异常，请稍后重试",
        )
    return _build_reservation_review_response(result)


@app.post(
    "/reservation/pending/{request_id}/reject",
    response_model=None,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ChatErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ChatErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ChatErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ChatErrorResponse},
    },
)
async def reject_pending_reservation_api(
    request_id: int,
    review_request: ReservationReviewRequest,
) -> dict | JSONResponse:
    """审核拒绝待审核预约申请；拒绝不会生成正式预约。"""

    try:
        # 审核拒绝只更新 pending 表，但仍是同步数据库 IO，需要放入线程池。
        result = await run_in_threadpool(
            reject_pending_reservation_request,
            request_id=request_id,
            review_comment=review_request.review_comment,
        )
    except Exception:
        return _build_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error="服务不可用",
            message="服务当前处理出现异常，请稍后重试",
        )
    return _build_reservation_review_response(result)


@app.post(
    "/reservation/request",
    response_model=ReservationRequestResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ChatErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ChatErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ChatErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ChatErrorResponse},
    },
)
async def create_reservation_request_api(
    reservation_request: ReservationCreateInput,
) -> ReservationRequestResponse | JSONResponse:
    """提交待审核预约申请，不代表正式预约已确认。"""

    try:
        # 预约申请写库函数是同步 PyMySQL IO，必须放到线程池避免阻塞事件循环。
        result = await run_in_threadpool(
            create_reservation_request,
            reservation_request,
        )
    except Exception:
        # 未预期异常统一用固定中文兜底，不暴露数据库或堆栈细节。
        return _build_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            error="服务不可用",
            message="服务当前处理出现异常，请稍后重试",
        )

    if result.get("success") is True:
        return ReservationRequestResponse(
            request=result["request"],
            message=result["message"],
        )

    error_code = str(result.get("error_code") or "RESERVATION_REQUEST_ERROR")
    message = str(result.get("message") or "预约申请提交失败，请稍后重试")
    status_code = (
        status.HTTP_503_SERVICE_UNAVAILABLE
        if error_code == "DATABASE_ERROR"
        else status.HTTP_400_BAD_REQUEST
    )
    return _build_error_response(
        status_code=status_code,
        error=error_code,
        message=message,
    )
