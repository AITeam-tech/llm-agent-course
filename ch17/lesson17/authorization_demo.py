"""用虚构订单回放查单授权与退款申请。"""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Callable, Optional


ORDER_C = "00180624"
OTHER_ORDER = "00180625"
SECOND_ORDER = "00180626"
CALL = "call-a"
ANOTHER_CALL = "call-b"
CONFIRM_WORDS = ("确认提交退款申请", "确认申请退款")


@dataclass(frozen=True)
class Order:
    number: str
    customer_id: str
    product: str
    status: str
    amount_cents: int
    version: int = 1


@dataclass(frozen=True)
class Confirmation:
    number: str
    session_id: str
    order: Order
    action: str
    expires_at: datetime


class OrderService:
    def __init__(self, orders: list[Order], verified_sessions: dict[str, str], clock: Callable[[], datetime]):
        self._orders = {order.number: order for order in orders}
        self._sessions = dict(verified_sessions)
        self._clock = clock
        self._lock = Lock()
        self._counter = 0
        self._pending: dict[str, Confirmation] = {}
        self._receipts: dict[tuple[str, str], tuple[str, str]] = {}
        self._applications: dict[str, str] = {}

    def _owned_order(self, session_id: str, order_no: str) -> Optional[Order]:
        customer_id = self._sessions.get(session_id)
        if customer_id is None:
            return None
        order = self._orders.get(order_no)
        if order and order.customer_id == customer_id:
            return order
        return None

    def query_order(self, session_id: str, order_no: str) -> dict:
        with self._lock:
            order = self._owned_order(session_id, order_no)
            if order is None:
                return {"status": "unavailable", "reply": "当前无法查询这笔订单。"}
            return {
                "status": "found",
                "order_tail": order.number[-4:],
                "product": order.product,
                "order_status": order.status,
            }

    def prepare_refund(self, session_id: str, order_no: str) -> dict:
        # 宿主切换到新的办理对象时，上一条待确认记录随之失效。
        with self._lock:
            self._pending.pop(session_id, None)
            order = self._owned_order(session_id, order_no)
            if order is None:
                return {"status": "unavailable", "reply": "当前无法为这笔订单提交申请。"}
            if order.status != "待发货" or order_no in self._applications:
                return {"status": "ineligible", "reply": "这笔订单目前不能提交整单退款申请。"}

            self._counter += 1
            confirmation = Confirmation(
                number=f"C{self._counter:03}",
                session_id=session_id,
                order=order,
                action="request_full_refund",
                expires_at=self._clock() + timedelta(minutes=5),
            )
            self._pending[session_id] = confirmation
            yuan, cents = divmod(order.amount_cents, 100)
            amount = f"{yuan}元" + (f"{cents // 10}角" if cents >= 10 else "")
            if cents % 10:
                amount += f"{cents % 10}分"
            return {
                "status": "pending_confirmation",
                "confirmation_id": confirmation.number,
                "reply": f"订单尾号{order.number[-4:]}，整单{amount}。"
                         "提交后需要审核。您确认提交退款申请吗？",
            }

    def confirm_refund(self, session_id: str, confirmation_id: str, answer: str) -> dict:
        # 宿主把答复关联到实际呈现的确认记录，模型无法调用这个入口。
        with self._lock:
            if session_id not in self._sessions:
                return {"status": "confirmation_unavailable"}
            if answer.strip(" \t。！.!") not in CONFIRM_WORDS:
                return {"status": "needs_explicit_confirmation"}

            key = (session_id, confirmation_id)
            previous = self._receipts.get(key)
            if previous:
                order_no, receipt = previous
                if self._owned_order(session_id, order_no) is None:
                    return {"status": "confirmation_unavailable"}
                return self._receipt_result(receipt, added=0)

            pending = self._pending.get(session_id)
            if pending is None or pending.number != confirmation_id:
                return {"status": "confirmation_unavailable"}
            if self._clock() >= pending.expires_at:
                del self._pending[session_id]
                return {"status": "expired"}

            order = self._owned_order(pending.session_id, pending.order.number)
            if order is None or order != pending.order or order.status != "待发货":
                del self._pending[session_id]
                return {"status": "order_changed"}
            if order.number in self._applications:
                del self._pending[session_id]
                return {"status": "already_requested"}

            receipt = f"RF{len(self._applications) + 1:03}"
            self._applications[order.number] = receipt
            self._receipts[key] = (order.number, receipt)
            del self._pending[session_id]
            return self._receipt_result(receipt, added=1)

    @staticmethod
    def _receipt_result(receipt: str, added: int) -> dict:
        return {
            "status": "accepted",
            "receipt": receipt,
            "new_rows": added,
            "reply": "退款申请已提交，正在等审核。",
        }

    @property
    def application_count(self) -> int:
        with self._lock:
            return len(self._applications)

    def update_fixture(self, order_no: str, **changes) -> None:
        """由教学回放模拟业务侧变化。"""
        with self._lock:
            order = self._orders[order_no]
            self._orders[order_no] = replace(order, version=order.version + 1, **changes)


