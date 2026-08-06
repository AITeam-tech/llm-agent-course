# Dify 实战操作手册

本文件面向后续处理本目录 Dify 实战、截图和课程编写任务的 LLM。目标是留下可复核、可复用的 Dify 资源与课程材料，而不是只描述界面操作。

## 适用范围和边界

- 当前课程的 Dify 资源使用官方 Tongyi 供应商，不主动新增第二个模型供应商。
- 凭据从章节的 `.env` 读取，且仅在运行时使用；不要在终端输出、Dify 截图、课程 Markdown 或提交记录中写入真实值。
- 本课程的百炼兼容 API 代码可能需要 `LLM_BASE_URL`，但 Tongyi Dify 插件不填写该项。不要把源码客户端的配置照搬进 Dify。
- 保留原始知识源 Markdown；Dify 知识库应直接上传它们的副本，不能为了平台索引而修改课程知识源。
- 不记录账户名、邮箱、密码、完整服务地址、API Key、会话标识或其他个人信息。

## 启动和健康检查

1. 确认 Docker Desktop 已运行，再进入本机 Dify 的 `docker/` 目录执行 `docker compose up -d`。
2. 用 `docker compose ps` 确认入口、API、Web、数据库、向量库、Worker 和 `plugin_daemon` 均正常运行。
3. 打开本机 Dify，确认能登录并进入“集成”“知识库”“工作室”。不要把登录凭据写进课程或本文件。
4. 若需要排障，优先查看定向日志，例如 `docker compose logs --tail=200 plugin_daemon`；不要执行会删除数据的 `docker compose down -v`，除非用户明确授权。

### Tongyi 插件安装失败

官方 Tongyi 插件安装时还要由 `plugin_daemon` 下载 Python 依赖。若安装或更新失败，先区分“百炼鉴权失败”和“PyPI 下载超时”：

1. 从 `plugin_daemon` 日志确认失败的依赖和网络阶段。
2. 为该容器配置可访问的 PyPI 镜像或 pip 源，然后只重启相关守护进程并重试安装。
3. 插件安装成功后，再在 Dify 界面添加和测试模型。
4. 不因网络故障临时改用其他模型供应商；若仍无法安装，记录失败原因和日志摘要，等待用户决定。

## Tongyi 与百炼配置

1. 从 `ch04/.env` 读取 `LLM_API_KEY`，不要打印该变量值。
2. 在“集成 -> 模型供应商”中安装并配置官方 Tongyi 插件；使用中国大陆默认端点。
3. 在同一供应商内分别配置并测试：

| 能力 | 课程模型 |
| --- | --- |
| LLM | `deepseek-v4-flash` |
| Embedding | `qwen3.7-text-embedding` |
| Rerank | `qwen3-rerank` |

4. 如果 `qwen3.7-text-embedding` 不在插件预置列表中，按 Dify 的“添加模型”流程作为自定义 Embedding 模型添加，再执行连接测试。
5. 只有三个连接测试均成功后，才开始建立知识库或 Chatflow。

## 知识库操作与验收

当前课程的可复用知识库是 **`ch04-发货规则（Dify 实战）`**。必要时应优先复用该知识库，而不是重复创建同内容的库。

### 建库参数

1. 直接上传 `presale-shipping.md`、`in-stock-shipping.md`、`custom-shipping.md`。
2. 选择高质量索引，使用 `qwen3.7-text-embedding`。
3. 按课程设定填写分段最大长度 **420 token**、重叠 **48 token**。课程文案使用“Token 上限”或“分段最大长度”，不要写成字符数。
4. 为每份文档创建并填入 `product_type` 元数据：`presale`、`in_stock`、`custom`。
5. 检索使用混合检索和 `qwen3-rerank`，Top K 为 `4`，关闭分数阈值。

`product_type` 是 Dify 文档元数据，不应把 Markdown YAML front matter 当作自动映射。少量文档可在详情页填写；批量文档使用文档列表的“元数据”批量编辑，或由数据源/知识管道、服务 API 按文档 ID 批量写入。勾选“应用于所有选定文档”才会为所有选中文档创建或写入该字段。

### 检索验收

- 用“预售商品什么时候发货”“现货多久发货”“定制商品发货时间”分别测试，首个命中应来自对应规则文档。
- 元数据过滤应作为独立验收：过滤到 `custom` 后，确认候选不混入预售或现货文档。
- Dify 的“混合检索 + Rerank”与源码的“BM25 + KNN + RRF”不是同一实现。课程不得把 Dify 分数、权重或重排结果解释为 RRF 分数。

