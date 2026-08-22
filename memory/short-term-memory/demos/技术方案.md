# Agent 短期记忆 Demo 技术方案设计

## 1. 文档说明

本文档基于 `memory/short-term-memory/demos` 当前实现，梳理智能电商客服短期记忆的技术方案。方案以“为什么我的订单还不发货”为统一演示场景，通过四个独立 Demo 逐步回答以下问题：

1. 模型为什么无法自动记住上一轮对话；
2. 如何在同一进程内恢复同一会话；
3. 如何跨进程、跨重启持久化会话；
4. 如何在长对话中控制模型上下文规模。

本文先描述现有教学实现，再单独列出生产化改造建议，避免把 Demo 的简化设计误认为生产方案。

## 2. 目标与边界

### 2.1 建设目标

- 用可运行应用展示短期记忆从无状态到持久化、再到上下文压缩的演进过程；
- 使用 `user_id + session_id` 隔离会话，防止不同用户或不同会话串话；
- 使用统一的 Qwen 接入层和系统提示词，保证四个 Demo 的模型行为可对照；
- 让 Demo 03 和 Demo 04 共享 PostgreSQL checkpoint，使已有会话可以无缝进入压缩阶段；
- 在页面直接展示本轮模型上下文或 checkpoint 消息，便于观察状态变化。

### 2.2 非目标

- 不查询真实订单、物流或用户数据；
- 不实现长期记忆、用户画像、向量检索和跨会话召回；
- 不保存业务任务状态、人工审批状态或订单快照；
- 不提供模型或数据库的本地降级实现；
- 不把教学阈值、单进程锁和启动时建表直接作为生产配置。

## 3. 总体方案

### 3.1 技术选型

| 层次 | 选型 | 职责 |
| --- | --- | --- |
| 页面 | 原生 HTML、CSS、JavaScript | 输入会话标识和消息，展示回复及 checkpoint 状态 |
| HTTP 服务 | FastAPI + Uvicorn | 参数校验、健康检查、静态页面和聊天接口 |
| 会话编排 | LangGraph `MessagesState` / LangChain `create_agent` | 追加消息、恢复状态、执行模型调用和摘要中间件 |
| 模型接入 | `langchain_openai.ChatOpenAI` | 通过 OpenAI-compatible API 调用 Qwen |
| 进程内存储 | LangGraph `InMemorySaver` | Demo 02 的临时 checkpoint |
| 持久化存储 | PostgreSQL + `PostgresSaver` | Demo 03/04 的持久化 checkpoint |
| 上下文压缩 | `SummarizationMiddleware` | 用摘要替换较早消息并保留最近窗口 |
| 配置与依赖 | `.env` + `python-dotenv` + `uv` | 管理运行配置和 Python 3.11+ 依赖 |

### 3.2 逻辑架构

```mermaid
flowchart LR
    Browser["教学页面"] --> API["FastAPI 接口层"]
    API --> Flow["会话流程层"]
    Flow --> Model["Qwen Chat Model"]
    Flow --> Memory["InMemorySaver<br/>Demo 02"]
    Flow --> PG["PostgresSaver<br/>Demo 03 / 04"]
    Middleware["SummarizationMiddleware<br/>Demo 04"] --> Flow
    Config["环境变量配置"] --> API
    Config --> Model
    Config --> PG
```

四个 Demo 是同一问题的四个独立实现，不是同一服务中的四种运行模式。它们各自拥有 FastAPI 应用、静态页面和固定端口，因此可以并行启动并进行对照观察。

### 3.3 演进关系

| Demo | 核心机制 | 状态位置 | 可跨请求 | 可跨重启 | 长对话压缩 | 固定端口 |
| --- | --- | --- | --- | --- | --- | --- |
| Demo 01 | 每次只发送当前消息 | 无 | 否 | 否 | 否 | 8001 |
| Demo 02 | `MessagesState` + `InMemorySaver` | 当前 Python 进程 | 是 | 否 | 否 | 8002 |
| Demo 03 | `MessagesState` + `PostgresSaver` | PostgreSQL | 是 | 是 | 否 | 8003 |
| Demo 04 | `create_agent` + 摘要中间件 + `PostgresSaver` | PostgreSQL | 是 | 是 | 是 | 8004 |

## 4. 模块设计

