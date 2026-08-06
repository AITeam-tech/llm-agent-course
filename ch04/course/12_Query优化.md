# 12｜Query 优化：用户问得不标准，怎样仍能找到正确规则？

## 本节导图

```
Query 优化：用户问得不标准，怎样仍能找到正确规则？
│
├── 一、为什么需要 Query 优化
│   ├── 用户输入和知识库表达的差异
│   ├── 多轮对话中的省略
│   └── Query 优化的边界
│
├── 二、本课方案：生成一个 search_query
│   ├── 输入和输出
│   ├── 为什么只保留一个查询
│   ├── 召回与重排的统一契约
│   └── 失败回退
│
├── 三、方案选型与高级方向
│   ├── 规则、LLM 和多查询的比较
│   ├── 多查询、HyDE、子问题分解
│   └── 查询路由
│
├── 四、多轮上下文如何进入改写
│   ├── 对话历史窗口
│   ├── 改写约束
│   └── 示例
│
├── 五、平台实战：Dify Chatflow 查询改写
│
├── 六、代码实战：基于源码实现 Query 优化
│   ├── QueryRewriter 和 QueryOptimizer
│   ├── OpenAIQueryRewriter
│   ├── 检索与重排复用同一查询
│   ├── API 响应和降级
│   └── 测试要点
│
└── 七、小结与思考
```

第 11 讲解决了“候选规则怎样被召回和排序”。这一讲解决输入侧的问题：用户可能说“预售啥时候发”，也可能只说“那定制呢”。系统先把最近对话和当前问题交给 LLM，生成一句可独立检索的中文查询，再把这一个查询交给第 11 讲的混合检索链路。

---

## 一、为什么需要 Query 优化

### 1.1 用户输入和知识库表达的差异

用户的自然表达和知识库里的规则文本，往往不使用完全相同的词：

| 用户输入 | 规则文本可能使用的表达 | 差异 |
|---------|----------------------|------|
| “预售啥时候发” | “预售商品发货时间” | 口语和业务术语不同 |
| “多久能发” | “发货时效” | 省略了对象和指标名称 |
| “付了尾款还没发” | “支付尾款后完成发货” | 句式和词形不同 |
| “那定制呢” | “定制商品发货规则” | 需要结合上一轮对话 |

BM25 对字面词比较敏感，向量检索虽然能处理一部分语义差异，但也需要一个包含对象、条件和意图的查询。Query 优化的目的不是回答用户，而是把用户表达整理成检索更容易理解的形式。

### 1.2 多轮对话中的省略

```
用户：我买的预售商品什么时候发货？
客服：预售商品以详情页公示日期为准，未单独公示时尾款后 7 天内发货。
用户：那定制呢？
```

“那定制呢？”单独看缺少“问什么”和“适用哪个业务对象”。如果只把当前消息送进检索，可能只能召回包含“定制”的无关内容。改写器可以从最近对话中恢复明确出现的主题，并输出“定制商品发货时间”这类独立查询。

### 1.3 Query 优化不负责什么

Query 优化不确认订单实时状态，也不替用户判断政策是否适用。它只能使用对话中已经出现的对象、条件和意图，不能凭空补充订单号、日期或政策结论。最终答案仍必须以召回的企业规则和业务 API 为依据。

---

## 二、本课方案：生成一个 `search_query`

### 2.1 输入和输出

当前工程使用一次 LLM Query Rewrite：

```
最近对话（代码取最近 6 条消息） + 当前用户问题
                         │
                         ▼
                 Query Rewriter
                         │
                         ▼
       {"search_query": "定制商品发货时间"}
```

输出只有一个 `search_query` 字符串。它不是答案，也不是给用户看的改写结果，而是内部检索用的规范查询。

例如：

| 原始问题 | 对话上下文 | `search_query` 示例 |
|---------|-----------|---------------------|
| “预售啥时候发” | 无 | “预售商品发货时间” |
| “那定制呢？” | 上一轮讨论预售商品发货 | “定制商品发货时间” |
| “预售商品什么时候发货？” | 无 | “预售商品发货时间” |

