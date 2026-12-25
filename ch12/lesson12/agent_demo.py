"""第 12 讲。只回放同一通电话内的最终转写，时间一律指同一个周五。
默认用规则模拟模型提议。可传入 replay("change", chooser=自己的函数)。
"""
import argparse
import sys
from copy import deepcopy
from pathlib import Path

if not __package__:
    here = Path(__file__).resolve()
    # 支持两种运行位置：课程源码工作区的 lesson12，或仓库里的 ch12/lesson12。
    for root in (here.parents[2], here.parents[1]):
        if (root / "ch11" / "lesson11" / "workflow_demo.py").exists() or (root / "lesson11" / "workflow_demo.py").exists():
            sys.path.insert(0, str(root))
            break
try:
    from ch11.lesson11.workflow_demo import MockService, Workflow, ORDER_C
except ModuleNotFoundError:
    from lesson11.workflow_demo import MockService, Workflow, ORDER_C

LOGISTICS_C = "SF_DEMO_C"
GOAL = "这箱苹果周五要送人，你看现在怎么办？"
CASES = {
    "noon": "中午出门", "evening": "晚上才用", "inside": "下午四点要用",
    "change": "中午改到晚上", "known": "开头就说了时间", "ambiguous": "两箱苹果，用户选 C",
    "no_link": "没有可信的订单与运单对应记录", "no_eta": "只有运输中，没有预计时段",
    "decline": "先别催", "remind": "请帮我催，确认提交", "cancel": "确认时取消",
    "shipped": "工作流重查时已发货", "timeout": "上次查到已发货，本次查单超时",
    "repeat": "故意重复查订单", "bypass": "故意跳过流程直接提交",
}
ACTIONS = ("ask_order", "query_order", "ask_waybill", "query_logistics",
           "ask_time", "offer", "workflow", "answer")


class Service(MockService):
    """给第 11 讲的模拟服务补上可信映射、物流结果和查询计数。"""
    def __init__(self, case):
        super().__init__()
        if case not in ("decline", "remind", "cancel", "shipped"):
            self.orders[ORDER_C] = "已发货"
        self.query_timeout = case == "timeout"
        self.links = {} if case == "no_link" else {ORDER_C: LOGISTICS_C}
        self.eta = None if case == "no_eta" else (14, 18)
        self.order_queries = self.logistics_queries = 0
        self.last_order = None

    def query_order_status(self, order_no):
        self.order_queries += 1
        self.last_order = None
        self.last_order = super().query_order_status(order_no)
        return self.last_order

    def query_logistics_status(self, logistics_no):
        self.logistics_queries += 1
        assert logistics_no == LOGISTICS_C
        return dict(logistics_no=logistics_no, status_name="运输中", eta=self.eta,
                    source="query_logistics_status", queried_at="2026-11-11T10:00:05+08:00", mock=True)


class CheckedOrderWorkflow(Workflow):
    """替换原来从‘待核单’起步的构造器。重新查单、等待确认、写入都用第 11 讲。"""
    def __init__(self, service, view):
        if view["order_no"] != ORDER_C or view["reminder"] is not True:
            raise ValueError("需要已核对的苹果订单和明确的催单请求")
        self.service, self.order_no = service, view["order_no"]
        self.turn_id, self.generation_id = view["turn_id"], 0
        self.question_turn = self.confirmed_turn = None
        self.pending_action = self.pending_action_resource_id = None
        self.operation_id = self.receipt_id = None
        self.step, self.log = "查单中", []
        self.record("用户说「" + view["user"] + "」")
        self.query()


def choose(view: dict) -> str:
    """可替换的提议函数。只读当前可见信息，不看回放名称、下一句回答或后台。"""
    if not view["order_no"]:
        return "ask_order"
    if view["order"] is None:
        return "query_order"
    status = view["order"]["status_name"]
    if status == "待发货":
        if view["reminder"] is None:
            return "offer"
        return "workflow" if view["reminder"] else "answer"
    if status == "已发货":
        if not view["logistics_no"]:
            return "ask_waybill"
        if view["logistics"] is None:
            return "query_logistics"
        if view["logistics"]["eta"] and view["deadline"] is None:
            return "ask_time"
    return "answer"