### 4.1 公共模块

#### 配置模块 `config.py`

- 应用导入时加载 `.env`；
- `load_settings()` 校验 `DASHSCOPE_API_KEY`，并读取 Qwen Base URL 和模型名；
- `load_postgres_settings()` 校验数据库名、用户和密码；
- 使用 `psycopg.conninfo.make_conninfo` 构造连接串，避免手工处理密码中的特殊字符；
- 缺少必需配置时直接抛出 `RuntimeError`，不静默使用假配置或降级存储。

#### 模型模块 `llm.py`

`QwenClient` 统一封装 Qwen 调用：

- 使用 OpenAI-compatible 接口；
- `temperature=0`，降低教学演示的随机性；
- 每次调用都在消息前加入统一 `SYSTEM_PROMPT`；
- 明确模型没有真实订单查询能力，禁止编造订单状态、发货时间和物流信息；
- 同时提供 `reply()` 简单接口和 `chat_model` 原生 LangChain 模型，分别服务 Demo 01-03 与 Demo 04。

### 4.2 Demo 01：无状态对话

接口只接收 `message`。流程层构造仅含当前用户输入的消息列表并调用模型，不读取或写入任何历史状态。

```mermaid
sequenceDiagram
    participant U as 用户
    participant A as FastAPI
    participant F as 无状态流程
    participant M as Qwen
    U->>A: POST /api/chat {message}
    A->>F: chat_without_memory(message)
    F->>M: System Prompt + 当前消息
    M-->>F: 回复
    F-->>A: answer + 本轮 messages
    A-->>U: 响应
```

该 Demo 的关键观察结果是：第二轮只发送订单号时，模型上下文中不存在第一轮的“为什么还不发货”。

### 4.3 Demo 02：进程内会话

应用启动时创建一个 `InMemoryCheckpointChat`，其中的图和 `InMemorySaver` 在进程生命周期内持续复用。

图结构为：

```text
START -> call_model -> END
```

每次调用的处理步骤如下：

1. 服务端根据 `user_id` 和 `session_id` 生成 `thread_id`；
2. `InMemorySaver` 根据 `thread_id` 恢复旧 checkpoint；
3. `MessagesState` 的消息 reducer 追加本轮用户消息；
4. `call_model` 将完整消息历史传给 Qwen；
5. 节点只返回新增的 AI 消息；
6. reducer 合并消息，Checkpointer 保存新的完整状态。

进程重启后 `InMemorySaver` 被重新创建，所有会话随之丢失。该行为是 Demo 02 要展示的限制。

### 4.4 Demo 03：PostgreSQL 持久化会话

Demo 03 保持与 Demo 02 相同的图和消息追加语义，只把 Checkpointer 替换为 `PostgresSaver`。

```mermaid
sequenceDiagram
    participant U as 用户
    participant A as FastAPI
    participant G as LangGraph
    participant P as PostgreSQL
    participant M as Qwen
    U->>A: POST /api/chat
    A->>G: invoke(message, thread_id)
    G->>P: 读取最新 checkpoint
    P-->>G: 历史 MessagesState
    G->>G: 追加当前用户消息
    G->>M: System Prompt + 完整会话
    M-->>G: AIMessage
    G->>P: 写入新 checkpoint
    G-->>A: 完整消息状态
    A-->>U: answer + messages
```

资源生命周期设计：

- FastAPI `lifespan` 启动时读取 PostgreSQL 配置；
- `PostgresSaver.from_conn_string()` 创建连接；
- `setup()` 创建或迁移官方 checkpoint schema；
- Checkpointer 与 FastAPI 应用同生命周期；
- 应用退出时由上下文管理器关闭连接。

当前实现复用单个数据库连接，并通过进程内 `Lock` 串行执行图调用。这适合单进程教学演示，但会限制吞吐量，且不能解决多进程或多副本之间的并发写入问题。

### 4.5 Demo 04：持久化会话与上下文压缩

Demo 04 使用 `create_agent` 组合以下能力：

- 与 Demo 03 相同的 Qwen 模型和系统提示词；
- 与 Demo 03 相同的 PostgreSQL Checkpointer；
- `SummarizationMiddleware`；
- 空工具集，确保本单元只讨论短期会话记忆。

摘要策略如下：

