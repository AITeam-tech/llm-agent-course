# 第七章示例工程：电商客服 Function Calling

这个项目演示客服 Agent 如何通过 Function Calling 查询订单。模型只负责选择工具和生成参数，Host 负责注入可信身份、执行工具并把结果送回模型。

示例提供两种运行方式：

- 离线演示：无需 API Key，展示完整的“工具定义 -> 调用意图 -> 本地执行 -> 结果返回”闭环。
- 在线演示：连接 OpenAI-compatible Chat Completions API，由真实模型选择并调用工具。

## 目录结构

```text
ch07/ecommerce-function-calling/
  src/ecommerce_function_calling/
    domain.py          # 模拟订单业务层
    tools.py           # 工具 Schema 与受控执行器
    offline_demo.py    # 无需密钥的协议闭环
    agent.py           # 真实模型 Function Calling 循环
  tests/
```

## 安装

```bash
cd ch07/ecommerce-function-calling
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## 运行离线演示

```bash
python -m ecommerce_function_calling.offline_demo
```

输出会依次展示模型生成的工具参数、Host 执行后的结构化结果，以及基于事实生成的客服回复。

## 连接真实模型

先配置环境变量：

```bash
export DASHSCOPE_API_KEY="你的 API Key"
export LLM_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
export LLM_MODEL="qwen-plus"
```

再运行：

```bash
python -m ecommerce_function_calling.agent "为什么我昨天买的东西还没发货？"
```

`agent.py` 使用 OpenAI-compatible API。也可以把 `LLM_BASE_URL`、`LLM_MODEL` 和 API Key 换成其他兼容服务的配置。

## 运行测试

```bash
pytest
```

测试覆盖订单筛选、数据最小化、身份隔离、参数校验和错误返回，不访问外部服务。

## 与第八章的关系

本项目中的 `query_order` 是 Agent 进程内注册的本地工具。第八章会把同类订单、物流和工单能力迁移到 `ch08/ecommerce-mcp-skill`，通过 MCP Server 供多个 Agent 标准化复用。