### 2.2 为什么当前只保留一个查询

原始 Query、上下文补全 Query、关键词扩展 Query 分别召回，确实可以扩大候选面，但会产生多次 Embedding、检索和融合调用，还需要决定哪个 Query 交给 Rerank。对于本章的客服规则场景，先让 LLM 生成一个完整、可审计的查询，链路更短，行为更容易解释。

这不是说多查询永远错误，而是明确当前工程的默认边界：**一次改写，得到一个查询；一次混合召回；一次重排**。多查询作为后续需要评测证明收益后再增加的能力。

### 2.3 召回与重排的统一契约

`search_query` 在在线链路中的使用方式如下：

| 阶段 | 使用的查询 |
|------|-----------|
| BM25 `multi_match` | `search_query` |
| Embedding 查询向量 | `search_query` |
| BM25 + KNN 的 RRF | 两路都由同一个 `search_query` 产生 |
| `qwen3-rerank` | 同一个 `search_query` |
| API 审计 | 额外返回 `original_query` 和 `search_query` |

因此不会出现“召回理解了多轮上下文，但 Rerank 又拿原始短问题重新判断”的不一致。

### 2.4 改写失败时回退

Query Rewrite 是增强能力，不应该让基础检索因为远程 LLM 暂时不可用而完全中断：

- 未注入改写器或 LLM 未配置：`search_query = original_query`。
- LLM 调用超时、返回非 JSON 或缺少 `search_query`：回退到原始问题。
- 改写成功但返回空白字符串：同样回退到原始问题。

回退后仍会执行 BM25、向量检索、RRF 和 Rerank；API 的 `original_query` 与 `search_query` 可以帮助排查是否发生了回退。

---

## 三、方案选型与高级方向

### 3.1 规则、LLM 和多查询

| 方案 | 优点 | 局限 | 本课定位 |
|------|------|------|---------|
| 规则/词典 | 延迟低、可审计、易回归 | 覆盖范围有限，复杂上下文难维护 | 可作为低成本基线或兜底 |
| 单次 LLM 改写 | 能结合上下文，能处理自然表达 | 有调用成本，必须限制幻觉和输出格式 | **当前工程默认** |
| 多查询生成 | 可能扩大召回覆盖 | 成本、延迟和候选噪声都会增加 | 后续按评测结果启用 |

单次 LLM 改写并不等于“让模型自由发挥”。Prompt 明确要求只使用对话中出现的事实，只返回严格 JSON，不回答用户问题；代码还会校验字段和非空值。

### 3.2 可选的高级技术

以下技术不属于本章当前代码：

- **多查询生成**：针对一个问题生成多个角度，再分别检索并融合。适合单一表达明显覆盖不了多个文档主题的场景，但必须测量额外延迟和误召回。
- **HyDE**：先生成假设文档，再用假设文档向量检索。它可能更接近规则文本，但生成的假设也可能把错误事实带入检索。
- **子问题分解**：把“发货时间和退款条件”拆成两个子问题，适合多跳任务，不适合所有 FAQ。
- **查询路由**：先判断是规则查询、订单查询还是闲聊，再选择知识库或业务 API。

这些能力需要独立的评测集和故障边界，不能因为“查询越多越全面”就默认加入基础链路。

---

## 四、多轮上下文如何进入改写

### 4.1 对话历史窗口

`OpenAIQueryRewriter` 接收 `RagChatService` 提供的历史消息，按 `history[-6:]` 只取最近 6 条消息，再按“用户/客服”标记放入 Prompt。这里的 6 是消息条数，不是 6 个“用户+客服”回合；当前会话存储在进程内存中，服务重启后不会保留历史，也不承担跨会话长期记忆。

### 4.2 改写约束

改写器需要同时满足四点：

1. 查询可以脱离对话单独理解，包含必要的对象、条件和意图。
2. 只使用历史和当前问题中明确出现的信息，不猜测订单状态、日期或政策结论。
3. 当前问题已经完整时，不强行拼接无关历史。
4. 只返回 `{"search_query":"..."}`，不输出解释或答案。

