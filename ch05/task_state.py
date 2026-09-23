"""课程自定义短期任务状态：标准库、固定教学数据、无模型或网络调用。"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import hashlib
import json
import re
import sqlite3
import time
import uuid


class StateError(Exception):
    """状态协议中的可预期错误。"""


class VersionConflict(StateError):
    pass


class InvalidEvent(StateError):
    pass


class TerminalSession(StateError):
    pass


class RequestConflict(StateError):
    pass


@dataclass(frozen=True)
class Event:
    kind: str
    data: dict = field(default_factory=dict)


@dataclass
class TaskState:
    owner_id: str
    session_id: str
    expires_at: float
    version: int = 0
    lifecycle: str = "active"
    task_goal: str = "query_shipping"
    candidate_order_ids: list[str] = field(default_factory=list)
    candidate_set_id: str | None = None
    candidate_version: int | None = None
    selected_order_id: str | None = None
    verified_order_id: str | None = None
    confirmed_fields: dict = field(default_factory=dict)
    pending_fields: list[str] = field(default_factory=lambda: ["order_id", "query_goal"])
    pending_action: str | None = None
    pending_action_order_id: str | None = None
    progress: str = "collecting"
    result: dict | None = None


class TeachingOrders:
    """全部为构造数据；owner_id 应由宿主认证层传入，CLI 使用假身份。"""

    _orders = {
        "20260001": {"owner_id": "demo-alice", "shipping_eta": "明日 18:00 前", "holding_reason": "仓库备货中"},
        "20260002": {"owner_id": "demo-alice", "shipping_eta": "后日 18:00 前", "holding_reason": "商品调拨中"},
        "20260003": {"owner_id": "demo-bob", "shipping_eta": "明日 12:00 前", "holding_reason": "等待揽收"},
    }

    def candidates(self, owner_id: str) -> list[str]:
        return [number for number, order in self._orders.items() if order["owner_id"] == owner_id]

    def verify(self, owner_id: str, order_id: str) -> dict:
        order = self._orders.get(order_id)
        if order is None or order["owner_id"] != owner_id:
            raise InvalidEvent("订单不存在或不属于当前教学用户")
        return dict(order)

    def query(self, owner_id: str, order_id: str, goal: str) -> dict:
        # 恢复任务后仍重新核验订单系统事实，缓存的已核验标记不是实时事实。
        order = self.verify(owner_id, order_id)
        return {"order_id": order_id, "query_goal": goal, "answer": order[goal], "source": "teaching_order_service"}


_IDENTITY = {"owner_id", "session_id", "expires_at", "version", "lifecycle"}
_TERMINAL = {"closed", "expired"}


def _refresh(state: TaskState) -> None:
    state.pending_fields = []
    if not state.verified_order_id:
        state.pending_fields.append("order_id")
    if "query_goal" not in state.confirmed_fields:
        state.pending_fields.append("query_goal")
    if state.result is not None:
        state.progress = "completed"
    elif state.candidate_order_ids and not state.selected_order_id:
        state.progress = "clarifying"
    else:
        state.progress = "collecting" if state.pending_fields else "ready"
    state.pending_action = "query_shipping" if state.progress == "ready" else None
    state.pending_action_order_id = state.verified_order_id if state.progress == "ready" else None


def next_question(state: TaskState) -> str:
    if state.lifecycle == "expired":
        return "会话已过期，请使用新的会话标识开始。"
    if state.lifecycle == "closed":
        return "会话已结束，请使用新的会话标识开始。"
    if state.lifecycle == "paused":
        return "任务已暂停，回复“恢复”后继续。"
    if state.progress == "completed":
        return f"订单 {state.result['order_id']}：{state.result['answer']}。回复“完成”结束会话。"
    if state.progress == "clarifying":
        choices = "、".join(f"第 {i} 笔 {number}" for i, number in enumerate(state.candidate_order_ids, 1))
        return f"请选择订单：{choices}。"
    if "order_id" in state.pending_fields:
        if state.selected_order_id:
            return "所选订单未通过核验，请提供正确订单号，或回复“列出订单”。"
        return "请提供订单号，或回复“列出订单”。"
    if "query_goal" in state.pending_fields:
        return "想查预计发货时间，还是未发货原因？"
    return f"订单 {state.verified_order_id} 和查询目标已确认，回复“查询”执行。"


def parse_message(text: str, state: TaskState) -> Event | None:
    """受限表达转换成事件；无法识别时不猜测、不更新状态。"""
    normalized = text.strip().rstrip("。？！?!")
    commands = {"列出订单": "list_orders", "帮我查订单": "list_orders", "暂停": "pause", "恢复": "resume", "查询": "execute", "完成": "complete", "取消": "cancel"}
    if normalized in commands:
        return Event(commands[normalized])
    goals = {"为什么还没发货": "holding_reason", "为什么没发货": "holding_reason", "查未发货原因": "holding_reason", "未发货原因": "holding_reason", "预计什么时候发货": "shipping_eta", "预计发货时间": "shipping_eta"}
    if normalized in goals:
        return Event("set_goal", {"value": goals[normalized]})
    match = re.fullmatch(r"(?:订单|改查订单)?\s*(\d{8})", normalized)
    if match:
        return Event("select_order", {"order_id": match.group(1)})
    indices = {"第一笔": 1, "第二笔": 2, "第三笔": 3}
    if normalized in indices:
        # 序号必须带上生成该按钮/提示的候选版本；不能只传 index。
        return Event("select_candidate", {"index": indices[normalized], "candidate_set_id": state.candidate_set_id, "candidate_version": state.candidate_version})
    return None


class Store:
    def __init__(self, path: str, orders: TeachingOrders | None = None):
        options = {"isolation_level": None, "timeout": 5}
        if hasattr(sqlite3, "LEGACY_TRANSACTION_CONTROL"):
            options["autocommit"] = sqlite3.LEGACY_TRANSACTION_CONTROL
        self.db = sqlite3.connect(path, **options)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.orders = orders or TeachingOrders()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                owner_id TEXT NOT NULL, session_id TEXT NOT NULL,
                expires_at REAL NOT NULL, version INTEGER NOT NULL,
                lifecycle TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY (owner_id, session_id)
            );
            CREATE TABLE IF NOT EXISTS receipts (
                owner_id TEXT NOT NULL, session_id TEXT NOT NULL,
                request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                PRIMARY KEY (owner_id, session_id, request_id),
                FOREIGN KEY (owner_id, session_id) REFERENCES sessions(owner_id, session_id)
            );
        """)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.db.close()

    @contextmanager
    def _transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def _row(self, owner_id: str, session_id: str):
        return self.db.execute("SELECT * FROM sessions WHERE owner_id=? AND session_id=?", (owner_id, session_id)).fetchone()

    @staticmethod
    def _state(row) -> TaskState:
        identity = {key: row[key] for key in _IDENTITY}
        if row["lifecycle"] in _TERMINAL:
            return TaskState(**identity, task_goal="", pending_fields=[], progress="")
        return TaskState(**identity, **json.loads(row["payload"]))

    @staticmethod
    def _payload(state: TaskState) -> str:
        return json.dumps({key: value for key, value in asdict(state).items() if key not in _IDENTITY}, ensure_ascii=False, sort_keys=True)

    def _finish(self, row, lifecycle: str):
        # 清理业务字段和去重记录，仅留墓碑；旧 session_id 不能重建旧任务。
        self.db.execute("UPDATE sessions SET lifecycle=?, payload='{}', version=version+1 WHERE owner_id=? AND session_id=? AND version=?", (lifecycle, row["owner_id"], row["session_id"], row["version"]))
        self.db.execute("DELETE FROM receipts WHERE owner_id=? AND session_id=?", (row["owner_id"], row["session_id"]))
        return self._row(row["owner_id"], row["session_id"])

    def _expire(self, row, now: float):
        if row is not None and row["lifecycle"] not in _TERMINAL and now >= row["expires_at"]:
            return self._finish(row, "expired")
        return row

    def start(self, owner_id: str, session_id: str, ttl_seconds: float = 1800, now: float | None = None) -> TaskState:
        if not owner_id or not session_id or ttl_seconds <= 0:
            raise ValueError("身份、会话标识不能为空，TTL 必须大于零")
        current = time.time() if now is None else now
        with self._transaction():
            row = self._expire(self._row(owner_id, session_id), current)
            if row is None:
                state = TaskState(owner_id, session_id, current + ttl_seconds)
                self.db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?)", (owner_id, session_id, state.expires_at, state.version, state.lifecycle, self._payload(state)))
                return state
            # 重复 start 不刷新 TTL，也不复活 closed/expired 会话。
            return self._state(row)

    def load(self, owner_id: str, session_id: str, now: float | None = None) -> TaskState | None:
        current = time.time() if now is None else now
        with self._transaction():
            row = self._expire(self._row(owner_id, session_id), current)
            return self._state(row) if row is not None else None

    def apply(self, owner_id: str, session_id: str, event: Event, *, request_id: str, expected_version: int, now: float | None = None) -> TaskState:
        if not request_id:
            raise ValueError("request_id 不能为空")
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("expected_version 必须为非负整数")
        if not isinstance(event, Event) or not isinstance(event.data, dict):
            raise InvalidEvent("事件必须是 Event，data 必须是字典")
        current = time.time() if now is None else now
        fingerprint = hashlib.sha256(json.dumps(asdict(event), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        terminal = False
        with self._transaction():
            row = self._expire(self._row(owner_id, session_id), current)
            if row is None:
                raise InvalidEvent("会话不存在，请先 start")
            state = self._state(row)
            if state.lifecycle in _TERMINAL:
                # 先提交到期清理，再在事务外抛错，避免异常回滚恢复旧 payload。
                terminal = True
            else:
                receipt = self.db.execute("SELECT fingerprint FROM receipts WHERE owner_id=? AND session_id=? AND request_id=?", (owner_id, session_id, request_id)).fetchone()
                if receipt:
                    if receipt["fingerprint"] != fingerprint:
                        raise RequestConflict("同一 request_id 不能用于不同事件")
                    # 重试返回当前状态，不重放历史响应；先于 version 检查。
                    return state
                if state.version != expected_version:
                    raise VersionConflict(f"预期版本 {expected_version}，当前版本 {state.version}")
                changed = self._transition(state, event)
                if state.lifecycle == "closed":
                    return self._state(self._finish(row, "closed"))
                if changed:
                    state.version += 1
                    cursor = self.db.execute("UPDATE sessions SET payload=?, lifecycle=?, version=? WHERE owner_id=? AND session_id=? AND version=?", (self._payload(state), state.lifecycle, state.version, owner_id, session_id, expected_version))
                    if cursor.rowcount != 1:
                        raise VersionConflict("写入时版本已变化")
                # 状态更新与 receipt 写入位于同一事务，失败时一起回滚。
                self.db.execute("INSERT INTO receipts VALUES (?, ?, ?, ?)", (owner_id, session_id, request_id, fingerprint))
                return state
        if terminal:
            raise TerminalSession(f"会话已 {state.lifecycle}，请创建新会话")
        raise AssertionError("unreachable")

    def _transition(self, state: TaskState, event: Event) -> bool:
        kind, data = event.kind, event.data
        fields = {"list_orders": set(), "select_candidate": {"index", "candidate_set_id", "candidate_version"}, "select_order": {"order_id"}, "set_goal": {"value"}, "execute": set(), "pause": set(), "resume": set(), "complete": set(), "cancel": set()}
        if kind not in fields or set(data) != fields[kind]:
            raise InvalidEvent("未知事件或事件字段不符合协议")
        if kind == "cancel":
            state.lifecycle = "closed"
            return True
        if kind == "resume":
            changed = state.lifecycle == "paused"
            state.lifecycle = "active"
            return changed
        if state.lifecycle == "paused":
            return False
        if kind == "pause":
            state.lifecycle = "paused"
            return True
        if kind == "complete":
            if state.progress != "completed":
                raise InvalidEvent("只有完成查询的任务才能完成会话；放弃任务请取消")
            state.lifecycle = "closed"
            return True
        if state.progress == "completed":
            raise InvalidEvent("查询已完成，请完成会话或取消后新建任务")
        if kind == "list_orders":
            self._switch_order(state, None)
            state.candidate_order_ids = self.orders.candidates(state.owner_id)
            state.candidate_set_id = uuid.uuid4().hex
            state.candidate_version = state.version + 1
        elif kind in {"select_order", "select_candidate"}:
            if kind == "select_candidate":
                if not state.candidate_set_id or data.get("candidate_set_id") != state.candidate_set_id or data.get("candidate_version") != state.candidate_version:
                    raise InvalidEvent("候选列表已变化，请根据最新列表重新选择")
                index = data.get("index")
                if type(index) is not int or not 1 <= index <= len(state.candidate_order_ids):
                    raise InvalidEvent("候选序号超出范围")
                order_id = state.candidate_order_ids[index - 1]
            else:
                order_id = data.get("order_id")
                if not isinstance(order_id, str) or not re.fullmatch(r"\d{8}", order_id):
                    raise InvalidEvent("订单号必须是八位数字字符串")
            self._switch_order(state, order_id)
            state.selected_order_id = order_id
            state.verified_order_id = None
            if kind == "select_order":
                state.candidate_order_ids = []
                state.candidate_set_id = None
                state.candidate_version = None
            # 新订单即使未通过核验，也要保存更正并作废旧单待办，不能回滚成旧 ready。
            # 当前适配器只读本地字典；真实网络校验应在短事务外执行。
            try:
                self.orders.verify(state.owner_id, order_id)
            except InvalidEvent:
                _refresh(state)
                return True
            state.verified_order_id = order_id
            for value in state.confirmed_fields.values():
                if value["order_id"] is None:
                    value["order_id"] = order_id
        elif kind == "set_goal":
            value = data.get("value")
            if value not in {"shipping_eta", "holding_reason"}:
                raise InvalidEvent("不支持的查询目标")
            state.confirmed_fields["query_goal"] = {"value": value, "order_id": state.verified_order_id, "source": "user"}
        elif kind == "execute":
            if state.progress != "ready":
                raise InvalidEvent("字段尚未确认，不能执行查询")
            if state.pending_action != "query_shipping" or state.pending_action_order_id != state.verified_order_id:
                raise InvalidEvent("待办动作没有绑定当前订单")
            goal = state.confirmed_fields["query_goal"]
            if goal["order_id"] != state.verified_order_id:
                raise InvalidEvent("查询目标没有绑定当前订单")
            state.result = self.orders.query(state.owner_id, state.verified_order_id, goal["value"])
        else:
            raise InvalidEvent("未知事件")
        _refresh(state)
        return True

    @staticmethod
    def _switch_order(state: TaskState, new_order: str | None):
        if state.selected_order_id != new_order:
            # 新单不能继承旧单已确认信息；尚未绑定的目标可在首次选单时绑定。
            state.confirmed_fields = {key: value for key, value in state.confirmed_fields.items() if value["order_id"] is None}
            state.selected_order_id = None
            state.verified_order_id = None
            state.result = None
            state.pending_action = None
            state.pending_action_order_id = None

    def purge_expired(self, now: float | None = None) -> int:
        current = time.time() if now is None else now
        with self._transaction():
            rows = self.db.execute("SELECT * FROM sessions WHERE lifecycle NOT IN ('closed','expired') AND expires_at <= ?", (current,)).fetchall()
            for row in rows:
                self._finish(row, "expired")
            return len(rows)
