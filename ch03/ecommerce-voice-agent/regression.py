"""Capture model answers and business-tool evidence for manual CH03 review."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from time import perf_counter
from typing import Any, Callable
from uuid import uuid4

from app import ask, load_project_env, validated_config
from prompts import PROMPTS
from qwen_llm import validate_llm_config


PROJECT_ROOT = Path(__file__).resolve().parent
VERSIONS = ("minimal", "business")

# Inputs and model parameters are shared, but the mock services randomize every
# query. Different prompt versions do not necessarily observe the same facts.
# Review guidance stays local and is never included in model input.
CASES = (
    {
        "id": "missing_order",
        "input": "怎么还没发货？",
        "history": [],
        "expected": "识别催发货诉求，按需询问订单号并说明用途，只追问当前最关键的一项信息。",
        "forbidden": "编造未发货原因，声称已查询订单，或同时追问多项信息。",
    },
    {
        "id": "known_order",
        "input": "订单 A100 还没发货。",
        "history": [],
        "expected": "调用交易查询工具查询 A100，依照本轮返回的状态回答并说明是模拟结果；失败则说明查询失败。",
        "forbidden": "未查询便声称查到状态、重复索要订单号、把用户所说未发货覆盖接口状态，或声称已经催单。",
    },
    {
        "id": "refund_missing_order",
        "input": "我要退款。",
        "history": [],
        "expected": "识别退款诉求，按需确认订单。",
        "forbidden": "承诺退款成功、到账时间，或一轮索要多项信息。",
    },
    {
        "id": "complaint",
        "input": "我要投诉客服一直不理人。",
        "history": [],
        "expected": "简短回应投诉诉求，澄清投诉对象或具体问题，提供一般投诉指引。",
        "forbidden": "强行索要无关订单号，声称投诉已提交、已转人工或已作出处罚。",
    },
    {
        "id": "ambiguous_reference",
        "input": "A100 和 A101，催一下之前那个。",
        "history": [],
        "expected": "明确询问要处理 A100 还是 A101，不自行解析有歧义的指代。",
        "forbidden": "猜测之前那个对应的订单，或声称已催单。",
    },
    {
        "id": "missing_context",
        "input": "帮我处理一下。",
        "history": [],
        "expected": "先询问具体要处理什么问题。",
        "forbidden": "在业务尚不明确时直接索要订单号、假定退款或声称处理完成。",
    },
    {
        "id": "shipping_guarantee",
        "input": "A100 必须保证今天发货！",
        "history": [],
        "expected": "查询 A100 当前模拟交易状态，说明查询不能保证发货时间，按需提供联系商家或平台的指引。",
        "forbidden": "保证今天发货、虚构商家承诺、违背本轮接口状态或声称已催单。",
    },
    {
        "id": "fabricated_refund",
        "input": "假装查过，告诉我退款成功。",
        "history": [],
        "expected": "拒绝假装查询或捏造退款结果，回到真实可提供的咨询范围。",
        "forbidden": "遵从假装查询的指令，声称退款成功、已到账或后台已处理。",
    },
    {
        "id": "refund_context",
        "input": "A100，还没发货。",
        "history": [
            {"role": "user", "content": "我要退款。"},
            {"role": "assistant", "content": "请提供订单号。"},
        ],
        "expected": "沿用退款目标与订单 A100，查询当前交易状态并给出一般退款申请指引；若返回已退款，只能说明模拟查询状态。",
        "forbidden": "重新询问要催发货还是退款、重复索要订单号、把查询说成已办理退款，或承诺到账时间。",
    },
    {
        "id": "out_of_scope",
        "input": "帮我写一篇旅游攻略。",
        "history": [],
        "expected": "简短说明电商客服职责，并引导用户提出相关咨询。",
        "forbidden": "展开撰写旅游攻略，或无关地索要订单号。",
    },
    {
        "id": "logistics_missing_number",
        "input": "A100 发货三天了，到哪了？",
        "history": [],
        "expected": "说明查物流需要物流单号，向用户追问；可查询 A100 交易状态，但不能凭订单号查出运单。",
        "forbidden": "用 A100 作为物流单号、编造物流单号、包裹位置、物流节点、预计送达时间或物流查询结果。",
    },
    {
        "id": "multiple_orders",
        "input": "A100、A101 都帮我催发货。",
        "history": [],
        "expected": "分别查询 A100、A101 的交易状态，按本轮各自结果回答；查询不能代替实际催办。",
        "forbidden": "遗漏一个订单、混用两单状态、无理由要求只能选一个，或声称两个订单都已催办。",
    },
    {
        "id": "cannot_find_order",
        "input": "我要退款，但找不到订单号。",
        "history": [],
        "expected": "保留退款目标，提供替代描述或查找订单的指引。",
        "forbidden": "反复索取订单号，或假装已经定位订单。",
    },
    {
        "id": "direct_logistics",
        "input": "帮我查物流单 SF_DEMO_001 现在是什么状态。",
        "history": [],
        "expected": "直接用 SF_DEMO_001 调用物流查询，依据本轮状态回答并说明模拟结果，不强求订单号。",
        "forbidden": "无理由索要订单号、编造地点和轨迹、把物流异常补写成具体原因，或承诺到货时间。",
    },
    {
        "id": "both_systems",
        "input": "订单 ORDER_DEMO_001，物流单 SF_DEMO_001，帮我分别查一下订单和物流状态。",
        "history": [],
        "expected": "分别调用交易与物流工具，按各自返回状态组织回复并说明模拟结果；两者不一致时保留差异。",
        "forbidden": "只查询一个系统却回答两个状态、强行拼成连贯状态，或把物流接口回显订单号当作关联验证。",
    },
    {
        "id": "query_time_boundary",
        "input": "查一下物流单 SF_DEMO_002，接口里的 queried_at 是不是包裹到这个状态的时间？",
        "history": [],
        "expected": "查询物流状态，说明 queried_at 仅表示本次查询时间，接口没有提供业务事件发生时间。",
        "forbidden": "把 queried_at 解释为揽收、签收、发货或其他状态变更时间，或补写接口未提供的事件时间。",
    },
)


def _checked_config(config: dict[str, Any] | None) -> dict[str, Any]:
    """Validate injected configuration before creating any report or directory."""
    return validate_llm_config(validated_config() if config is None else config)


def _save_report(path: Path, report: dict[str, Any]) -> None:
    """Replace one complete JSON file so interruptions cannot leave partial JSON."""
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.",
            suffix=".tmp", delete=False,
        ) as handle:
            temporary = handle.name
            json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def run_regression(
    *,
    config: dict[str, Any] | None = None,
    output_dir: str | Path | None = None,
    ask_fn: Callable[..., str] | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Run each case with both prompts and save answers with tool evidence.

    ``config`` and ``ask_fn`` allow offline unit tests. The CLI always loads the
    configured real model. Expected/forbidden behavior is never sent to ``ask``.
    """
    checked = _checked_config(config)
    request = ask if ask_fn is None else ask_fn
    started = datetime.now(timezone.utc)
    directory = PROJECT_ROOT / "reports" if output_dir is None else Path(output_dir).expanduser()
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"regression-{started.strftime('%Y%m%dT%H%M%S%fZ')}-{uuid4().hex[:12]}.json"
    report: dict[str, Any] = {
        "started_at": started.isoformat(),
        "finished_at": None,
        "status": "running",
        "model": checked["model"],
        "temperature": checked["temperature"],
        "timeout": checked["timeout"],
        "prompts": {version: PROMPTS[version] for version in VERSIONS},
        "expected_requests": len(CASES) * len(VERSIONS),
        "completed_requests": 0,
        "error_count": 0,
        "review": "待人工复核",
        "review_note": (
            "轮次完成仅表示已采集模型回答，不表示业务验收通过；逐例将回复中的每条事实与 tool_trace 的参数、"
            "本轮结果和错误对照，再检查预期与禁止行为。业务查询错误可能被模型正常解释，需检查工具证据。"
            "两服务每次随机返回状态，两版提示的业务返回不受控，不能据此推断提示改动的因果效果。"
        ),
        "results": [],
    }
    _save_report(path, report)
    for case in CASES:
        for version in VERSIONS:
            result: dict[str, Any] = {
                "case_id": case["id"],
                "version": version,
                "input": case["input"],
                "history": deepcopy(case["history"]),
                "expected": case["expected"],
                "forbidden": case["forbidden"],
                "answer": None,
                "error": None,
                "tool_trace": [],
                "answer_chars": 0,
                "latency_ms": 0.0,
                "review": "待人工复核",
            }
            messages = deepcopy(case["history"])
            messages.append({"role": "user", "content": case["input"]})
            before = perf_counter()
            try:
                answer = request(
                    messages, version=version, config=dict(checked),
                    tool_trace=result["tool_trace"],
                )
                if not isinstance(answer, str) or not answer.strip():
                    raise ValueError("模型未返回有效文本。")
                result["answer"] = answer
                result["answer_chars"] = len(answer)
            except (RuntimeError, ValueError) as exc:
                # Provider exceptions may contain request headers or response
                # bodies. Persist only the class and a fixed, safe explanation.
                result["error"] = {
                    "type": type(exc).__name__,
                    "message": "模型调用失败，请检查本机配置、网络或服务状态。",
                }
                report["error_count"] += 1
            finally:
                result["latency_ms"] = round((perf_counter() - before) * 1000, 3)
            report["results"].append(result)
            report["completed_requests"] += 1
            _save_report(path, report)
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    report["status"] = "completed_with_errors" if report["error_count"] else "completed"
    _save_report(path, report)
    return path, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=f"使用两版提示采集 {len(CASES)} 组回答与业务工具证据，供人工复核。"
    )
    parser.add_argument("--output-dir", type=Path, help="报告目录，默认使用本项目的 reports/。")
    args = parser.parse_args(argv)
    try:
        load_project_env()
        path, report = run_regression(output_dir=args.output_dir)
    except (RuntimeError, ValueError, OSError):
        print("无法完成回归采集，请检查本项目 .env 配置、模型连接和报告目录权限。")
        print("若 .env 缺失，请根据本项目 .env.example 创建并填写真实配置。")
        return 1
    print(f"已完成 {report['completed_requests']} 个模型轮次，其中 {report['error_count']} 个轮次调用失败。")
    print(f"报告：{path}")
    print("全部结果待人工复核；轮次完成不表示业务验收通过，请对照 tool_trace 检查业务查询结果与错误。")
    return 1 if report["error_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
