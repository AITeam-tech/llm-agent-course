# 15｜让网页客服和语音客服复用同一个订单能力——MCP

> 本讲目标：把第 14 讲的本地订单工具封装成 MCP 服务，让网页客服和语音客服两个调用方复用同一套订单能力。

## 一、工具能查订单了，为什么还要改？

上一讲，我们已经让语音客服不再猜订单，而是通过 `query_order` 查询真实状态。这个改动很关键，但它还只是“一个 Agent 项目里的本地工具”。

问题很快会冒出来：网页客服也要查订单，商家助手也要查订单，质检助手也要复盘订单处理过程。难道每个项目都复制一份工具描述、参数 Schema、身份校验、错误返回和审计日志吗？

如果只复制一份代码，短期确实快。但订单团队一旦新增“预计发货时间”字段，或者调整“预售商品”判断逻辑，多个调用方就要一起改。到这个阶段，难点已经不是“模型怎样调用函数”，而是“同一套业务能力怎样被多个 AI 应用稳定发现和复用”。

MCP，也就是 Model Context Protocol，补的就是这块连接层。它让外部能力通过标准方式暴露给 AI 应用：Client 能发现工具，能按协议调用，能读取资源和模板，而不是每个 Agent 各写一套适配。

本讲源码在 [GitHub：`packages/mcp-commerce`](https://github.com/AITeam-tech/llm-agent-course/tree/main/packages/mcp-commerce) 和 [GitHub：`apps/voice-api`](https://github.com/AITeam-tech/llm-agent-course/tree/main/apps/voice-api)。

![从重复适配到标准连接](../images/15-01-mcp-standard-connection.png)

图 1：没有统一协议时，每个 AI 应用都要各自适配业务系统；引入 MCP 后，外部能力可以通过标准连接层被多个应用复用。

## 二、前置条件：使用 MCP TypeScript SDK v2

本讲使用 MCP TypeScript SDK v2。2026 年 7 月 28 日之后，v2 是稳定发布线，包名也从旧的单体包拆成了：

```text
@modelcontextprotocol/server
@modelcontextprotocol/client
@modelcontextprotocol/node
```

对应依赖已经写在根目录 `package.json`。安装后先跑测试：

```bash
npm install
npm run lesson15:test
```

本讲涉及这些文件：

```text
packages/mcp-commerce/src/server.ts
packages/mcp-commerce/src/client.ts
apps/voice-api/src/lesson15-mcp-server.ts
apps/voice-api/src/lesson15-voice-client.ts
apps/voice-api/src/lesson15-web-client.ts
```

## 三、MCP 的三个角色放在客服系统里怎么理解？

MCP 里有三个角色：Host、Client、Server。

在我们的课程系统中，Host 是语音客服或网页客服应用。它接收用户输入，管理会话、身份、确认、模型调用和最终回复。Host 最知道“当前用户是谁”和“这次操作能不能继续”。

Client 是 Host 内部的协议连接器。它不关心订单业务细节，只负责连接 MCP Server、列出工具、调用工具、读取资源和获取 Prompt。

Server 是能力提供方。它把订单查询、未发货判断、创建工单这些能力整理成 MCP Tools，也可以把 SOP 规则暴露成 Resource，把语音回复模板暴露成 Prompt。

如果用一句人话记：Host 是掌柜的，Client 是跑腿的，Server 是后厨。掌柜的面对用户，跑腿的按规矩传菜，后厨真正处理订单能力。

![Host、Client、Server 三角色分工](../images/15-02-host-client-server.png)

图 2：Host 负责对话和安全确认，Client 负责协议连接，Server 负责把业务能力暴露成受控接口。

## 四、先把第 14 讲的工具注册成 MCP Tools

`packages/mcp-commerce/src/server.ts` 中创建了一个 MCP Server：

```ts
export function createCommerceMcpServer(context: CommerceMcpContext): McpServer {
  const server = new McpServer({
    name: 'ecommerce-voice-commerce',
    version: '0.1.0'
  });

  server.registerTool(
    'query_order',
    {
      title: '查询订单',
      description: '查询当前已核验客户的订单状态...',
      inputSchema: queryOrderInputSchema
    },
    async (args) => toMcpToolResult(await executeOrderTool('query_order', args, context))
  );

  return server;
}
```

注意，MCP Server 并没有绕开上一讲的执行器。它只是把已有的 `executeOrderTool` 包装成协议能力。身份边界、参数校验、写操作确认和审计日志仍然在原来的工具运行时里完成。

这也是 MCP 落地时很容易做错的地方：不要把 MCP Server 写成一个“直连数据库的快捷口”。Server 后面仍然应该是受控业务函数。

## 五、Resources 和 Prompts 也要一起暴露

如果 MCP Server 只暴露 Tools，Host 仍然要在自己的系统 Prompt 里维护一大段未发货 SOP。这样网页客服和语音客服虽然复用了订单工具，却没有复用业务经验。

所以示例 Server 还提供一个 Resource：

```ts
server.registerResource(
  'unshipped-order-sop',
  'policy://shipping/unshipped-order-sop',
  {
    title: '未发货处理 SOP',
    mimeType: 'text/markdown'
  },
  async (uri) => ({
    contents: [
      {
        uri: uri.href,
        mimeType: 'text/markdown',
        text: await readFile(resolve('fixtures/shipping-rules.md'), 'utf8')
      }
    ]
  })
);
```

它适合承载应用按需读取的规则，例如“预售商品以订单预计发货时间为准”“写操作必须确认”。这类内容不一定每轮都进入上下文，但 Host 需要时应该能用统一协议读到。

Server 还提供一个 Prompt：

```ts
server.registerPrompt(
  'unshipped_order_voice_reply',
  {
    title: '未发货语音回复模板',
    argsSchema: z.object({
      productName: z.string(),
      statusText: z.string(),
      reason: z.string(),
      expectedShipAt: z.string().nullable()
    })
  },
  ({ productName, statusText, reason, expectedShipAt }) => ({
    messages: [
      {
        role: 'user',
        content: {
          type: 'text',
          text: `请用 80 字以内回答用户。商品：${productName}...`
        }
      }
    ]
  })
);
```

Tools 主要由模型选择调用，Resources 通常由应用按需读取，Prompts 则更像客户端选择的任务模板。三者放在一起，MCP Server 才不只是“API 包一层”，而是把 AI 应用需要的能力入口、规则资料和任务模板都放到可复用层。

## 六、输入—过程—输出：两个调用方复用同一个 Server

先启动 Server：

```bash
npm run lesson15:server
```

你会看到：

```text
MCP server listening on http://127.0.0.1:4314/mcp
```

再开一个终端模拟语音客服 Host：

```bash
npm run lesson15:voice
```

它会先列出工具，再查询订单、判断未发货原因：

```json
{
  "host": "voice-customer-service",
  "tools": ["query_order", "evaluate_unshipped_order", "create_service_ticket"],
  "queryResult": {
    "ok": true,
    "data": {
      "total": 1
    }
  }
}
```

再模拟网页客服 Host：

```bash
npm run lesson15:web
```

网页客服不需要复制订单查询逻辑，只要通过 MCP Client 调用同一个 `query_order`。这就是本讲要验证的核心：调用方可以不同，能力来源保持一致。

## 七、失败与易错：MCP 不替你做权限

MCP 规定连接和调用方式，但不会替系统自动完成所有业务安全。

在示例里，MCP Server 初始化时仍然接收 Host 注入的上下文：

```ts
const server = createCommerceMcpServer({
  customerId: 'C1001',
  traceId: 'trace-mcp-http',
  auditLog
});
```

这表示当前会话已经核验为 `C1001`。模型不能通过工具参数改这个身份。创建工单这种写操作，也仍然要求 Host 先完成用户确认。

如果你把 `customerId` 放进 MCP Tool 的输入 Schema，或者让模型自己生成 `confirmedByUser: true`，那就把安全边界从系统交还给了模型。MCP 连接得再标准，也挡不住这种设计错误。

## 八、实战产物与阶段验收

本讲产物包括：

- 一个订单能力 MCP 服务：`packages/mcp-commerce/src/server.ts`
- 语音客服调用示例：`apps/voice-api/src/lesson15-voice-client.ts`
- 网页客服调用示例：`apps/voice-api/src/lesson15-web-client.ts`
- 两个调用方共享同一能力的测试：`packages/mcp-commerce/src/mcp-commerce.test.ts`

验收命令：

```bash
npm run lesson15:test
```

通过标准：Client 能发现 `query_order` 等工具；能通过 MCP 调用订单查询；能读取 `policy://shipping/unshipped-order-sop`；能获取 `unshipped_order_voice_reply` Prompt。

## 九、迁移提示：MCP 解决“连接”，Skill 解决“怎么做”

到这里，网页客服和语音客服已经能复用同一个订单能力。但它们还不一定会用同一种方式处理“未发货咨询”。有人可能先建议退款，有人可能忘了确认工单。

下一讲我们会把“催发货处理方法”封装成 Skill。MCP 让 Agent 找得到手脚，Skill 让 Agent 学会手艺。

## 课程小结

这一讲，我们把第 14 讲的本地工具提升为可复用 MCP 服务。MCP 的价值不在于让模型更聪明，而在于把外部能力变成可发现、可连接、可复用、可治理的接口。

在语音客服系统里，Host 管会话、身份和确认，Client 管协议连接，Server 管能力暴露。工具、规则和模板都放到 Server 侧之后，多个客服入口才能稳定复用同一套订单能力。

## 思考题

如果公司新增“退款资格查询”能力，你会把它做成本地工具，还是直接放进 MCP Server？请列出至少两个判断依据。

## 资料与版本

- MCP TypeScript SDK v2 Server 包说明：[https://www.npmjs.com/package/@modelcontextprotocol/server](https://www.npmjs.com/package/@modelcontextprotocol/server)，访问日期：2026-08-26。
- MCP TypeScript SDK v2 Client 包说明：[https://www.npmjs.com/package/@modelcontextprotocol/client](https://www.npmjs.com/package/@modelcontextprotocol/client)，访问日期：2026-08-26。
- MCP Streamable HTTP Node 适配器：[https://www.npmjs.com/package/@modelcontextprotocol/node](https://www.npmjs.com/package/@modelcontextprotocol/node)，访问日期：2026-08-26。
- MCP 2026-07-28 规范：[https://modelcontextprotocol.io/specification/2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28)。
