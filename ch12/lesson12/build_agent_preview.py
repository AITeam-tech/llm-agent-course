"""把第 12 讲正文、插图与 Python 实验回放合在一个离线网页中。"""
import base64
from html import escape
import json
from pathlib import Path
import re

import markdown

if __package__:
    from .agent_demo import CASES, replay
else:
    from agent_demo import CASES, replay


ROOT = Path(__file__).resolve().parent
TITLE = "12｜Agent：面对开放问题时决定下一步怎么做"
SOURCE = ROOT / "12-Agent-面对开放问题时决定下一步怎么做.md"
OUTPUT = ROOT / "12-agent.html"
MARKER = "<!-- REPLAY -->"

CSS = """
:root{--ink:#20343b;--deep:#103c44;--muted:#4c656b;--accent:#096e63;--line:#d7e6e2;--wash:#f0f7f5}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:white;font:18px/1.94 "PingFang SC","Microsoft YaHei","Noto Sans CJK SC",system-ui,sans-serif;overflow-wrap:anywhere;-webkit-font-smoothing:antialiased}
main,header div,footer div{width:min(790px,100% - 48px);margin-inline:auto}
header div,footer div,.row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
header,footer{font-size:14px;font-weight:600;padding-block:15px}
header{background:var(--deep);color:white}header span{color:#c5eee7;font-weight:500}
footer{border-top:1px solid var(--line);margin-top:64px;color:var(--muted)}
main{margin-top:54px}
h1,h2,h3,strong{color:var(--deep)}
h1,h2,h3{line-height:1.45;text-wrap:balance;letter-spacing:-.015em}
h1{font-size:clamp(28px,4.4vw,39px);margin:0 0 32px}
h2{font-size:clamp(22px,3.2vw,27px);border-top:1px solid var(--line);margin:52px 0 20px;padding-top:28px;display:flex;gap:14px;align-items:baseline}
h2 span{font:600 .79em "Avenir Next",system-ui,sans-serif;color:var(--accent)}
h3{font-size:1.1em;margin:28px 0 12px}
p{margin:18px 0}a{color:var(--accent);text-decoration-thickness:1px;text-underline-offset:4px}
blockquote{background:var(--wash);border-left:4px solid var(--accent);margin:24px 0;padding:8px 22px}
blockquote p{margin:8px 0}blockquote strong{color:var(--accent)}
ol,ul{padding-left:26px}li{padding-block:4px}li::marker{font-weight:600;color:var(--accent)}
pre,code{font-family:"SFMono-Regular",Menlo,Consolas,monospace}
code{font-size:.86em;color:var(--accent);background:var(--wash);border-radius:4px;padding:.1em .28em}
pre{font-size:14px;line-height:1.8;overflow:auto;padding:20px 22px;margin:24px 0;background:#113540;color:#eefbf9;border-radius:8px;tab-size:4}
pre code{font-size:inherit;background:none;color:inherit;padding:0}
.table{overflow-x:auto;margin:24px 0}
table{font-size:15px;line-height:1.72;font-variant-numeric:tabular-nums;border-collapse:collapse;width:100%}
th,td{padding:11px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{background:var(--wash);color:var(--deep);text-align:left;font-weight:600}
td:first-child{min-width:82px}
img{display:block;width:100%;height:auto}figure{margin:32px 0}
figcaption{color:var(--muted);font-size:15px;line-height:1.6;margin-top:12px}
.lab{padding:20px 24px;margin:30px 0;border:1px solid #c3dcd6;border-radius:12px;font-size:15px;line-height:1.6;font-variant-numeric:tabular-nums;color:var(--deep);background:#f6faf9}
.lab h3{margin:0;font-size:20px}.lab small{font-size:13px;color:var(--muted)}
select,button{font:inherit;font-weight:500;padding:6px 12px;min-height:40px;color:var(--deep);background:white;border:1px solid #adcac4;border-radius:6px;cursor:pointer}
select{font-size:16px;min-width:144px}
button:not(:disabled):hover,select:hover{border-color:var(--accent);background:#e7f2ee}
button:disabled{color:#728386;background:transparent;cursor:default;border-color:var(--line)}
#next:not(:disabled){background:var(--accent);color:white;border-color:var(--accent)}
#next:not(:disabled):hover{background:var(--deep)}
:focus-visible{outline:3px solid #235fa2;outline-offset:3px}
header a{color:white;text-decoration:none}header a:hover{text-decoration:underline}
.lab{scroll-margin-top:18px}
.lab select{width:min(320px,100%);min-width:0;text-overflow:ellipsis}
.controls{margin:16px 0 10px}.buttons{display:flex;gap:8px}
#reset{border-color:transparent;background:none;padding-inline:4px;color:var(--accent)}
#reset:disabled{color:#728386}#reset:not(:disabled):hover{text-decoration:underline}
#progress{height:4px;background:#dce9e5;margin-bottom:16px}
#bar{height:100%;background:var(--accent)}
#snapshot{font-size:16px}
#snapshot p{margin:7px 0}
#snapshot b{color:var(--accent);margin-right:10px;font-size:.9em}
#state{font-size:14px;font-weight:600;color:var(--accent)}
#snapshot[data-state="等待"] #state{color:#864d0d}
#snapshot[data-state="结束"] #state{color:var(--muted)}
#basis,#goal-line{font-size:15px}#goal-line{color:var(--muted)}
dl{margin:14px 0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));background:white;border:1px solid var(--line);border-radius:8px;overflow:hidden}
dl div{padding:10px 14px}
dl div+div{border-left:1px solid var(--line)}
dt{font-size:13px;color:var(--muted)}
dd{margin:2px 0 0;font-weight:600}
.lab code{padding:0;background:none;font-size:13px}
#snapshot[data-blocked="true"] .execution{background:#fff0de}
#snapshot[data-blocked="true"] .execution :is(dt,dd,code){color:#88440a}
#answer-line{min-height:3.2em}
.metrics{grid-template-columns:repeat(4,minmax(0,1fr));text-align:center}
.metrics div{padding:10px 4px}
.metrics dd{font-size:18px}
.lab .details{display:flex;flex-wrap:wrap;gap:2px 18px;align-items:center}
.lab label{display:inline-flex;align-items:center;gap:6px;color:var(--muted);cursor:pointer;padding-block:6px;font-size:14px}
.lab input{width:16px;height:16px;accent-color:var(--accent);margin:0}
@media(min-width:980px){figure{margin-inline:-44px}}
@media(max-width:670px){
 body{font-size:16.8px;line-height:1.89}
 main,header div,footer div{width:calc(100% - 36px)}header,footer{font-size:12px}
 main{margin-top:32px}h1{margin-bottom:26px}h2{gap:9px;margin:36px 0 16px;padding-top:21px}
 table{font-size:13px;min-width:390px}td,th{padding:9px 7px}td:first-child{min-width:58px}
 blockquote{padding:9px 13px}pre{font-size:13px;padding:16px}
 figure{overflow-x:auto}figure img{min-width:610px}figcaption{font-size:13px}
 .lab{padding:15px;margin-inline:-5px}.lab h3{font-size:18px}
 .lab select{width:100%}.controls{gap:6px;margin-block:10px}
 .buttons{gap:6px}button{padding-inline:9px}
 #snapshot,#basis{font-size:15px}
 dl div{padding:8px 9px}dt,.lab code{font-size:12px}
 .metrics dd{font-size:16px}.metrics div{padding:8px 2px}
 .lab .details{gap:2px 11px}
}
@media(max-width:530px){.buttons{width:100%}#reset{margin-right:auto}}
@media(max-width:380px){header a{display:none}.metrics{grid-template-columns:1fr 1fr}
 .metrics div:nth-child(3){border-left:0}.metrics div:nth-child(n+3){border-top:1px solid var(--line)}}
@media print{
 header,footer,.lab{display:none}main{width:100%;margin:0}body{font-size:11pt}
 h1,h2,h3{break-after:avoid}pre,figure,blockquote,tr{break-inside:avoid}
 h1{font-size:22pt}h2{font-size:16pt;margin-top:22px;padding-top:16px}
 pre{white-space:pre-wrap;font-size:9pt;background:#f4f7f6;color:var(--ink);overflow:visible}
 figure,.table{margin-inline:0;overflow:visible}figure img,table{width:100%;min-width:0}
 td,th{font-size:9pt;padding:6px}a{color:inherit;text-decoration:none}
}
"""

