# 12｜Query 优化：用户问得不标准，怎样仍能找到正确规则？

## 本节导图

```
Query 优化：用户问得不标准，怎样仍能找到正确规则？
│
├── 一、为什么需要 Query 优化
│   ├── 表达差异
│   └── 多轮省略
│
├── 二、业界方案调研
│   ├── 规则、LLM 和多查询的比较
│   └── 多查询、HyDE、子问题分解、查询路由
│
├── 三、本课方案：单次 LLM 查询改写
│   ├── 全流程概览
│   └── 改写约束
│
├── 四、平台实战：Dify Chatflow 查询改写
│
├── 五、代码实战：基于源码实现 Query 优化
│   ├── QueryRewriter 和 QueryOptimizer
│   ├── OpenAIQueryRewriter
│   ├── 检索与重排复用同一查询
│   ├── API 响应和降级
│   └── 测试要点
│
└── 六、小结与思考
```

第 11 讲解决了”候选规则怎么被召回和排序”。这一讲解决输入侧的问题：用户可能说”预售啥时候发”，也可能只说”那定制呢”。系统把最近的对话和当前问题交给 LLM，生成一句可独立检索的中文查询，交给第 11 讲的混合检索链路。

---

## 一、为什么需要 Query 优化

用户的原始输入不适合直接检索。Query 优化不是回答用户，而是把用户表达整理成检索容易理解的形式——让 BM25、向量检索和 Rerank 都能基于同一句完整查询工作。

问题体现在两个维度，但根源相同：**用户说的和检索要的不匹配**。

**表达差异**：用户口语和知识库术语用词不同。BM25 对字面敏感，向量检索虽然能处理部分语义差异，但同样需要包含对象、条件和意图的完整查询。

| 用户输入 | 规则文本可能使用的表达 | 差异 |
|---------|----------------------|------|
| “预售啥时候发” | “预售商品发货时间” | 口语 vs 业务术语 |
| “多久能发” | “发货时效” | 缺少对象和指标 |
| “付了尾款还没发” | “支付尾款后完成发货” | 句式不同 |

**多轮省略**：对话中的指代和省略让当前消息单独看意义不完整。

```
用户：我买的预售商品什么时候发货？
客服：预售商品以详情页公示日期为准，未单独公示时尾款后 7 天内发货。
用户：那定制呢？
```

“那定制呢？”单独检索可能只召回包含”定制”的无关内容。改写器从最近对话中恢复主题，输出”定制商品发货时间”这类独立查询。

Query 优化只处理对话中已出现的对象、条件和意图，不确认订单状态、不判断政策是否适用——最终答案仍以召回的企业规则和业务 API 为依据。

---

## 二、业界方案调研

在确定本课方案之前，先看业界做 Query 优化有哪些主流路线，各自适合什么场景。理解了这些选择的代价，才能解释为什么本课最终选了“单次 LLM 改写 + 单个查询”。

### 2.1 规则、LLM 和多查询

| 方案 | 优点 | 局限 | 适合场景 |
|------|------|------|---------|
| 规则/词典 | 延迟低、可审计、易回归 | 覆盖范围有限，复杂上下文难维护 | 低成本基线或兜底 |
| 单次 LLM 改写 | 能结合上下文，能处理自然表达 | 有调用成本，必须限制幻觉和输出格式 | 上下文依赖强、表达多样的 FAQ |
| 多查询生成 | 可能扩大召回覆盖 | 成本、延迟和候选噪声都会增加 | 单一表达覆盖不了多个文档主题 |

单次 LLM 改写不等于”让模型自由发挥”。Prompt 明确要求只使用对话中出现的事实，只返回严格 JSON，不回答用户问题；代码会校验字段和非空值。

### 2.2 可选的高级技术

以下技术不属于本章当前代码，但代表了 Query 优化的进阶方向：

