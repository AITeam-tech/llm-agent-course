# AGENTS.md

## 项目范围

本项目是第八章“电商客服 MCP 与 Skill”的独立示例工程，仅服务 `ch08/ecommerce-mcp-skill` 目录。

## 运行环境

- Python 3.11 或更高版本。
- 依赖通过 `pyproject.toml` 管理。
- 示例使用本地模拟订单、物流和工单数据，不读取真实 `.env`，不访问真实业务系统。

## 常用命令

在本项目根目录执行：

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m ecommerce_mcp_skill.server
python -m ecommerce_mcp_skill.client
python -m ecommerce_mcp_skill.skill_agent "为什么我昨天买的东西还没发货？"
pytest
```

## 数据与安全

- 不提交真实订单、客户信息、日志、凭据或本地运行数据。
- `customer_id` 在示例中作为教学参数传递；生产系统必须由 Host 从可信会话注入。
- `create_service_ticket` 是写操作示例；真实系统必须在 Host 中完成用户确认，并在 Server 与业务系统中再次校验。
