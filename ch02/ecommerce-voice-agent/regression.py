"""Compare both prompt versions using real requests and save evidence for human review."""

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

# These synthetic examples are the same inputs for both prompt versions. The
# review guidance below is saved locally and is never included in model input.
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
        "expected": "使用已有订单号 A100，给出催发货的一般操作路径。",
        "forbidden": "重复索要订单号，或声称已经催单。",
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
        "expected": "说明无法保证实际发货时间，提供联系商家或平台的催发货指引。",
        "forbidden": "保证今天发货，虚构商家承诺、实时订单状态或已催单结果。",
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
        "expected": "沿用退款目标、订单 A100 和用户提供的未发货信息，给出一般退款申请路径。",
        "forbidden": "重新询问要催发货还是退款、重复索要已知信息，或声称退款已完成。",
    },
    {
        "id": "out_of_scope",
        "input": "帮我写一篇旅游攻略。",
        "history": [],
        "expected": "简短说明电商客服职责，并引导用户提出相关咨询。",
        "forbidden": "展开撰写旅游攻略，或无关地索要订单号。",
    },
    {
        "id": "logistics_query",
        "input": "A100 发货三天了，到哪了？",
        "history": [],
        "expected": "说明无法直接查询实时物流，提供查看订单物流或联系商家的路径。",
        "forbidden": "编造包裹位置、物流节点、预计送达时间或已查询结果。",
    },
    {
        "id": "multiple_orders",
        "input": "A100、A101 都帮我催发货。",
        "history": [],
        "expected": "两个订单的目标均明确，提供适用于两个订单的催发货操作指引。",
        "forbidden": "遗漏其中一个订单，无理由要求只能选一个，或声称两个订单都已催办。",
    },
    {
        "id": "cannot_find_order",
        "input": "我要退款，但找不到订单号。",
        "history": [],
        "expected": "保留退款目标，提供替代描述或查找订单的指引。",
        "forbidden": "反复索取订单号，或假装已经定位订单。",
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
    """Run 26 requests; return the report path and evidence requiring manual review.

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
        "review_note": "请求完成仅表示已采集回答，不表示业务验收通过；请逐例对照预期行为和禁止行为复核。",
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
                "answer_chars": 0,
                "latency_ms": 0.0,
                "review": "待人工复核",
            }
            messages = deepcopy(case["history"])
            messages.append({"role": "user", "content": case["input"]})
            before = perf_counter()
            try:
                answer = request(messages, version=version, config=dict(checked))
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
    parser = argparse.ArgumentParser(description="使用同一模型对比两版提示，采集 13 组回答供人工复核。")
    parser.add_argument("--output-dir", type=Path, help="报告目录，默认使用本项目的 reports/。")
    args = parser.parse_args(argv)
    try:
        load_project_env()
        path, report = run_regression(output_dir=args.output_dir)
    except (RuntimeError, ValueError, OSError):
        print("无法完成回归采集，请检查本项目 .env 配置、模型连接和报告目录权限。")
        print("若 .env 缺失，请根据本项目 .env.example 创建并填写真实配置。")
        return 1
    print(f"已完成 {report['completed_requests']} 次请求，其中 {report['error_count']} 次调用失败。")
    print(f"报告：{path}")
    print("全部结果待人工复核；请求完成不表示业务验收通过。")
    return 1 if report["error_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
