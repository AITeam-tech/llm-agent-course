# 第 05 讲：短期任务状态

配套正文：[让系统记住当前订单和已经确认的信息——短期状态](第05讲正文.md)。本项目用受限文字输入演示字段收集、订单消歧、暂停恢复、版本检查、请求去重与会话清理。

## 环境

- Python 3.11+，可从 [Python 官网](https://www.python.org/downloads/)安装。
- 仅依赖 Python 标准库，无需安装额外包、Docker、模型服务、API Key 或环境变量。
- 以下命令均在本目录执行。SQLite 用于单机教学持久化，不提供 Web API 或多实例部署方案。

## 运行回放

```bash
python3 replay.py
```

程序会依次回放查询目标、列出订单、选单、暂停、恢复、查询和结束，并输出每轮回复、版本、处理进度与生命周期。每轮关闭并重新打开数据库连接；数据库位于临时目录，退出后自动删除。

`parse_message()` 是规则解析器，只接受规定表达。它不调用 LLM，无法识别的表达不会更新任务字段。

## 保留数据库，分进程继续任务

下面每条命令都是一个新 Python 进程，使用同一数据库和会话标识继续处理。默认教学身份为 `demo-alice`，可以访问订单 `20260001` 和 `20260002`。

```bash
python3 replay.py --db lesson05.sqlite3 --session example-01 --message "为什么还没发货"
python3 replay.py --db lesson05.sqlite3 --session example-01 --message "20260001"
python3 replay.py --db lesson05.sqlite3 --session example-01 --message "暂停"
python3 replay.py --db lesson05.sqlite3 --session example-01 --message "恢复"
python3 replay.py --db lesson05.sqlite3 --session example-01 --message "查询"
python3 replay.py --db lesson05.sqlite3 --session example-01 --message "完成"
```

每次输出 JSON，其中 `state` 是当前状态，`reply` 是下一步提示。选单后应为 `ready`；暂停、恢复保留这个进度；查询后变为 `completed`；“完成”关闭会话并清理业务字段。关闭后再次演示需要改用新的 `--session`，旧标识不会复活。

其他可用表达包括“列出订单”“预计发货时间”“未发货原因”“改查订单20260002”和“取消”。“完成”要求已经查询成功；放弃未完成任务使用“取消”。完整参数见：

```bash
python3 replay.py --help
```

单条消息使用“第一笔”“第二笔”或“第三笔”时，必须同时传入 `--candidate-set-id` 和 `--candidate-version`。它们分别取自刚才展示候选列表那次 JSON 输出的 `state.candidate_set_id` 与 `state.candidate_version`，后者不是 `state.version`。缺少参数或列表已经变更时会拒绝选择；完整订单号无需这些参数。默认回放会保留上一轮展示的候选上下文。

需要验证重复请求时，传入固定的 `--request-id`；重发时保持同一身份、会话和事件内容。`--expected-version` 可用于提交基于某个状态版本的事件，旧版本会被拒绝。同一请求编号换成另一事件也会被拒绝。

## 有效期与清理

首次创建会话时可用 `--ttl` 设置有效秒数，默认 1800 秒。它是从创建时开始计算的绝对期限，普通消息、重复创建、暂停和恢复都不会延长。读取或更新会话时会检查到期；也可主动扫描未再被访问的过期任务：

```bash
python3 replay.py --db lesson05.sqlite3 --purge
```

关闭或到期后，程序清空业务载荷并删除请求回执，保留含会话归属、标识、版本、到期时间和终态的失效标记（tombstone）。该标记用于阻止迟到请求复活旧任务，不是完整审计日志。运行载荷清理不等于擦除备份、日志副本或数据库文件中的历史字节。

## 验证

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q task_state.py replay.py tests
```

测试检查状态字段与下一步提示，包括多轮收集、候选选择、订单更正、暂停恢复、独立进程恢复、会话隔离、到期与终态清理、重复请求和版本冲突。测试使用教学数据和临时数据库，不验证真实模型理解能力或真实订单服务。

## 数据与可信边界

- 所有身份、订单和查询结果都是教学构造数据。不要写入真实订单、个人信息、凭据、录音或转录文本；数据库和日志仅留在本机，已纳入忽略规则。
- `--owner` 是可信宿主身份的教学替身，命令行参数本身不构成身份认证。接入应用时，身份必须来自已经验证的宿主上下文；本项目不实现生产鉴权。
- 用户选择订单不等于取得发货事实；适配器核验归属，执行查询时再次核验。当前适配器只读取本地构造数据。
- 请求回执只保证同一数据库中的状态变更不被重复推进，重试返回当前状态，不保证重放原回复，也不保证外部业务接口只执行一次。
- SQLite 写事务内只执行本地操作。接入模型或远程订单服务时，不能把慢调用直接塞进持锁事务。
