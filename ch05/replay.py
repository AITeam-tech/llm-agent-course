"""运行教学回放，或在独立进程中向同一个 SQLite 会话发送一条消息。"""

from dataclasses import asdict
import argparse
import json
from pathlib import Path
import tempfile
import uuid

from task_state import Event, InvalidEvent, StateError, Store, next_question, parse_message


def send(store, owner, session, message, request_id=None, expected_version=None, ttl=1800, choice_context=None):
    state = store.start(owner, session, ttl_seconds=ttl)
    event = parse_message(message, state)
    if event is None:
        return {"state": asdict(state), "reply": "未识别该教学表达，状态未更新。"}
    if event.kind == "select_candidate":
        if not choice_context or not choice_context.get("candidate_set_id") or choice_context.get("candidate_version") is None:
            raise InvalidEvent("序号选单必须携带实际展示列表的 candidate_set_id 和 candidate_version")
        event = Event("select_candidate", {"index": event.data["index"], "candidate_set_id": choice_context["candidate_set_id"], "candidate_version": choice_context["candidate_version"]})
    state = store.apply(owner, session, event, request_id=request_id or uuid.uuid4().hex, expected_version=state.version if expected_version is None else expected_version)
    return {"state": asdict(state), "reply": next_question(state)}


def demonstration(path):
    print("以下订单、身份和结果均为教学构造数据；解析器不是 LLM。")
    session = "demo-" + uuid.uuid4().hex
    displayed_state = None
    for message in ["为什么还没发货", "列出订单", "第一笔", "暂停", "恢复", "查询", "完成"]:
        # 每轮关闭并重开连接；独立进程恢复由测试套件验证。
        with Store(str(path)) as store:
            result = send(store, "demo-alice", session, message, choice_context=displayed_state)
        state = result["state"]
        displayed_state = state
        print(f"用户：{message}\n客服：{result['reply']}\n状态：version={state['version']} progress={state['progress'] or '已清理'} lifecycle={state['lifecycle']}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", help="SQLite 文件路径；不指定时使用临时目录")
    parser.add_argument("--owner", default="demo-alice", help="仅用于教学的可信宿主身份替身")
    parser.add_argument("--session", default="lesson-05")
    parser.add_argument("--message", help="发送一条受限自然语言表达，输出 JSON")
    parser.add_argument("--request-id")
    parser.add_argument("--expected-version", type=int)
    parser.add_argument("--candidate-set-id", help="序号选择所对应的实际展示候选集标识")
    parser.add_argument("--candidate-version", type=int, help="序号选择所对应的实际展示候选版本")
    parser.add_argument("--ttl", type=float, default=1800)
    parser.add_argument("--purge", action="store_true", help="清理所有已过期活动/暂停会话")
    args = parser.parse_args()
    if args.db is None:
        if args.message or args.purge:
            parser.error("单条消息或清理需要 --db，以便后续进程恢复")
        with tempfile.TemporaryDirectory(prefix="lesson05-") as directory:
            demonstration(Path(directory) / "state.sqlite3")
        return
    try:
        if args.message:
            with Store(args.db) as store:
                context = {"candidate_set_id": args.candidate_set_id, "candidate_version": args.candidate_version}
                result = send(store, args.owner, args.session, args.message, args.request_id, args.expected_version, args.ttl, context)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.purge:
            with Store(args.db) as store:
                print(json.dumps({"expired": store.purge_expired()}))
        else:
            demonstration(args.db)
    except StateError as error:
        parser.exit(2, f"{type(error).__name__}: {error}\n")


if __name__ == "__main__":
    main()
