"""可选实验。无参数只预览第一步输入。指定 --case 且不加 --show-prompt 才请求模型。"""
import argparse
import json
from os import environ
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

if __package__:
    from .agent_demo import CASES, replay
else:
    from agent_demo import CASES, replay


PROMPT = """你为语音客服选择下一步。根据用户目标和当前记录，只返回 actions 中的一个动作名。
不要输出参数、解释、标点或给用户的话。应用会绑定编号、执行动作和生成话术。
order、logistics 为 null 表示本轮还没查，状态未知表示没能查明。expired_order 已过期。
eta 是周五预计送达的起止小时，deadline 是用户最晚需要拿到包裹的小时。
ask_order 核对用户说的是哪笔订单。query_order 查询已核对订单的当前状态。
ask_waybill 已发货但缺少订单与运单的对应关系时核对运单。
query_logistics 用已关联的运单号查询物流。ask_time 有预计时段但缺少用户时间时追问。
offer 询问待发货的订单是否需要催。reminder 为 false 表示用户明确拒绝。
workflow 仅在待发货且 reminder 为 true 时进入催发货流程，提交仍需另行确认。
answer 依据现有证据回答，或在无法进一步判断时说明限制。不要重复同一次查询。"""


def messages(view):
    return [{"role": "system", "content": PROMPT},
            {"role": "user", "content": json.dumps(view, ensure_ascii=False)}]


def choose_with_model(view: dict) -> str:
    """一次请求只提议一个动作。动作是否可执行，仍由 agent_demo.reject 判断。"""
    url = environ.get("LESSON12_CHAT_URL", "").strip()
    model = environ.get("LESSON12_MODEL", "").strip()
    key = environ.get("LESSON12_API_KEY", "").strip()
    if not url or not model:
        raise ValueError("请设置 LESSON12_CHAT_URL 完整地址和 LESSON12_MODEL。")
    endpoint = urlsplit(url)
    local = endpoint.hostname in ("localhost", "127.0.0.1", "::1")
    if not endpoint.hostname or endpoint.scheme not in ("http", "https"):
        raise ValueError("LESSON12_CHAT_URL 需要完整的 HTTP 或 HTTPS 地址。")
    if not local and (not key or endpoint.scheme != "https"):
        raise ValueError("非本机服务需要 HTTPS 地址和 LESSON12_API_KEY。")

    body = {"model": model, "messages": messages(view), "stream": False}
    request = Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                      headers={"Content-Type": "application/json"})
    if key:
        request.add_unredirected_header("Authorization", "Bearer " + key)
    try:
        with urlopen(request, timeout=30) as response:
            content = json.load(response)["choices"][0]["message"]["content"]
    except HTTPError as error:
        raise RuntimeError(f"模型接口返回 HTTP {error.code}。") from None
    except OSError:
        raise RuntimeError("请求模型失败，请检查地址、服务和网络。") from None
    except (ValueError, KeyError, IndexError, TypeError):
        raise RuntimeError("未找到有效的 choices[0].message.content。") from None
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("模型没有返回动作文本。")
    return content.strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, help="用模型选择动作，不注入 repeat、bypass 的固定错误")
    parser.add_argument("--show-prompt", action="store_true", help="只打印第一步 messages，不访问模型")
    args = parser.parse_args(argv)
    if not args.case or args.show_prompt:
        def preview(view):
            print(json.dumps(messages(view), ensure_ascii=False, indent=2))
            return "answer"  # 结束离线预览，不继续模拟后面的选择
        replay(args.case or "noon", chooser=preview)
        return

    try:
        log = replay(args.case, chooser=choose_with_model)
    except (ValueError, RuntimeError) as error:
        parser.exit(1, f"回放停止，未切换到规则选择器。{error}\n")
    turn = None
    for row in log:
        if turn != row["turn_id"]:
            turn = row["turn_id"]
            print(f'第 {turn} 轮 用户：{row["user"]}')
        print(f'  提议 {row["proposal"]!r} → 执行 {row["action"]} | {row["observation"]} | {row["step"]}'
              f' | 查单 {row["order_queries"]} 查物流 {row["logistics_queries"]}'
              f' 提交 {row["writes"]} 新增 {row["rows"]} 回执 {row["receipt_id"] or "-"}')
        if row["reply"]:
            print("  机器人：" + row["reply"])


if __name__ == "__main__":
    main()