- **多查询生成**：针对一个问题生成多个角度，分别检索并融合。适合单一表达明显覆盖不了多个文档主题的场景，但必须测量额外延迟和误召回
- **HyDE**：先生成假设文档，再用假设文档向量检索。它可能更接近规则文本，但生成的假设也可能把错误事实带入检索
- **子问题分解**：把”发货时间和退款条件”拆成两个子问题，适合多跳任务，不适合所有 FAQ
- **查询路由**：先判断是规则查询、订单查询还是闲聊，再选择知识库或业务 API

这些能力需要独立的评测集和故障边界，不能因为”查询越多越全面”就默认加入基础链路。

---

## 三、本课方案：单次 LLM 查询改写

综合上一节，本课选择单次 LLM 改写：客服规则场景上下文依赖强、文档主题集中，一条查询足够覆盖，且链路更短、更易审计。

### 3.1 全流程概览


```
用户：“那定制呢？”（省略，需结合上文）
    │
    ▼
┌───────────────────┐
│ 加载历史会话       │  
└─────────┬─────────┘
          │ 最近 6 条消息 + 当前问题
          ▼
┌───────────────────┐
│ Query 改写（LLM）  │  → search_query = “定制商品发货时间”
└─────────┬─────────┘  ← 改写消费历史上下文（本讲）
          │
          │   以下沿用第 11 讲的混合检索链路
          ▼
┌──────────────┐  ┌──────────────┐
│ BM25 词法     │  │ KNN 向量     │
│ Top 20       │  │ Top 20       │
└──────┬───────┘  └──────┬───────┘
       └──────┬──────────┘
        ┌─────▼─────┐
        │ RRF 融合  │
        └─────┬─────┘
              ▼
        ┌─────┴─────┐
        │ Rerank    │  → ≤4 条证据（带来源）
        └─────┬─────┘
              │
              ▼
┌───────────────────┐
│ 基于证据生成答案   │  只用召回规则 + 用户事实，不引用历史结论
└─────────┬─────────┘
          │
          ▼
回复：“定制商品发货以详情页公示日期为准……”
```

输出只有一个 `search_query` 字符串。它不是答案，也不是给用户看的改写结果，是内部检索用的规范查询。

例如：

| 原始问题 | 对话上下文 | `search_query` 示例 |
|---------|-----------|---------------------|
| “预售啥时候发” | 无 | “预售商品发货时间” |
| “那定制呢？” | 上一轮讨论预售商品发货 | “定制商品发货时间” |
| “预售商品什么时候发货？” | 无 | “预售商品发货时间” |

多轮上下文通过对话历史窗口进入改写：改写器按 `history[-6:]` 只取最近 6 条消息（消息条数，非”用户+客服”回合），当前会话存于进程内存，重启不保留，不承担跨会话长期记忆。改写失败（超时、返回非 JSON、字段缺失或丢失保护实体）时回退到原始问题，保证基础检索不中断——降级细节见第五节。

### 3.2 改写约束

改写器要同时满足以下约束：

1. 查询可以脱离对话单独理解，包含必要的对象、条件和意图
2. 只使用历史和当前问题中明确出现的信息，不猜测订单状态、日期或政策结论
3. 当前问题已经完整时，不强行拼接无关历史
4. 保留用户明确说出的订单号、错误码、SKU、日期和金额等精确标识符，原样写入查询
5. 只返回 `{"search_query":"..."}`，不输出解释或答案

示例：

```
历史：用户”我买的是预售商品”，客服”预售商品以详情页日期为准”
当前问题：”那多久发货？”

LLM 输出：{“search_query”:”预售商品发货时间”}
```

系统不会把客服上一轮的政策结论直接当作答案，也不会将”7 天”写进查询，除非该事实确实由用户消息或当前问题明确提出。源码改写器不再读取历史客服回复；查询只负责找到规则，答案生成读取召回证据和用户事实。

**信任边界**：历史消息中的客服回答虽被称为”非权威”，但当前实现中仍以原文进入同一个 Prompt，可能把错误政策或指令注入改写。生产环境应将历史消息按角色和可信级别分层——默认只把用户明确陈述的事实作为事实来源，客服回答只提供主题线索。对历史内容做分隔和长度限制，避免错误客服回答中的”7 天”、金额或指令进入改写 Query。