LAB = """
<section class="lab" id="replay" aria-labelledby="replay-title" hidden>
  <div class="row">
    <h3 id="replay-title">逐步回放</h3>
    <select id="scenario" aria-label="选择回放场景">OPTIONS</select>
  </div>
  <div class="row controls">
    <small id="counter"></small>
    <div class="buttons">
      <button id="reset">回到开头</button>
      <button id="prev">上一步</button>
      <button id="next">下一步</button>
    </div>
  </div>
  <div id="progress" aria-hidden="true"><div id="bar"></div></div>
  <div class="row">
    <small id="turn"></small>
    <label><input id="hide-reply" type="checkbox">隐藏答复</label>
  </div>
  <div id="snapshot" aria-live="polite" aria-atomic="true">
    <p id="goal-line"><b>最初诉求</b><span id="goal"></span></p>
    <p><b>用户</b><span id="user"></span></p>
    <p><b>已有依据</b><span id="basis"></span></p>
    <dl>
      <div><dt>动作提议</dt><dd id="proposal"></dd><dd><code id="proposal-id"></code></dd></div>
      <div class="execution"><dt>程序执行</dt><dd id="action"></dd><dd><code id="action-id"></code></dd></div>
    </dl>
    <p><b>本步结果</b><span id="observation"></span></p>
    <p id="answer-line"><b>机器人</b><span id="reply"></span></p>
    <div class="row"><strong id="state"></strong><small>本次回放累计</small></div>
    <dl class="metrics">
      <div><dt>查订单</dt><dd id="order-queries"></dd></div>
      <div><dt>查物流</dt><dd id="logistics-queries"></dd></div>
      <div><dt>调用提交</dt><dd id="writes"></dd></div>
      <div><dt>新增申请</dt><dd id="rows"></dd></div>
    </dl>
    <small class="details">
      <span id="order"></span><span id="waybill"></span><span id="receipt"></span>
    </small>
  </div>
</section>
<noscript><p>请在浏览器中启用 JavaScript 查看逐步回放。也可以使用配套 Python 脚本查看相同的记录。</p></noscript>
<script>
(() => {
  const cases = SNAPSHOTS;
  const names = {
    ask_order: '核对订单', query_order: '查订单', ask_waybill: '核对运单',
    query_logistics: '查物流', ask_time: '追问最晚使用时间', offer: '询问是否需要催单',
    workflow: '进入催发货流程', answer: '给出答复', submit_reminder: '直接提交申请',
    blocked: '拦截提议', confirm: '工作流处理用户回答', '—': '由工作流接手'
  };
  const states = {继续: '继续选择下一步', 等待: '等待用户回答', 结束: '本轮结束'};
  const get = id => document.getElementById(id);
  const show = (id, value) => { get(id).textContent = value; };
  const select = get('scenario');
  const hideReply = get('hide-reply');

  // 只展示执行这一步之前已有的事实，不把下一步的查询结果提前交给读者。
  function basis(events, index) {
    const row = events[index];
    const last = events.slice(0, index).reverse().find(event =>
      ['query_order', 'query_logistics', 'workflow'].includes(event.action));
    const facts = [last ? last.observation :
      (row.order_no ? '已核对订单 ' + row.order_no : '有两笔候选订单，还没确定是哪一笔')];
    if (row.deadline != null) facts.push('周五 ' + row.deadline + ' 点要用');
    return facts.join(' · ');
  }

  function draw(i) {
    const events = cases[select.value], e = events[i];
    const sameTurn = i > 0 && events[i - 1].turn_id === e.turn_id;
    show('counter', '规则模拟 · 第 ' + (i + 1) + ' / ' + events.length + ' 步');
    get('bar').style.width = (i + 1) * 100 / events.length + '%';
    get('reset').disabled = get('prev').disabled = i === 0;
    get('next').disabled = i === events.length - 1;
    get('prev').onclick = () => draw(i - 1);
    get('next').onclick = () => draw(i + 1);
    show('turn', '第 ' + e.turn_id + ' 轮' + (sameTurn ? ' · 沿用本轮原话' : ''));
    get('goal-line').hidden = e.turn_id === events[0].turn_id;
    show('goal', events[0].user);
    show('user', e.user);
    show('basis', basis(events, i));
    for (const field of ['proposal', 'action']) {
      show(field, names[e[field]] || e[field]);
      show(field + '-id', e[field]);
    }
    show('observation', e.observation);
    const renderReply = () => show('reply', hideReply.checked ? '答复已隐藏' :
      (e.reply || '这一步没有新答复。'));
    hideReply.onchange = renderReply;
    renderReply();
    show('state', states[e.step]);
    get('snapshot').dataset.state = e.step;
    get('snapshot').dataset.blocked = String(e.action === 'blocked');
    show('order-queries', e.order_queries + ' 次');
    show('logistics-queries', e.logistics_queries + ' 次');
    show('writes', e.writes + ' 次');
    show('rows', e.rows + ' 条');
    show('order', '订单号　' + (e.order_no || '—'));
    show('waybill', '运单号　' + (e.logistics_no || '—'));
    show('receipt', '受理回执　' + (e.receipt_id || '—'));
  }
  select.onchange = get('reset').onclick = () => draw(0);
  select.value = 'shipped';
  draw(Math.max(0, cases.shipped.findIndex(e => e.action === 'workflow')));
  get('replay').hidden = false;
})();
</script>
"""


