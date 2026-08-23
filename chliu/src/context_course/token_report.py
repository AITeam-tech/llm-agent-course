from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict


def estimate_tokens(value: Any) -> int:
    """确定性的教学估算，不是任何供应商的计费 Token 统计。"""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return max(1, math.ceil(len(text) / 2.5))


def write_report(path: Path, baseline: Dict[str, Any], pruned: Dict[str, Any]) -> Dict[str, Any]:
    baseline_tokens = estimate_tokens(baseline)
    pruned_tokens = estimate_tokens(pruned)
    report = {
        "measurement": "deterministic teaching estimate: serialized characters / 2.5",
        "baseline": {"estimated_input_tokens": baseline_tokens},
        "pruned": {"estimated_input_tokens": pruned_tokens},
        "saved_tokens": baseline_tokens - pruned_tokens,
        "saved_percent": round((baseline_tokens - pruned_tokens) * 100 / baseline_tokens, 1),
        "baseline_context": baseline,
        "pruned_context": pruned,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