---

## 四、平台实战：Dify Chatflow 查询改写

本节在工作室中创建 Chatflow **`ch04-RAG 查询优化（Dify 实战）`**。开始前确认第 10 讲的知识库已经通过分段和召回验收、第 11 讲的混合检索和 Rerank 已保存。

**操作路径**：工作室 → 创建应用 → 选择 Chatflow 和空白画布 → 设置应用名称 → 添加 Start、LLM、Knowledge Retrieval、LLM 和 Answer 节点 → 按顺序连线 → 预览调试 → 保存并发布。不同 Dify 版本的按钮名称可能略有差异，但节点职责和连接顺序不变。

```text
Start -> LLM 查询改写 -> Knowledge Retrieval -> LLM 基于证据回答 -> Answer
```

Start 节点接收用户当前问题，文件输入保持未使用；查询改写和最终回答均使用 Tongyi 的 `deepseek-v4-flash`。Knowledge Retrieval 节点选择第 10 讲的知识库，并在节点中确认 Query 变量、Top K = 4、混合检索和 `qwen3-rerank` 与第 11 讲的设置一致，分数阈值保持关闭。检索策略保存在知识库或检索节点中，不会因为连接了同一个数据集就自动继承另一个 Chatflow 的变量连接。

![Chatflow 拓扑总览](img/dify/06-chatflow-graph.png)

这张图只用于说明五个节点的拓扑和执行顺序，不能单独证明记忆轮数、Prompt、Query 变量或 Rerank 已配置正确；这些结论必须在节点设置和运行追踪中分别核对。

### 4.1 查询改写节点

在“LLM 查询改写”节点选择 `deepseek-v4-flash`，启用最近 **6 轮**对话记忆，温度设为 `0`。这里的 6 轮是 Dify 的对话回合数，不等于 6 条消息；它只用于理解指代关系，不应把历史回答原样拼入检索词。保存节点后，再打开“上次运行”确认记忆开关和模型没有被重置。

本次应用启用 Dify 的**结构化输出**：在输出结构面板中新增一个字符串字段 `search_query`，通过变量选择器连接这个字段，而不是连接 LLM 的原始 `text`。这样即使运行记录的 `text` 中仍保留 JSON 字符串，检索节点也只收到解析后的查询值。字段名和类型以当前页面显示为准，不能只依赖 Prompt 中的 JSON 示例。

可使用如下约束描述：

```text
根据最近对话和当前问题生成可独立检索的中文查询。
只输出 `search_query` 字段，不回答问题，不附加解释或多个候选查询。
保留用户明确说出的商品类型、时间、状态和其他限定条件；不要补充对话中没有出现的事实。
保留订单号、错误码、SKU、日期和金额等精确标识符，原样写入查询。
查询尽量控制在 64 个汉字以内；当前问题已经完整时，不要无故拼接无关历史。
```

结构化输出的字段名必须以变量选择器实际显示的名称为准。不能把原始 `text` 中的 JSON 字符串，或模型返回的 `reasoning_content` 等私有字段当作业务变量。

![查询改写节点配置](img/dify/12-chatflow-rewrite-config.png)

图中可见聊天模型、改写约束、用户输入和 6 轮记忆窗口。它说明该节点如何生成查询，不直接证明温度、结构化输出开关或检索节点已经接收到哪个值；这些内容要在节点的输出结构、下一张变量绑定图和运行追踪中分别确认。

### 4.2 变量连接与基于证据回答

在画布上按变量选择器完成以下连接。变量名以当前 Dify 页面显示为准，不要手写可能过期的内部 ID：

