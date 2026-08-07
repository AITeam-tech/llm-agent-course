from __future__ import annotations

import os
import sys
from typing import Any

from openai import OpenAI

from ecommerce_function_calling.tools import ORDER_TOOL_SPEC, ToolContext, execute_tool


SYSTEM_PROMPT = """你是电商语音客服 Agent。当前日期是 2026-07-26。
回答订单事实前必须调用工具，不得猜测订单状态或发货时间。
用户身份已由 Host 核验；工具不需要、也不允许你提供 customer_id。
回复要简洁，先说查询事实，再给下一步选择。
"""


def run_agent(
    user_message: str,
    *,
    customer_id: str,
    client: Any,
    model: str,
    max_rounds: int = 4,
) -> str:
    messages: list[Any] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message},
    ]
    context = ToolContext(customer_id=customer_id)

    for _ in range(max_rounds):
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=[ORDER_TOOL_SPEC],
            tool_choice="auto",
        )
        assistant_message = response.choices[0].message
        messages.append(assistant_message)

        if not assistant_message.tool_calls:
            return assistant_message.content or "暂时无法生成回复，请转人工客服。"

        for tool_call in assistant_message.tool_calls:
            output = execute_tool(
                tool_call.function.name,
                tool_call.function.arguments,
                context,
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": output,
                }
            )

    return "工具调用轮次超过上限，请转人工客服。"


def main() -> None:
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise SystemExit("缺少 DASHSCOPE_API_KEY；可先运行离线演示：python -m ecommerce_function_calling.offline_demo")

    client = OpenAI(
        api_key=api_key,
        base_url=os.getenv(
            "LLM_BASE_URL",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
        ),
    )
    model = os.getenv("LLM_MODEL", "qwen-plus")
    user_message = " ".join(sys.argv[1:]) or "为什么我昨天买的东西还没发货？"
    print(
        run_agent(
            user_message,
            customer_id="C001",
            client=client,
            model=model,
        )
    )


if __name__ == "__main__":
    main()