| 配置 | 当前教学值 | 语义 |
| --- | --- | --- |
| `trigger_tokens` | 120 | 估算 token 数达到阈值时触发 |
| `trigger_messages` | 6 | 消息数达到阈值时触发 |
| `keep_messages` | 2 | 压缩后保留最近两条原文 |
| 条件关系 | OR | token 或消息数任一达到即触发 |

压缩请求的处理过程：

```mermaid
flowchart TD
    Start["收到用户消息"] --> Load["按 thread_id 恢复 checkpoint"]
    Load --> Append["追加本轮用户消息"]
    Append --> Check{"达到 token 或消息阈值？"}
    Check -- "否" --> Reply["调用 Qwen 生成回复"]
    Check -- "是" --> Summarize["调用 Qwen 更新较早对话摘要"]
    Summarize --> Replace["用摘要替换旧消息<br/>保留最近 2 条原文"]
    Replace --> Reply
    Reply --> Save["保存新的 checkpoint state"]
    Save --> View["返回压缩后的 messages 与 policy"]
```

摘要提示词要求保留用户诉求、订单号、明确约束、客服承诺和未完成问题，同时禁止补充原文不存在的事实。摘要由中间件写回当前 checkpoint，旧消息不会另存到业务表。

系统通过比较调用前后摘要消息的 ID 判断本轮是否发生压缩，而不是根据消息数量或摘要文本猜测。页面将带有 `lc_source=summarization` 标记的消息显示为 `summary` 角色。

## 5. 会话与数据设计

### 5.1 会话标识

统一的会话隔离键为：

```text
thread_id = f"{user_id}:{session_id}"
```

- `user_id` 用于隔离不同用户；
- `session_id` 用于隔离同一用户的不同会话；
- 两者去除首尾空白后均不能为空；
- Demo 03 和 Demo 04 必须保持完全相同的生成规则和默认 checkpoint namespace。

当前拼接方式适用于受控教学输入。生产环境应使用不可歧义的编码方式或独立字段，并由认证上下文生成 `user_id`，不能直接信任客户端自报身份。

### 5.2 消息模型

流程内部使用 LangChain `BaseMessage` / LangGraph `MessagesState`。HTTP 响应转换为页面所需的简单结构：

```json
{
  "role": "user | assistant | system | summary",
  "content": "消息正文"
}
```

`summary` 是页面展示角色，不是用户输入角色；它由中间件消息的元数据推导得到。

### 5.3 PostgreSQL 数据边界

Demo 03/04 只使用 `PostgresSaver` 官方维护的表：

- `checkpoint_migrations`；
- `checkpoints`；
- `checkpoint_blobs`；
- `checkpoint_writes`。

不额外创建订单表、用户表、摘要表或原始消息表。Demo 04 对 checkpoint 当前 state 的压缩是覆盖式状态演进，不提供原始全文审计能力。

## 6. 接口设计

### 6.1 通用接口

`GET /`

- 返回当前 Demo 的静态教学页面。

`GET /api/health`

- Demo 01/02 返回 `{"ok": true, "demo": "demo0x"}`；
- Demo 03/04 额外返回 `"storage": "postgresql"`。

当前健康检查只表示 FastAPI 路由可访问，不执行 Qwen 或 PostgreSQL 深度探测。

### 6.2 聊天接口

`POST /api/chat`

Demo 01 请求：

```json
{
  "message": "为什么我的订单还不发货？"
}
```

Demo 02/03/04 请求：

```json
{
  "user_id": "customer-1001",
  "session_id": "shipping-01",
  "message": "订单号是 20260001。"
}
```

Demo 01/02/03 响应：

```json
{
  "answer": "模型回复",
  "messages": [
    {"role": "user", "content": "消息"},
    {"role": "assistant", "content": "回复"}
  ]
}
```

Demo 04 响应：

```json
{
  "messages": [
    {"role": "summary", "content": "较早对话摘要"},
    {"role": "user", "content": "最近消息"},
    {"role": "assistant", "content": "模型回复"}
  ],
  "policy": {
    "trigger_tokens": 120,
    "trigger_messages": 6,
    "keep_messages": 2
  },
  "compressed": true
}
```

校验失败统一返回 HTTP 400。FastAPI/Pydantic 无法解析请求结构时使用框架默认的 HTTP 422。

### 6.3 清空接口

