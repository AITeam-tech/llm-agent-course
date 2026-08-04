# Agent 短期记忆 Demos

每个 Demo 都有独立的后端入口、页面、端口和说明文档，可以单独启动和阅读：

1. [Demo 01｜没有记忆的客服](demo01-stateless-chat/README.md)：每次只向模型发送当前消息。
2. [Demo 02｜能接上话的客服](demo02-in-memory-checkpoint/README.md)：用 `MessagesState` 追加消息，用 `InMemorySaver` 按 `thread_id` 恢复会话。

## 环境

- Python 3.11+
- `uv`
- 调用 Qwen 时需在 `.env` 中配置 `DASHSCOPE_API_KEY`，真实 Key 不得提交

未配置 Key 时应用会直接启动失败，不提供本地回退模型。

## 安装与启动

```bash
uv sync
cp .env.example .env
```

然后按各 Demo README 中的命令单独启动。

## 验证

```bash
uv run pytest
uv run python -m compileall src tests
```
