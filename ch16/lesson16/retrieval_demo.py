"""回放一笔教学订单怎样找到发货规则，用标准库即可运行。"""

import argparse
import json
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional


RULE_FILE = Path(__file__).with_name("shipping_rules.md")
RULE_METADATA = {
    "现货发货时效": ("stock", "in_stock"),
    "预售公示日期": ("presale_notice", "presale"),
    "预售尾款时效": ("presale_balance", "presale"),
    "标准定制发货时效": ("custom", "custom"),
}
PRODUCT_NAMES = {"in_stock": "现货", "presale": "预售", "custom": "标准定制"}
KEYWORDS = ("发货", "现货", "预售", "尾款", "公示", "定制", "设计稿")

# 两组固定的语义召回结果代表检索服务的教学回放数据。
SEMANTIC_REPLAY = {
    "发货": ("stock", "presale_notice", "presale_balance", "custom"),
    "寄出": ("presale_notice", "presale_balance", "stock", "custom"),
}


@dataclass(frozen=True)
class Rule:
    rule_id: str
    product_type: str
    title: str
    text: str

    @property
    def source(self) -> str:
        return f"shipping_rules.md § {self.title}"


@dataclass(frozen=True)
class Order:
    order_no: str
    product_type: str
    status: str = "待发货"
    # “无公示”必须由业务查询确认，不能用空日期推断。
    notice: str = "unknown"
    published_date: Optional[date] = None
    paid_at: Optional[datetime] = None
    design_confirmed_on: Optional[date] = None


def load_rules(path: Path = RULE_FILE) -> list[Rule]:
    # 教学文件约定每个二级标题下是一条完整规则。
    pattern = r"^## ([^\n]+)\n(.*?)(?=^## |\Z)"
    rules = []
    for title, body in re.findall(pattern, path.read_text(encoding="utf-8"), re.M | re.S):
        rule_id, product_type = RULE_METADATA[title]
        rules.append(Rule(rule_id, product_type, title, body.strip()))
    return rules


def retrieve(query: str, rules: list[Rule]) -> tuple[list[str], list[str], list[str]]:
    terms = [term for term in KEYWORDS if term in query]
    matches = [(rule.rule_id, sum(term in rule.title + rule.text for term in terms)) for rule in rules]
    keyword = [rule_id for rule_id, score in sorted(matches, key=lambda pair: -pair[1]) if score]
    semantic_record = next((ids for phrase, ids in SEMANTIC_REPLAY.items() if phrase in query), ())
    available = {rule.rule_id for rule in rules}
    semantic = [rule_id for rule_id in semantic_record if rule_id in available]

    scores: dict[str, float] = {}
    for ranking in (keyword, semantic):
        for position, rule_id in enumerate(ranking, start=1):
            scores[rule_id] = scores.get(rule_id, 0) + 1 / (60 + position)
    return keyword, semantic, sorted(scores, key=scores.__getitem__, reverse=True)


def pick_rule(order: Order) -> Optional[str]:
    if order.product_type == "presale":
        return {"published": "presale_notice", "absent": "presale_balance"}.get(order.notice)
    return {"in_stock": "stock", "custom": "custom"}.get(order.product_type)


def explain(question: str, order: Order, rules: list[Rule]) -> dict:
    # 此入口处理已识别为发货咨询的当前订单，沿用上游确认好的商品类型。
    product_name = PRODUCT_NAMES.get(order.product_type, "类型待核实的")
    query = question
    if question.strip("？?。 ") in ("那这单呢", "那这笔呢"):
        query = f"这笔{product_name}订单的发货时间"
    keyword, semantic, candidates = retrieve(query, rules)
    by_id = {rule.rule_id: rule for rule in rules}
    target = pick_rule(order)
    exclusions = {}
    evidence = None
    for rule_id in candidates:
        rule = by_id[rule_id]
        if rule.product_type != order.product_type:
            exclusions[rule_id] = "商品类型不符"
        elif rule_id != target:
            exclusions[rule_id] = "条款适用条件未满足"
        else:
            evidence = rule

    result = {
        "order_no": order.order_no,
        "status": order.status,
        "query": query,
        "keyword_hits": keyword,
        "semantic_hits": semantic,
        "candidates": candidates,
        "excluded": exclusions,
        "evidence": {"source": evidence.source, "text": evidence.text} if evidence else None,
        "deadline": None,
        "missing": None,
        "reply": f"这单目前{order.status}。",
    }

    if order.status != "待发货":
        result["evidence"] = None
        return result
    if order.product_type == "presale" and order.notice == "unknown":
        result["missing"] = "详情页是否单独公示发货日期"
        result["reply"] += "还得核实详情页有没有单独写发货日期，现在给不了具体日期。"
    elif evidence is None:
        result["missing"] = "适用的发货规则"
        result["reply"] += "暂时没找到适用的发货规则，还不能确认发货时间。"
    elif target == "presale_notice" and order.published_date:
        result["deadline"] = order.published_date.isoformat()
        result["reply"] += f"按商品页公示，这单的发货日期是{order.published_date:%m月%d日}发货。"
    elif target in ("stock", "presale_balance") and order.paid_at:
        amount, unit = re.search(r"(\d+) (天|小时)", evidence.text).groups()
        duration = timedelta(days=int(amount)) if unit == "天" else timedelta(hours=int(amount))
        deadline = order.paid_at + duration
        result["deadline"] = deadline.isoformat()
        payment = "尾款" if target == "presale_balance" else "订单款"
        result["reply"] += (
            f"按规则，从您付完{payment}算，{amount}{unit}内发货。按这笔订单的付款记录，"
            f"时限到{deadline.month}月{deadline.day}日{deadline:%H:%M}。"
        )
    elif target == "custom" and order.design_confirmed_on:
        workdays = re.search(r"\d+ 个工作日", evidence.text).group()
        result["reply"] += f"按规则，设计稿确认后 {workdays}内发货。"
    else:
        result["missing"] = {
            "stock": "付款时间",
            "presale_notice": "公示日期",
            "presale_balance": "尾款支付时间",
            "custom": "设计稿确认时间",
        }[target]
        result["reply"] += f"还缺{result['missing']}，现在给不了具体日期。"
    return result


def replay(case: str) -> dict:
    base = Order(
        "00180624",
        "presale",
        notice="absent",
        paid_at=datetime.fromisoformat("2026-12-21T10:00:00+08:00"),
    )
    orders = {
        "published": replace(base, notice="published", published_date=date(2026, 12, 30)),
        "balance": base,
        "filter": base,
        "unknown": replace(base, notice="unknown"),
        "no_payment": replace(base, paid_at=None),
        "no_rule": base,
        "custom": replace(base, product_type="custom", design_confirmed_on=date(2026, 12, 21)),
    }
    rules = [] if case == "no_rule" else load_rules()
    question = {
        "filter": "我买的苹果什么时候发货？",
        "balance": "还要等多久才寄出？",
    }.get(case, "那这单呢？")
    return explain(question, orders[case], rules)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("published", "balance", "filter", "unknown", "no_payment", "no_rule", "custom"))
    args = parser.parse_args()
    cases = (args.case,) if args.case else ("published", "balance", "filter", "unknown", "no_payment", "no_rule", "custom")
    for case in cases:
        print(json.dumps({"case": case, **replay(case)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
