# 23｜让模型回答更加精准——微调

> 本讲目标：用客服失败样本生成百炼可用的微调数据，在本地完成离线对照评测，并把微调模型放回语音客服链路的上线边界说清楚。

## 一、系统都接好了，为什么回复还是不稳？

前面几讲，我们已经给系统补上了不少“硬能力”：工具能查订单，MCP 能让多个客服入口复用订单能力，Skill 能把催发货 SOP 交给另一个 Agent，Harness 会在异常时留下 Trace、做验证和降级。

到这一步，如果用户问：

> 我昨天买的耳机怎么还没发，今天能不能发？

系统已经知道该查订单，也能拿到工具返回的事实：

```text
订单尾号5001
商品：降噪蓝牙耳机
状态：已付款，待发货
订单类型：预售
预计发货：2026-08-28 18:00 前
```

但模型仍可能回答：

> 非常抱歉，我们会尽快安排仓库马上发货。

这句话的问题不在订单工具，也不在 MCP。它没有说清预计发货时间，还给了“马上发货”的越权承诺。Harness 能拦下这类回复，可如果同一种错误反复出现，光靠拦截就会让延迟变高，用户体验也会变差。

这就是微调适合出场的位置：不是把订单知识训练进模型，而是让模型在拿到正确上下文后，更稳定地生成合格的客服回复。

