# 实测输入记录

此目录只存放本机的、已经脱敏的实测记录，`*.json` 已被 Git 忽略。不要把客户姓名、手机号、地址、订单明细、录音、完整转写、密钥或日志提交到仓库。

记录必须来自你的实际测试。以下只说明字段契约，不是可直接用于验收的样例数据。

| 字段 | 用途 |
|---|---|
| `current_text`、`turn`、`history` | 本轮实际转写和此前消息；历史可用 `relevance: "irrelevant"` 标注已确认无关项。 |
| `system_rules` | 可选。该次实际模型调用使用的系统规则；回放会将其置于 raw 与 ctx 请求首条消息。 |
| `task_state` | 宿主已确认的任务、状态、已确认资源与事实；可选 `candidate_resource_id`、`candidate_turn`、`last_updated_turn` 用于表达待校验候选，候选订单不能填进 `confirmed_facts`。 |
| `tool_results` | 实际工具调用结果；填写 `tool_name`、`resource_id`、`obtained_turn`、可选 `expires_after_turn`、`source` 与 `relevance`。 |
| `conflicts` | 可选。真实宿主检测到的冲突；每项填写 `field`、`trusted_value`、`incoming_value`、`reason`。回放不会猜测或补造冲突。 |
| `observed_usage` | 可选。裁剪前/后真实模型请求返回的 `prompt_tokens`、`completion_tokens`。 |
| `pricing` | 可选。你确认的 `input_per_million`、`output_per_million` 单价。 |
| `acceptance` | 可选。实际验收标签，例如任务是否继续、确认订单是否保留、用户是否需要重复说明。 |

运行：

```bash
python -m context_course lesson07 --input testdata/voice-session.json --history-limit 8
python -m context_course lesson08 --input testdata/voice-session.json --history-limit 8 --recent-window 4 --report reports/token-comparison.json
```

这里的 `testdata/voice-session.json` 是文件位置示例：请将你自己的脱敏会话记录放到该位置，文件仍然不会提交到仓库。`lesson07` 会输出 `raw_messages`、`context_messages`、`context_snapshot` 和消息规模对比；`lesson08` 会在报告中输出 raw、ctx、裁剪后三份消息及两段 Token 差异。没有提供的订单、工具结果、usage、价格和验收结论不会由模块补全。`OrderLookupPort` 只是接入真实订单服务的接口；课程仓库不提供假的订单数据或假的查询服务。
