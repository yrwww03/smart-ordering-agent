"""本地时间 MCP Server。

这个文件负责把普通 Python 时间函数暴露成 MCP 工具。
第一版只提供 get_current_time，用于学习“工具发现 -> 工具调用 -> 结构化返回”的 MCP 数据流。
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer


BEIJING_TIMEZONE = "Asia/Shanghai"


def build_current_time_payload() -> dict[str, str | int]:
    """构造当前北京时间结果。

    这个函数是纯业务函数，不依赖 MCP。
    这样设计的好处是：自动化测试可以直接验证返回结构，不需要启动 MCP 子进程。
    """

    current_time = datetime.now(ZoneInfo(BEIJING_TIMEZONE))
    return {
        "timezone": BEIJING_TIMEZONE,
        "date": current_time.strftime("%Y-%m-%d"),
        "time": current_time.strftime("%H:%M:%S"),
        "datetime": current_time.strftime("%Y-%m-%d %H:%M:%S"),
        "weekday": current_time.strftime("%A"),
        "timestamp": int(current_time.timestamp()),
    }


time_mcp_server = MCPServer(
    "smart-ordering-time",
    instructions=(
        "提供当前北京时间工具，帮助上层应用理解今天、明天、今晚、明晚等相对时间表达。"
    ),
)


@time_mcp_server.tool(
    name="get_current_time",
    description="获取当前北京时间，固定时区为 Asia/Shanghai。第一版不需要输入参数。",
)
def get_current_time() -> dict[str, str | int]:
    """MCP 工具入口：返回当前北京时间。

    MCP Client 调用 get_current_time 时，最终执行的就是这个函数。
    """

    return build_current_time_payload()


def main() -> None:
    """以 stdio 方式启动 MCP Server。

    stdio 模式不会监听端口，而是通过 stdin/stdout 和 Client 交换 MCP 消息。
    """

    time_mcp_server.run("stdio")


if __name__ == "__main__":
    main()