def reject(view, action):
    """应用独立检查提议。编号由应用从已核对的记录中取，提议者不能指定。"""
    order, package = view["order"], view["logistics"]
    status = (order or {}).get("status_name")
    if action not in ACTIONS:
        return "不能直接提交" if action == "submit_reminder" else "动作不在可选范围"
    if action == "ask_order" and view["order_no"]:
        return "已经核对过订单"
    if action != "ask_order" and not view["order_no"]:
        return "尚未核对订单"
    if action == "query_order" and order is not None:
        return "没有新信息，拦截重复查单"
    if action == "ask_waybill" and (status != "已发货" or view["logistics_no"]):
        return "当前无需核对运单"
    if action == "query_logistics":
        if status != "已发货" or not view["logistics_no"]:
            return "缺少已发货状态或可信的订单与运单对应记录"
        if package is not None:
            return "没有新信息，拦截重复查物流"
    if action == "ask_time" and (not (package or {}).get("eta") or view["deadline"] is not None):
        return "没有可比较的预计时段，或用户已经说过时间"
    if action == "offer" and (status != "待发货" or view["reminder"] is not None):
        return "当前不适合询问是否需要催发货"
    if action == "workflow" and (status != "待发货" or view["reminder"] is not True):
        return "需要待发货状态和用户明确的催单请求"


def clock(hour):
    return {12: "中午十二点", 16: "下午四点", 20: "晚上八点"}.get(hour, f"{hour}点")


def window(eta):
    if not eta:
        return "暂无预计送达时间"
    if eta == (14, 18):
        return "预计周五下午两点到六点送到"
    return f"预计周五{eta[0]}点到{eta[1]}点送到"


def answer(view):
    """本轮答复只使用已经拿到的证据，不把预计送达说成保证。"""
    status = (view["order"] or {}).get("status_name")
    if status == "待发货":
        return "这单还没发货，暂时看不出周五能不能到。如果时间不能改，建议您提前备一箱。"
    if status != "已发货":
        return "这次还不能确认是否发货，周五能不能赶上也不好判断。"
    package = view["logistics"]
    if not package or package["status_name"] != "运输中":
        return "这单已经发货了，还没查到对应包裹的物流信息。"
    if not package["eta"]:
        return "包裹还在运输中，暂时没有预计送达时间，周五能不能赶上还不好判断。"
    start, end = package["eta"]
    hour = view["deadline"]
    if hour is None:
        return "包裹" + window(package["eta"]) + "。"
    if hour < start:
        return f"按现在的预计时间，{clock(hour)}可能赶不上。要是到时就得带走，建议您提前备一箱。"
    if hour > end:
        return f"按目前的预计，{clock(hour)}应该赶得上。不过送达时间还可能变。"
    return f"{clock(hour)}在预计送达时段内，也可能到时还没收到。要是必须赶上，建议您提前备一箱。"


class Session:
    def __init__(self, service, chooser):
        self.service, self.chooser = service, chooser
        self.log, self.flow = [], None
        self.view = dict(turn_id=20, goal=GOAL, actions=ACTIONS, order_no=None, order=None, expired_order=None,
                         logistics_no=None, logistics=None, deadline=None, reminder=None)

    def record(self, proposal, action, observation, step="继续", reply=""):
        v, service = self.view, self.service
        self.log.append(dict(
            turn_id=v["turn_id"], user=v["user"], proposal=proposal, action=action,
            observation=observation, step=step, reply=reply, order_no=v["order_no"],
            logistics_no=v["logistics_no"], deadline=v["deadline"],
            order_queries=service.order_queries, logistics_queries=service.logistics_queries,
            writes=service.writes, rows=len(service.applications),
            receipt_id=self.flow.receipt_id if self.flow else None,
        ))

    def observe_order(self, result):
        v = self.view
        if not result or result.get("order_no") != v["order_no"] or not result.get("status_name"):
            result = dict(status_name="未知")
        v["order"] = result
        if result["status_name"] == "已发货":
            v["logistics_no"] = self.service.links.get(v["order_no"])
        return result["status_name"]

    def turn(self, user, *, confirmation=None, **facts):
        """facts 来自本轮人工标注的最终转写。跨轮只更新本轮改变的事实。"""
        v = self.view
        v.update(facts, turn_id=v["turn_id"] + 1, user=user)
        if self.flow and self.flow.step == "待确认":
            if confirmation is None:
                self.record("—", "confirm", "还没有明确回答", "等待", self.flow.last_reply)
                return
            question_turn, response = confirmation
            self.flow.answer(v["turn_id"], question_turn, response)
            reply = self.flow.last_reply
            if self.flow.step == "已受理":
                reply += "周五能不能送到，还要看后续的物流信息。"
            step = "等待" if self.flow.step == "待确认" else "结束"
            self.record("—", "confirm", self.flow.step, step, reply)
            return

        # 每次只选一步。查询回填后继续，提问、答复或拦截后立即交还话筒。
        while True:
            proposal = self.chooser(deepcopy(v))
            reason = reject(v, proposal)
            if reason:
                self.record(proposal, "blocked", reason, "结束", answer(v))
                return
            if proposal == "query_order":
                try:
                    result = self.service.query_order_status(v["order_no"])
                except TimeoutError:
                    result = None
                status = self.observe_order(result)
                note = f'{v["order_no"]} {status}' if result else "查单超时，最新状态未知"
                if v["logistics_no"]:
                    note += f'，关联运单 {v["logistics_no"]}'
                if v["expired_order"]:
                    note += f'，旧记录“{v["expired_order"]["status_name"]}”已失效'
                self.record(proposal, proposal, note)
            elif proposal == "query_logistics":
                package = self.service.query_logistics_status(v["logistics_no"])
                if (not package or package.get("logistics_no") != v["logistics_no"]
                        or package.get("status_name") != "运输中"):
                    package = dict(status_name="未知", eta=None)
                package.setdefault("eta", None)
                v["logistics"] = package
                self.record(proposal, proposal, f'{v["logistics_no"]} {package["status_name"]}，{window(package["eta"])}')
            elif proposal == "workflow":
                self.flow = CheckedOrderWorkflow(self.service, v)
                status = self.observe_order(self.service.last_order)
                step = {"待确认": "等待", "已发货": "继续"}.get(self.flow.step, "结束")
                self.record(proposal, proposal, "工作流重查：" + status, step, self.flow.last_reply)
                if step != "继续":
                    return
            elif proposal == "answer":
                self.record(proposal, proposal, "按目前的依据回答", "结束", answer(v))
                return
            else:
                estimate = window((v["logistics"] or {}).get("eta"))
                questions = {
                    "ask_order": ("有两笔候选订单", "您说的是昨天买的那箱，还是前天那箱？"),
                    "ask_waybill": ("缺少可信的对应关系", "这单已经发货了，能和您核对一下运单号吗？"),
                    "ask_time": ("还不知道最晚要用的时间", f"这箱苹果{estimate}。您最晚几点得拿到？"),
                    "offer": ("还不知道是否需要催", "这单还没发货，暂时看不出周五能不能到。需要帮您申请催发货吗？"),
                }
                note, reply = questions[proposal]
                self.record(proposal, proposal, note, "等待", reply)
                return


