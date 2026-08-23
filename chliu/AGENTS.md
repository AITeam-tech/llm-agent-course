# chliu 项目规则

## 目标

本项目是“上下文组织与上下文裁剪”两讲的可复用 Python 模块。它由 `ch01/realtime-voice-agent` 导入；本项目不运行独立的客服服务。

## 运行

在本目录执行：

```bash
cd ..
source .venv/bin/activate
pip install -r requirements.txt
cd chliu
python -m context_course lesson07 --input /绝对路径/你的脱敏实测记录.json
python -m context_course lesson08 --input /绝对路径/你的脱敏实测记录.json --report reports/token-comparison.json
```

项目没有必需的在线服务或 API Key。测试输入只接受用户提供或实际运行导出的脱敏记录；不得在仓库中编造订单、会话、转写、工具结果或评测期望。`.env` 只用于本机可选配置，不得提交。

## 课程边界

- 第 07 讲只组织本轮所需上下文，不把整段聊天记录直接交给模型。
- 第 08 讲只裁剪可证明无关、重复或过期的信息；输入记录中标为已确认的事实、未完成任务和仍有效的工具结果必须保留。
- Token 统计是确定性的教学估算，不得声称为任意云模型的账单 Token；真实计费必须以供应商响应为准。
- 课程报告必须由 `context_course` 命令基于用户提供的实测记录生成，不能手写或伪造结果。
