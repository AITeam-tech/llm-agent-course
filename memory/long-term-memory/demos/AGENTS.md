# 长期记忆 Demo 项目规则

## 项目说明

- 本目录是电商客服长期记忆的独立可运行 Demo。
- Python 版本为 3.11+，使用 `uv` 管理依赖。
- LangGraph + PostgreSQL `PostgresSaver` 只负责短期会话状态；Mem0 OSS + Elasticsearch 只负责用户长期记忆。
- 页面恢复聊天记录时必须从 LangGraph checkpoint 读取，并使用 `user_id + thread_id` 隔离；浏览器只保存当前身份标识，不作为消息历史的数据源。
- PostgreSQL checkpoint 使用带借出前健康检查的连接池；数据库短暂断线时 API 返回 JSON `503`，不得把纯文本 500 直接暴露给前端。
- 订单、支付、库存、物流和售后状态必须来自业务工具，禁止写入长期记忆。
- 订单自然语言定位必须使用当前 `user_id` 限定候选范围，再按时间、商品等条件筛选；不得跨用户匹配订单。
- 订单业务工具由模型基于工具 Schema 选择，不使用关键词写死路由；`user_id` 必须由应用状态注入，不能作为模型生成的工具参数。

## 配置和数据边界

- 本机配置只写入 `.env`；提交的变量契约为 `.env.example`。
- 所有运行配置必须在 `.env` 中显式赋值，应用代码不提供环境默认值；`__SET_LOCALLY__` 只表示待填写，启动时必须拒绝。
- Elasticsearch 长期记忆索引固定为 `long-term-memory-v1`，向量维度固定为 1024。
- Mem0 使用 `infer=False` 接收应用层筛选后的记忆候选，避免默认实体索引和隐式业务事实写入；候选 `memory_key` 必须来自应用维护的固定白名单，并通过格式、长度和交易事实校验。
- Mem0 完成长记忆增删改后必须 refresh Elasticsearch 索引，保证 API 和页面能够立即读到本轮写入结果。
- 客服回答必须在本轮记忆写入结果确定后生成；只有实际 ADD/UPDATE/DELETE 成功时才能声称已记录或已删除。
- 长期记忆候选是否存在由模型按语义判断，不使用“我喜欢”等关键词枚举；非业务消息首次返回空候选时最多复核一次，避免无限重试。
- 颜色、风格、材质、饮食、运动、爱好、品牌和商品类别是多值集合槽位；模型只提取本轮 `liked_items`/`disliked_items`，存储层负责合并、反向偏好迁移和兼容旧文本，不能用新项目覆盖已有项目。
- 尺码按上衣、下装和鞋码使用独立固定 key；旧 `preference.clothing.size` 只用于存量读取兼容，不再允许模型生成。
- 服装尺码候选允许 `S`、`M`、`L` 等单字符值，候选长度校验不得误删；写入向量库前必须规范化为包含偏好类别的完整语义文本。
- 新增或实际更新长期记忆时记录 `observed_at` 和 `source_thread_id`；`created_at` 仅表示首次持久化时间，不能冒充用户原始表达时间。
- Mem0 运行历史保存在忽略目录 `.data/`，不提交运行数据库、日志、用户对话或记忆数据。
- Demo 输入只能使用教学构造的用户、订单和记忆数据。

## 启动和验证

- 安装依赖：`uv sync`
- 启动：`uv run python -m long_term_memory_demo.server`
- 测试：`uv run pytest`
- 编译检查：`uv run python -m compileall src tests`
- 所有命令均在本目录执行。
