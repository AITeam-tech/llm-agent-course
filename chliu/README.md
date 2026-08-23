# 电商客服上下文组织与裁剪

本模块对应两讲递进式实战课：第 07 讲让模型只看到当前任务需要的信息；第 08 讲在长对话中裁剪重复、过期和无关内容，同时保留可继续办理任务的已确认事实。`ch01/realtime-voice-agent` 在每轮调用 LLM 前使用它组织消息。

模块不包含任何订单、会话、录音、转写或工具结果样本。报告只处理你提供的脱敏实测记录；真实测试数据保存在仓库外的 `testdata/*.json` 或其他受控位置。

## 运行

```bash
cd ..
source .venv/bin/activate
pip install -r requirements.txt
cd chliu
python -m context_course lesson07 --input /absolute/path/to/sanitized-session.json
python -m context_course lesson08 --input /absolute/path/to/sanitized-session.json --report reports/token-comparison.json
```

`lesson07` 会打印实测记录对应的上下文和被排除信息；`lesson08` 会生成包含裁剪前后上下文和教学 Token 估算的 JSON 报告。记录格式见 [testdata/README.md](testdata/README.md)。

## 验收

- 重复或停顿转写不会重复进入历史窗口。
- 输入记录明确标注的任务状态、确认事实和有效工具结果会进入模型上下文。
- 长对话裁剪后会保留输入记录中声明的当前状态和有效工具结果。
- 报告不对未提供的数据作准确率、成本或业务正确性结论。
