from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from dotenv import load_dotenv
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI

from agent.tools.langchain_menu_tools import search_menu_tool
from agent.tools.langchain_reservation_draft_tools import update_reservation_draft_tool
from agent.tools.langchain_time_mcp_tools import get_current_time_tool
from api.services.reservation_draft_store import build_reservation_draft_context


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SYSTEM_PROMPT_FILE = PROJECT_ROOT / "agent" / "prompt" / "system_prompt.txt"


def _parse_chinese_simple(raw: str) -> int:
    """Parse simple Chinese numerals (1-20) used in menu quantity intents."""

    single = {
        "一": 1,
        "二": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
        "十": 10,
        "两": 2,
        "俩": 2,
    }

    if raw in single:
        return single[raw]
    if raw == "十一":
        return 11
    if len(raw) == 2 and raw[0] in single and raw[1] == "十":
        return single[raw[0]] * 10
    if len(raw) == 2 and raw[0] == "十" and raw[1] in single:
        return 10 + single[raw[1]]
    if len(raw) == 3 and raw[1] == "十":
        return single[raw[0]] * 10 + single[raw[2]]
    return -1


def _infer_limit_from_user_input(user_input: str) -> int | None:
    """Infer explicit requested count from user input."""

    compact_input = re.sub(r"\s+", "", user_input)
    if not compact_input:
        return None

    arabic_match = re.search(r"(\d+)(?=道|份|个|道菜)", compact_input)
    if arabic_match is not None:
        value = int(arabic_match.group(1))
        return value if value >= 1 else None

    chinese_match = re.search(
        r"([一二三四五六七八九十两俩]{1,3})(?=道|份|个|道菜)",
        compact_input,
    )
    if chinese_match is not None:
        number = _parse_chinese_simple(chinese_match.group(1))
        if number >= 1:
            return number

    return None


class AgentExecutionError(RuntimeError):
    """Error container for agent runtime errors."""

    def __init__(self, error: str, public_message: str) -> None:
        self.error = error
        self.public_message = public_message
        super().__init__(f"{error}：{public_message}")


@dataclass(frozen=True)
class DeepSeekConfig:
    """Configuration of DeepSeek-compatible provider."""

    # repr=False avoids leaking API key in logs
    api_key: str = field(repr=False)
    base_url: str
    model: str
    temperature: float = 0.0

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "DeepSeekConfig":
        """Load DeepSeek config from environment."""

        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)

        required_keys = (
            "DEEPSEEK_API_KEY",
            "DEEPSEEK_BASE_URL",
            "DEEPSEEK_MODEL",
        )
        missing_keys = [key for key in required_keys if not os.getenv(key)]
        if missing_keys:
            missing_text = ", ".join(missing_keys)
            raise RuntimeError(f"Missing DeepSeek config: {missing_text}")

        temperature_text = os.getenv("DEEPSEEK_TEMPERATURE", "0")
        try:
            temperature = float(temperature_text)
        except ValueError as exc:
            raise RuntimeError("DEEPSEEK_TEMPERATURE 必须是数字") from exc

        return cls(
            api_key=os.environ["DEEPSEEK_API_KEY"],
            base_url=os.environ["DEEPSEEK_BASE_URL"],
            model=os.environ["DEEPSEEK_MODEL"],
            temperature=temperature,
        )


def load_system_prompt(prompt_file: Path | None = None) -> str:
    """Read system prompt text."""

    target_file = prompt_file or DEFAULT_SYSTEM_PROMPT_FILE
    prompt = target_file.read_text(encoding="utf-8").strip()
    if not prompt:
        raise RuntimeError("系统提示词不能为空")
    return prompt


def create_deepseek_model(config: DeepSeekConfig | None = None) -> BaseChatModel:
    """Build ChatOpenAI-compatible DeepSeek model."""

    model_config = config or DeepSeekConfig.from_env()
    return ChatOpenAI(
        api_key=model_config.api_key,
        base_url=model_config.base_url,
        model=model_config.model,
        temperature=model_config.temperature,
    )


