<!-- BEGIN:nextjs-agent-rules -->
# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` before writing any code. Heed deprecation notices.
<!-- END:nextjs-agent-rules -->

## 目录作用

这个目录是前端独立应用，负责提供 ChatGPT 风格会话页面，并通过 REST + SSE 协议接入后端 Agent 服务。

## 主要子目录

- `src/app`：Next.js 应用入口、页面和全局样式
- `src/components`：页面组件和 assistant-ui 适配组件
- `src/lib`：API、状态管理、消息转换和类型定义
- `public`：静态资源目录
