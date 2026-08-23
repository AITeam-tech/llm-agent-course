# 实测输入记录

此目录只存放本机的、已经脱敏的实测记录，`*.json` 已被 Git 忽略。不要把客户姓名、手机号、地址、订单明细、录音、完整转写、密钥或日志提交到仓库。

每条记录至少包含以下字段；字段值必须来自你的实际测试，而不是示例或编造数据：

```json
{
  "current_text": "本轮实际输入的脱敏文本",
  "turn": 1,
  "history": [{"role": "user", "content": "脱敏历史文本", "turn": 1}],
  "task_state": {
    "task": "由宿主确认的当前任务",
    "status": "由宿主确认的当前状态",
    "confirmed_resource_id": "已脱敏的已确认资源标识",
    "confirmed_facts": {}
  },
  "tool_results": []
}
```

使用 `python -m context_course lesson07 --input <path>` 检查本轮上下文；使用 `lesson08` 生成裁剪报告。输入记录没有提供的事实不会由模块补全。
