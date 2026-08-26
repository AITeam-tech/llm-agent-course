# 16｜把已经做好的催发货能力交给另一个 Agent——Skill

> 本讲目标：把前面已经完成的催发货处理方法整理成 Skill，让另一个客服 Agent 加载后，也能按同一套步骤查询订单、判断未发货原因并生成语音回复。

## 一、有了 MCP，为什么处理方式还是会飘？

第 15 讲之后，网页客服和语音客服已经能复用同一个 MCP 订单能力。它们都能查订单，也能判断未发货原因。

但这还不等于它们会用同一种方式处理用户问题。

用户问：“我昨天买的耳机为什么还没发货？”一个 Agent 查完订单后，可能直接说“请耐心等待”；另一个 Agent 可能马上建议退款；还有一个 Agent 可能忘了“创建催发货工单前必须确认”。工具结果是稳定的，处理方法却不稳定。

这说明外部能力和业务经验不是一回事。MCP 解决“能连接什么”，Skill 解决“遇到一类任务时应该怎样做”。

本讲不重新铺抽象概念，而是直接把已经完成的催发货能力整理成一个可迁移能力包：`packages/skills/unshipped-order-sop/SKILL.md`。

![把散落的业务经验收纳成 Skill](../images/16-01-scattered-experience-to-skill.png)

图 1：Skill 把散落在 Prompt、客服 SOP、规则、脚本和评测中的经验，收纳为可加载、可复用的任务能力包。

## 二、前置条件：先保证前两讲能力可用

本讲依赖第 14 讲工具运行时和第 15 讲 MCP Server。先执行：

```bash
npm run lesson14:test
npm run lesson15:test
```

再跑本讲：

```bash
npm run lesson16:demo
```

涉及文件如下：

```text
packages/skills/unshipped-order-sop/SKILL.md
packages/skill-runtime/src/skill-loader.ts
packages/skill-runtime/src/unshipped-skill-agent.ts
apps/voice-api/src/lesson16-skill-agent.ts
```

这里的“另一个 Agent”不是重新搭一个大系统，而是用一个新的运行入口模拟另一个客服应用。它通过 MCP Client 连接同一个订单能力，再按 Skill 里的 SOP 处理未发货问题。

## 三、把催发货流程、提示、工具和规则整理成一个包

Skill 的入口是 `SKILL.md`。示例里先写清适用场景：

```markdown
用户表达订单尚未发货、催发货、询问最晚发货时间，
或在未发货状态下咨询是否可以退款。
```

再写清不适用场景：

```markdown
- 已经发货后的物流轨迹异常。
- 优惠券、发票、会员积分等非发货问题。
- 用户要求直接退款但尚未确认订单归属。
```

这两段很重要。触发条件写得太窄，会漏掉“今天能不能发”“我不想等了”；写得太宽，优惠券、发票、售后换货都会误进催发货流程。

接着列出这个 Skill 可以使用的外部能力：

```markdown
- query_order：查询当前已核验客户的订单状态。
- evaluate_unshipped_order：判断未发货原因、预计发货时间、是否超时和建议动作。
- create_service_ticket：创建催发货或退款咨询工单。该工具是写操作，必须先得到用户明确确认。
- policy://shipping/unshipped-order-sop：未发货处理规则摘要。
```

Skill 不实现这些工具。工具仍然由 MCP Server 提供。Skill 的职责是告诉 Agent：处理这类任务时，应该在什么条件下使用哪些能力。

## 四、把 SOP 写成 Agent 能遵守的处理步骤

Skill 的核心是处理流程：

```markdown
1. 确认 Host 已经完成用户身份核验，不从用户自然语言里采信 customerId。
2. 用户没有提供订单号时，先调用 query_order。
3. 找到待发货订单后，调用 evaluate_unshipped_order。
4. 如果仍在承诺时效内，先说明事实和预计发货时间，再给出继续等待或申请退款咨询的选择。
5. 如果已经超过承诺时效，询问是否创建催发货工单。
6. 只有用户明确确认后，才能调用 create_service_ticket。
```

这段不是写给客服主管看的制度文件，而是写给 Agent 加载的任务说明。它应该足够具体，能影响工具顺序、回复结构和风险动作。

语音客服还要额外限制回复方式：

```markdown
- 80 字以内，短句优先。
- 先说查询结果，再给用户选择。
- 不播报完整订单号，只播报尾号。
- 不承诺系统没有返回的信息。
```

如果你把这些都塞进全局 System Prompt，短期也能跑。但订单、退款、发票、物流、优惠券每类任务都有自己的 SOP，全部塞进去，上下文会膨胀，也更容易互相干扰。Skill 的价值，是把某一类任务的处理方法独立出来，命中任务时再加载。

![Skill 的渐进式披露](../images/16-02-progressive-disclosure.png)

图 2：Skill 的内容应随着任务推进逐步加载。未命中的 Skill 和当前不用的资源不应占用模型上下文。

## 五、定义另一个 Agent 何时加载这项能力

示例加载器在 `packages/skill-runtime/src/skill-loader.ts`：

```ts
export async function loadUnshippedOrderSkill(): Promise<SkillManifest> {
  const raw = await readFile(resolve('packages/skills/unshipped-order-sop/SKILL.md'), 'utf8');

  return {
    name: 'unshipped-order-sop',
    raw,
    triggers: ['未发货', '还没发货', '催发货', '最晚发货', '不想等了'],
    requiredTools: ['query_order', 'evaluate_unshipped_order', 'create_service_ticket']
  };
}
```

