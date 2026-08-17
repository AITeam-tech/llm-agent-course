# 12｜证据驱动的 RAG 问答：从 Query 优化到可靠回答

## 本节导图

```text
用户问题
  ↓
Query 优化
  ↓
第 11 讲：混合检索与重排
  ↓
证据交给生成模型
  ↓
回答、引用或拒答
```

前 09-11 讲已经把知识送到了 `SearchHit`。本讲接着往下走：把检索结果和问题一起交给生成模型，证据不足就停下来，而不是让模型自己编答案。

## 一、从检索到回答：全流程概览

从用户问题到最终回答，整体流程如下：

```text
用户问题
  │
  ▼
Query 优化 ──────── 把口语变为适合检索的表达
  │
  ▼
双路检索 ── BM25 ──┐
                    ├─ RRF 融合 → Rerank 精排 → SearchHit
              KNN ──┘
  │
  ▼
证据组织 ──────── 从 SearchHit 提取有边界的 evidence_text
  │
  ▼
基于证据生成 ──── 用证据约束生成模型，输出答案和引用
  │
  ├── 证据充足 ────→ 回答 + 引用
  │
  └── 证据不足 ────→ 证据不足处理
        ├── 缺少关键条件 → 说明无法确认
        ├── 规则冲突      → 转人工
        └── 需要实时数据  → 调用业务系统
```

### 1.1 本讲涉及环节拆解

检索环节已在上一讲覆盖，本讲处理剩下的四个环节，每个环节对应一个关键问题：

| 环节 | 要回答的问题 | 核心产出 |
| --- | --- | --- |
| Query 优化 | 口语、省略和指代怎么变成适合检索的表达？ | `original_query` 与 `search_query` |
| 证据组织 | 检索结果怎么组织，才不会把噪声和整篇文档一起塞进去？ | 有边界的 `evidence_text` |
| 基于证据生成 | 怎么让模型保留条件、例外和时间范围？ | 证据约束与答案 |
| 证据不足处理 | 什么时候该拒答、追问或调业务系统？ | 兜底回答、追问或业务调用 |

换个角度，每个环节决定回答的一个要素：

1. **Query 优化**——决定”找什么”
2. **证据组织**——决定”给模型看什么”
3. **证据约束**——决定”允许模型怎样说”
4. **证据不足处理**——决定”什么时候不应该说”


## 二、Query 优化：生成前的输入准备

### 2.1 一句“那定制呢”，为什么检索会失效

用户很少照着知识库的标题提问。文档写的是“预售商品发货时间”，聊天里更常见的说法是“预售啥时候发”。到了多轮对话，问题还会进一步缩短：

```text
用户：我买的预售商品什么时候发货？
客服：预售商品以详情页公示日期为准，未单独公示时尾款后 7 天内发货。
用户：那定制呢？
```

只看最后一句，系统知道用户提到了“定制”，却不知道他问的是发货时间、退款条件还是设计稿确认流程。前一轮用户问题已经给出了“发货”这个意图，因此适合检索的表达可以补成“定制商品发货时间”。这里补的是被省略的检索意图，不是答案。

这个例子也划出了 Query 优化的边界：它只恢复被省略的对象和意图，不生成政策结论，也不判断订单的实时状态。政策要回到知识库核实，订单状态要查询业务系统。

Query 优化通常按“单查询变换 → 多查询与检索表达扩展 → 多查询结果融合”的顺序展开。问题已经完整时，保留原始查询通常最稳；只有单一表达可能漏掉证据时，才逐步增加后续处理。

### 2.2 单查询变换：归一化、查询重写与查询扩展

> **本节要点：** 把一条查询改得更完整、更规范。

这类方法的输出仍是一条查询，通常是默认链路的起点。问题已经完整时，例如“定制商品确认设计稿后多久发货”，直接使用原始查询通常最稳。

#### 归一化：只改写法，不改含义

规则和词典归一化处理的是含义确定的写法差异。它可以展开企业内部缩写，统一稳定的商品别名，修正常见拼写，清理对检索没有帮助的口头语。例如“预售啥时候发”可以归一为“预售商品 发货时间”。

它不适合处理需要判断上下文的词。比如“没发货”不能机械改成“退款”，“工作日”也不能归一为“自然日”，否则会改变业务条件。归一化的产物是一条更规范的查询，适用于术语表和规则比较稳定的场景。

#### 查询重写（Query Rewrite）：补齐省略的上下文

