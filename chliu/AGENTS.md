# chliu 项目规则

## 目标

本项目是“上下文组织与上下文裁剪”两讲的可复用 Python 模块。它由 `ch01/realtime-voice-agent` 导入；本项目不运行独立的客服服务。

## 运行

在本目录执行：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m context_course lesson07 --input testdata/voice-session.json
python -m context_course lesson08 --input testdata/voice-session.json --report reports/token-comparison.json
```

项目没有必需的在线服务或 API Key。测试输入只接受用户提供或实际运行导出的脱敏记录；不得在仓库中编造订单、会话、转写、工具结果或评测期望。`.env` 只用于本机可选配置，不得提交。

## 课程边界

- 第 07 讲将系统规则、当前转写、任务状态、结构化会话摘要、关键历史和有效工具结果组织为同一份模型消息；订单候选不能替代真实订单工具确认的事实。
- 当用户报出另一笔订单时，候选订单成为当前焦点但不与既有确认订单自动冲突；只有宿主明确标记为更正当前焦点时才记录冲突。改派等后续动作必须等焦点订单完成工具核验后才能执行。
- 第 08 讲只裁剪可证明无关、重复或过期的信息；输入记录中标为已确认的事实、未完成任务和仍有效的工具结果必须保留，历史窗口不能删除它们。
- Token 统计默认是确定性的教学估算；只有实测记录提供供应商 usage 和用户确认的单价时才计算成本，且不得把估算当作任意云模型账单。
- 课程报告必须由 `context_course` 命令基于用户提供的实测记录生成，不能手写或伪造结果。
- 回放对比固定输出 `raw_messages`、`context_messages` 和 `pruned_messages`；三者分别表示原始请求、可信上下文请求和裁剪后请求，不能用其中任意一项代替真实模型质量结论。

## 文章与请求投影

- 在线讲次编号与历史 CLI 名称分开说明；引用 API 时以当前实现为准，不能把旧命令的输出描述成新投影函数已经接入。
- `can_execute_pending_action()` 只检查动作与确认对象、当前焦点的一致性，不构成权限、业务条件、时效或用户确认检查。文章与宿主接入均不得把它作为完整授权。
- 区分订单号、运单号、当前焦点与曾确认对象；确认对象不代表旧业务状态仍然有效。工具结果需要宿主检查来源、对象和时效，异步结果还需检查当前任务版本。
- `request_projection.build_text_request()` 仅投影文本请求：稳定规则放在 system，动态材料保留数据性质。它接受宿主已筛选的工具依据与长期记忆，不执行鉴权、召回或业务操作，不替代 Tool Calling 配对消息和原有组装器。
