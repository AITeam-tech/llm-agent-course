"""第 11 讲：一通电话、一个模拟服务，按顺序回放事件。不联网、不播放声音。"""

import argparse
from dataclasses import dataclass

ORDER_C = "00180624"  # 第 09 讲苹果订单的 order_no，保留前导零
CASES = {
    "normal": "正常受理", "query_timeout": "重新查单超时",
    "change": "改口换单", "cancel": "取消催单", "shipped": "确认期间已发货",
    "duplicate": "同一请求送达两次", "lost": "回执丢失后核对", "repeat": "打断后重播",
}


def transition(step, answer):
    if step not in ("待核单", "待确认"):
        return step, "忽略"
    if answer == "取消":
        return "已取消", "清除待办"
    if answer == "改口":
        return "待选单", "清除待办"
    if answer == "对":
        if step == "待核单":
            return "查单中", "查单"
        return "提交中", "提交"
    return step, "忽略"


@dataclass(frozen=True)
class Receipt:
    order_no: str
    operation_id: str
    receipt_id: str


class Ineligible(Exception):
    """服务明确拒绝本次申请，携带写入时的订单状态。"""


class MockService:
    def __init__(self):
        self.orders = {ORDER_C: "待发货"}
        self.applications = {}  # 操作编号 → 受理回执，兼作本实验的申请表
        self.writes = 0        # 提交工具的调用次数，包含拒绝和重复送达
        self.query_timeout = False
        self.lose_receipt = False

    def query_order_status(self, order_no):
        if self.query_timeout:
            raise TimeoutError
        return dict(order_no=order_no, status_name=self.orders.get(order_no),
                    source="query_order_status", queried_at="2026-11-11T10:00:00+08:00", mock=True)

    def submit_reminder(self, order_no, operation_id):
        self.writes += 1
        previous = self.applications.get(operation_id)
        if previous:
            if previous.order_no != order_no:
                raise ValueError("同一操作编号不能用于另一笔订单")
            return previous

        status = self.orders.get(order_no)
        if status != "待发货":
            raise Ineligible(status)
        receipt = Receipt(order_no, operation_id, f"R{len(self.applications) + 1:03d}")
        self.applications[operation_id] = receipt
        if self.lose_receipt:  # 故意在写入后、返回前制造超时
            self.lose_receipt = False
            raise TimeoutError
        return receipt

    def lookup_reminder(self, operation_id):
        return self.applications.get(operation_id)