这里用关键词触发，是为了让代码可离线运行。真实系统可以把触发判断交给结构化意图识别、规则分类器或模型，但返回结果仍然要可测试：这个用户问题为什么加载了 Skill？为什么没有加载另一个 Skill？

测试里会验证两句话：

```ts
expect(shouldLoadUnshippedOrderSkill('我昨天买的耳机还没发货', skill)).toBe(true);
expect(shouldLoadUnshippedOrderSkill('优惠券为什么不能用', skill)).toBe(false);
```

这就是 Skill 使用说明最小的评测入口。

## 六、让另一个 Agent 加载 Skill 并执行

`packages/skill-runtime/src/unshipped-skill-agent.ts` 是本讲的核心运行逻辑：

```ts
export async function runUnshippedSkillAgent(client: Client, userText: string) {
  const skill = await loadUnshippedOrderSkill();

  if (!shouldLoadUnshippedOrderSkill(userText, skill)) {
    return {
      loadedSkill: null,
      toolSequence: [],
      reply: '这个问题不属于催发货处理范围，我先帮您转到对应服务。'
    };
  }

  const query = await client.callTool({
    name: 'query_order',
    arguments: { orderedDate: '2026-08-25' }
  });

  const evaluation = await client.callTool({
    name: 'evaluate_unshipped_order',
    arguments: { orderId: order.orderId }
  });
}
```

你会看到，这个 Agent 并没有重新实现订单查询。它只是加载 Skill，按 Skill 规定的顺序调用 MCP 工具。能力迁移的关键也在这里：换一个 Agent，不是复制一堆 Prompt 和工具代码，而是让它加载同一个任务能力包。

## 七、输入—过程—输出：看加载前后的行为差异

执行：

```bash
npm run lesson16:demo
```

你会看到类似输出：

```json
{
  "loadedSkill": "unshipped-order-sop",
  "toolSequence": ["query_order", "evaluate_unshipped_order"],
  "reply": "查到了，尾号 5001 的降噪蓝牙耳机还没发货，这笔订单是预售商品，当前仍在调货。预计 08-28 18:00 前发出。您可以继续等，也可以申请退款咨询。",
  "audit": [
    { "toolName": "query_order", "ok": true },
    { "toolName": "evaluate_unshipped_order", "ok": true }
  ]
}
```

这里的关键不是回复有多华丽，而是三件事可观察：命中了哪个 Skill，按什么顺序调用了工具，最后回复是否符合未发货 SOP。

如果输入“优惠券为什么不能用”，这个 Agent 不会加载催发货 Skill，而是返回“转到对应服务”。这能防止一个 Skill 因为触发过宽，抢走本不属于自己的任务。

## 八、失败与易错：Skill 不是权限系统

`SKILL.md` 里写了“创建工单前必须确认”，但这句话本身不能替代系统权限。

安全边界仍然要落在系统里：

- Host 负责用户身份核验；
- Host 负责写操作前的语音确认；
- MCP Server 负责参数校验、订单归属和幂等；
- 业务系统负责最终状态流转。

Skill 更像操作手册，不是门禁卡。它能提高任务稳定性，但不能作为唯一安全机制。否则我们只是把“相信模型会听话”从 Prompt 挪到了 Skill，风险并没有降低。

## 九、实战产物与阶段验收

本讲产物包括：

- 可被另一个客服 Agent 加载的催发货 Skill：`packages/skills/unshipped-order-sop/SKILL.md`
- Skill 使用说明：触发条件、不适用场景、可用外部能力、处理流程和语音回复要求
- Skill 测试用例：`packages/skill-runtime/src/skill-runtime.test.ts`
- 能力迁移清单：本讲第十节

验收命令：

```bash
npm run lesson16:test
```

通过标准：未发货问题会加载 `unshipped-order-sop`；优惠券问题不会误加载；加载后工具顺序是 `query_order` 再 `evaluate_unshipped_order`；回复只播报订单尾号，不承诺系统没返回的信息。

## 十、迁移清单：为最终退款或售后任务做准备

当你把催发货能力迁移到另一个 Agent 时，可以按这张清单检查：

- 可以复用：MCP Client、订单查询工具、未发货判断工具、审计日志、语音回复约束。
- 需要替换：触发条件、任务 SOP、参考规则、测试样例。
- 必须重审：写操作确认、订单归属、退款或售后的服务端权限。
- 应该新增：新任务的失败样本和误触发用例。

第 25 讲最终实战里，把催发货迁移到退款或售后，本质上就是沿着这张清单做取舍。

## 课程小结

这一讲，我们把“已经能办成的催发货方法”封装成了 Skill。MCP 负责连接订单和工单能力，Skill 负责沉淀处理顺序、规则边界和回复要求。

当另一个 Agent 加载这个 Skill 后，它不需要重写订单工具，也不需要复制大段 Prompt，就能按同一套 SOP 处理未发货咨询。这就是业务经验可迁移的起点。

## 思考题

如果要把“退款资格咨询”做成一个新 Skill，你会复用 `query_order` 吗？哪些规则必须放进新的 `SKILL.md`，哪些应该作为单独参考资料按需读取？

## 资料与版本

- Claude Skills 概览：[https://docs.anthropic.com/en/docs/claude-code/skills](https://docs.anthropic.com/en/docs/claude-code/skills)，访问日期：2026-08-26。
- MCP TypeScript SDK v2：[https://www.npmjs.com/package/@modelcontextprotocol/server](https://www.npmjs.com/package/@modelcontextprotocol/server)，访问日期：2026-08-26。
- 示例工程：Node.js 20.11+、npm 10.2+、TypeScript 7、MCP TypeScript SDK 2.0.0。