仅 Demo 04 提供 `POST /api/reset`：

```json
{
  "user_id": "customer-1001",
  "session_id": "shipping-01"
}
```

接口调用 `delete_thread(thread_id)`，只清除目标 thread，不影响其他用户和会话。

## 7. 配置、部署与启动

### 7.1 配置契约

| 环境变量 | 必需 | 使用范围 | 说明 |
| --- | --- | --- | --- |
| `DASHSCOPE_API_KEY` | 是 | 全部 Demo | Qwen API 凭据 |
| `QWEN_BASE_URL` | 否 | 全部 Demo | OpenAI-compatible 服务地址 |
| `QWEN_MODEL` | 否 | 全部 Demo | 默认 `qwen-plus` |
| `POSTGRES_HOST` | Demo 03/04 | Demo 03/04 | PostgreSQL 地址 |
| `POSTGRES_PORT` | Demo 03/04 | Demo 03/04 | 默认 5432 |
| `POSTGRES_DB` | Demo 03/04 | Demo 03/04 | 必须显式填写 |
| `POSTGRES_USER` | Demo 03/04 | Demo 03/04 | 必须显式填写 |
| `POSTGRES_PASSWORD` | Demo 03/04 | Demo 03/04 | 必须显式填写 |
| `POSTGRES_SSLMODE` | Demo 03/04 | Demo 03/04 | 按目标实例能力设置 |
| `LANGGRAPH_STRICT_MSGPACK` | 否 | checkpoint | 严格序列化配置 |

真实 `.env` 不进入版本控制。`.env.example` 只定义变量契约，不填入 API Key、数据库账号或密码。

### 7.2 运行拓扑

教学环境可在同一主机启动四个独立进程：

```text
Browser -> 127.0.0.1:8001 -> Demo 01 -> Qwen
Browser -> 127.0.0.1:8002 -> Demo 02 -> Qwen + 进程内存
Browser -> 127.0.0.1:8003 -> Demo 03 -> Qwen + PostgreSQL
Browser -> 127.0.0.1:8004 -> Demo 04 -> Qwen + PostgreSQL
```

Demo 03/04 首次启动会执行 `PostgresSaver.setup()`，数据库账号需要建表权限。生产环境应将 schema 初始化从应用启动流程移到独立迁移步骤，并给运行账号最小化权限。

## 8. 并发、异常与一致性

### 8.1 当前策略

- Demo 02 依赖单进程内存，不支持跨进程共享；
- Demo 03/04 使用进程内 `Lock` 串行调用，共享单个 Checkpointer 连接；
- 同一请求中的 checkpoint 恢复、图执行和保存由 LangGraph 调用链管理；
- 模型或数据库异常未在业务层吞掉，由 FastAPI 返回服务端错误；
- 配置缺失时应用尽早失败，避免服务以不完整能力启动。

### 8.2 已知限制

- 当前锁会串行化所有 thread，而不只是同一 thread，吞吐量有限；
- 进程内锁对多 Worker、多实例无效；
- 客户端重试可能导致同一消息被重复追加，接口没有幂等键；
- 没有请求超时、重试、熔断或速率限制；
- 没有针对同一 thread 并发写入的显式冲突处理策略；
- 健康检查不能证明外部模型和数据库真实可用；
- 摘要替换旧消息后，无法从本项目恢复被覆盖的原文。

## 9. 安全与数据治理

- 所有用户、订单号、订单状态和回复都必须是教学构造数据；
- 系统提示词限制模型能力边界，禁止声称已查询真实订单；
- API Key 和数据库凭据只从本机 `.env` 或进程环境读取；
- PostgreSQL 连接通过结构化参数构造，避免特殊字符破坏连接串；
- 页面用 `textContent` 渲染消息，避免把模型内容直接当作 HTML 注入；
- 生产环境必须增加身份认证和授权，服务端从可信身份上下文取得用户标识；
- 生产环境应配置 TLS、凭据轮换、数据库最小权限、日志脱敏和数据保留周期。

## 10. 测试与验收

### 10.1 自动化测试范围