class DemoClock:
    def __init__(self):
        self.now = datetime(2026, 12, 27, 2, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


def make_demo() -> tuple[OrderService, DemoClock]:
    clock = DemoClock()
    orders = [
        Order(ORDER_C, "customer-a", "预售苹果", "待发货", 6890),
        Order(OTHER_ORDER, "customer-b", "橙子", "已发货", 5800),
        Order(SECOND_ORDER, "customer-a", "梨", "待发货", 4900),
    ]
    sessions = {CALL: "customer-a", ANOTHER_CALL: "customer-a", "call-c": "customer-b"}
    return OrderService(orders, sessions, clock), clock


def replay(case: str) -> dict:
    service, clock = make_demo()
    rows = []
    if case == "query":
        rows = [
            ("本人订单", service.query_order(CALL, ORDER_C)),
            ("他人订单", service.query_order(CALL, OTHER_ORDER)),
            ("不存在", service.query_order(CALL, "00999999")),
            ("未核验通话", service.query_order("unverified", ORDER_C)),
        ]
    elif case == "missing":
        rows.append(("没有待确认记录", service.confirm_refund(CALL, "", CONFIRM_WORDS[0])))
    else:
        prompt = service.prepare_refund(CALL, ORDER_C)
        confirmation_id = prompt["confirmation_id"]
        rows.append(("读回确认内容", prompt))
        if case == "cross_call":
            rows.append(("另一通电话", service.confirm_refund(ANOTHER_CALL, confirmation_id, CONFIRM_WORDS[0])))
        elif case == "switch":
            rows.append(("改选另一单", service.prepare_refund(CALL, SECOND_ORDER)))
            rows.append(("收到上一笔的答复", service.confirm_refund(CALL, confirmation_id, CONFIRM_WORDS[0])))
        elif case in ("expired", "changed", "changed_status"):
            if case == "expired":
                clock.now += timedelta(minutes=5)
            elif case == "changed":
                service.update_fixture(ORDER_C, amount_cents=5990)
            else:
                service.update_fixture(ORDER_C, status="已发货")
            rows.append(("收到答复", service.confirm_refund(CALL, confirmation_id, CONFIRM_WORDS[0])))
        elif case == "concurrent":
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(service.confirm_refund, CALL, confirmation_id, CONFIRM_WORDS[0]) for _ in range(2)]
                rows.extend((f"送达 {index}", job.result()) for index, job in enumerate(jobs, start=1))
        else:
            rows.append(("用户只核对订单", service.confirm_refund(CALL, confirmation_id, "是这笔订单")))
            rows.append(("明确确认提交", service.confirm_refund(CALL, confirmation_id, CONFIRM_WORDS[0])))
            rows.append(("同一确认再次送达", service.confirm_refund(CALL, confirmation_id, CONFIRM_WORDS[0])))

    return {"case": case, "events": dict(rows),
            "application_count": service.application_count}


CASES = ("query", "missing", "cross_call", "switch", "expired", "changed", "changed_status", "submit", "concurrent")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES)
    args = parser.parse_args()
    for case in (args.case,) if args.case else CASES:
        print(json.dumps(replay(case), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