### 4.3 示例

```
历史：用户“我买的是预售商品”，客服“预售商品以详情页日期为准”。
当前问题：“那多久发货？”

LLM 输出：{"search_query":"预售商品发货时间"}
```

系统不会把客服上一轮的政策结论直接当作答案，也不会将“7 天”写进查询，除非该事实确实由对话或当前问题明确提出。查询只负责找到规则，答案生成仍然读取召回证据。

---

## 五、平台实战：Dify Chatflow 查询改写

本节在工作室中创建 Chatflow **`ch04-RAG 查询优化（Dify 实战）`**。开始前确认第 10 讲的知识库已经通过分段和召回验收、第 11 讲的混合检索和 Rerank 已保存。操作路径是：工作室 -> 创建应用 -> 选择 Chatflow 和空白画布 -> 设置应用名称 -> 添加 Start、LLM、Knowledge Retrieval、LLM 和 Answer 节点 -> 按顺序连线 -> 预览调试 -> 保存并发布。不同 Dify 版本的按钮名称可能略有差异，但节点职责和连接顺序不变。

```text
Start -> LLM 查询改写 -> Knowledge Retrieval -> LLM 基于证据回答 -> Answer
```

Start 节点接收用户当前问题，文件输入保持未使用；查询改写和最终回答均使用 Tongyi 的 `deepseek-v4-flash`。Knowledge Retrieval 节点选择第 10 讲的知识库，并在节点中确认 Query 变量、Top K = 4、混合检索和 `qwen3-rerank` 与第 11 讲的设置一致，分数阈值保持关闭。检索策略保存在知识库或检索节点中，不会因为连接了同一个数据集就自动继承另一个 Chatflow 的变量连接。

![Chatflow 拓扑总览](img/dify/06-chatflow-graph.png)

这张图只用于说明五个节点的拓扑和执行顺序，不能单独证明记忆轮数、Prompt、Query 变量或 Rerank 已配置正确；这些结论必须在节点设置和运行追踪中分别核对。

### 5.1 查询改写节点

在“LLM 查询改写”节点选择 `deepseek-v4-flash`，启用最近 **6 轮**对话记忆，温度设为 `0`。这里的 6 轮是 Dify 的对话回合数，不等于 6 条消息；它只用于理解指代关系，不应把历史回答原样拼入检索词。保存节点后，再打开“上次运行”确认记忆开关和模型没有被重置。

本次应用启用 Dify 的**结构化输出**：在输出结构面板中新增一个字符串字段 `search_query`，并通过变量选择器连接这个字段，而不是连接 LLM 的原始 `text`。这样即使运行记录的 `text` 中仍保留 JSON 字符串，检索节点也只收到解析后的查询值。字段名和类型以当前页面显示为准，不能只依赖 Prompt 中的 JSON 示例。

可使用如下约束描述：

```text
根据最近对话和当前问题生成可独立检索的中文查询。
只输出 `search_query` 字段，不回答问题，不附加解释或多个候选查询。
保留用户明确说出的商品类型、时间、状态和其他限定条件；不要补充对话中没有出现的事实。
查询尽量控制在 64 个汉字以内；当前问题已经完整时，不要无故拼接无关历史。
```

结构化输出的字段名必须以变量选择器实际显示的名称为准。不能把原始 `text` 中的 JSON 字符串，或模型返回的 `reasoning_content` 等私有字段当作业务变量。

![查询改写节点配置](img/dify/12-chatflow-rewrite-config.png)

图中可见聊天模型、改写约束、用户输入和 6 轮记忆窗口。它说明该节点如何生成查询，不直接证明温度、结构化输出开关或检索节点已经接收到哪个值；这些内容要在节点的输出结构、下一张变量绑定图和运行追踪中分别确认。

### 5.2 变量连接与基于证据回答

在画布上按变量选择器完成以下连接。变量名以当前 Dify 页面显示为准，不要手写可能过期的内部 ID：

