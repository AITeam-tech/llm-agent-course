# AGENTS

## 目录作用

这个目录是技术客服 Agent 的后端核心实现，负责 API、工作流、存储、知识检索、日志配置、领域规则和模型调用。

## 典型内容

- `app.py`：FastAPI 入口
- `workflow.py`：LangGraph 工作流
- `repository.py`、`models.py`、`db.py`：持久化层
- `knowledge.py`：知识检索服务
- `llm.py`：模型调用
- `logs.py`：日志模板与白名单配置
