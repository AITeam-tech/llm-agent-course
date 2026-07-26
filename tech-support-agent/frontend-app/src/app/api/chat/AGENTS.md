# AGENTS

## 目录作用

这个目录预留给与聊天相关的前端侧 API Route。

## 当前状态

此目录目前不承载聊天 API Route。聊天请求由 `src/lib/agent-api.ts` 发往
`/backend/api/v1/chat`，再由 Next.js 同源代理转发到后端；不要改为浏览器直连后端。