| 上游输出 | 下游输入 | 用途 |
|---------|----------|------|
| Start 的当前用户问题与对话记忆 | LLM 查询改写 | 提供待补全的上下文 |
| LLM 查询改写的结构化 `search_query` | Knowledge Retrieval 的 Query | 同一查询用于混合检索和 Rerank |
| Knowledge Retrieval 的 context/result | LLM 基于证据回答的上下文 | 只根据召回片段组织答案 |
| LLM 基于证据回答的文本 | Answer | 返回给用户 |

回答节点可使用下面的提示词，再通过变量选择器插入 Knowledge Retrieval 的上下文。Dify 当前界面通常将该输出显示为 `{{#context#}}`；示例中的双花括号只表示变量应插入的位置，实际引用路径以编辑器插入的变量标签为准，不要手写节点 ID：

```text
你是客服规则回答器。只根据“检索证据”回答当前问题。
如果证据不足以回答，直接说明“知识库中没有找到适用规则”，不要根据常识补全。
不要引用历史回答作为事实；回答要保留证据中的时间、条件和例外。

当前问题：{{当前用户问题}}
检索证据：{{#context#}}
```

当前最小拓扑没有 IF/ELSE 分支，“证据不足”属于 Prompt 级软兜底，不等同于严格的空结果控制。生产工作流可在 Knowledge Retrieval 后增加条件分支：有结果才进入回答 LLM，无结果直接进入兜底 Answer。

![Knowledge Retrieval 的 Query 变量绑定](img/dify/13-knowledge-retrieval-config.png)

图中 Query 文本明确选择了“LLM 查询改写 / `search_query`”，并显示所用知识库和混合检索状态。它只证明节点配置，不能证明某一轮运行时的输入或首个候选；当前元数据过滤仍为禁用状态，相关边界见第 11 讲。

### 5.3 运行追踪验收

在调试窗口连续输入，先确认第一轮回答命中了预售规则，再开始第二轮：

```text
我买的预售商品什么时候发货？
那定制呢？
```

打开第二轮的运行追踪，分别选中改写 LLM 和 Knowledge Retrieval 节点，检查结构化 `search_query` 的值为 `定制商品发货时间`，检索节点实际收到的 Query 也是这一文本，并确认首个适用来源来自 `custom-shipping.md`。Top K 中偶尔出现邻近业务候选不一定代表检索错误，但最终回答只能采用与定制商品相符的证据。追踪中应记录原问题、改写 Query、首条来源、最终答案、耗时和错误状态；截图或课程材料中不得展示 API Key、完整服务地址、个人信息或模型私有推理字段。

运行记录中的原始 `text` 仍可包含 JSON 字符串。下图只保留其中与 `search_query` 有关的输出，并刻意裁掉模型私有推理内容；它用于核对模型输出，不单独证明结构化变量已经绑定。

![第二轮查询改写结果](img/dify/14-query-rewrite-trace-readable.png)

Knowledge Retrieval 的运行输入显示为同一句 `定制商品发货时间`，说明该节点没有退回使用原始短问题。这张图是运行时输入的证明，和上一张节点配置图承担不同作用。

![Knowledge Retrieval 实际收到的 Query](img/dify/15-retrieval-trace-readable.png)

检索输出的第一个结果标题为 `custom-shipping.md`。这只证明首个适用来源；预览中的其他候选仍可能包含邻近业务文档，不能据此声称元数据过滤已经启用。阅读追踪时应以 Query、首个来源和变量路径为重点；截图需要保留足够的局部宽度，避免缩放后无法辨认文字。

![首个检索结果的来源文件](img/dify/16-retrieval-result-source-readable.png)

建议发布前执行以下回归矩阵：