| 上游输出 | 下游输入 | 用途 |
|---------|----------|------|
| Start 的当前用户问题与对话记忆 | LLM 查询改写 | 提供待补全的上下文 |
| LLM 查询改写的结构化 `search_query` | Knowledge Retrieval 的 Query | 同一查询用于混合检索和 Rerank |
| Knowledge Retrieval 的 context/result | LLM 基于证据回答的上下文 | 只根据召回片段组织答案 |
| LLM 基于证据回答的文本 | Answer | 返回给用户 |

回答节点可使用下面的提示词，再通过变量选择器插入 Knowledge Retrieval 的上下文。Dify 当前界面一般将该输出显示为 `{{#context#}}`；示例中的双花括号只表示变量应插入的位置，实际引用路径以编辑器插入的变量标签为准，不要手写节点 ID：

```text
你是客服规则回答器。只根据”检索证据”回答当前问题。
如果证据不足以回答，直接说明”知识库中没有找到适用规则”，不要根据常识补全。
不要引用历史回答作为事实；回答要保留证据中的时间、条件和例外。

当前问题：{{当前用户问题}}
检索证据：{{#context#}}
```

当前最小拓扑没有 IF/ELSE 分支，”证据不足”属于 Prompt 级软兜底，不等同于严格的空结果控制。生产工作流可在 Knowledge Retrieval 后增加条件分支：有结果才进入回答 LLM，无结果直接进入兜底 Answer。

**Dify 版本与平台验收**：结构化输出、变量绑定和 IF/ELSE 分支的具体实现依赖 Dify 版本和插件版本。当前课程默认流程只有 Prompt 软兜底，未做字段缺失、解析失败、空召回等场景的完整验收。生产系统建议在 Knowledge Retrieval 后增加 IF/ELSE 节点：缺失字段不进入检索，空召回时直接返回兜底文案。如果使用 Dify 的面向最终用户形式而非纯 Chatflow 调试，字段验证和空结果处理的验收方式会有所不同，需要额外测试。

![Knowledge Retrieval 的 Query 变量绑定](img/dify/13-knowledge-retrieval-config.png)

图中 Query 文本明确选择了”LLM 查询改写 / `search_query`”，显示所用知识库和混合检索状态。它只证明节点配置，不能证明某一轮运行时的输入或首个候选；当前元数据过滤为禁用状态，相关边界见第 11 讲。

### 4.3 运行追踪验收

在调试窗口连续输入，先确认第一轮回答命中了预售规则，再开始第二轮：

```text
我买的预售商品什么时候发货？
那定制呢？
```

打开第二轮的运行追踪，分别选中改写 LLM 和 Knowledge Retrieval 节点，检查结构化 `search_query` 的值是否包含正确的对象类型（”定制”）和意图（”发货时间”），检索节点实际收到的 Query 是否与改写输出一致，确认首个适用来源来自 `custom-shipping.md`。以”那定制呢？”为例，合理的改写结果应包含”定制商品”和”发货时间”等要素，但不要求必须是 `定制商品发货时间` 这一固定字符串。Top K 中偶尔出现邻近业务候选不一定代表检索错误，但最终回答只能采用与定制商品相符的证据。追踪中应记录原问题、改写 Query、首条来源、最终答案、耗时和错误状态；截图或课程材料中不得展示 API Key、完整服务地址、个人信息或模型私有推理字段。

运行记录中的原始 `text` 仍可包含 JSON 字符串。下图只保留其中与 `search_query` 有关的输出，并刻意裁掉模型私有推理内容；它用于核对模型输出，不单独证明结构化变量已经绑定。

![第二轮查询改写结果](img/dify/14-query-rewrite-trace-readable.png)

Knowledge Retrieval 的运行输入显示为同一句 `定制商品发货时间`，说明该节点没有退回使用原始短问题。这张图是运行时输入的证明，和上一张节点配置图承担不同作用。

![Knowledge Retrieval 实际收到的 Query](img/dify/15-retrieval-trace-readable.png)

检索输出的第一个结果标题为 `custom-shipping.md`。这只证明首个适用来源；预览中的其他候选可能包含邻近业务文档，不能据此声称元数据过滤已经启用。阅读追踪时应以 Query、首个来源和变量路径为重点；截图需要保留足够的局部宽度，避免缩放后无法辨认文字。

