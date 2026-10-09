# chliu 项目规则

## 目标

本项目是“上下文组织与上下文裁剪”两讲的可复用 Python 模块。它由 `ch01/realtime-voice-agent` 导入；本项目不运行独立的客服服务。

## 运行

在本目录执行：

```bash
cd ..
source .venv/bin/activate
pip install -r requirements.txt
cd chliu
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

## 正文与实现一致性

- 讲解上下文裁剪时，区分历史窗口和业务状态：未标记无关的历史仍可能因窗口限制被移除；模块不会自动将历史里的地址、条件或确认提取为状态。
- `can_execute_pending_action()` 只检查动作对象与焦点、确认订单是否一致，不代表地址、权限、承运商规则等执行条件均已满足。
- 报告的默认估算包含传入的完整对象；当前组织后与裁剪后对象含 `snapshot`。正文不得将该估算差值表述为实际模型输入 Token 或费用节省，比较请求规模时须对实际 `messages` 使用相同口径。
- `ContextPruner` 的命令行回放与线上接入应分开说明；`ConversationContext.build_messages()` 只调用构建器，不自动执行裁剪器。

- 课程正文解释状态或筛选算法时，应给出连贯的输入事件、前后状态和结果解读；逐项裁剪示意必须与实际筛选顺序一致，并区分教学推演、结构检查与真实模型验收。
