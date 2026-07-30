"""把本地 MCP 时间工具适配为 LangChain Tool。

这一层的职责是连接两个世界：

LangChain Agent 看到的是 get_current_time_tool；
工具内部真实通过 MCP stdio Client 调用 mcp_servers.time_server。

重要说明：
    这不是“Agent 原生动态发现 MCP 工具”的最终形态。
    当前文件只是学习版桥接层：大模型仍通过 LangChain function calling 调用工具，
    被调用的 LangChain 工具内部再转发到 MCP Server。
"""

# 允许在类型注解里使用尚未完全求值的类型，减少运行时导入负担。
from __future__ import annotations

# asyncio 用来把 MCP SDK 的异步 Client 调用桥接到同步 LangChain Tool。
import asyncio
# sys.executable 用来确保 MCP Server 子进程使用当前虚拟环境里的 Python。
import sys
# Path 用来计算项目根目录，保证子进程能正确 import mcp_servers 包。
from pathlib import Path
# Any 用于接收 MCP SDK 返回对象中不同形态的结构化内容。
from typing import Any

# LangChain 的 @tool 装饰器会把普通 Python 函数包装成模型可调用工具。
from langchain_core.tools import tool
# ClientSession 是 MCP Client 会话；StdioServerParameters 描述如何启动 stdio Server。
from mcp import ClientSession, StdioServerParameters
# stdio_client 会根据 StdioServerParameters 启动 MCP Server 子进程，并建立读写流。
from mcp.client.stdio import stdio_client


# 当前文件在 agent/tools 下，parents[2] 正好回到项目根目录。
# 这个根目录会作为 MCP Server 子进程的 cwd，避免子进程找不到 mcp_servers 包。
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 这段描述会提供给大模型。
# 它的作用是引导模型：遇到相对时间，尤其预约时间，应该先调用当前时间工具。
GET_CURRENT_TIME_TOOL_DESCRIPTION = (
    "获取当前北京时间。用户提到今天、明天、后天、今晚、明晚、周几、几点等相对时间，"
    "尤其是预约到店时间时，应先调用此工具获得当前日期时间，再进行理解。"
)


def _extract_mcp_tool_result(result: Any) -> Any:
    """从 MCP SDK 的工具返回对象中提取真实业务结果。

    MCP call_tool 的返回对象外层包含协议字段；业务数据通常在 structured_content。
    这里做一层兼容，避免适配层依赖太多 SDK 内部细节。
    """

    # MCP 2.0 的工具返回对象通常会把结构化业务结果放在 structured_content。
    structured_content = getattr(result, "structured_content", None)
    if structured_content is not None:
        return structured_content

    # 如果没有 structured_content，就兼容读取 content 列表。
    # 有些工具可能以文本块形式返回结果。
    content = getattr(result, "content", None)
    if content:
        first_content = content[0]
        return getattr(first_content, "text", first_content)

    # 兜底返回原对象，方便上层抛出“结构异常”而不是吞掉问题。
    return result


async def _call_time_mcp_server_async() -> dict[str, Any]:
    """异步启动本地 MCP Server，并调用 get_current_time 工具。"""

    # stdio 模式下，Client 负责启动 Server 子进程；Server 不需要提前常驻运行。
    server_params = StdioServerParameters(
        # command 是要启动的可执行程序；这里使用当前虚拟环境的 Python。
        command=sys.executable,
        # args 表示执行 python -m mcp_servers.time_server。
        # 这会进入 mcp_servers/time_server.py 的 main()，启动 MCP Server。
        args=["-m", "mcp_servers.time_server"],
        # cwd 指向项目根目录，保证 Python 子进程能找到项目源码包。
        cwd=PROJECT_ROOT,
    )

    # stdio_client 会真正启动上面配置的 Server 子进程。
    # read_stream/write_stream 是 MCP Client 与 Server 通信的读写通道。
    async with stdio_client(server_params) as (read_stream, write_stream):
        # ClientSession 在读写通道之上封装 MCP 协议方法，比如 initialize/call_tool。
        async with ClientSession(read_stream, write_stream) as session:
            # MCP 会话必须先 initialize，让 Client 和 Server 交换能力信息。
            await session.initialize()
            # 这里才是真正的 MCP 工具调用：调用 Server 端注册的 get_current_time。
            result = await session.call_tool("get_current_time", {})

    # MCP 返回的是协议对象，不是直接的业务 dict，所以先拆出业务内容。
    extracted_result = _extract_mcp_tool_result(result)
    # 时间工具约定必须返回 dict；如果不是 dict，说明 Server 或协议结果不符合预期。
    if not isinstance(extracted_result, dict):
        raise RuntimeError("MCP 时间工具返回结构异常")
    return extracted_result


def call_time_mcp_server() -> dict[str, Any]:
    """同步包装 MCP 异步调用，供同步 LangChain Tool 使用。"""

    # 当前 Agent 的 run_single_turn 是同步函数，并且在 FastAPI 中被放入线程池执行；
    # 因此这里可以使用 asyncio.run() 来桥接异步 MCP Client。
    # 注意：如果未来把 Agent 改成真正 async，这里就应该改成 await，而不是 asyncio.run()。
    return asyncio.run(_call_time_mcp_server_async())


@tool(
    "get_current_time",
    description=GET_CURRENT_TIME_TOOL_DESCRIPTION,
)
def get_current_time_tool() -> dict[str, Any]:
    """通过 MCP Server 获取当前北京时间，并返回给 Agent。"""

    try:
        # LangChain Tool 被模型调用后，先进入这里。
        # 这里不直接算时间，而是转交 MCP Client 去调用 MCP Server。
        current_time = call_time_mcp_server()
    except Exception:
        # 不向模型或用户暴露 MCP 子进程、协议、路径等底层异常细节。
        return {
            "success": False,
            "error_code": "MCP_TIME_TOOL_ERROR",
            "message": "当前时间工具暂时不可用，请稍后重试",
        }

    # 返回给 Agent 的是稳定 JSON 结构，后续会被 run_single_turn 序列化成 ToolMessage。
    return {
        "success": True,
        "current_time": current_time,
        "message": f"当前北京时间为 {current_time.get('datetime', '未知时间')}",
    }