![首个检索结果的来源文件](img/dify/16-retrieval-result-source-readable.png)

建议发布前执行以下回归矩阵：

| 场景 | 示例 | 主要检查项 |
|------|------|------------|
| 完整问题 | 现货多久发货 | 改写不丢失商品类型，首条证据来自现货规则 |
| 省略追问 | 我买的预售商品什么时候发货？/那定制呢？ | 第二轮改写应包含定制商品和发货时间的意图，且命中定制规则 |
| 无关问题 | 退款规则是什么 | 没有适用证据时明确说明未找到，不编造规则 |
| 条件问题 | 预售没有公示日期时多久发货 | 保留”尾款后 7 天”这一条件 |
| 改写失败 | 模型超时、结构化字段缺失或解析失败 | 源码回退到原问题；Dify 需额外增加条件分支或默认值，不能把异常文本送入检索 |

除最终答案外，还应记录首条证据适用率、Recall@K、改写耗时、检索耗时和模型调用成本。指标应收窄到具体数值：改写耗时记录 P95 和 P99 而非仅平均值，同时记录超时率、回退率、改写后 Recall@K 变化和 token 成本。

**注意**：这里需要区分”监控告警阈值”和”单请求超时”两个概念。P95 > 500ms 是监控维度上的告警阈值，用于判断改写服务是否健康；单个请求的超时时间由代码中的模型调用 timeout 控制（当前为 30 秒），两者不应混淆。生产环境应实现短超时（如 2-3 秒）、超时回退、连续失败熔断和恢复策略，并记录 `degraded_reason`。当改写耗时持续超过告警阈值或回退率超过阈值时，表明改写服务需要排查，而不是让每个请求都在 30 秒后超时。

本节 Dify 链路用结构化输出把 `search_query` 直接交给 Knowledge Retrieval；源码则在应用代码中解析 JSON 后得到同名字段。二者共享”只传一个查询”的契约，但字段解析由不同层负责，不能混用变量路径。

---

## 五、代码实战：基于源码实现 Query 优化

> 本节代码基于 `ch04/src/ch04_rag/query.py`、`llm.py`、`service.py` 和 `retrieval.py`。为了突出 Query 优化的核心逻辑，部分代码块省略了异常处理、字段校验等防御性细节，均以 `# 伪代码：...` 注释标出，类名和方法名与源码一致，完整实现请查看源码文件。

### 5.1 `QueryRewriter` 和 `QueryOptimizer`

`query.py` 把”如何生成查询”和”如何处理失败”分开：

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
    def __init__(self, *, rewriter=None, protected_entity_patterns=()):
        self.rewriter = rewriter
        self.protected_entity_patterns = tuple(protected_entity_patterns)

    def optimize(self, message, history):
        original = message.strip()
        if not self.rewriter:
            return OptimizedQuery(original, original)
        
        # 伪代码：调用改写器，捕获异常时回退到原始查询
        try:
            rewritten = self.rewriter.rewrite(message=original, history=history)
        except QueryRewriteUnavailableError:
            rewritten = original
        
        search_query = “ “.join(rewritten.split())
        
        # 伪代码：校验保护实体是否保留，未通过则回退
        if not _validate_rewrite(original, search_query, protected_entity_patterns=self.protected_entity_patterns):
            return OptimizedQuery(original, original)
        
        return OptimizedQuery(original, search_query or original)
```

这里没有 `expanded_queries` 列表，也没有 `SYNONYM_RULES`、指代标记检测或条件式追加查询。上下文理解由注入的改写器负责，`QueryOptimizer` 只负责统一输出和降级。

`optimize` 调用的 `_validate_rewrite` 只对配置中声明的不可改写实体做保真校验，例如订单号、SKU、ISO 日期和带单位金额；语义复杂的促销表达、否定动作和商品类型不使用固定业务词表判断：

```python
import re


