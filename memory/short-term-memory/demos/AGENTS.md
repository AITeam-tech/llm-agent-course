# AGENTS.md

## 项目说明

本目录是“Agent 短期记忆”课程的可运行 Demo 项目。当前包含四个独立应用：

- Demo 01｜没有记忆的客服：无状态模型调用；
- Demo 02｜能接上话的客服：LangGraph `MessagesState` + `InMemorySaver` 进程内会话。
- Demo 03｜重启后还能接上话的客服：LangGraph `MessagesState` + PostgreSQL `PostgresSaver` 持久化会话。
- Demo 04｜对话很长也不用全部发送：沿用 Demo 03 的 PostgreSQL checkpoint，使用 LangChain `SummarizationMiddleware` 以摘要替换旧消息并保留最近窗口。

## 运行边界

- Python 3.11+，使用 `uv` 管理依赖；LangChain 和 LangGraph 统一使用 1.x，以支持 `SummarizationMiddleware`。
- Qwen 使用 `langchain_openai.ChatOpenAI` 调用 OpenAI-compatible API；`src/short_memory_demos/config.py` 统一从 `.env` 或进程环境读取配置，真实 Key 不得提交。`DASHSCOPE_API_KEY` 是启动必需项，缺失时必须直接失败，不提供本地回退逻辑。
- 订单表和会话表只使用教学构造数据，禁止写入真实用户或订单数据。
- 每个 Demo 必须在自身的 `src/short_memory_demos/<demo_name>/` 包内放置独立的 `server.py`、FastAPI 入口和页面，并使用固定端口；不得用一个下拉框切换多个 Demo。所有启动命令和环境要求集中写在 `demos/README.md`，不为每个 Demo 重复编写 README。
- 会话只保存消息，不维护业务任务状态、中断审批或订单快照。
- PostgreSQL 连接必须拆分为 `POSTGRES_*` 环境变量，数据库名、账号和密码必须显式填写，不得猜测或写入源码、README 或 `.env.example`；`POSTGRES_SSLMODE` 必须保留在配置契约中，并按目标实例实际能力设置。
- Demo 03 使用官方 `PostgresSaver` 自带 schema，不额外创建业务表或重复的消息表，也不提供 SQLite 或内存存储回退；`setup()` 仅用于教学启动，生产部署应由迁移流程执行。
- Demo 04 沿用 Demo 03 的 `PostgresSaver` 和默认 checkpoint namespace，相同 `thread_id` 必须能够直接恢复 Demo 03 的消息；不得另建摘要表、原始消息表或内存存储回退。
- Demo 04 使用官方 `SummarizationMiddleware`，允许它覆盖 checkpoint 当前 state 中的旧消息；教学触发条件为约 120 token 或 6 条消息，并保留最近 2 条原文。页面中的 token 数是近似值，不作为 Qwen 计费依据。

## 验证

- 修改后至少运行 `uv run pytest` 和 `uv run python -m compileall src tests`。
- 需要外部服务的验证必须在 README 说明启动顺序和环境变量。
- 不提交 `.env`、运行数据库、日志、缓存或 API Key。
- 课程代码尽量用中文注释解释关键决策，尤其是会话隔离、消息持久化、摘要更新和 checkpoint 恢复；避免给每一行写无信息量的注释。
- 架构、接口契约、会话键、存储方式或压缩策略发生变化时，同步更新 `TECHNICAL_DESIGN.md`；启动命令仍以 `README.md` 为唯一入口。
