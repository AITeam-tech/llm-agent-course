# Agent 短期记忆 Demos

这个项目只演示核心会话内容的保存、隔离、持久化和压缩，不维护订单号、流程阶段、审批结果等额外会话状态。

页面提供四种模式：

1. 无记忆客服：每次只向模型发送当前消息。
2. LangGraph 内存会话：用 `MessagesState` 追加消息，用 `InMemorySaver` 按 `thread_id` 恢复会话。
3. MySQL 会话消息：把同样的消息列表持久化到 MySQL。
4. LangGraph Checkpoint：使用 `MessagesState` 与 MySQL Checkpointer 保存消息，达到阈值后生成滚动摘要。

## 环境

- Python 3.11+
- `uv`
- Demo 3 和 Demo 4 需要 MySQL 8
- 调用 Qwen 时需在 `.env` 中配置 `DASHSCOPE_API_KEY`，真实 Key 不得提交

未配置 Key 时，项目使用本地回退回复和本地摘要，仍可观察会话隔离与压缩结果。

## 安装与启动

```bash
uv sync
cp .env.example .env
docker compose up -d
uv run python -m short_memory_demos
```

只运行 Demo 1 和 Demo 2 时不需要启动 MySQL；填写 `.env` 中的 Key 即可调用 Qwen。

打开 <http://127.0.0.1:8000>。

先发送“为什么我的订单还不发货？”，再发送“20260001”。Demo 1 第二轮只能看到编号；Demo 2 使用同一个用户 ID 和 Session ID 时能恢复第一轮消息。更换其中任意一个 ID 可以观察会话隔离；重启服务后，Demo 2 的内存会话会丢失。Demo 3 和 Demo 4 继续演示持久化与摘要压缩。

## 验证

```bash
uv run pytest
uv run python -m compileall src tests
```
