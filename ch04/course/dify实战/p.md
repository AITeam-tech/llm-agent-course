# Dify 实战执行记录

## 目标与边界

本次实战将第 10-12 讲的 Dify 部分落地为可复用资源，并以真实界面截图替换原先的平台占位描述。

- 模型供应商只使用官方 Tongyi 插件。
- 百炼 API Key 仅在 Tongyi 供应商的凭据输入框中使用。
- 原始知识库 Markdown 和课程源码均未修改；Dify 使用上传后的索引副本。
- 截图只保留教学所需的模型、知识库和运行状态，不包含密钥、完整地址或账户名称。

## 模型与插件

`plugin_daemon` 的 Python 依赖下载改为可用的 PyPI 镜像后，已安装官方 Tongyi 插件 `langgenius/tongyi:0.2.7`。在同一供应商下完成以下模型配置并通过连接测试：

| 用途 | 模型 |
| --- | --- |
| 对话与回答 | `deepseek-v4-flash` |
| 向量化 | `qwen3.7-text-embedding` |
| 重排 | `qwen3-rerank` |

官方插件清单未预置 `qwen3.7-text-embedding`，但百炼接口支持该模型，因此将其补充为自定义 Embedding 模型后完成了验证。没有为失败情形额外安装第二个模型供应商。

![Tongyi 供应商与能力类型](../img/dify/01-tongyi-models.png)

图中只用于确认官方 Tongyi 插件和 LLM、TEXT EMBEDDING、RERANK 能力类型已经出现；三个模型的连接测试结果以 Dify 页面逐一显示的状态为准，不能从这张裁剪图单独推断。

## 知识库

已创建知识库 **`ch04-发货规则（Dify 实战）`**，并直接上传三份课程知识源：

- `presale-shipping.md`
- `in-stock-shipping.md`
- `custom-shipping.md`

索引选择高质量模式；分段最大长度为 **420 token**、重叠为 **48 token**。每份文档均填写 `product_type` 文档元数据：

| 文档 | `product_type` |
| --- | --- |
| `presale-shipping.md` | `presale` |
| `in-stock-shipping.md` | `in_stock` |
| `custom-shipping.md` | `custom` |

![三份文档已索引](../img/dify/02-dataset-indexing.png)

这张图只证明三份文档状态为“可用”，不证明分段质量已经通过验收。

![分段与文档元数据](../img/dify/03-dataset-segments-metadata.png)

当前片段图同时显示了文档元数据和分段结果。`product_type=custom` 已正确写入，但 YAML Front Matter、标签和列表被拆成了孤立片段；这是切分问题的诊断图，不是最终索引通过证据。若要复用知识库，应保留原始 Markdown，在上传副本中清理 Front Matter 或调整分隔规则后重建并复验。

文档列表支持选中多份文件后批量编辑元数据。少量样本可以在文档详情中逐篇检查；大量文档应通过批量编辑、知识管道或服务 API 维持字段值，不依赖 YAML front matter 自动映射。

![批量元数据编辑](../img/dify/08-dataset-batch-metadata.png)

检索设置为混合检索，使用 `qwen3-rerank`，Top K 为 `4`，关闭分数阈值。关键词/向量混合与 Rerank 是 Dify 的托管检索能力，不等同于第 11 讲源码中 BM25、KNN 与 RRF 的实现。

![混合检索与 Rerank](../img/dify/04-retrieval-config.png)

三类规则的基础召回已完成，但现有图 05 的候选中仍出现 `in-stock-shipping.md`，只能作为未过滤时的候选噪声反例。当前 Chatflow 的元数据过滤仍为禁用状态，因此没有把它写成已成功的过滤验收。Dify 的过滤模式包括禁用、自动和手动；只有上游提供可信 `product_type` 变量时，才应启用手动过滤并单独截取过滤条件和过滤后候选。

![未过滤时的候选结果反例](../img/dify/05-retrieval-metadata-filter.png)

## Chatflow

已创建 Chatflow **`ch04-RAG 查询优化（Dify 实战）`**，结构如下：

```text
Start -> LLM 查询改写 -> Knowledge Retrieval -> LLM 基于证据回答 -> Answer
```

查询改写节点使用 `deepseek-v4-flash`，开启最近 **6 轮**记忆，并启用结构化输出字段 `search_query`。Knowledge Retrieval 的 Query 通过变量选择器连接该字段；运行记录的原始 `text` 虽会显示 JSON 字符串，但不能直接作为检索变量。

```text
LLM 查询改写.search_query
```

回答节点通过变量选择器接收检索上下文 `{{#context#}}`，据证据生成最终回复；不要手写节点内部 ID。

回答 Prompt 的运行约束为：只能依据企业规则证据回答，不编造日期、金额、订单状态和政策结论，保留条件、例外和时间范围；证据不足时说明无法确认，需要实时信息时转业务系统。当前 Chatflow 未增加 IF/ELSE 硬拒答分支，因此这里是 Prompt 级软约束，不等同于严格的证据充分性判断。

![Chatflow 节点拓扑](../img/dify/06-chatflow-graph.png)

## 验证结果

已执行两轮对话：

```text
用户：我买的预售商品什么时候发货？
改写：预售商品发货时间
回答：无公示日期时，尾款成功后 7 天内发货。

用户：那定制呢？
改写：定制商品发货时间
回答：设计稿确认后 10 个工作日内发货。
```

本次已完成运行追踪：第二轮结构化 `search_query` 为“定制商品发货时间”，Knowledge Retrieval 收到同一 Query，首个结果标题为 `custom-shipping.md`。候选中仍可能出现邻近业务文档，不能把该结果解释为元数据过滤已经生效。

![查询改写节点配置](../img/dify/12-chatflow-rewrite-config.png)

![Knowledge Retrieval 的变量绑定](../img/dify/13-knowledge-retrieval-config.png)

![第二轮查询改写结果](../img/dify/14-query-rewrite-trace-readable.png)

这张图只核对模型输出中的 `search_query` 内容，不能单独证明结构化变量已经连接。

![Knowledge Retrieval 实际收到的 Query](../img/dify/15-retrieval-trace-readable.png)

这张图核对运行时输入，确认检索节点收到的是改写后的完整查询，而不是原始的“那定制呢？”。

![首个检索结果来源](../img/dify/16-retrieval-result-source-readable.png)

这张图只核对首个结果的来源文件。由于当前未启用元数据过滤，其他候选仍可能来自邻近业务文档；正式课程发布时应使用更宽的局部截图，保证来源和关键片段可读。

回答结果截图只用于核对最终文本是否保留规则条件、例外和来源；它不能单独证明回答节点 Prompt、变量绑定或空召回分支已经配置。

![回答结果与引用](../img/dify/17-answer-output-trace-readable.png)

## 课程文档

- `10_索引构建.md`：模型、上传、索引、分段和元数据验收。
- `11_混合检索.md`：混合检索、Rerank、元数据过滤及与 RRF 的边界。
- `12_证据驱动的RAG问答.md`：Query 改写、证据上下文、Grounded Prompt、回答引用和运行追踪。
