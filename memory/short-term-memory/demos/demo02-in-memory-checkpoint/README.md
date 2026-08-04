# Demo 02｜能接上话的客服

这个 Demo 用 `MessagesState` 定义消息的追加规则，用 `InMemorySaver` 按 `thread_id` 保存和恢复图状态。它对应课程中“先在内存里把对话接起来”的可运行实现。

## 启动

在 `demos/` 目录执行：

```bash
uv sync
uv run uvicorn short_memory_demos.demo02_in_memory_checkpoint.app:app --port 8002
```

打开 <http://127.0.0.1:8002>。保持用户 ID 和 Session ID 不变，依次发送“为什么我的订单还不发货？”和“20260001”，右侧会出现恢复后的完整消息。更换任意一个 ID 可验证会话隔离，重启进程可验证内存状态会丢失。