| 测试对象 | 已覆盖行为 |
| --- | --- |
| 配置 | 缺少 Qwen Key 失败；缺少 PostgreSQL 凭据失败；特殊字符密码正确进入连接串 |
| Demo 01 | 每次请求只包含当前消息 |
| Demo 02 | 同 thread 恢复历史；不同用户/会话隔离 |
| Demo 03 | 新服务实例可从同一 Checkpointer 恢复；thread 隔离 |
| Demo 04 | 达阈值后摘要替换旧消息；短会话不压缩；兼容 Demo 03 checkpoint；新实例恢复摘要；定向清空 thread |
| Server | 四个 `server.py` 可直接运行且端口正确 |

单元测试使用 Fake LLM 和 `InMemorySaver`，不会访问外部模型或真实 PostgreSQL。这样可以稳定验证会话语义，但不能替代外部集成测试。

### 10.2 验收场景

1. **无状态验证**：Demo 01 连续发送问题和订单号，第二轮上下文只出现订单号；
2. **进程内恢复**：Demo 02 使用相同 ID 连续对话，可以恢复上一轮；重启后历史丢失；
3. **会话隔离**：Demo 02/03/04 更换用户 ID 或 Session ID，不应看到原 thread 消息；
4. **持久化恢复**：Demo 03 对话后重启服务，相同 ID 继续询问时仍可恢复历史；
5. **跨 Demo 兼容**：先在 Demo 03 形成历史，再用相同 ID 调用 Demo 04，能够恢复并压缩同一 checkpoint；
6. **摘要触发**：Demo 04 达到约 120 token 或 6 条消息后出现 `summary`，并保留最近两条原文；
7. **定向清理**：清空一个 thread 后，其他用户或 Session 的 checkpoint 不受影响。

项目级检查命令：

```bash
uv run pytest
uv run python -m compileall src tests
```

提交前还需在仓库根目录执行：

```bash
pre-commit run --all-files
```

## 11. 生产化改造建议

当前 Demo 已完整表达短期记忆机制，但生产部署前至少需要完成以下改造：

| 优先级 | 改造项 | 目的 |
| --- | --- | --- |
| P0 | 接入认证鉴权，由服务端生成用户维度 | 防止伪造 `user_id` 读取或删除他人会话 |
| P0 | 将 `setup()` 移到数据库迁移流水线 | 分离 schema 管理与应用运行权限 |
| P0 | 使用数据库连接池和适合并发的 Checkpointer 接入方式 | 支持多请求、多 Worker 和多副本 |
| P0 | 设计同 thread 串行策略或乐观并发控制 | 防止并发消息覆盖、乱序 |
| P0 | 加入请求幂等键 | 避免客户端重试重复写入消息 |
| P1 | 增加模型/数据库超时、有限重试和错误分类 | 提高故障可控性 |
| P1 | 将摘要阈值配置化并按实际模型 tokenizer 评估 | 控制成本并减少上下文溢出风险 |
| P1 | 增加摘要质量回归集 | 验证订单号、约束、承诺和未完成问题不丢失 |
| P1 | 增加就绪探针和外部依赖监控 | 区分进程存活与服务可用 |
| P1 | 增加结构化日志、trace、延迟和 token 指标 | 定位调用链与成本问题 |
| P1 | 定义 checkpoint TTL、删除和审计策略 | 满足数据生命周期要求 |
| P2 | 评估是否保留压缩前原文的独立审计链路 | 在成本、隐私与可追溯性之间取舍 |

建议将生产读写链路收敛为：认证网关确定用户身份，业务服务生成稳定且不可歧义的 thread key，按 thread 控制并发，LangGraph 通过连接池访问 PostgreSQL，模型网关统一处理超时、重试、限流与观测。摘要仍属于会话 state 的派生表示，不应与长期记忆或业务事实库混用。

## 12. 关键决策总结

1. **消息状态归 LangGraph 管理**：业务代码只提交本轮消息，不手工拼接和保存历史；
2. **会话隔离依赖统一 thread key**：Demo 02-04 均使用 `user_id + session_id`；
3. **持久化只使用官方 checkpoint schema**：不重复建设消息表；
4. **Demo 03/04 共享协议**：相同 thread key、默认 namespace 和 Checkpointer schema 保证状态兼容；
5. **压缩直接演进 checkpoint state**：摘要替换较早原文，保留最近窗口，不额外维护摘要表；
6. **教学配置不直接等于生产配置**：低摘要阈值、单连接锁和启动时建表只服务演示目的。