def run_single_turn(
    user_input: str,
    model: BaseChatModel | None = None,
    debug: bool = False,
    max_tool_rounds: int = 3,
    chat_history: list[dict[str, str]] | None = None,
) -> str:
    """Run one assistant interaction to final text answer."""

    normalized_input = user_input.strip()
    if not normalized_input:
        raise ValueError("用户输入不能为空")
    if debug:
        print("\n[用户输入]")
        print(normalized_input)

    if model is not None:
        source_model = model
    else:
        try:
            source_model = create_deepseek_model()   
        except Exception as exc:
            raise AgentExecutionError(
                error="模型配置异常",
                public_message="智能助手模型配置不可用，请联系服务维护人员",
            ) from exc

    try:
        system_prompt = load_system_prompt()
    except Exception as exc:
            raise AgentExecutionError(
                error="系统提示词异常",
                public_message="系统提示词加载失败，请联系服务维护人员",
            ) from exc

    # 绑定工具后，LangChain 会把工具名称、描述和 Pydantic JSON Schema 传给模型。
    # 当前暴露菜单查询、预约草稿更新和当前时间查询；不会暴露任何直接写库的预约提交工具。
    available_tools = [
        search_menu_tool,
        update_reservation_draft_tool,
        get_current_time_tool,
    ]
    tools_by_name = {tool.name: tool for tool in available_tools}
    bound_model = source_model.bind_tools(available_tools)
    system_prompt_with_context = (
        f"{system_prompt}\n\n"
        f"{build_reservation_draft_context()}"
    )
    messages = [SystemMessage(content=system_prompt_with_context)]

    # 前端传来的最近历史用于恢复多轮上下文；未知 role 在 agent 层忽略，
    # API 层已经负责严格校验，CLI 或测试直接调用时不因一条坏历史中断。
    for history_item in chat_history or []:
        role = str(history_item.get("role") or "").strip()
        content = str(history_item.get("content") or "").strip()
        if not content:
            continue
        if role == "user":
            messages.append(HumanMessage(content=content))
        elif role == "assistant":
            messages.append(AIMessage(content=content))

    # 当前用户消息始终放在最后，避免模型把历史消息当作最新需求处理。
    messages.append(HumanMessage(content=normalized_input))
    tool_rounds = 0

    while True:
        # stop tool loops after the limit, then force model summary by tool results
        if tool_rounds >= max_tool_rounds:
            summary_messages = list(messages)
            summary_messages[0] = SystemMessage(
                content=(
                    f"{messages[0].content}\n\n"
                    "# 工具调用轮次上限说明\n"
                    "工具调用已达到上限，不得继续请求工具。\n"
                    "请只基于当前已返回的工具结果给用户一个自然语言总结。\n"
                    "如已有结果，不再重复请求工具。\n"
                    "不得捏造未由工具返回的信息。"
                )
            )
            try:
                response = source_model.invoke(summary_messages)
            except Exception as exc:
                raise AgentExecutionError(
                    error="强制总结异常",
                    public_message=(
                        "已完成工具查询，但模型生成最终总结失败，请稍后重试"
                    ),
                ) from exc

            final_content = response.content
            if not isinstance(final_content, str) or not final_content.strip():
                raise AgentExecutionError(
                    error="强制总结异常",
                    public_message="模型没有返回有效总结，请重新提问",
                )
            final_answer = final_content.strip()
            if debug:
                print("\n[最终回答]")
                print(final_answer)
            return final_answer

        try:
            response = bound_model.invoke(list(messages))
        except Exception as exc:
            raise AgentExecutionError(
                error="模型调用异常",
                public_message="智能助手模型调用失败，请稍后重试",
            ) from exc
        messages.append(response)

        if not response.tool_calls:
            final_content = response.content
            if not isinstance(final_content, str) or not final_content.strip():
                raise AgentExecutionError(
                    error="模型回答异常",
                    public_message="模型没有返回有效回答，请重新提问",
                )
            final_answer = final_content.strip()
            if debug:
                print("\n[最终回答]")
                print(final_answer)
            return final_answer

        tool_rounds += 1
        for tool_call in response.tool_calls:
            tool_name = tool_call["name"]
            tool = tools_by_name.get(tool_name)
            normalized_tool_args = dict(tool_call["args"])

            if tool_name == "search_menu":
                inferred_limit = _infer_limit_from_user_input(normalized_input)
                normalized_tool_args["limit"] = inferred_limit if inferred_limit else 1

            if tool is None:
                raise AgentExecutionError(
                    error="工具注册异常",
                    public_message=f"模型请求了未注册工具 {tool_name}，请联系服务维护人员",
                )

            if debug:
                print("\n[模型工具调用]")
                print(tool_name)
                print(
                    "args:"
                    + json.dumps(
                        normalized_tool_args,
                        ensure_ascii=False,
                        default=str,
                    )
                )

            try:
                tool_result = tool.invoke(normalized_tool_args)
            except Exception as exc:
                raise AgentExecutionError(
                    error="工具执行异常",
                    public_message="工具执行失败，请稍后重试",
                ) from exc

            serialized_result = json.dumps(tool_result, ensure_ascii=False, default=str)
            if debug:
                print("\n[工具返回]")
                print(serialized_result)

            messages.append(
                ToolMessage(
                    content=serialized_result,
                    tool_call_id=tool_call["id"],
                )
            )


def _configure_console_output(stream: TextIO | None = None) -> None:
    """Set error-replacement mode for terminal output."""

    target_stream = stream or sys.stdout
    reconfigure = getattr(target_stream, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(errors="replace")


def main() -> None:
    """Read one user input from CLI and run agent."""

    _configure_console_output()
    user_input = input("请输入问题：")
    try:
        run_single_turn(user_input, debug=True)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"\n执行失败：{exc}")
        raise SystemExit(1) from exc
  

if __name__ == "__main__":
    main()