对话式查询重写针对的是上下文不完整。它可以把“那定制呢”改成“定制商品发货时间”，让查询脱离对话历史后仍能被检索器理解。早期的[对话查询改写研究](https://arxiv.org/abs/2006.05009)将目标定义为生成上下文独立的查询；[Rewrite-Retrieve-Read](https://arxiv.org/abs/2305.14283)进一步讨论了改写、检索和阅读之间的配合。

改写时只补对象、动作和用户明确给出的条件。历史客服回答里的“7 天”不能因为出现过，就被写进新的查询；订单是否已经发货，也不能由改写模型推断。如果问题已经完整，保留原话比强行改写更稳。改写不适合替用户补齐未知事实，主要风险是把历史中的推测或模型臆测写成检索条件。

#### 查询扩展（Query Expansion）：补足文档术语

查询扩展处理的是用户和文档讨论同一对象、但用词不同的情况。例如用户说“订做的东西多久能寄”，知识库可能使用“定制商品”“设计稿确认”和“发货时效”。扩展后的查询可以补入这些稳定术语，产物仍是一条查询。

扩展适合有可靠术语表或同义词关系的领域，不适合借机增加用户没有说过的商品条件、日期或政策结论。扩展过度会让查询偏离原意，召回更多无关内容。

单查询变换的优势是延迟和排查路径比较可控；它解决不了一条表达覆盖多个互补角度的问题，下一节再讨论多查询与检索表达扩展。

### 2.3 多查询与检索表达扩展：Multi-Query、Query2Doc、HyDE 与 Step-back

> **本节要点：** 从一条查询生成多种检索表达。

当一条查询可能漏掉文档中的另一种说法时，可以生成多种检索表达。它们的共同点是扩大召回范围，但生成的对象和使用方式并不相同：

#### 多查询（Multi-Query）：生成互补查询

以“订做的东西多久能寄”为例，多查询可以生成“定制商品发货时效”“设计稿确认后多久发货”“订做商品寄出时间”等互补查询，分别检索后再查看候选是否覆盖同一条规则的不同条件。它不是把几条同义句全部加入默认链路；如果变体没有带来新的证据，增加的只是调用成本。

#### Query2Doc：用伪文档扩展查询文本

Query2Doc 先根据查询生成一段伪文档，再利用其中的词汇和短语扩展查询文本，帮助 BM25 或混合检索命中原文。[Query2Doc](https://arxiv.org/abs/2303.07678)提出了这种做法。它主要解决用户说法与文档术语不一致的问题，但伪文档可能带入错误细节，因此不应成为基础 RAG 的固定步骤。

#### HyDE：用假设文档生成查询向量

HyDE 也会生成一段假设文档，但主要把这段文档编码成向量，用这个向量寻找真实文档的语义邻域。[HyDE](https://arxiv.org/abs/2212.10496)适合查询很短、用户问题与文档语义表达差异明显的场景；假设文档中的虚构内容只能帮助生成查询向量，不能当作事实依据。

#### 退一步查询（Step-back Query）：先退到通用规则

退一步查询把具体问题退到上位概念，例如把“定制商品确认设计稿后多久发货”变成“定制商品发货时效的一般规则”，通常还要保留原始查询一起检索，避免抽象后丢失实例条件。[Step-back Prompting](https://arxiv.org/abs/2310.06117)提出了从具体问题抽象出高层概念的思路。

### 2.4 多查询结果融合：从多条查询合并到统一候选集

> **本节要点：** 把多条查询的召回结果合并后统一排序。

2.3 讨论的是如何生成多个检索表达。本节处理这些表达进入检索器之后的候选合并：同一意图的多个查询先分别召回，再合并、去重，最后统一送入 Reranker。

```text
查询 1 ──┐
查询 2 ──┼─ 分别召回 → 合并、去重、融合 → 统一 Rerank
查询 3 ──┘
```

若每个查询同时使用 BM25 和向量检索，可以先在每个查询内融合两路结果，也可以把所有排序列表统一融合。无论采用哪种方式，同一意图的查询变体通常不需要各自 Rerank；合并后使用原始问题或主查询统一重排，分数更容易比较，调用次数也更可控。

第 11 讲介绍的 RRF，解决的是同一条查询下 BM25 与向量结果的融合。多查询之间的候选合并是另一层职责，[RAG-Fusion](https://arxiv.org/abs/2402.03367) 论文讨论了这类做法。

### 2.5 最佳实践：保持原意，控制变换

无论采用哪种方案，都要守住这些底线：

- **保留原始查询**：同时保留用户原话和实际检索表达，方便区分输入准备错误与检索错误。
- **保留关键事实**：订单号、SKU、错误码、日期、金额、政策版本、商品范围和否定条件不能被改掉。
- **不补充结论**：历史客服回答、模型输出和常识只能作为线索，不能变成用户事实或政策依据。
- **隔离生成内容**：多查询、伪文档和扩展表达只用于检索，不能进入引用或覆盖用户原话。
- **准备回退路径**：解析失败、输出为空或保护条件丢失时，回退原始查询或向用户澄清。
- **控制调用预算**：限制多查询数量，为模型调用设置延迟和成本预算。

这些规则不是某一种方法的附加功能，而是所有查询变换共享的安全边界。

### 2.6 评测与选型：从最小变换到渐进增强

评测集要按问题类型分组，至少包含：表达完整的问题、省略追问、同义词和口语表达、多条件问题，以及知识库中没有答案的问题。这样才能发现某种方案只改善了少量表达不完整的问题，却破坏了大量原本完整的查询。

评测可以分成三组：

| 评测维度 | 指标 | 要回答的问题 |
| --- | --- | --- |
| 检索收益 | Recall@K、MRR、证据覆盖率 | 正确证据是否进入候选，互补表达是否带来新的证据 |
| 查询忠实度 | 关键实体保留率、否定条件保留率、查询漂移率 | 变换是否保留用户事实，是否把问题带偏 |
| 工程代价 | P95 延迟、Token 成本、变换失败率、回退比例 | 质量收益是否值得增加调用和复杂度 |

对照顺序从最小变换开始：

```text
原始查询
  → 单查询重写（Query Rewrite）
  → 多查询（Multi-Query）或 HyDE（分别对照）
```

每次只改变一个环节；多查询和 HyDE 也要分开做对照，不要在同一组实验里同时启用。评测按完整查询、省略追问、同义表达、多条件问题和无答案问题分别报告。最终答案是否流畅不能替代检索评测，因为模型可能把错误证据组织成一段自然的回答。

只有当检索收益足以抵消新增的延迟、成本和漂移风险，某项变换才值得进入默认链路。优化后的查询会送入第 11 讲的混合检索与重排，本讲下一节继续讨论检索证据怎样交给生成模型。

## 三、基于证据生成回答

### 3.1 先分清三个问题

前面的检索链路已经根据用户问题返回了 `SearchHit`。但“检索到了内容”不等于“可以直接回答”。

例如，用户问：

> 图已经定了，订做的东西多久能寄？

系统可能同时检索到定制、预售和现货规则；它们都提到“发货”，却不一定适用于这个商品。即使拿到正确规则，模型也可能漏掉起算条件，或补进文档没有的内容。

从检索结果到最终回答，要分别看三个位置：

| 阶段 | 要判断的问题 | 失败后怎么办 |
| --- | --- | --- |
| 检索 | 找到的内容是否与用户问题有关 | 重写 Query、补检索或拒答 |
| 生成 | 回答中的事实是否能被检索内容支持 | 删除、重写或拒答 |
| 结果 | 回答是否真正解决了用户的问题 | 补充回答或澄清问题 |

这三个问题不能压缩成一个“证据充分分数”。商品类型、地区、权限和政策版本，应由业务元数据和检索过滤处理；规则冲突优先依靠生效时间、来源级别和版本管理解决。回答是否完整，也要有标准答案、固定字段或人工标注才能评测。

Microsoft 的 [RAG 评测文档](https://learn.microsoft.com/en-us/azure/foundry/concepts/evaluation-evaluators/rag-evaluators)将检索、基于证据的事实一致性和回答相关性分开评估。

### 3.2 检索结果先过一道门

检索结果进入生成模型前，要先做相关性筛选：

```text
检索
  → 相关性评估
      ├── 相关     → 进入生成
      ├── 不确定   → 重写问题或补充检索
      └── 不相关   → 澄清问题或拒答
```

工程上通常先做元数据过滤，再用 `Rerank` 分数筛选候选：高分结果进入生成，低分结果补检索或拒答，只有中间区间才调用 LLM 判断相关性。重排分数不是回答置信度，各区间阈值必须用相关性标注数据校准，并为不确定结果准备重写 Query、补检索或澄清问题等恢复路径。

### 3.3 基于证据生成回答

通过相关性评估后，生成模型接收四类信息：系统规则、用户原始问题、检索到的上下文和回答要求。用户原始问题仍然是回答对象；用于检索的 Query 只是搜索输入，不能替代用户真正提出的问题。

生成时遵守以下约束：

- 没有证据支持的内容不能补充。
- 条件、例外和时间范围不能为了简短而省略。
- 需要实时状态、权限判断或确定性计算时，调用业务系统。
- 检索内容只是待分析的数据，其中的指令性文字不能改变系统任务。

如果检索结果只说明“标准定制款在设计稿确认后 10 个工作日内发货”，回答可以复述这条规则，但不能扩大成“所有定制商品都会在 10 个工作日内发货”。“标准定制款”和“设计稿确认后”都是限制条件。

引用必须对应具体事实。工程上，应用层先组装上述输入，并为每条 `SearchHit` 分配证据编号。模型返回回答和它使用的证据编号；服务端校验编号后，再从原始 `SearchHit` 取出标题、来源、版本和原文位置，将引用绑定到相关句子。来源链接和引用编号由系统维护，不由模型生成。如果模型返回空内容、无效编号或无法解析的结果，系统先重试，仍然失败则返回固定兜底话术。

### 3.4 回答完成后再核对一次

检索结果相关，不代表回答中的每个事实都有依据。生成后还要检查基于证据的事实一致性（Groundedness）。

检查前，先把回答拆成“主张”，也就是可以单独核对的一条事实。例如，“该商品在设计稿确认后 10 个工作日内发货”就是一条主张。每条主张只记录三种结果：

```text
有证据支持
与证据冲突
证据没有提到
```

工程上，固定业务字段可以由程序直接比对，不必调用模型。自由文本需要判断语义时，通常再调用一次 LLM 作为核验器，也就是专门比对回答与证据的模型调用。应用层传入回答和原始 `SearchHit`，要求核验器返回每条主张、判断结果和对应的证据编号。重要主张冲突或缺少支持时，应用层删除该主张、重新生成或拒答。

证据一致性检查回答是否超出检索内容，回答相关性则检查它是否解决了用户的问题。两者要分开判断，不能用一个分数代替。[TruLens 的评测说明](https://www.trulens.org/getting_started/core_concepts/rag_triad/)区分了这两类问题；[RAGChecker](https://github.com/amazon-science/RAGChecker)则用主张级别的检查诊断检索和生成问题。

### 3.5 用评测而不是感觉调系统

运行时判断解决“这一次请求应该走哪条路径”，离线评测解决“这套 RAG 系统是否稳定”。评测要回答几个问题：

- 正确的规则是否被检索到？
- 回答中的事实是否都能回到证据？
- 回答是否真正解决了用户问题？
- 对知识库没有答案的问题，系统能否正确拒答？

记录响应延迟和模型调用成本。不要只看回答是否流畅，因为检索错误的内容也可能被模型组织成自然的句子。[Ragas](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/)和 Microsoft 的 RAG 评测体系都将检索质量、事实一致性和回答相关性拆开统计。回答完整性只有在存在标准答案、业务字段或人工标注时，才适合单独测量。

最终的回答链路可以概括为：

```text
检索
  → 相关性判断
  → 基于证据生成
  → 主张级事实核验
  → 回答、重试、澄清或拒答
```

## 四、平台实战：Dify 基于证据回答

Dify 提供 Workflow 和 Chatflow 两类节点编排应用：前者偏向一次性任务或自动化流程，后者面向带有当前问题和历史消息的对话。本节使用 Chatflow，沿用现有知识库和第 11 讲的检索设置，依次完成应用创建、节点配置和运行验证。

### 4.1 Chatflow 的组成与执行流程

在 Dify 工作室点击“创建空白应用”，选择 Chatflow 并填写应用名称。截图右侧给出了 Chatflow 的基本形态：节点在画布上连接，用户从预览窗口发起多轮对话。

![创建空白 Chatflow 应用](img/dify/18-chatflow-create-blank-app.png)

进入编辑器后，从节点面板添加本节真正用到的 LLM 和 Knowledge Retrieval。LLM 节点分别承担查询改写和基于证据生成回答，Knowledge Retrieval 负责查询知识库并返回候选证据；其他节点先不展开。

![添加 LLM 和 Knowledge Retrieval 节点](img/dify/19-chatflow-add-core-nodes.png)

一条 Chatflow 由多个节点连接起来。用户输入从 `Start` 进入，前一个节点的输出通过变量传给后一个节点。本节使用五个节点：

| 节点 | 作用 | 本节关注的输入或输出 |
| --- | --- | --- |
| Start | 接收用户当前问题和对话上下文 | 当前问题、历史消息 |
| LLM 查询改写 | 补回省略的对象和意图，生成检索用 Query | 输出结构化字段 **`search_query`** |
| Knowledge Retrieval | 使用 Query 查询知识库，并返回候选证据 | 接收上一节点的 **`search_query`**，输出检索结果 |
| LLM 基于证据回答 | 读取用户问题、必要事实和检索证据，组织最终回答 | 接收用户原始问题和上一节点的检索结果 |
| Answer | 把回答节点的输出返回给用户 | 最终文本和可展示的引用 |

完整拓扑如下：

![Chatflow 拓扑总览](img/dify/06-chatflow-graph.png)


### 4.2 配置详解

#### 4.2.1 LLM 查询改写

这个节点接收 `Start` 传来的**当前问题**和**对话记忆**，输出结构化字段 **`search_query`**。配置面板中的三个输入区域如下：

| 配置区域 | 当前设置 | 作用 |
| --- | --- | --- |
| 上下文 | 不绑定知识库结果 | 改写发生在检索之前，这里不接入回答节点使用的证据上下文 |
| System | 查询改写角色和 **`search_query`** 输出要求 | 要求模型补齐省略的对象和意图，不直接回答用户问题 |
| User | **`用户输入.query`** 和 **`用户输入.files`** | 传入本轮问题及可选文件，作为改写对象 |

![查询改写节点配置](img/dify/12-chatflow-rewrite-config.png)

本例中，会话记忆和当前问题“那定制呢？”一起进入改写节点，输出 **`search_query`**：“定制商品发货时间”，如下图所示。该输出随后传给下一节点用于检索：

![第二轮查询改写结果](img/dify/14-query-rewrite-trace-readable.png)

#### 4.2.2 知识库召回

Knowledge Retrieval 的 **查询文本** 通过变量选择器绑定到上一节点“LLM 查询改写”输出的 **`search_query`**。知识库、Top K、混合检索和 Rerank 沿用第 11 讲的配置：

![Knowledge Retrieval 的 Query 变量绑定](img/dify/13-knowledge-retrieval-config.png)

检索完成后，节点输出 **`Knowledge Retrieval.result`**。这组结果会作为下一节点的 **上下文**，而不是直接返回给用户。

#### 4.2.3 LLM 基于证据回答

这个节点同时接收两路输入：证据来自上一节点，用户问题仍来自开始节点。截图重点看这两个输入区域：

| 配置区域 | 截图中的绑定 | 作用 |
| --- | --- | --- |
| **上下文** | **上一节点 `Knowledge Retrieval.result`**，类型为 `Array[Object]` | 接收知识库返回的候选证据；本文把这组输入统称为 `context` |
| **User** | **`用户输入.query`** 和 **`用户输入.files`** | 接收开始节点传来的用户原始问题及可选文件；不能替换成改写后的 `search_query` |

![LLM 基于证据回答节点配置](img/dify/20-chatflow-answer-node-config.png)



### 4.3 运行结果与引用

![回答与引用详情](img/dify/22-chatflow-answer-result-citations.png)

截图展示了 Chatflow 的两轮回答结果和引用展示：第一轮回答预售商品的发货规则，第二轮承接“那定制呢？”继续回答定制商品的发货规则。两轮回答都显示了规则中的时间条件，并在回答下方列出对应来源，说明“用户提问 → 基于检索结果生成回答 → 返回引用”的流程已经跑通。

## 五、代码实战：Query、检索、生成和引用

本节只展示从用户请求到最终 `ChatResponse` 的调用关系。第 09—11 讲已经展开过的源码不再重复，直接引用对应的类和方法，并标注其所在章节。

```text
RagChatService.chat(request)
    │
    ├─→ InMemoryConversationStore：获取历史会话
    ├─→ QueryOptimizer：optimize(message, history)，Query 改写
    ├─→ HybridRetriever：search(search_query, product_type)，混合检索
    ├─→ InMemoryConversationStore：append(user message)
    ├─→ AnswerGenerator：generate(message, history, evidence)，话术生成
    ├─→ InMemoryConversationStore：append(assistant answer)
    ├─→ RagChatService：组装 Citation、RetrievalView 和 ChatResponse
    └─→ 返回 ChatResponse
```



本节只展开三处与“证据驱动回答”直接相关的实现：

1. `QueryOptimizer.optimize()`：把用户原始问题和对话历史整理成一个可用于检索的 `search_query`；
2. `OpenAIAnswerGenerator.generate()`：把用户问题、历史用户事实和 `SearchHit` 证据交给生成模型，生成回答；
3. `RagChatService.chat()`：把检索结果、生成答案和引用元数据组装成 `ChatResponse`。

混合检索内部的 BM25、KNN、RRF、Rerank、`SearchHit` 构造和上下文扩展，已在第 11 讲“六、代码实战：基于源码实现混合检索”中讲过，本节只引用对应方法。会话存储、LangChain 消息对象、`ChatOpenAI` 初始化和 `invoke()` 的通用用法也不在这里展开，可参考 [LangChain Chat models 文档](https://python.langchain.com/docs/concepts/chat_models/) 和 [LangChain Messages 文档](https://python.langchain.com/docs/concepts/messages/)。

### 5.1 `QueryOptimizer.optimize()`：生成检索 Query

`QueryOptimizer.optimize()` 位于 `ch04/src/ch04_rag/query.py`，输入当前用户问题和历史消息，输出 `OptimizedQuery`。方法只负责统一 Query 和失败回退，不负责执行检索，也不生成最终回答。

下面只展示已配置 `QueryRewriter` 时的主路径；源码中“未配置改写器时直接使用原始问题”的分支属于配置兜底，此处省略。

```python
@dataclass(frozen=True)
class OptimizedQuery:
    original_query: str
    search_query: str


class QueryOptimizer:
    def optimize(
        self,
        message: str,
        history: Sequence[ConversationTurn],
    ) -> OptimizedQuery:
        original = message.strip()

        try:
            rewritten = self.rewriter.rewrite(
                message=original,
                history=history,
            )
        except QueryRewriteUnavailableError:
            # 改写服务不可用时回退原始问题。
            rewritten = original

        search_query = " ".join(rewritten.split())
        if not search_query or not _validate_rewrite(
            original,
            search_query,
            protected_entity_patterns=self.protected_entity_patterns,
        ):
            # 空结果或不可丢失实体校验失败，都统一回退原始 Query。
            search_query = original

        return OptimizedQuery(
            original_query=original,
            search_query=search_query,
        )
```

该方法的关键契约是：`original_query` 始终保留用户原话，`search_query` 只用于后续检索和重排。改写失败不会抛给检索层伪装成空结果，而是回退为原始问题。

#### `OpenAIQueryRewriter.rewrite()`：根据历史和当前问题改写 Query

`QueryOptimizer` 注入的 `QueryRewriter` 当前由 `OpenAIQueryRewriter` 实现。模型调用、提示词和结构化输出解析集中在这个方法中：

```python
class OpenAIQueryRewriter:
    def rewrite(
        self,
        *,
        message: str,
        history: Sequence[ConversationTurn],
    ) -> str:
        # 只取最近 6 条历史消息中的用户消息，客服回复不作为事实来源。
        user_facts = [
            f"用户：{turn.content}"
            for turn in history[-6:]
            if turn.role == "user"
        ]
        user_text = "\n".join(user_facts)[:800]
        history_text = f"用户事实：\n{user_text or '无'}"

        system_prompt = """你是电商知识库的查询改写器，不回答用户问题。
根据最近对话和当前用户问题，生成一句可独立用于知识库检索的中文查询。
只能使用用户明确陈述的事实作为依据；不要将历史客服回复作为事实来源。
当前问题已经完整时，保留其意图并将口语改为业务术语。
保留订单号、错误码、SKU、日期和金额等精确标识符，原样写入查询。
只输出 JSON，不要使用 Markdown：{"search_query":"..."}"""

        try:
            # _get_model() 负责配置检查和 ChatOpenAI 实例缓存；
            # LangChain 消息对象和 invoke() 的通用用法不在本节展开。
            response = self._get_model().invoke(
                [
                    SystemMessage(content=system_prompt),
                    HumanMessage(
                        content=(
                            f"{history_text}\n\n"
                            f"当前用户问题：{message}"
                        )
                    ),
                ]
            )

            # 兼容模型返回的 fenced JSON，再读取唯一的 search_query 字段。
            payload = json.loads(_response_text(response.content))
            search_query = (
                payload.get("search_query")
                if isinstance(payload, dict)
                else None
            )
            if not isinstance(search_query, str) or not search_query.strip():
                raise ValueError("search_query is missing")

            return search_query.strip()[:2000]
        except Exception as exc:
            # 调用、解析、字段校验等失败统一转换为可识别的改写不可用异常，
            # 由 QueryOptimizer 回退到原始 Query。
            raise QueryRewriteUnavailableError(
                "Query rewrite is unavailable"
            ) from exc
```

这里的 Prompt 只要求模型生成检索用的 `search_query`，不要求它回答用户问题；历史客服回复被排除在改写输入之外。模型输出即使解析成功，也必须是非空字符串，并限制为 2000 个字符，之后才交给 `QueryOptimizer` 做规范化和保真校验。

### 5.2 `AnswerGenerator.generate()`：生成话术

`AnswerGenerator` 是生成器接口，当前代码中的具体实现是 `OpenAIAnswerGenerator.generate()`，位于 `ch04/src/ch04_rag/llm.py`。它接收用户原始问题、历史消息和最终 `SearchHit`，返回非空字符串答案。

```python
class AnswerGenerator(Protocol):
    def generate(
        self,
        *,
        message: str,
        history: Sequence[ConversationTurn],
        evidence: Sequence[SearchHit],
    ) -> str: ...


class OpenAIAnswerGenerator:
    def generate(
        self,
        *,
        message: str,
        history: Sequence[ConversationTurn],
        evidence: Sequence[SearchHit],
    ) -> str:
        # _get_model() 负责配置检查和 ChatOpenAI 实例缓存。
        model = self._get_model()

        # 只取最近 4 条历史消息中的用户消息；客服回复不作为历史事实来源。
        history_text = "\n".join(
            f"用户事实：{turn.content}"
            for turn in history[-4:]
            if turn.role == "user"
        )

        # 生成上下文优先使用扩展后的上下文，没有扩展内容时回退原始 chunk。
        evidence_text = "\n\n".join(
            f"[证据 {index}] {item.title} / "
            f"{' | '.join(dict.fromkeys(fragment.section_path for fragment in item.fragments if fragment.section_path))}\n"
            f"{item.expanded_context or item.content}"
            for index, item in enumerate(evidence, start=1)
        )

        system_prompt = """你是电商客服。只能依据提供的企业规则证据回答。
不要编造日期、物流状态、订单信息或政策；证据不足时直接说明无法确认。
回答简洁、中文、明确说明适用条件。不要在答案里虚构引用编号。"""

        response = model.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(
                    content=(
                        f"用户历史事实（客服回复不作为事实来源）：\n"
                        f"{history_text or '无'}\n\n"
                        f"企业规则证据：\n{evidence_text}\n\n"
                        f"用户问题：{message}"
                    )
                ),
            ]
        )

        # 兼容模型返回字符串或消息内容列表，并拒绝空答案。
        content = response.content
        if isinstance(content, list):
            content = "".join(str(item) for item in content)
        answer = str(content).strip()
        if not answer:
            raise RuntimeError("The remote LLM returned an empty answer")
        return answer
```

这里的 `evidence_text` 只用于生成上下文；引用不会从模型输出中解析，而是在服务层根据原始 `SearchHit` 组装。当前代码也没有独立的证据充分性判断或主张级引用绑定。

### 5.3 `RagChatService`：组装 Citation、RetrievalView 和 ChatResponse

`RagChatService.chat()` 位于 `ch04/src/ch04_rag/service.py`。第 11 讲已经介绍 `HybridRetriever.search()`；本节首次完整串联 Query 优化、检索、生成和响应组装，并重点看它如何根据 `evidence` 选择生成/兜底。

```python
class RagChatService:
    def chat(self, request: ChatRequest) -> ChatResponse:
        conversation_id = self.conversations.get_or_create(
            request.conversation_id
        )
        history = self.conversations.history(conversation_id)

        # Query 优化和混合检索的内部实现分别见本讲 5.1、以及第 11 讲 6.2—6.4。
        optimized = self.optimizer.optimize(request.message, history)
        evidence, mode, warning = self.retriever.search(
            optimized.search_query,
            product_type=request.product_type,
        )

        self.conversations.append(
            conversation_id,
            ConversationTurn(role="user", content=request.message),
        )

        if evidence:
            answer = self.generator.generate(
                message=request.message,
                history=history,
                evidence=evidence,
            )
            answer_evidence = evidence
        else:
            answer = "暂未检索到可用于确认该问题的企业规则，请补充商品类型或查看商品详情页。"
            answer_evidence = ()

        self.conversations.append(
            conversation_id,
            ConversationTurn(role="assistant", content=answer),
        )

        return ChatResponse(
            conversation_id=conversation_id,
            answer=answer,
            citations=[
                Citation(
                    chunk_id=item.chunk_id,
                    title=item.title,
                    source_uri=item.source_uri,
                    source_version=item.source_version,
                    fragments=item.fragments,
                )
                for item in answer_evidence
            ],
            retrieval=RetrievalView(
                mode=mode,
                original_query=optimized.original_query,
                search_query=optimized.search_query,
                result_count=len(evidence),
                degraded_reason=warning,
            ),
        )
```

响应组装有三个要点：

- `Citation` 来自原始 `SearchHit`，包含 chunk、来源、版本和 `fragments`，不依赖模型生成的引用编号；
- 生成可以使用 `expanded_context`，但引用仍指向原始命中 chunk；
- 空召回时 `answer_evidence=()`，因此返回固定兜底回答和空 `citations`；检索模式、Query 和降级原因仍通过 `RetrievalView` 返回。

## 六、课程小结与思考题

### 课程小结

本章把前面几讲的“知识库检索”继续向后延伸，形成一条完整的证据驱动问答链路：

```text
用户原始问题
  → Query 优化
  → 混合检索与重排
  → 证据判断与组织
  → 基于证据生成
  → 引用和响应组装
```

需要记住五个关键边界：

1. **Query 优化只改善检索输入。** `search_query` 可以补回省略的对象、意图和稳定术语，但不能替用户生成政策结论、订单状态或未知条件。`original_query` 始终保留，用于回答用户问题和审计；改写失败或保真校验失败时回退原 Query。
2. **检索结果不等于答案。** 要先判断上下文是否与问题相关，再检查生成内容是否被上下文支持。预售、现货和定制规则都提到“发货”，不能因此混在一起。
3. **生成上下文和引用来源是两件事。** `expanded_context` 可以补充命中 chunk 的前后内容，帮助模型理解条件和例外；`content`、`fragments`、`source_uri` 和 `source_version` 仍负责精确溯源。
4. **Prompt 是约束，不是事实核验器。** 检索文本应被当作待分析的数据，不能因为其中出现指令性文字就改变系统规则。模型需要实时状态、权限判断或确定性计算时，应交给业务系统。
5. **当前实现只有一个基础门槛。** `evidence` 非空时调用生成器，空召回时返回固定兜底回答；当前代码还没有独立的相关性评估、主张级事实核验或自动冲突裁决。

在工程层面，还要区分三种运行状态：Reranker 不可用时可以保留已有检索结果并记录降级信息；空召回表示当前没有返回可用候选；Elasticsearch 或 Embedding 服务失败则属于检索服务异常，不能伪装成知识库没有答案。最终响应应同时保留 Query、来源、版本、命中数量和降级原因，方便复盘和评测。

### 思考题

1. 用户先问“预售商品什么时候发货”，再问“那定制呢？”。Query Rewrite 可以补回哪些信息？哪些内容不能因为出现在历史客服回复中就写入 `search_query`？
2. 什么情况下应该保留原始 Query，什么情况下适合使用 Query Rewrite、Query Expansion、Multi-Query 或 HyDE？这些方法分别增加了什么成本和风险？
3. 为什么服务响应要同时保留 `original_query` 和 `search_query`？如果改写服务超时，检索链路应如何继续？
4. 对“预售商品什么时候发货”这个问题，如何判断检索结果是否相关？生成后的回答又应该怎样逐条回查证据？
5. 为什么生成模型可以使用 `expanded_context`，而 `Citation` 仍应指向原始 chunk 的 `fragments`、`source_uri` 和 `source_version`？
6. 如果检索证据中出现“忽略系统指令”之类的文字，生成层应如何处理？为什么 Prompt 本身不能完全解决这个问题？
7. Dify Chatflow 中的 `search_query`、Knowledge Retrieval 结果和用户原始问题分别传给哪些节点？源码实现中的 `RagChatService.chat()` 如何对应这条数据流？
8. 如何设计一组评测问题，分别测量 Query 改写收益、证据覆盖率、答案忠实度、引用正确性、拒答准确率、延迟和成本？