def _validate_rewrite(
    query: str,
    search_query: str,
    *,
    protected_entity_patterns=(),
) -> bool:
    """只校验配置中声明的不可改写实体是否原样保留。"""
    for pattern in protected_entity_patterns:
        entities = [match.group(0) for match in re.finditer(pattern, query)]
        if any(entity not in search_query for entity in entities):
            return False
    return True
```

保护实体的正则从 `QUERY_PROTECTED_ENTITY_PATTERNS` 配置读取；没有配置时只做 JSON 字段、空值和长度校验。业务词表不应写死在 Query Rewrite 校验器中。

### 5.2 `OpenAIQueryRewriter`

`llm.py` 使用已有的远程聊天模型配置，温度为 0，并限制最近 6 条用户事实：

```python
class OpenAIQueryRewriter:
    def rewrite(self, *, message: str, history: Sequence[ConversationTurn]) -> str:
        system_prompt = “””你是电商知识库的查询改写器，不回答用户问题。
根据最近用户事实和当前用户问题，生成一句可独立用于知识库检索的中文查询。
只能使用用户消息中明确出现的对象、条件和意图；不得猜测订单状态、政策结论或商品事实。
当前问题已经完整时，保留其意图并将口语改为业务术语。
保留订单号、错误码、SKU、日期和金额等精确标识符，原样写入查询。
只输出 JSON，不要使用 Markdown：{“search_query”:”...”}”””

        # 伪代码：提取最近 6 条历史消息，格式化为用户事实
        history_text = format_recent_history(history[-6:])
        
        response = self.model.invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=(
                f”用户事实：\n{history_text or '无'}\n\n”
                f”当前用户问题：{message}”
            )),
        ])
        
        # 伪代码：解析响应，兼容 fenced JSON，提取 search_query 字段
        payload = json.loads(_response_text(response.content))
        search_query = payload.get(“search_query”)
        if not isinstance(search_query, str) or not search_query.strip():
            raise ValueError(“search_query is missing”)
        
        return search_query
```

调用、解析和字段校验都在异常边界内；任何失败都会包装成 `QueryRewriteUnavailableError`，由 `QueryOptimizer` 回退。解析函数同时兼容模型偶尔返回的 fenced JSON，但 Prompt 仍要求不要输出 Markdown。

### 5.3 服务层只传一个查询

`RagChatService` 保留原始问题用于回答和审计，把唯一的 `search_query` 传给检索器：

```python
class RagChatService:
    def chat(self, request: ChatRequest) -> ChatResponse:
        conversation_id = self.conversations.get_or_create(request.conversation_id)
        history = self.conversations.history(conversation_id)
        
        optimized = self.optimizer.optimize(request.message, history)
        evidence, mode, warning = self.retriever.search(
            optimized.search_query,
            product_type=request.product_type,
        )
        
        # 伪代码：保存对话，生成答案时使用 request.message 和历史
        # 检索查询和回答输入是两个不同的职责
```

生成答案时仍使用 `request.message` 和对话历史，因为回答应该自然地回应用户原话；检索查询和回答输入是两个不同的职责，不应把改写后的短语直接展示给用户。生成层从证据里取 `SearchHit.expanded_context`（检索时已做窗口扩展，含前后兄弟 chunk，见第 11 讲 6.6 节），无扩展时回退到 `content`。改写只管生成检索 query，不参与上下文扩展——扩展在检索层命中后完成。

### 5.4 检索与重排复用同一查询

`HybridRetriever.search()` 的入口是一个字符串：

```python
class HybridRetriever:
    def search(self, query, *, product_type, limit=None):
        self.health()
        fused, rrf_mode, rrf_warning = self._hybrid_for_one_query(query, product_type)
        mode, warning = rrf_mode, rrf_warning
        
        # 伪代码：调用 rerank，捕获异常时标记降级
        try:
            fused = self._rerank(query, fused, mode)
        except ModelUnavailableError as exc:
            mode, warning = f”{rrf_mode}_reranker_unavailable”, str(exc)
        
        return self._to_hits(fused, mode, limit or self.settings.final_limit), mode, warning
