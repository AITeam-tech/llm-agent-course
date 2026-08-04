# Agent 短期记忆 Demos

这个项目只演示核心会话内容的保存、隔离、持久化和压缩，不维护订单号、流程阶段、审批结果等额外会话状态。

页面提供四种模式：

1. 无记忆客服：每次只向模型发送当前消息。
2. 内存会话消息：按 `user_id + session_id` 保存消息，并自动摘要较早内容。
3. MySQL 会话消息：把同样的消息列表持久化到 MySQL。
4. LangGraph Checkpoint：使用 `MessagesState` 与 MySQL Checkpointer 保存消息，达到阈值后生成滚动摘要。

## 环境

- Python 3.11+
- `uv`
- Demo 3 和 Demo 4 需要 MySQL 8
- 调用 Qwen 时需要在 `src/short_memory_demos/config.py` 本地填写 Key，真实 Key 不得提交

未配置 Key 时，项目使用本地回退回复和本地摘要，仍可观察会话隔离与压缩结果。

## 安装与启动

```bash
uv sync
docker compose up -d
uv run python -m short_memory_demos
```

打开 <http://127.0.0.1:8000>。

先发送“为什么我的订单还不发货？”，再发送“20260001”，可以观察同一会话如何接续。继续发送多轮消息后，Demo 2、Demo 3 和 Demo 4 会把较早对话压缩为摘要，并保留最近两条原始消息。

## 验证

```bash
uv run pytest
uv run python -m compileall src tests
```
