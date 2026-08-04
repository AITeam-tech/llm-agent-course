# Demo 01｜没有记忆的客服

这个 Demo 只把当前用户消息交给 Qwen，不读取、不合并、也不保存任何历史消息。它对应课程中“模型为什么会忘记上一句话”的基线场景。

## 启动

在 `demos/` 目录执行：

```bash
uv sync
uv run uvicorn short_memory_demos.demo01_stateless_chat.app:app --port 8001
```

打开 <http://127.0.0.1:8001>。先发送“为什么我的订单还不发货？”，再发送“20260001”。右侧“本次模型上下文”在第二轮只会出现订单号。