## Chatflow 操作与验收

当前课程的可复用应用是 **`ch04-RAG 查询优化（Dify 实战）`**。拓扑固定为：

```text
Start -> LLM 查询改写 -> Knowledge Retrieval -> LLM 基于证据回答 -> Answer
```

1. 两个 LLM 节点使用 `deepseek-v4-flash`。
2. “LLM 查询改写”启用最近 6 轮聊天记忆、温度设为 `0`，结构化输出只保留 `search_query`。
3. Knowledge Retrieval 的 Query 必须连接 `LLM 查询改写.structured_output.search_query`；不要同时把原问题和改写 Query 传给检索节点。
4. 回答节点读取 Knowledge Retrieval 的 `{{#context#}}`，并要求只根据当前召回证据回答。
5. 发布前先在预览中运行多轮验收：

```text
我买的预售商品什么时候发货？
那定制呢？
```

第二轮的改写应为“定制商品发货时间”。在运行追踪中核对：改写节点输出该 `search_query`，Knowledge Retrieval 输入同一 Query，重排首个命中为 `custom-shipping.md`。Top K 中出现邻近业务候选不等于最终回答可以使用它们。

## 界面控制策略

1. 有浏览器控制能力时，优先使用可读取语义结构的 Browser 或 Chrome 控制接口：先读取页面结构，再按可见标签、角色或测试标识点击、输入和等待。
2. 浏览器会话或标签失效时，重新创建标签并打开 Dify 页面；不要读取 Cookie、Local Storage、密码管理器或浏览器个人资料来恢复登录。
3. 仅在需要视觉定位、没有可用的语义控制接口时，使用 Computer Use。动作前先截图确认目标，动作后用页面文本或截图复核状态。
4. 涉及模型设置、删除、重置或发布时，先核对目标名称、当前状态和影响范围。不要误删已创建的知识库、应用或文档。
5. 不改变已验证的 Chatflow 行为只为制作截图。若必须演示临时配置，先保存当前值，截图后立即恢复并重新验证。

## 截图和脱敏

截图目录为 `course/img/dify/`，按章节和含义命名，例如：

```text
01-tongyi-models.png
02-dataset-indexing.png
03-dataset-segments-metadata.png
04-retrieval-config.png
05-retrieval-metadata-filter.png
06-chatflow-graph.png
07-chatflow-trace-query-rewrite.png
08-dataset-batch-metadata.png
```

### 截图要求

- 每张图必须来自实际 Dify 界面，能支撑相邻课程文字的关键结论。
- 截图前检查界面是否显示密钥、完整地址、账户名称、头像旁的用户名、邮箱或其他个人信息。
- 可以裁去固定侧栏、顶部地址栏和不相关的空白区域；不能裁去会改变检索结果、配置值或运行结论的内容。
- 截图后人工查看成品，特别检查左下角账户区域和右侧日志/预览区。
- 课程正文与 `dify实战/p.md` 均使用相对图片链接：课程文件使用 `img/dify/...`，本目录中的执行记录使用 `../img/dify/...`。

## 课程编写规则

1. 在第 10 讲记录模型、文件上传、高质量索引、分段、元数据和索引验收。
2. 在第 11 讲记录混合检索、Rerank、Top K、阈值、元数据过滤，并明确其不等同于 RRF。
3. 在第 12 讲记录 Chatflow 拓扑、6 轮记忆、`search_query` 变量连接、证据回答和多轮运行追踪。
4. 区分“已由界面截图直接证明”“已由运行追踪验证”“课程推荐做法”。不要把没有截图支持的结果写成界面上已经展示的配置。
5. 每次实战完成后更新 `dify实战/p.md`：记录模型、知识库、Chatflow、验证语句、截图索引和已知限制；不得复制凭据或机器私有信息。

## 交付前检查

- 三类模型连接测试成功。
- 三份文档索引完成，`product_type` 全部正确。
- 三类发货问题命中各自规则；元数据过滤独立复核通过。
- 多轮追问改写和检索变量可在运行追踪中核验。
- 所有 Markdown 图片链接存在，截图可打开。
- 文档中没有旧 Diff 平台实战描述、API Key、完整地址、绝对用户路径或个人信息。
