"""CH03 交易/物流查询与回复 CLI；不加载语音服务。"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from prompts import PROMPTS, build_messages
from qwen_llm import QwenChatClient, llm_config_from_env, validate_llm_config

BASE_DIR = Path(__file__).resolve().parent


def load_project_env():
    # 显式路径避免 python-dotenv 向上查找其他项目的配置。
    load_dotenv(BASE_DIR / ".env", override=False)


def validated_config():
    return validate_llm_config(llm_config_from_env())


def ask(history, version="business", *, config=None, tool_trace=None):
    """调用真实模型；DEMO_MODE 只作用于旧语音演示，不改变实验数据来源。"""
    build_messages(history, version)  # 请求前验证版本、角色和最后一轮。
    config = validated_config() if config is None else validate_llm_config(config)
    client = QwenChatClient(**config, system_prompt=PROMPTS[version], tool_trace=tool_trace)

    async def collect():
        parts = [part async for part in client.stream_reply(history)]
        return "".join(parts).strip()

    return asyncio.run(collect())


def compare(text, *, config=None, output_fn=None):
    config = validated_config() if config is None else validate_llm_config(config)
    history = [{"role": "user", "content": text}]
    answers, failed = {}, []
    for version in PROMPTS:
        try:
            answers[version] = ask(history, version, config=config)
        except (RuntimeError, ValueError) as exc:
            failed.append(version)
            if output_fn:
                output_fn(f"\n[{version}] 调用失败：{exc}")
            continue
        if output_fn:
            output_fn(f"\n[{version}]\n{answers[version]}")
    if failed:
        raise RuntimeError("提示对比未全部完成，失败版本：" + ", ".join(failed))
    return answers


def chat(version="business", *, config=None, input_fn=input, output_fn=print):
    config = validated_config() if config is None else validate_llm_config(config)
    history = []
    output_fn(f"提示版本：{version}；/clear 清空当前对话，/exit 退出。")
    while True:
        try:
            text = input_fn("用户：").strip()
        except (EOFError, KeyboardInterrupt):
            output_fn("对话结束。")
            return
        if text == "/exit":
            return
        if text == "/clear":
            history.clear()
            output_fn("当前对话已清空。")
            continue
        if not text:
            continue
        candidate = [*history, {"role": "user", "content": text}]
        try:
            answer = ask(candidate, version, config=config)
        except (RuntimeError, ValueError) as exc:
            output_fn(f"调用失败：{exc}；本轮未加入历史，可以重试。")
            continue
        # 仅保存收到完整有效回复的轮次；失败重试不会留下半轮历史。
        history = [*candidate, {"role": "assistant", "content": answer}]
        output_fn(f"助手：{answer}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="第 03 讲：查询交易与物流状态后生成回复")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("preview", "compare", "ask"):
        command = commands.add_parser(name)
        command.add_argument("--text", default="怎么还没发货？")
        if name in ("preview", "ask"):
            command.add_argument("--prompt", choices=PROMPTS, default="business")
    interactive = commands.add_parser("chat")
    interactive.add_argument("--prompt", choices=PROMPTS, default="business")
    args = parser.parse_args(argv)
    try:
        if args.command == "preview":
            # 不加载 .env、不校验凭据、不发送请求。
            print(json.dumps(build_messages([{"role": "user", "content": args.text}], args.prompt),
                             ensure_ascii=False, indent=2))
            return 0
        load_project_env()
        config = validated_config()
        if args.command == "compare":
            compare(args.text, config=config, output_fn=print)
        elif args.command == "ask":
            print(ask([{"role": "user", "content": args.text}], args.prompt, config=config))
        else:
            chat(args.prompt, config=config)
        return 0
    except (RuntimeError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("实验已中断。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
