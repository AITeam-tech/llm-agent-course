# Agent 短期记忆 Demos

每个 Demo 都有独立的 `server.py`、后端入口、页面和固定端口，可以单独启动：

1. [Demo 01｜没有记忆的客服](src/short_memory_demos/demo01_stateless_chat/server.py)：每次只向模型发送当前消息。
2. [Demo 02｜能接上话的客服](src/short_memory_demos/demo02_in_memory_checkpoint/server.py)：用 `MessagesState` 追加消息，用 `InMemorySaver` 按 `thread_id` 恢复会话。
3. [Demo 03｜重启后还能接上话的客服](src/short_memory_demos/demo03_postgres_checkpoint/server.py)：用 PostgreSQL `PostgresSaver` 保存 checkpoint，服务重启后仍能恢复同一 thread。
4. [Demo 04｜对话很长也不用全部发送](src/short_memory_demos/demo04_context_compression/server.py)：接着 Demo 03 的 PostgreSQL checkpoint，使用 `SummarizationMiddleware` 以摘要替换旧消息并保留最近窗口。

## 环境

- Python 3.11+
- `uv`
- 调用 Qwen 时需在 `.env` 中配置 `DASHSCOPE_API_KEY`，真实 Key 不得提交
- Demo 03 和 Demo 04 连接 `llm-agent-course.rwlb.rds.aliyuncs.com:5432`，需在 `.env` 中填写 `POSTGRES_DB`、`POSTGRES_USER` 和 `POSTGRES_PASSWORD`

真实 Key、数据库账号和密码不得提交。缺少所需配置时应用会直接启动失败，不提供本地回退模型或内存数据库。

## 安装与启动

```bash
uv sync
cp .env.example .env
```

在第一个终端启动 Demo 01：

```bash
uv run python -m short_memory_demos.demo01_stateless_chat.server
```

打开 <http://127.0.0.1:8001>。先发送“为什么我的订单还不发货？”，再发送“20260001”。右侧“本次模型上下文”在第二轮只会出现订单号。

在第二个终端启动 Demo 02：

```bash
uv run python -m short_memory_demos.demo02_in_memory_checkpoint.server
```

打开 <http://127.0.0.1:8002>。保持用户 ID 和 Session ID 不变，依次发送上述两条消息，右侧会出现恢复后的完整消息。更换任意一个 ID 可验证会话隔离，重启进程可验证内存状态会丢失。

在第三个终端启动 Demo 03：

```bash
uv run python -m short_memory_demos.demo03_postgres_checkpoint.server
```

打开 <http://127.0.0.1:8003>。首次启动会调用 `PostgresSaver.setup()` 创建 checkpoint 表，因此数据库账号需要建表权限。`POSTGRES_DB` 必须填写管理员实际分配的数据库名，不做默认猜测。示例根据当前实例能力设置 `sslmode=prefer`；生产实例支持 TLS 时，应把 `POSTGRES_SSLMODE` 改为 `require` 或更严格的校验模式。

保持用户 ID 和 Session ID 不变，先发送“为什么我的订单还不发货？”，再发送“20260001”。停止服务并重新执行启动命令，然后发送“我刚才提供的订单号是什么？”。右侧仍会显示重启前后的完整消息，说明新进程通过 PostgreSQL 和原 `thread_id` 恢复了 checkpoint。

Demo 03 只使用 `PostgresSaver` 自动维护的 `checkpoint_migrations`、`checkpoints`、`checkpoint_blobs` 和 `checkpoint_writes` 四张内部表，不额外创建订单表、用户表或消息表。

在第四个终端启动 Demo 04：

```bash
uv run python -m short_memory_demos.demo04_context_compression.server
```

Demo 04 使用与 Demo 03 相同的 PostgreSQL checkpoint schema 和 `thread_id` 规则。可以先在 Demo 03 使用某个用户 ID、Session ID 完成几轮对话，再用相同 ID 打开 Demo 04 继续追问；Demo 04 会恢复已有消息，并在模型上下文超过约 120 token 或 6 条消息时由 LangChain `SummarizationMiddleware` 调用 Qwen 生成摘要，同时保留最近 2 条原文。

摘要触发后，中间件会用摘要消息覆盖 checkpoint 当前 state 中的旧消息。页面会播放“恢复旧 state、摘要早期消息、替换 messages、保存新 checkpoint”的四步动画；左侧显示压缩后的 checkpoint 消息，右侧显示本轮模型使用的“摘要 + 最近窗口”。页面中的 token 是近似值，不等同于 Qwen 的计费 token。

## 验证

```bash
uv run pytest
uv run python -m compileall src tests
```