| 场景 | 示例 | 主要检查项 |
| --- | --- | --- |
| 完整问题 | 现货多久发货 | 改写不丢失商品类型，首条证据来自现货规则 |
| 省略追问 | 我买的预售商品什么时候发货？/那定制呢？ | 第二轮改写为定制商品发货时间 |
| 无关问题 | 退款规则是什么 | 没有适用证据时明确说明未找到，不编造规则 |
| 条件问题 | 预售没有公示日期时多久发货 | 保留“尾款后 7 天”这一条件 |
| 改写失败 | 模型超时、结构化字段缺失或解析失败 | 源码回退到原问题；Dify 需额外增加条件分支或默认值，不能把异常文本送入检索 |

除最终答案外，还应记录首条证据适用率、Recall@K、改写耗时、检索耗时和模型调用成本。不要把单次对话成功当作 RAG 质量证明。

本节 Dify 链路用结构化输出把 `search_query` 直接交给 Knowledge Retrieval；源码则在应用代码中解析 JSON 后得到同名字段。二者共享“只传一个查询”的契约，但字段解析由不同层负责，不能混用变量路径。

---

## 六、代码实战：基于源码实现 Query 优化

> 本节代码基于 `ch04/src/ch04_rag/query.py`、`llm.py`、`service.py` 和 `retrieval.py`。

### 6.1 `QueryRewriter` 和 `QueryOptimizer`

`query.py` 把“如何生成查询”和“如何处理失败”分开：

```python
class QueryRewriter(Protocol):
    def rewrite(
        self, *, message: str, history: Sequence[ConversationTurn]
    ) -> str: ...


@dataclass(frozen=True)
class OptimizedQuery:
    original_query: str
    search_query: str


class QueryOptimizer:
    def __init__(self, *, rewriter: QueryRewriter | None = None):
        self.rewriter = rewriter

    def optimize(self, message, history):
        original = message.strip()
        if not self.rewriter:
            return OptimizedQuery(original, original)
        try:
            rewritten = self.rewriter.rewrite(
                message=original, history=history
            )
        except QueryRewriteUnavailableError:
            rewritten = original
        search_query = " ".join(rewritten.split())
        return OptimizedQuery(original, search_query or original)
```

这里没有 `expanded_queries` 列表，也没有 `SYNONYM_RULES`、指代标记检测或条件式追加查询。上下文理解由注入的改写器负责，`QueryOptimizer` 只负责统一输出和降级。

### 6.2 `OpenAIQueryRewriter`

`llm.py` 使用已有的远程聊天模型配置，温度为 0，并限制最近 6 条历史消息：

```python
system_prompt = """你是电商知识库的查询改写器，不回答用户问题。
根据最近对话和当前用户问题，生成一句可独立用于知识库检索的中文查询。
只能使用对话中明确出现的对象、条件和意图；不得猜测订单状态、政策结论或商品事实。
当前问题已经完整时，保留其意图并将口语改为业务术语。
只输出 JSON，不要使用 Markdown：{"search_query":"..."}"""

response = model.invoke([
    SystemMessage(content=system_prompt),
    HumanMessage(content=(
        f"最近对话：\n{history_text or '无'}\n\n"
        f"当前用户问题：{message}"
    )),
])
payload = json.loads(_response_text(response.content))
search_query = payload.get("search_query")
if not isinstance(search_query, str) or not search_query.strip():
    raise ValueError("search_query is missing")
```

调用、解析和字段校验都在异常边界内；任何失败都会包装成 `QueryRewriteUnavailableError`，由 `QueryOptimizer` 回退。解析函数同时兼容模型偶尔返回的 fenced JSON，但 Prompt 仍要求不要输出 Markdown。

### 6.3 服务层只传一个查询

`RagChatService` 保留原始问题用于回答和审计，把唯一的 `search_query` 传给检索器：

```python
optimized = self.optimizer.optimize(request.message, history)
evidence, mode, warning = self.retriever.search(
    optimized.search_query,
    product_type=request.product_type,
)
```

生成答案时仍使用 `request.message` 和对话历史，因为回答应该自然地回应用户原话；检索查询和回答输入是两个不同的职责，不应把改写后的短语直接展示给用户。

### 6.4 检索与重排复用同一查询

`HybridRetriever.search()` 的入口是一个字符串：