def replay(case: str, chooser=None) -> list[dict]:
    """场景负责依次送入用户回答、改变后台。选择器看不到后续的脚本。"""
    if case not in CASES:
        raise ValueError(f"未知场景 {case}")
    if chooser is None:
        chooser = {"repeat": lambda v: "query_order", "bypass": lambda v: "submit_reminder"}.get(case, choose)
    call = Session(Service(case), chooser)
    if case == "timeout":
        # 上次查询只供对照，不能代替本次的 order。
        call.view["expired_order"] = dict(order_no=ORDER_C, status_name="已发货", mock=True,
                                          source="query_order_status", queried_at="2026-11-10T15:00:00+08:00")
    opening = "这箱苹果周五中午十二点得带走，你看怎么办？" if case == "known" else GOAL
    call.turn(opening, order_no=None if case == "ambiguous" else ORDER_C,
              deadline=12 if case == "known" else None)
    if call.log[-1]["action"] == "ask_order":
        call.turn("昨天买的那一箱。", order_no=ORDER_C)
    if call.log[-1]["action"] == "offer":
        if case == "decline":
            call.turn("先别催，我只想知道来不来得及。", reminder=False)
        else:
            if case == "shipped":
                call.service.orders[ORDER_C] = "已发货"
            call.turn("那帮我催一下吧。", reminder=True)
            if call.flow and call.flow.step == "待确认":
                # 对应第 22 轮的提问，单独给出用户在第 23 轮的真实选择。
                if case == "cancel":
                    call.turn("算了，先别催。", confirmation=(22, "取消"))
                else:
                    call.turn("对，现在提交。", confirmation=(22, "对"))
    if call.log[-1]["action"] == "ask_time":
        hour = {"evening": 20, "inside": 16}.get(case, 12)
        call.turn({12: "中午十二点我就得带着出门了。", 16: "下午四点。", 20: "晚上八点才用。"}[hour],
                  deadline=hour)
        if case == "change" and call.log[-1]["action"] == "answer":
            call.turn("时间改了，晚上八点才用。", deadline=20)
    return call.log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, help="只回放指定场景")
    case = parser.parse_args().case
    for key in ([case] if case else CASES):
        print(f"\n{key} | {CASES[key]}")
        turn = None
        for row in replay(key):
            if row["turn_id"] != turn:
                turn = row["turn_id"]
                print(f'第 {turn} 轮 用户：{row["user"]}')
            print(f'  提议 {row["proposal"]} → 执行 {row["action"]} | {row["observation"]} | {row["step"]}'
                  f' | 查单 {row["order_queries"]} 查物流 {row["logistics_queries"]}'
                  f' 提交 {row["writes"]} 新增 {row["rows"]} 回执 {row["receipt_id"] or "-"}')
            if row["reply"]:
                print("  机器人：" + row["reply"])


if __name__ == "__main__":
    main()
