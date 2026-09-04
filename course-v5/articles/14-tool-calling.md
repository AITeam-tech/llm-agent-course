# 14｜让系统真正连接订单和物流系统——工具调用

> 本讲目标：把“为什么我昨天买的耳机还没发货”从模型推测，改造成一次可校验、可审计、可测试的订单查询工具调用。

## 一、它已经会回答，为什么还不能相信？

走到这一讲，我们的语音客服已经能听懂用户的催发货意图，也能在多轮对话里保留当前任务状态。看起来，只要把用户问题交给模型，它就能说出一句像样的回复：

> 一般情况下，商品会在 48 小时内发出，请您耐心等待。

这句话听起来没毛病，但它没有查订单。用户买的是现货还是预售？订单是不是已经发货？有没有地址复核、缺货、支付复核？预计最晚发货时间是什么？这些事实不在模型参数里，而在订单和物流系统里。

所以这一讲不是让模型“更会说”，而是给它接上一只可控的手：当用户问具体订单状态时，模型只能提出工具调用意图，真正的查询由 Host 侧应用执行，并且留下审计日志。

本讲源码在 [GitHub：`apps/voice-api`](https://github.com/AITeam-tech/llm-agent-course/tree/main/apps/voice-api) 和 [GitHub：`packages/tool-runtime`](https://github.com/AITeam-tech/llm-agent-course/tree/main/packages/tool-runtime)。默认使用 mock 数据，不需要真实订单系统账号。

![客服 Agent 的订单查询工作台](../images/14-01-order-query-workbench.png)

图 1：接入订单工具后，客服 Agent 不再根据通用知识猜测，而是先查询当前客户的真实订单，再生成回复。

## 二、前置条件：先确认你跑的是课程新版工程

课程新版参考实现使用 Node.js 20.11+ 和 npm 10.2+。在仓库根目录执行：

```bash
npm install
npm run lesson14:demo
```

如果你暂时没有真实模型、ASR、TTS 或订单服务账号，不影响本讲实践。`fixtures/orders.json` 里放的是教学构造订单，`VOICE_MODE=mock` 会让模型选择工具这一步由一个确定性的 mock LLM 代替。

本讲会用到这几个文件：

```text
fixtures/orders.json
packages/order-domain/src/order-service.ts
packages/tool-runtime/src/order-tools.ts
packages/tool-runtime/src/mock-llm.ts
apps/voice-api/src/lesson14-tool-calling-demo.ts
```

这几个文件的关系很简单：`order-domain` 模拟业务系统，`tool-runtime` 定义工具契约和执行边界，`voice-api` 把用户问题、工具调用和最终回复串起来。

## 三、先把订单查询做成“业务函数”，不要一上来就写工具

工具调用的第一层边界在业务函数里。不要把订单表原样丢给模型，也不要让模型决定用户是谁。

在 `packages/order-domain/src/order-service.ts` 中，查询函数接收可信的 `customerId`，再接收模型可以提供的查询线索：

```ts
export function queryOrders(input: QueryOrderInput): QueryOrderResult {
  const matches = orders
    .filter((order) => order.customerId === input.customerId)
    .filter((order) => !input.orderId || order.orderId === input.orderId)
    .filter((order) => !input.productKeyword || order.productName.includes(input.productKeyword))
    .filter((order) => !input.orderedDate || order.orderedAt.startsWith(input.orderedDate))
    .sort((left, right) => right.orderedAt.localeCompare(left.orderedAt));

  return {
    orders: matches.slice(0, 5).map(toSummary),
    total: matches.length
  };
}
```

这里最值得注意的不是日期过滤，而是第一行过滤：先按 `customerId` 收窄。`customerId` 来自 Host 侧已经核验过的会话，不来自用户话语，也不出现在工具参数里。

返回值也经过 `toSummary` 重建，只保留客服回复需要的字段。原始订单里的 `riskTag`、`settlementPrice`、`warehouseNote` 等内部字段不会进入模型上下文。这不是为了省 Token，而是为了让工具遵守最小必要原则。

你可以用测试验证这个边界：

```bash
npm run lesson14:test
```

其中一个用例会故意让当前用户 `C1001` 查询另一个用户的订单 `O20260823003`，结果必须是 0 条。

## 四、再写工具契约：描述、参数 Schema、只读边界

业务函数准备好之后，才轮到工具定义。`packages/tool-runtime/src/order-tools.ts` 里定义了三个工具：

```ts
export const toolSpecs = [
  {
    name: 'query_order',
    description: '查询当前已核验客户的订单状态...',
    inputSchema: queryOrderInputSchema
  },
  {
    name: 'evaluate_unshipped_order',
    description: '判断待发货订单的原因、预计发货时间、是否超时以及下一步建议...',
    inputSchema: evaluateUnshippedOrderInputSchema
  },
  {
    name: 'create_service_ticket',
    description: '为当前客户的订单创建催发货或退款咨询工单...',
    inputSchema: createServiceTicketInputSchema
  }
] as const;
```

本讲重点先放在只读工具 `query_order`。它的参数 Schema 是：

```ts
export const queryOrderInputSchema = z
  .object({
    orderId: z.string().min(6).max(32).optional(),
    productKeyword: z.string().min(1).max(30).optional(),
    orderedDate: z.string().regex(/^\d{4}-\d{2}-\d{2}$/).optional()
  })
  .strict();
```

`strict()` 很关键。模型如果擅自生成 `customerId: "C2002"`，执行器会直接拒绝，而不是“顺手使用”。这一步把工具调用从“模型说了算”变成“模型提议，系统验收”。

![工具参数与可信上下文的分流](../images/14-02-schema-and-trusted-context.png)

图 2：订单号、商品和日期属于模型可提取的查询线索；客户身份属于 Host 掌握的可信上下文，两者在执行器中汇合。

## 五、执行器：参数不可信，结果要可审计

真正把工具跑起来的是 `executeOrderTool`：

```ts
export async function executeOrderTool(
  toolName: string,
  rawArguments: unknown,
  context: ToolContext
): Promise<ToolResult> {
  const startedAt = Date.now();

  try {
    if (toolName === 'query_order') {
      const args = queryOrderInputSchema.parse(rawArguments);
      const data = queryOrders({ customerId: context.customerId, ...args });
      return { ok: true, data };
    }

    return { ok: false, errorCode: 'UNKNOWN_TOOL', message: `未注册的工具：${toolName}` };
  } finally {
    context.auditLog.append({
      traceId: context.traceId,
      toolName,
      customerId: context.customerId,
      elapsedMs: Date.now() - startedAt
    });
  }
}
```

示例里省略了部分分支，但完整代码已经处理了参数错误、业务错误和写操作确认。你要记住这条边界：工具 Schema 是给模型看的“菜单”，执行器才是系统真正的门。

审计日志也不是生产系统里才需要。语音客服排查问题时，经常要回答三个问题：这一通电话有没有调工具？调的是哪个工具？参数是不是来自已确认信息？如果没有日志，后面第 22 讲做 Trace 时就没有证据可串。

## 六、输入—过程—输出：跑一遍催发货查询

执行：

```bash
npm run lesson14:demo
```

你会看到类似输出：

```json
{
  "toolCall": {
    "name": "query_order",
    "arguments": {
      "orderedDate": "2026-08-25"
    }
  },
  "toolResult": {
    "ok": true,
    "data": {
      "orders": [
        {
          "orderId": "O20260825001",
          "productName": "降噪蓝牙耳机",
          "statusText": "已付款，待发货"
        }
      ],
      "total": 1
    }
  },
  "reply": "查到了，您这笔降噪蓝牙耳机当前是已付款，待发货，预计 08-28 18:00 前发出。"
}
```

这段输出里，`toolCall` 模拟模型生成的工具调用意图，`toolResult` 来自受控执行器，`reply` 才是给用户听的语音回复。它们分开显示，是为了让你看清一次工具调用里每个环节的责任。

真实接入模型时，可以参考 OpenAI 的 Function Calling/Tools 文档：[Function calling guide](https://platform.openai.com/docs/guides/function-calling)。但不管使用哪家兼容接口，工程边界都一样：模型只生成工具名和参数，Host 校验并执行。

## 七、失败与易错：别把写操作当成查询

本讲还有一个故意埋下的边界：`create_service_ticket` 是写操作。创建催发货工单、退款咨询、取消订单都不能因为模型想调用就直接执行。

示例代码要求写操作参数必须包含：

```ts
confirmedByUser: z.literal(true)
```

这不是让模型自己填 `true`，而是要求 Host 在语音侧完成确认之后再补这个字段。比如机器人要先问：

> 我可以帮您创建催发货工单，确认要处理尾号 5001 的订单吗？

用户明确说“确认”之后，Host 才能把 `confirmedByUser: true` 注入执行器。这个设计会在第 18 讲权限校验里继续收紧。

## 八、实战产物与阶段验收

本讲你应该得到三个产物：

- 模拟订单查询工具：`packages/tool-runtime/src/order-tools.ts`
- 工具调用测试集：`packages/tool-runtime/src/order-tools.test.ts`
- 工具错误处理方案：`executeOrderTool` 的 `INVALID_ARGUMENTS`、`UNKNOWN_TOOL`、`BUSINESS_ERROR`

验收命令：

```bash
npm run lesson14:test
```

通过标准：所有测试通过；跨用户订单查询被拒绝；模型生成额外字段时不会覆盖 Host 可信身份；写操作缺少确认时不能执行。

## 九、迁移提示：这只“手”下一讲要变成共享能力

现在 `query_order` 还是当前语音客服应用里的本地工具。如果公司里还有网页客服、商家助手、质检助手都要查订单，我们不应该把这份工具描述、参数 Schema 和执行器复制三遍。

下一讲我们会把它封装成 MCP 服务，让网页客服和语音客服通过同一套协议调用同一个订单能力。

## 课程小结

这一讲我们解决了开场的问题：客服 Agent 不能再靠常识猜订单，而要通过受控工具查询真实业务事实。

最值得记住的是三条边界：模型负责提出工具调用；Host 负责注入可信身份、校验参数和拦截写操作；业务函数负责返回最小必要字段。工具调用不是把权限交给模型，而是给模型一条可观察、可约束的办事通道。

## 思考题

如果用户说“帮我取消这笔还没发货的订单”，你会把哪些字段放进模型可生成的参数，哪些字段必须由 Host 注入？取消订单前至少需要哪两类确认？

## 资料与版本

- OpenAI Function Calling 文档：[https://platform.openai.com/docs/guides/function-calling](https://platform.openai.com/docs/guides/function-calling)，访问日期：2026-08-26。
- 示例工程：Node.js 20.11+、npm 10.2+、TypeScript 7、Zod 4。
