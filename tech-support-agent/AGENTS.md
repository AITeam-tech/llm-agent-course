# AGENTS

本文件是仓库级 Agent 入口。项目仅支持 macOS；先阅读与任务相关的 `agents/` 文档，再修改代码或启动服务。

## 必读文档

- `agents/启动与测试.md`：首次克隆后的环境变量、启动、测试和端到端验收流程。
- `agents/Elasticsearch.md`：本地 Elasticsearch 的启动、索引、验证和故障排查。
- `agents/依赖组件.md`：SQLite、Tablestore、LLM、日志 MCP、Python、Node 和本地模型依赖。
- `support-domain-mcp/README.md`：涉及日志 MCP、领域 MCP 或官方 Observability MCP 时的服务链路、配置和部署限制。

## Skills 向导

- 遇到本地依赖安装、启动、停止、重启或状态检查，先阅读 `agents/skills/macos-local-dev/SKILL.md`，再执行其中指定的 `agents/scripts/` 脚本。
- Skill 只支持 macOS，负责管理本地 Elasticsearch、后端、前端和启用的本地域 MCP；不得通过 `npx next` 绕过项目启动入口。
- 安装 `uv` 或 Docker Desktop 前必须先获得用户明确同意。Agent 或非交互运行时，使用 Skill 规定的命令级控制变量传递选择，不得静默安装。

## 配置与安全

- 真实配置只存在于根目录 `.env`，不得读取后输出、不得提交、不得复制到代码、测试或文档。
- 若 `.env` 缺失，必须停止启动操作并提示用户根据 `.env.example` 创建并填写 `.env`；不得猜测或伪造真实凭据。
- `TECH_SUPPORT_UV_MODE` 和 `TECH_SUPPORT_ES_MODE` 只是单次命令的授权/降级选择，不写入 `.env` 或 `.env.example`。
- 后端自动化测试使用 `backend/tests/conftest.py` 中的虚构 `test-*` 配置，不依赖真实 `.env`；领域 MCP 的测试使用假上游，不访问真实 SLS 或官方 MCP。
- `backend/data/`、SQLite、模型缓存、日志、`.env` 和 `docs/` 都是本地资料，不得加入提交。

## 工作约定

- 后端源码和测试在 `backend/`；运行时使用 `PYTHONPATH=src`。
- 前端源码在 `frontend-app/`；通过 `/backend` 同源代理访问后端 REST 与 SSE。
- 修改前端流式请求时，保持 `/backend` 代理链路，避免绕过代理直连后端。
- 真实服务验收只使用无敏感的测试问题；长期记忆验收使用临时测试标记，结束后不要将测试数据导出到仓库。
