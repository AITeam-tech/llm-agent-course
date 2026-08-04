# AGENTS.md

## 项目说明

本目录是“Agent 短期记忆”课程的可运行 Demo 项目。当前包含两个独立应用：

- Demo 01｜没有记忆的客服：无状态模型调用；
- Demo 02｜能接上话的客服：LangGraph `MessagesState` + `InMemorySaver` 进程内会话。

## 运行边界

- Python 3.11+，使用 `uv` 管理依赖。
- Qwen 使用 `langchain_openai.ChatOpenAI` 调用 OpenAI-compatible API；`src/short_memory_demos/config.py` 统一从 `.env` 或进程环境读取配置，真实 Key 不得提交。`DASHSCOPE_API_KEY` 是启动必需项，缺失时必须直接失败，不提供本地回退逻辑。
- 订单表和会话表只使用教学构造数据，禁止写入真实用户或订单数据。
- 每个 Demo 必须有独立的 `server.py`、FastAPI 入口、页面和固定端口，不得用一个下拉框切换多个 Demo；所有启动命令和环境要求集中写在 `demos/README.md`，不为每个 Demo 重复编写 README。
- 会话只保存消息，不维护业务任务状态、中断审批或订单快照。

## 验证

- 修改后至少运行 `uv run pytest` 和 `uv run python -m compileall src tests demo01-stateless-chat demo02-in-memory-checkpoint`。
- 需要外部服务的验证必须在 README 说明启动顺序和环境变量。
- 不提交 `.env`、运行数据库、日志、缓存或 API Key。
- 课程代码尽量用中文注释解释关键决策，尤其是会话隔离、消息持久化、摘要更新和 checkpoint 恢复；避免给每一行写无信息量的注释。
