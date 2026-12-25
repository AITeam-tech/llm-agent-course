"""从模拟电话生成独立的离线回放网页，只依赖 Python 标准库。"""

import json
from pathlib import Path

from workflow_demo import CASES, replay


CSS = """
:root{--ink:#20343b;--deep:#103c44;--muted:#4c656b;--accent:#096e63;--line:#d7e6e2;--wash:#f0f7f5}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:white;font:18px/1.94 "PingFang SC","Microsoft YaHei","Noto Sans CJK SC",system-ui,sans-serif;overflow-wrap:anywhere;-webkit-font-smoothing:antialiased}
main{width:min(790px,100% - 48px);margin-inline:auto}
.row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
main{margin-top:54px}
h1,h2,h3,strong{color:var(--deep)}
h1,h2,h3{line-height:1.45;text-wrap:balance;letter-spacing:-.015em}
h1{font-size:clamp(28px,4.4vw,39px);margin:0 0 32px}
.lab{padding:20px 24px;margin:30px 0;border:1px solid #c3dcd6;border-radius:12px;font-size:15px;line-height:1.6;font-variant-numeric:tabular-nums;color:var(--deep);background:#f6faf9}
.lab h3{margin:0;font-size:20px}.lab small{font-size:13px;color:var(--muted)}
select,button{font:inherit;font-weight:500;padding:6px 12px;min-height:40px;color:var(--deep);background:white;border:1px solid #adcac4;border-radius:6px;cursor:pointer}
select{font-size:16px;min-width:144px}
button:not(:disabled):hover,select:hover{border-color:var(--accent);background:#e7f2ee}
button:disabled{color:#728386;background:transparent;cursor:default;border-color:var(--line)}
#next:not(:disabled){background:var(--accent);color:white;border-color:var(--accent)}
#next:not(:disabled):hover{background:var(--deep)}
:focus-visible{outline:3px solid #235fa2;outline-offset:3px}
.controls{margin:15px 0 10px}.buttons{display:flex;gap:8px}
#reset{border-color:transparent;background:none;padding-inline:3px;color:var(--accent)}
#reset:disabled{color:#728386}#reset:not(:disabled):hover{text-decoration:underline}
#progress{height:4px;background:#dce9e5;margin-bottom:17px}
#bar{height:100%;background:var(--accent)}
.scene{font-size:16px;min-height:116px}
.scene p{margin:7px 0}.scene b{color:var(--accent);margin-right:12px}
.scene div{font-size:14px;color:var(--muted)}
.metrics{display:grid;grid-template-columns:1fr 1fr 1.15fr;margin:12px 0;background:white;border:1px solid var(--line);border-radius:7px}
.metrics div{padding:12px 6px;text-align:center}
.metrics div+div{border-left:1px solid var(--line)}
dt{font-size:14px;color:var(--muted)}dd{margin:3px 0 0;font-size:19px;font-weight:600}
.lab [data-pending=true] .receipt{background:#fff3df;color:#854608}
.lab [data-pending=true] .receipt dt{color:inherit}
#contrast{margin:10px 0;color:#814314}
.details{display:flex;flex-wrap:wrap;gap:4px 18px}
@media(max-width:670px){
 main{width:calc(100% - 36px);margin-top:24px}body{font-size:16px}
 .lab{padding:15px;margin-inline:-5px}.lab h3{font-size:18px}
 .scene{font-size:15px;min-height:145px}
 .buttons{gap:5px}.controls{gap:5px}button{padding-inline:9px}
 dt{font-size:12px}dd{font-size:16px}.metrics div{padding:10px 2px}
}
@media(max-width:425px){.controls small{width:100%}.buttons{width:100%}#reset{margin-right:auto}}
"""

LAB = """
<section class="lab" hidden aria-labelledby="replay-title">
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
  <div id="progress"><div id="bar"></div></div>
  <div id="snapshot" aria-live="polite" aria-atomic="true">
    <div class="scene">
      <div id="step"></div>
      <p><b>事件</b><span id="event"></span></p>
      <p><b>答复</b><span id="reply"></span></p>
    </div>
    <dl class="metrics">
      <div><dt>调用提交接口</dt><dd id="writes"></dd></div>
      <div><dt>后台新增申请</dt><dd id="rows"></dd></div>
      <div class="receipt"><dt>应用收到的回执</dt><dd id="receipt"></dd></div>
    </dl>
    <p id="contrast">后台已有申请，应用还没收到回执。再走一步，观察申请条数和回执各有什么变化。</p>
    <small class="details">
      <span id="order"></span><span id="confirmed"></span>
      <span id="operation"></span><span id="generation"></span>
    </small>
  </div>
</section>
<script>
(() => {
  const cases = SNAPSHOTS;
  const get = id => document.getElementById(id);
  const show = (id, value) => { get(id).textContent = value; };
  const select = get('scenario');
  select.value = 'lost';
  function draw(i) {
    const events = cases[select.value], e = events[i];
    const pending = e.rows > 0 && !e.receipt_id;
    show('counter', '教学模拟 · 第 ' + (i + 1) + ' / ' + events.length + ' 步');
    get('bar').style.width = (i + 1) * 100 / events.length + '%';
    get('reset').disabled = get('prev').disabled = i === 0;
    get('next').disabled = i === events.length - 1;
    get('prev').onclick = () => draw(i - 1);
    get('next').onclick = () => draw(i + 1);
    show('step', '第 ' + e.turn_id + ' 轮 · ' + e.step);
    show('event', e.event);
    show('reply', e.reply || '这一步没有新答复。');
    show('writes', e.writes + ' 次');
    show('rows', e.rows + ' 条');
    show('receipt', e.receipt_id || (pending ? '待核实' : '—'));
    show('order', '订单号　' + (e.order_no || '—'));
    show('confirmed', '确认提交　' + (e.confirmed_turn ? '第 ' + e.confirmed_turn + ' 轮' : '—'));
    show('operation', '操作编号　' + (e.operation_id || '—'));
    show('generation', '最近播报编号　' + (e.generation_id || '—'));
    get('snapshot').dataset.pending = String(pending);
    get('contrast').hidden = !pending;
  }
  select.onchange = get('reset').onclick = () => draw(0);
  draw(Math.max(0, cases.lost.findIndex(e => e.step === '待核实')));
  document.querySelector('.lab').hidden = false;
})();
</script>
"""


def replay_panel():
    """网页只切换快照，不在浏览器里重新实现状态转换。"""
    rows = {key: replay(key) for key in CASES}
    data = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    options = "".join(f'<option value="{key}">{label}</option>' for key, label in CASES.items())
    return LAB.replace("OPTIONS", options).replace("SNAPSHOTS", data)


def build():
    page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>第 11 讲 · 催发货工作流回放</title><style>{CSS}</style></head>
<body><main>
<h1>催发货申请，到底提交成功了吗？</h1>
<p>先看回执丢失的场景。点一次“下一步”，看看后台申请条数和应用收到的回执，哪一项变了？</p>
<noscript>请启用 JavaScript 查看回放，或运行 python3 lesson11/workflow_demo.py --case lost 查看同一组记录。</noscript>
{replay_panel()}
</main></body></html>"""
    output = Path(__file__).with_name("replay.html")
    output.write_text(page, encoding="utf-8")
    print(output)


if __name__ == "__main__":
    build()