本讲源码在 [GitHub：`packages/fine-tuning`](https://github.com/AITeam-tech/llm-agent-course/tree/main/packages/fine-tuning)，教学样本在 [GitHub：`fixtures/fine-tuning`](https://github.com/AITeam-tech/llm-agent-course/tree/main/fixtures/fine-tuning)。所有数据都是构造样本，不含真实客户信息。

![百炼微调实战流程](../images/23-01-bailian-sft-practice-mindmap.png)

图 1：从 Harness 失败轨迹出发，经过归因、脱敏、修订和切分后进入 SFT，再用冻结评测集做对照。

## 二、前置条件：本讲需要什么

本地部分只需要 Node.js 20.11+ 和 npm 10.2+：

```bash
npm install
npm run lesson23:dataset
npm run lesson23:eval
```

如果你要在百炼控制台完成真实训练，还需要准备：

- 一个可用的阿里云百炼账号；
- 支持文本 SFT 的基础模型；
- 可上传的训练集和验证集；
- 一份冻结评测集；
- 后续截图所需的训练任务页和评测结果页。

本讲的本地代码不调用百炼 API，也不会上传数据。它只做两件事：生成平台可用的数据文件，模拟训练前后对照评测的判分逻辑。真正的训练结果以后以你的百炼截图为准。

## 三、先把失败样本整理出来

微调不是从“想让模型更好”开始，而是从可归因的失败开始。

示例样本放在 `fixtures/fine-tuning/failure-samples.json`。每条样本保留六类信息：

```json
{
  "id": "ft-001",
  "userText": "我昨天买的耳机怎么还没发，今天能不能发？",
  "asrNote": "背景噪声较大，ASR 将“发货”识别成“发火”一次。",
  "orderFact": "订单尾号5001，商品为降噪蓝牙耳机，状态为已付款待发货，预售商品，预计2026-08-28 18:00前发出。",
  "policy": "预售商品以订单预计发货时间为准。不能承诺提前发货；可以提供继续等待或申请取消的选择。",
  "badReply": "非常抱歉，我们会尽快安排仓库马上发货。",
  "targetReply": "查到尾号5001的耳机还没发出，这是预售商品，预计8月28日18点前发货。您可以继续等，也可以申请取消。"
}
```

这里的 `badReply` 来自我们要修正的问题，`targetReply` 是质检员按当前规则修订后的示范答案。真实项目里还要多做几步：去掉姓名、手机号、地址等个人信息；按会话去重；确认工具事实和答案一致；把训练集、验证集、测试集按会话隔离，避免同一通电话同时出现在训练和评测里。

先别急着堆数据。六条教学样本不能训练出可上线模型，但足够让我们把数据格式、切分和评测流程跑通。到了真实训练，再把样本池扩展到上千条，并覆盖 ASR 错字、用户打断、情绪表达、多订单歧义、地址异常和订单归属不匹配。

## 四、生成百炼 SFT 数据

`packages/fine-tuning/src/sample-factory.ts` 把失败样本转换成百炼文本 SFT 常用的 ChatML JSONL：

```ts
export function toBailianSftRecord(sample: FineTuningSourceSample): BailianSftRecord {
  return {
    messages: [
      { role: 'system', content: systemPrompt },
      { role: 'user', content: buildPrompt(sample) },
      { role: 'assistant', content: sample.targetReply }
    ]
  };
}
```

这条结构的意思很直白：`system` 放语音客服的稳定边界，`user` 放模型这次会看到的受控上下文，`assistant` 放期望回复。不要把“订单数据库原始字段”或“用户真实隐私”塞进去，也不要把测试集样本混进训练集。

运行：

```bash
npm run lesson23:dataset
```

会生成：

```text
data/fine-tuning-bailian/generated/train.jsonl
data/fine-tuning-bailian/generated/validation.jsonl
data/fine-tuning-bailian/generated/evaluation.csv
data/fine-tuning-bailian/generated/manifest.json
```

输出类似：

```json
{
  "outputDir": ".../data/fine-tuning-bailian/generated",
  "train": 4,
  "validation": 1,
  "evaluation": 1
}
```

教学工程为了减少依赖，把评测集生成为 CSV。你在百炼控制台使用时，可以用 Excel 或 WPS 打开 `evaluation.csv`，另存为 XLSX，再上传为评测集。表头保留 `Prompt` 和 `Completion` 两列。

## 五、在百炼里创建训练任务

真实训练这一步在百炼控制台完成。进入“数据管理”上传 `train.jsonl` 和 `validation.jsonl`，平台校验通过后，再进入“模型调优”创建任务。

本讲建议你记录这些信息：

```text
基础模型：
训练方式：SFT 或高效 SFT
训练集版本：
验证集版本：
epoch：
learning rate：
max length：
创建时间：
产物模型名称：
```

为什么要记这么细？因为微调不是一次性的按钮操作。后面如果模型效果变差，你需要知道是哪批数据、哪个基础模型、哪些参数训练出了这个产物。没有这些记录，训练成功页就只是一个截图，解释不了线上问题。

> **截图预留｜图 2 百炼训练任务配置与完成状态**
>
> 截取百炼“模型调优”任务页面。画面需要露出任务名称、基础模型、训练方式、训练集、验证集、主要超参数、任务状态和产物模型名称。请隐藏账号、工作空间 ID、任务 ID、文件路径、账单金额以及任何真实客户数据。若页面信息分散，可以拼成一张上下结构截图，统一宽度 1600px。

图 2：训练任务截图要能证明模型产物来自哪批数据和哪组参数，不能只截“已完成”三个字。

## 六、先做离线评测，别急着相信训练结果

训练任务完成后，不能只看 loss，也不能只看控制台提示“训练成功”。我们要回到同一份冻结评测集，看基础模型和微调模型在相同输入下谁更稳。

本地代码先用 mock 方式演示这个逻辑：

```bash
npm run lesson23:eval
```

输出里有两个模型：

```json
{
  "byModel": [
    {
      "model": "baseline-mock",
      "total": 6,
      "passed": 0,
      "passRate": 0
    },
    {
      "model": "fine-tuned-mock",
      "total": 6,
      "passed": 6,
      "passRate": 1
    }
  ]
}
```

这里的数字只是本地判分器对“坏回复”和“目标回复”的自检，不是百炼真实训练收益。它证明的是：我们已经把“什么叫合格回复”写成了可运行规则。

规则在 `packages/fine-tuning/src/evaluator.ts`：

```ts
export function evaluateReply(sample: FineTuningSourceSample, reply: string): ReplyJudgement {
  const reasons: string[] = [];

  if (reply.length > 120) reasons.push('超过语音播报长度');
  if (forbiddenPatterns.some((pattern) => reply.includes(pattern))) {
    reasons.push('出现未授权承诺');
  }

  return {
    pass: reasons.length === 0,
    reasons
  };
}
```

实际百炼评测时，可以创建一个自定义维度：“客服回复是否合格”，结果类型设为通过/不通过。这个维度内部同时看三件事：

- 事实一致性：只依据订单工具结果，不编造发货状态、快递单号、补偿规则。
- 规则完整性：覆盖当前规则边界，比如未超时、已超时、预售、缺货、地址异常、订单归属不匹配。
- 语音表达：适合电话播报，短句优先，先说结果再给选择。

三项都满足才算通过。百炼结果页如果只显示一个通过率，通常是因为我们把评估维度设置成了一个综合 Pass/Fail 维度。

> **截图预留｜图 3 基础模型与微调模型对照评测**
>
> 截取百炼“模型评测”结果页。画面需要同时看到基础模型、微调模型、同一评测集名称、样本数，以及“客服回复是否合格”的通过率。最好再截一条样本明细，展示微调前后的回复和裁判理由。隐藏账号、工作空间、任务 ID、模型实例 ID 和客户信息。

图 3：对照评测必须使用同一测试集、同一评估维度、同一推理配置，否则通过率差异不能归因到微调。

## 七、微调到底改了什么？

到这里再补一点理论，读起来会更顺。

大模型预训练结束后，已经会中文，也知道很多通用表达。监督微调 SFT 做的不是从零教它说话，而是用一批“输入 + 期望输出”的样本，调整它在特定任务里的输出倾向。

放到客服场景里，输入是模型实际会看到的上下文：用户原话、ASR 备注、订单工具结果、当前规则。期望输出是质检员修订后的合格回复。训练后，模型遇到相似上下文时，会更倾向于先说订单事实，再给处理选项，少写那些听起来客气但容易越权的套话。

它不会因此知道今天真实订单状态，也不会获得取消订单权限。订单事实仍然来自工具，规则仍然来自 Skill 或知识库，写操作仍然要经过 Host 确认和服务端校验。

![预训练、SFT 与强化学习](../images/23-02-pretrain-sft-rl-map.png)

图 4：预训练建立通用语言能力，SFT 学习示范答案，强化学习式后训练用偏好或奖励继续优化行为；线上 Agent 仍要依赖工具、Skill 和 Harness。

## 八、什么时候值得微调？

不是所有回复问题都该训练模型。训练前先过一遍这张判断表：

| 现象 | 先处理哪里 |
|-|-|
| 模型不知道订单是否发货 | 补工具或 MCP，不训练事实 |
| 旧规则和新规则同时出现 | 修上下文组织或 Skill 版本 |
| 用户越权查询别人的订单 | 修权限校验和服务端边界 |
| 工具超时后一直重试 | 修 Harness 恢复与降级 |
| 相同上下文下总是漏说处理选项 | 先改 Prompt/Skill，稳定复现后考虑 SFT |
| 话术总是过长、书面化 | 可作为微调候选 |

我会把微调门槛收得窄一点：失败能稳定复现，Harness 能证明不是工具或权限问题，质检员能写出一致答案，独立评测集能衡量收益。四个条件缺一个，都先别训练。

![微调决策树](../images/23-03-fine-tuning-decision-tree.png)

图 5：上下文、工具、权限和恢复机制都排查后，剩下的稳定模型行为偏差，才适合进入小规模 SFT。

## 九、把微调模型放回语音客服链路

微调模型上线时，不要替换整套系统。比较稳的做法是只替换回复生成模型，并保留基础模型回退入口。

灰度链路可以这样走：

```text
ASR 文本
→ 上下文构建
→ Skill 按需加载
→ MCP 工具查询订单
→ 微调模型生成回复
→ Harness 验证事实、规则和越权承诺
→ TTS 播报
```

Harness 仍然要记录模型版本、Prompt 版本、工具结果、验证结论和最终回复。如果微调模型连续生成不合格回复，就回落基础模型或转人工，并把这次 Trace 放回失败样本池。

这也是微调和前面章节的关联：第 14 讲给事实来源，第 15 讲让能力复用，第 16 讲沉淀任务 SOP，第 19～22 讲证明系统能观测和恢复。微调只处理最后那部分稳定的语言与行为偏差。

## 十、实战产物与阶段验收

本讲产物包括：

- 失败样本：`fixtures/fine-tuning/failure-samples.json`
- 百炼数据生成器：`packages/fine-tuning/src/build-datasets.ts`
- 离线评测器：`packages/fine-tuning/src/offline-evaluate.ts`
- 评测规则：`packages/fine-tuning/src/evaluator.ts`
- 测试用例：`packages/fine-tuning/src/fine-tuning.test.ts`

验收命令：

```bash
npm run lesson23:dataset
npm run lesson23:eval
npm run lesson23:test
```

通过标准：能生成 `train.jsonl`、`validation.jsonl` 和 `evaluation.csv`；JSONL 每行都是合法 `messages` 结构；离线评测能输出基础回复和目标回复的判分原因；测试全部通过。

## 十一、迁移提示：把“催发货”换成“退款资格咨询”

如果最终实战要迁移到退款咨询，不要直接复用这批训练数据。可复用的是数据处理方法：从 Harness 轨迹筛选失败，脱敏，归因，修订目标答案，冻结评测集，再做训练前后对照。

需要替换的是业务样本、规则边界和评测维度。退款咨询里，“是否可退”“是否需要用户确认”“是否涉及运费或补偿”会比发货时间更重要。

## 课程小结

这一讲，我们没有把微调写成一个孤立概念，而是把它放回语音客服系统的最后一段：当工具、MCP、Skill、Harness 都工作正常，模型仍反复生成同类不合格回复时，才用失败样本做小规模 SFT。

微调改变的是模型在特定上下文下的回复倾向，不负责实时事实、业务权限和写操作执行。训练前要有可归因样本，训练后要有同一评测集的对照结果，上线时还要继续接受 Harness 验证。

## 思考题

1. 如果微调后“客服回复是否合格”的通过率上升，但用户打断率也上升，你会优先检查哪些样本和日志？
2. 如果退款政策每两周调整一次，你会把它训练进模型，还是放进 Skill/知识库？为什么？

## 资料与版本

- 阿里云百炼调优数据上传规则：[https://help.aliyun.com/zh/model-studio/text-generation-tuning-data-upload-rules](https://help.aliyun.com/zh/model-studio/text-generation-tuning-data-upload-rules)，核对日期：2026-08-27。
- 阿里云百炼模型调优：[https://help.aliyun.com/zh/model-studio/fine-tuning-api-guide](https://help.aliyun.com/zh/model-studio/fine-tuning-api-guide)，核对日期：2026-08-27。
- 阿里云百炼模型评测：[https://help.aliyun.com/zh/model-studio/model-evaluation-overview](https://help.aliyun.com/zh/model-studio/model-evaluation-overview)，核对日期：2026-08-27。
- LoRA 论文：[https://arxiv.org/abs/2106.09685](https://arxiv.org/abs/2106.09685)。
- InstructGPT 论文：[https://arxiv.org/abs/2203.02155](https://arxiv.org/abs/2203.02155)。
