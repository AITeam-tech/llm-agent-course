# 电商客服上下文组织与裁剪

本模块对应两讲递进式实战课：第 07 讲让模型只看到当前任务需要的信息；第 08 讲在长对话中裁剪重复、过期和无关内容，同时保留可继续办理任务的已确认事实。`ch01/realtime-voice-agent` 在每轮调用 LLM 前使用它组织消息。

模块不包含任何订单、会话、录音、转写或工具结果样本。报告只处理你提供的脱敏实测记录；真实测试数据保存在仓库外的 `testdata/*.json` 或其他受控位置。

## 运行

需要 Python 3.9–3.13。在本项目目录创建环境并安装本模块，不依赖兄弟项目：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m context_course lesson07 --input /absolute/path/to/sanitized-session.json
python -m context_course lesson08 --input /absolute/path/to/sanitized-session.json --report reports/token-comparison.json
```

`lesson07` 会同时打印 `raw_messages`、`context_messages`、任务状态、结构化会话摘要、关键历史、工具结果、冲突和被排除信息；`lesson08` 会生成原始、组织后、裁剪后三份 messages 的教学 Token 对比，以及可选的真实 usage/成本/验收标签报告。记录格式见 [testdata/README.md](testdata/README.md)。

## 在线第 06 讲：文本请求投影

新版在线定稿将上下文组织编为第 06 讲，现有 `lesson07` / `lesson08` 命令保留历史名称。[第 06 讲正文](docs/06-让每次调用只看到当前任务需要的信息——上下文组织.md)配套的 `context_course.request_projection.build_text_request` 是独立的可调用函数；它没有替换原有命令中的组装器。

宿主取得 `context_snapshot`，完成证据和记忆的权限、对象、用途及时效筛选后，可调用：

```python
from context_course.request_projection import build_text_request

messages = build_text_request(
    context_snapshot,
    selected_tools=selected_tool_evidence,
    selected_memories=selected_memory_references,
)
```

这些变量必须来自宿主处理后的记录；没有相关材料时显式传空列表。函数将稳定规则放入 `system`，将动态材料作为参考数据，并保留本轮输入在最后；不执行模型请求、鉴权、记忆检索或业务操作。仅接受 `user` / `assistant` 文本历史，工具调用与结果的配对消息由原工具编排器处理。`can_execute_pending_action()` 只表示对象一致性，不构成完整业务授权。

## 验收

- 重复或停顿转写不会重复进入历史窗口。
- 输入记录明确标注的任务状态、确认事实和有效工具结果会进入模型上下文；候选订单不会冒充确认订单。
- 新候选订单会成为当前焦点；只有宿主明确标注为更正当前焦点时，模块才记录订单冲突。待办动作必须在焦点订单核验完成后才能由宿主执行。
- 长对话裁剪后会保留系统规则、结构化会话摘要、当前状态和有效工具结果。
- 冲突订单候选不会覆盖已确认订单，而是要求宿主复核。
- 报告不对未提供的 usage、价格、验收标签或业务正确性作结论。