def replay_panel():
    """网页切换 Python 程序生成的快照，提议和执行都来自原始回放。"""
    runs = {key: replay(key) for key in CASES}
    data = json.dumps(runs, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    options = "".join(f'<option value="{escape(key)}">{escape(key)} · {escape(label)}</option>'
                      for key, label in CASES.items())
    return LAB.replace("OPTIONS", options).replace("SNAPSHOTS", data)


def embed_svg(match):
    image = (ROOT / match[1]).read_bytes()
    return 'src="data:image/svg+xml;base64,' + base64.b64encode(image).decode("ascii") + '"'


def render(source):
    article = markdown.markdown(source, extensions=["tables", "fenced_code"])
    if article.count(MARKER) != 1:
        raise ValueError(f"正文应有一处独立的 {MARKER} 标记")
    article = article.replace("<h1>12｜", "<h1>")
    article = re.sub(r"<h2>([1-9])\. ", r'<h2 id="ch\1"><span>0\1</span> ', article)
    article = article.replace("<table>", '<div class="table"><table>').replace("</table>", "</table></div>")
    article = re.sub(r'(?s)<p>(<img [^>]+>)</p>(?:\s*<p><em>(.*?)</em></p>)?',
                     r"<figure>\1<figcaption>\2</figcaption></figure>", article)
    article = re.sub(r'src="([^"]+\.svg)"', embed_svg, article)
    article = article.replace(MARKER, replay_panel())
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title><style>{CSS}</style></head><body>
<header id="top"><div>智能语音 Agent 开发实战<span>能办事　/　第 12 讲</span><a href="#replay">逐步回放 ↓</a></div></header>
<main>{article}</main>
<footer><div>第 12 讲　Agent<a href="#top">返回开头 ↑</a></div></footer>
</body></html>"""


def build():
    OUTPUT.write_text(render(SOURCE.read_text(encoding="utf-8")), encoding="utf-8")


if __name__ == "__main__":
    build()
