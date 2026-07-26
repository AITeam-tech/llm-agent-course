# AGENTS

## 目录作用

这个目录预留给前端应用内的 API Route 或代理路由。

## 当前状态

此目录目前不承载 API Route。浏览器统一通过 `/backend` 同源代理访问后端；代理规则在
`frontend-app/next.config.ts`，请求封装在 `src/lib/agent-api.ts`。不要改为浏览器直连后端。