```python
def search(self, query, *, product_type, limit=None):
    self.health()
    fused = self._hybrid_for_one_query(query, product_type)
    mode, warning = "hybrid_rrf_reranked", None
    try:
        fused = self._rerank(query, fused)
    except ModelUnavailableError as exc:
        mode, warning = "hybrid_rrf_reranker_unavailable", str(exc)
    return self._to_hits(
        fused, mode, limit or self.settings.final_limit
    ), mode, warning
```

在 `_hybrid_for_one_query` 中，同一个 `query` 同时用于：

```python
vector = self.embeddings.embed_query(query)
lexical_query = {
    "multi_match": {
        "query": query,
        "fields": ["title^4", "section_path^2", "content", "tags^2"],
        "operator": "or",
    }
}
```

Elasticsearch 的 RRF 只融合这一次查询产生的 BM25 和 KNN 排名。若服务端不支持 RRF，客户端降级实现也只融合这两张列表；不存在“多个 Query 的外层 RRF”。随后 `_rerank(query, fused)` 再用同一个查询调用 `qwen3-rerank`。

### 6.5 API 响应和降级

响应中的检索元数据形如：

```json
{
  "mode": "hybrid_rrf_reranked",
  "original_query": "那多久发货？",
  "search_query": "预售商品发货时间",
  "result_count": 1,
  "degraded_reason": null
}
```

`original_query` 用于复盘用户输入，`search_query` 用于复盘实际检索输入。Query Rewrite 回退时，两者通常相同；Rerank 不可用时仍保留 RRF 结果，并通过 `mode` 和 `degraded_reason` 说明降级。Elasticsearch 或 Embedding 不可用则仍按检索服务错误处理，不能伪装成“没有命中规则”。

### 6.6 测试要点

当前代码和测试应围绕以下契约建立回归：

1. 注入替身改写器时，历史和当前问题会生成一个 `search_query`。
2. 改写器抛出不可用异常时，查询回退为原始问题。
3. LLM 返回普通 JSON 或 fenced JSON 时，能解析出 `search_query`；字段缺失应触发回退路径（当前代码已实现，建议补充独立回归用例）。
4. API 同时返回 `original_query` 和 `search_query`，检索器只收到一个改写后的字符串。
5. Embedding 和 Reranker 收到的查询完全相同，避免多轮补全后重排又使用原始 Query。

---

## 七、小结与思考

### 本节要点

1. **Query 优化处理表达差异，不替代业务判断**：它只为检索生成更完整的表达。
2. **当前工程采用单次 LLM Query Rewrite**：最近对话和当前问题输入 LLM，输出一个 `search_query`。
3. **召回和重排使用同一个查询**：BM25、KNN、RRF 和 Rerank 不再各自选择不同 Query。
4. **原始问题始终保留**：`original_query` 用于审计和 API 展示，`search_query` 用于实际检索。
5. **改写失败可回退**：LLM 不可用时使用原始问题，保证基础检索仍可执行。
6. **多查询、HyDE、子问题分解和路由是后续能力**：只有在评测证明单查询不足时才应加入。

### 课后思考

1. 如果用户的问题本身已经完整，为什么改写器不应该强行拼接全部历史？
2. 如何设计一组样本，检查 LLM 是否把“定制商品”错误改成了“预售商品”？
3. 如果 Query Rewrite 平均增加 300 毫秒延迟，你会用哪些指标判断收益是否值得？
4. 什么场景需要从单一 `search_query` 升级为多查询或子问题分解？

### 本章总结

| 讲次 | 内容 | 核心产出 |
|------|------|---------|
| 09 | RAG 全景 | 理解 RAG 的价值、边界和整体链路 |
| 10 | 索引构建 | 文档 → 切分 → 向量化 → ES 写入 |
| 11 | 混合检索 | BM25 + KNN → RRF → Rerank |
| 12 | Query 优化 | 对话历史 + 当前问题 → 一个 `search_query` |

下一章将进入 Agent，让系统面对开放问题时自主决定下一步，把 Prompt、Workflow、RAG 等能力组合进一个可自主决策的客服智能体。
