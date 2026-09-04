from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, Optional


def estimate_tokens(value: Any) -> int:
    """确定性的教学估算，不是任何供应商的计费 Token 统计。"""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return max(1, math.ceil(len(text) / 2.5))


def _cost(usage: Dict[str, Any], pricing: Dict[str, Any]) -> Optional[float]:
    """按实测 usage 和用户提供单价计算，避免在课程中写死会变化的价格。"""
    input_price = pricing.get("input_per_million")
    output_price = pricing.get("output_per_million")
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    if not all(isinstance(value, (int, float)) for value in (input_price, output_price, prompt, completion)):
        return None
    return round(prompt * input_price / 1_000_000 + completion * output_price / 1_000_000, 8)


def write_report(
    path: Path,
    raw: Dict[str, Any],
    context: Dict[str, Any],
    pruned: Dict[str, Any],
    pruned_snapshot: Dict[str, Any],
    observed_usage: Optional[Dict[str, Dict[str, Any]]] = None,
    pricing: Optional[Dict[str, Any]] = None,
    acceptance: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    raw_tokens = estimate_tokens(raw)
    context_tokens = estimate_tokens(context)
    pruned_tokens = estimate_tokens(pruned)
    report: Dict[str, Any] = {
        "measurement": "deterministic teaching estimate: serialized characters / 2.5",
        "raw": {"estimated_input_tokens": raw_tokens},
        "context": {"estimated_input_tokens": context_tokens},
        "pruned": {"estimated_input_tokens": pruned_tokens},
        "raw_to_context_saved_tokens": raw_tokens - context_tokens,
        "raw_to_context_saved_percent": round((raw_tokens - context_tokens) * 100 / raw_tokens, 1),
        "context_to_pruned_saved_tokens": context_tokens - pruned_tokens,
        "context_to_pruned_saved_percent": round(
            (context_tokens - pruned_tokens) * 100 / context_tokens, 1
        ),
        "raw_messages": raw,
        "context_messages": context,
        "pruned_messages": pruned,
        "pruned_context": pruned,
        "pruned_snapshot": pruned_snapshot,
    }
    if observed_usage:
        report["observed_usage"] = observed_usage
        if pricing:
            report["observed_cost"] = {
                name: _cost(usage, pricing)
                for name, usage in observed_usage.items()
                if isinstance(usage, dict)
            }
            report["pricing"] = pricing
    if acceptance:
        report["acceptance"] = acceptance
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
