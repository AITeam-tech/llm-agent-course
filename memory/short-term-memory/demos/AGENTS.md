# AGENTS.md

## 项目说明

本目录是“Agent 短期记忆”课程的可运行 Demo 项目，提供一个简洁网页和四种后端模式：

- Demo 1：无记忆客服；
- Demo 2：LangGraph `MessagesState` + `InMemorySaver` 进程内会话；
- Demo 3：MySQL 会话消息持久化与用户隔离；
- Demo 4：LangGraph + MySQL checkpoint 与会话摘要压缩。

## 运行边界

- Python 3.11+，使用 `uv` 管理依赖。
- Qwen 使用 `langchain_openai.ChatOpenAI` 调用 OpenAI-compatible API；`src/short_memory_demos/config.py` 统一从 `.env` 或进程环境读取配置，真实 Key 不得提交。`DASHSCOPE_API_KEY` 是启动必需项，缺失时必须直接失败，不提供本地回退逻辑。
- 订单表和会话表只使用教学构造数据，禁止写入真实用户或订单数据。
- Demo 3 和 Demo 4 需要 MySQL；Demo 1 和 Demo 2 不依赖 MySQL。
- 会话只保存消息和摘要，不维护业务任务状态、中断审批或订单快照。
- 上下文压缩只实现滚动摘要与最近消息窗口，不扩展到长期记忆检索。

## 验证

- 修改后至少运行 `uv run pytest` 和 `uv run python -m compileall src tests`。
- 需要外部服务的验证必须在 README 说明启动顺序和环境变量。
- 不提交 `.env`、运行数据库、日志、缓存或 API Key。
- 课程代码尽量用中文注释解释关键决策，尤其是会话隔离、消息持久化、摘要更新和 checkpoint 恢复；避免给每一行写无信息量的注释。
