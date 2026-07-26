# AGENTS

## 目录作用

这个目录保存前端的数据和协议层代码，负责连接后端 API、维护会话状态并把流式事件转换成页面消息模型。

## 典型内容

- `agent-api.ts`：REST/SSE 调用封装
- `chat-store.ts`：前端会话状态
- `thread-messages.ts`：后端事件到消息 part 的映射
- `backend-types.ts`：后端协议类型定义
