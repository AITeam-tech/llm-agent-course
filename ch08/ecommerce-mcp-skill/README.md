# 第八章示例工程：电商客服 MCP 与 Skill

这是第八章“业务能力复用与业务经验复用”的配套代码。它演示两件事：

- 使用 MCP Server 暴露订单查询、物流查询、未发货判断和创建工单工具。
- 使用 Skill 包沉淀“未发货处理 SOP”，并驱动一个最小 Agent 按 SOP 调用 MCP 工具。

示例只使用内存中的模拟数据，不访问真实订单系统，也不需要模型 API Key。

## 目录结构

```text
ch08/ecommerce-mcp-skill/
  pyproject.toml
  src/ecommerce_mcp_skill/
    domain.py
    server.py
    client.py
    skill_agent.py
  skills/unshipped-order-sop/
    SKILL.md
    references/refund_rules.md
  tests/
```

## 安装

```bash
cd ch08/ecommerce-mcp-skill
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## 启动 MCP Server

```bash
python -m ecommerce_mcp_skill.server
```

默认端点是：

```text
http://127.0.0.1:8000/mcp
```

## 验证 MCP 工具

保持 Server 运行，另开终端执行：

```bash
cd ch08/ecommerce-mcp-skill
source .venv/bin/activate
python -m ecommerce_mcp_skill.client
```

你会看到工具列表、未发货判断结果和工单创建结果。

## 验证 Skill Agent

保持 Server 运行，执行：

```bash
python -m ecommerce_mcp_skill.skill_agent "为什么我昨天买的东西还没发货？"
```

这个脚本会加载 `skills/unshipped-order-sop/SKILL.md`，按 SOP 调用 MCP 工具，并生成一段适合语音客服播报的回复。

## 运行测试

```bash
pytest
```

测试覆盖模拟业务逻辑、Skill 加载和回复生成，不依赖外部服务。

## 生产化提醒

- 示例中的 `customer_id` 只是教学参数，真实系统必须从可信会话注入。
- 创建工单、取消订单、退款等写操作必须由 Host 先获得用户明确确认。
- MCP Server 不应返回订单表的全部字段，只返回客服任务需要的最小必要信息。
