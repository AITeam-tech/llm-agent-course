# AGENTS.md

## 项目定位

`apps/voice-api` 是目录 5.0 的 Node.js 参考实现入口，用于演示电商智能语音客服在第 14、15、16 讲中的增量能力。

## 运行环境

- Node.js 20.11+
- npm 10.2+
- 默认使用 mock 数据和 mock LLM，不需要真实模型、ASR、TTS 或订单系统账号。

## 常用命令

- `npm run lesson14:demo`
- `npm run lesson14:test`
- `npm run lesson15:server`
- `npm run lesson15:voice`
- `npm run lesson15:web`
- `npm run lesson15:test`
- `npm run lesson16:demo`
- `npm run lesson16:test`
- `npm run lesson23:dataset`
- `npm run lesson23:eval`
- `npm run lesson23:test`

## 数据边界

- 所有订单、物流、用户和对话数据均为教学构造数据。
- 不读取真实 `.env`，不写入真实业务系统。
- `customerId` 只来自 Host 侧可信会话，不能来自模型参数或用户自然语言。
