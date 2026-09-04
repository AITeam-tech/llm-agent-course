# 电商客服长期记忆 Demo

这是一个独立的端到端 Demo：LangGraph + PostgreSQL 保存短期会话，应用层提取稳定用户偏好，Mem0 OSS 通过 Elasticsearch 保存和检索长期记忆。

## 数据边界

- 长期记忆只保存颜色、尺码、配送和口味等稳定偏好。
- 订单、支付、退款、库存和物流状态只来自业务工具。
- 所有 ES 查询在检索阶段按 `user_id` 过滤。
- Mem0 使用 `infer=False`，候选提取和业务过滤由应用显式控制。
- 订单业务路由使用 Qwen Function Calling；模型选择工具和查询参数，应用注入当前 `user_id` 后执行。
- Mem0 的本地运行历史写入 `.data/mem0-history.db`，它是内部运行文件，不是业务记忆表，也不会提交。

## 环境要求

- Python 3.11+
- `uv`
- 可访问的 PostgreSQL
- Elasticsearch 8.x
- OpenAI-compatible 的 Qwen LLM 和 Embedding 服务

先根据 `.env.example` 补齐本机 `.env`。以下变量必须填写：

```text
LLM_API_KEY
LLM_BASE_URL
LLM_MODEL_ID
ELASTICSEARCH_URL
ELASTICSEARCH_USERNAME
ELASTICSEARCH_PASSWORD
POSTGRES_HOST
POSTGRES_DB
POSTGRES_USER
POSTGRES_PASSWORD
```

`.env` 中的每个配置项都必须显式赋值，应用代码不提供默认值。`__SET_LOCALLY__` 是待填写标记，保留该标记时服务会拒绝启动。

当前索引固定为 `long-term-memory-v1`，Embedding 固定为 `qwen3.7-text-embedding` 和 1024 维。修改模型或维度后必须创建新索引并全量重建，不能混用旧向量。

## 安装和启动

在本目录运行：

```bash
uv sync
uv run python -m long_term_memory_demo.server
```

浏览器访问：<http://127.0.0.1:8010>

聊天消息由 PostgreSQL checkpoint 保存。页面会记住当前用户和 Thread ID，并在刷新后
通过 `/api/history` 恢复该会话的消息；切换 Thread ID 会加载对应的独立短期会话。

服务启动时会：

1. 校验环境变量；
2. 创建或校验 Elasticsearch 索引；
3. 初始化 Mem0 内部历史文件；
4. 运行 `PostgresSaver.setup()`；
5. 启动 FastAPI。

缺少必需配置时直接启动失败，不回退到内存或伪造模型。

## API

### 对话

```http
POST /api/chat
Content-Type: application/json

{
  "user_id": "customer-1001",
  "thread_id": "session-a",
  "message": "我喜欢黑色衣服，平时穿 L 码"
}
```

### 查询长期记忆

```http
GET /api/memories?user_id=customer-1001
```

### 删除长期记忆

```http
DELETE /api/memories/{memory_id}?user_id=customer-1001
```

## 演示流程

1. 使用 `session-a` 表达“我喜欢黑色衣服，平时穿 L 码，偏好菜鸟驿站取件”。
2. 点击“新会话”，在新的 thread 中请求推荐，观察召回结果。
3. 输入“我现在改穿 M 码”，确认尺码记忆原 ID 更新为 M。
4. 输入“删除我的配送偏好”，确认配送记忆消失。
5. 输入“订单 ORD-2026-002 已经退款了吗”，确认回复使用业务系统结果且不新增记忆。
6. 切换用户 ID，确认无法读取前一个用户的记忆。

教学订单数据包含 `ORD-2026-001`、`ORD-2026-002` 和 `ORD-2026-003`。使用默认用户
`customer-1001` 输入“昨天买的鞋怎么还不发货”，会按当前日期和商品名称自动匹配
`ORD-2026-003`，无需用户先提供订单号；其他用户无法查询这笔订单。

## 验证

```bash
uv run pytest
uv run python -m compileall src tests
```

仓库密钥扫描在仓库根目录执行：

```bash
pre-commit run --all-files
```