class Workflow:
    """第 21 轮开始。身份和订单归属已在上游核验，历史查询不参与本次资格判断。"""

    def __init__(self, service):
        self.service = service
        self.turn_id = self.question_turn = 21
        self.generation_id = 2  # 接第 10 讲的两次播报
        self.step = "待核单"
        self.order_no = self.confirmed_turn = None
        self.pending_action = self.pending_action_resource_id = None
        self.operation_id = self.receipt_id = None
        self.log = []
        self.record("用户说「那帮我催一下吧」", "您说的是昨天买苹果的那一单吗？")

    def record(self, event, reply=""):
        if reply:
            self.generation_id += 1
            self.last_reply = reply
        # rows 供实验者核对后台，应用只能根据收到的回执组织答复。
        self.log.append(dict(
            turn_id=self.turn_id, event=event, step=self.step, reply=reply,
            writes=self.service.writes, rows=len(self.service.applications),
            operation_id=self.operation_id, receipt_id=self.receipt_id,
            generation_id=self.generation_id, order_no=self.order_no,
            confirmed_turn=self.confirmed_turn, pending_action=self.pending_action,
            pending_action_resource_id=self.pending_action_resource_id,
        ))

    def answer(self, turn_id, question_turn, answer):
        """模拟上游给出的回答及其归属。此处每轮只问一个问题。"""
        if (self.question_turn is None or question_turn != self.question_turn
                or turn_id <= self.turn_id):
            self.record(f"忽略对第 {question_turn} 轮问题的迟到或重复回答")
            return
        self.turn_id = turn_id
        self.step, action = transition(self.step, answer)
        if action == "忽略":
            self.record("没有收到明确答复，保持等待")
            return
        self.question_turn = None  # 消费掉这次提问
        if action == "清除待办":
            self.pending_action = self.pending_action_resource_id = None
            if answer == "改口":
                self.order_no = None
                self.record("用户说「等等，我说的是另一单」", "请告诉我另一笔订单的订单号。")
            else:
                self.record("用户说「算了，先别催」", "好的，这次不提交。")
        elif action == "查单":
            self.order_no = ORDER_C
            self.record("用户说「对」，确定是苹果订单")
            self.query()
        elif action == "提交":
            self.submit()

    def query(self):
        if self.step != "查单中" or self.order_no != ORDER_C:
            return
        try:
            result = self.service.query_order_status(self.order_no)
        except TimeoutError:
            result = {}
        status = result.get("status_name") if result.get("order_no") == self.order_no else None
        if status == "待发货":
            self.step = "待确认"
            self.pending_action = "催发货"
            self.pending_action_resource_id = "ORDER_C"
            self.question_turn = self.turn_id
            self.record("重新查到待发货", "这单还在等发货。现在帮您提交催发货申请吗？")
        elif status == "已发货":
            self.step = "已发货"
            self.record("重新查到已发货", "这单已经发货了，没有提交催发货申请。")
        else:
            self.step = "查单失败"
            self.record("没有查到有效状态", "这次还是没查到发货状态，催发货申请还没提交。")

    def submit(self):
        if self.step != "提交中":
            self.record("拦截了不符合条件的提交请求")
            return
        if (self.order_no != ORDER_C or self.pending_action != "催发货"
                or self.pending_action_resource_id != "ORDER_C"):
            self.pending_action = self.pending_action_resource_id = None
            self.step = "已停止"
            self.record("待办与确认对象不一致", "还需要重新核对这笔订单，这次没有提交。")
            return
        self.pending_action = self.pending_action_resource_id = None
        self.confirmed_turn = self.turn_id
        # 本实验每次只模拟一通电话。跨会话时不可单用轮次生成操作编号。
        self.operation_id = f"op-{self.confirmed_turn}"
        self.record("用户说「对」，确认提交并保存操作编号")
        try:
            receipt = self.service.submit_reminder(self.order_no, self.operation_id)
        except Ineligible as exc:
            self.step = "未受理"
            reason = "这单已经发货了" if str(exc) == "已发货" else "这单目前无法催发货"
            self.record("提交时重新检查，未通过", reason + "，这次申请没有受理。")
        except TimeoutError:
            self.check_receipt(None, "提交后等待回执超时")
        else:
            self.check_receipt(receipt, "收到受理回执")

    def check_receipt(self, receipt, event):
        if self.step not in ("提交中", "待核实") or not self.operation_id:
            return
        if (isinstance(receipt, Receipt) and receipt.order_no == self.order_no
                and receipt.operation_id == self.operation_id and receipt.receipt_id):
            self.step = "已受理"
            self.receipt_id = receipt.receipt_id
            self.record(event, "这笔苹果订单的催发货申请已经受理了。")
        else:
            self.step = "待核实"
            self.record(event, "暂时还不能确认申请有没有受理。")

    def reconcile(self):
        if self.step == "待核实":
            receipt = self.service.lookup_reminder(self.operation_id)
            self.check_receipt(receipt, "按原操作编号核对受理结果")

    def repeat(self, turn_id):
        if self.step == "已受理" and turn_id > self.turn_id:
            self.turn_id = turn_id
            self.record("用户说「再说一遍」", self.last_reply)


def replay(case: str) -> list[dict]:
    if case not in CASES:
        raise ValueError(f"未知场景 {case}")
    service = MockService()
    flow = Workflow(service)
    service.query_timeout = case == "query_timeout"
    flow.answer(22, 21, "对")
    if case == "query_timeout":
        return flow.log
    if case == "shipped":
        service.orders[ORDER_C] = "已发货"
        flow.record("等待用户确认期间，后台订单变成已发货")
    service.lose_receipt = case == "lost"
    flow.answer(23, 22, {"change": "改口", "cancel": "取消"}.get(case, "对"))

    if case in ("change", "cancel"):
        flow.answer(23, 22, "对")  # 已处理第 23 轮改口或取消，旧确认回调迟到
    elif case == "duplicate":
        receipt = service.submit_reminder(flow.order_no, flow.operation_id)
        flow.record(f"同一请求再次送达，返回原受理编号 {receipt.receipt_id}")
    elif case == "lost":
        flow.reconcile()
    elif case == "repeat":
        flow.record("受理结果播到一半被打断")
        flow.repeat(24)
    return flow.log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, help="查看单个场景的逐步回放")
    case = parser.parse_args().case
    for key in ([case] if case else CASES):
        log = replay(key)
        for row in (log if case else log[-1:]):
            label = f"第 {row['turn_id']} 轮 {row['event']}" if case else f"{key} {CASES[key]}"
            print(f"{label} | {row['step']} | 提交 {row['writes']} 次 | 新增 {row['rows']} 条"
                  f" | 操作 {row['operation_id'] or '-'} | 回执 {row['receipt_id'] or '-'}")
            if case and row["reply"]:
                print(f"  g={row['generation_id']}  {row['reply']}")


if __name__ == "__main__":
    main()