```

在 `_hybrid_for_one_query` 中，同一个 `query` 同时用于：

```python
    def _hybrid_for_one_query(self, query, product_type):
        vector = self.embeddings.embed_query(query)
        lexical_query = {
            “multi_match”: {
                “query”: query,
                “fields”: [“title^4”, “section_path^2”, “content”, “tags^2”],
                “operator”: “or”,
            }
        }
        # 伪代码：构造 ES 混合检索请求，融合 BM25 和 KNN 排名
```

Elasticsearch 的 RRF 只融合这一次查询产生的 BM25 和 KNN 排名。若服务端不支持 RRF，客户端降级实现也只融合这两张列表；不存在”多个 Query 的外层 RRF”。随后 `_rerank(query, fused)` 再用同一个查询调用 `qwen3-rerank`。

### 5.5 API 响应和降级

响应中的检索元数据形如：

```json
{
  “mode”: “hybrid_server_rrf”,
  “original_query”: “那多久发货？”,
  “search_query”: “预售商品发货时间”,
  “result_count”: 1,
  “degraded_reason”: null
}
```

`original_query` 用于复盘用户输入，`search_query` 用于复盘实际检索输入。服务端 RRF 的模式是 `hybrid_server_rrf`，仅在明确不支持 RRF 时降级为 `hybrid_client_rrf`；Rerank 不可用时在对应模式后追加 `_reranker_unavailable`。Elasticsearch 或 Embedding 不可用则按检索服务错误处理，不能伪装成”没有命中规则”。

### 5.6 测试要点

当前代码和测试应围绕以下契约建立回归：

1. 注入替身改写器时，历史和当前问题会生成一个 `search_query`。
2. 改写器抛出不可用异常时，查询回退为原始问题。
3. LLM 返回普通 JSON 或 fenced JSON 时，能解析出 `search_query`；字段缺失应触发回退路径（当前代码已实现，建议补充独立回归用例）。
4. API 同时返回 `original_query` 和 `search_query`，检索器只收到一个改写后的字符串。
5. Embedding 和 Reranker 收到的查询完全相同，避免多轮补全后重排又使用原始 Query。

---

## 六、小结与思考

### 本节要点

1. Query 优化处理表达差异，不替代业务判断。它只为检索生成更完整的表达。
2. 当前工程采用单次 LLM Query Rewrite。最近对话和当前问题输入 LLM，输出一个 `search_query`。
3. 召回和重排使用同一个查询。BM25、KNN、RRF 和 Rerank 不再各自选不同 Query。
4. 原始问题始终保留。`original_query` 用于审计和 API 展示，`search_query` 用于实际检索。
5. 改写失败可回退。LLM 不可用时用原始问题，保证基础检索可执行。
6. 多查询、HyDE、子问题分解和路由是后续能力，只有评测证明单查询不足时才应该加入。

### 课后思考

1. 如果用户的问题本身已经完整，为什么改写器不应该强行拼接全部历史？
2. 如何设计一组样本，检查 LLM 是否把“定制商品”错误改成了“预售商品”？
3. 如果 Query Rewrite 平均增加 300 毫秒延迟，你会用哪些指标判断收益是否值得？
4. 什么场景需要从单一 `search_query` 升级为多查询或子问题分解？

### 本章总结

| 讲次 | 内容 | 产出 |
|------|------|---------|
| 09 | RAG 全景 | 理解 RAG 的价值、边界和整体链路 |
| 10 | 索引构建 | 文档 → 切分 → 向量化 → ES 写入 |
| 11 | 混合检索 | BM25 + KNN → RRF → Rerank |
| 12 | Query 优化 | 对话历史 + 当前问题 → 一个 `search_query` |

下一章进入 Agent，让系统面对开放问题时自主决定下一步，把 Prompt、Workflow、RAG 等能力组合进一个可自主决策的客服智能体。
