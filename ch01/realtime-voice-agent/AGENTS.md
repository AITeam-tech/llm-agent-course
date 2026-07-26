# AGENTS.md

## 项目说明

这是 Chapter 1 的实时语音对话示例。`server.py` 提供浏览器页面与 `/ws` WebSocket，并通过 `qwen_realtime.py` 转发音频到 Qwen Realtime。

## 本地启动

在本目录执行以下命令：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python server.py
```

在 `.env` 中填写有效的 `DASHSCOPE_API_KEY`，然后打开 `http://127.0.0.1:8000` 并授权浏览器使用麦克风。端口冲突时，在 `.env` 中设置 `SERVER_PORT` 后重启。

真实 `.env` 只保留在本机，不能读取后输出、提交或复制到测试、日志、文档和聊天记录。可提交的仅是 `.env.example`。可选项包括 `QWEN_MODEL`、`QWEN_VOICE`、`QWEN_BASE_URL` 与 `SERVER_PORT`。

## 验证与修改

- `python test_api.py` 会访问外部 Qwen Realtime API，需要真实本机配置，且可能产生费用。
- 基础启动验证为运行 `python server.py` 后确认首页可访问。
- 保持当前 PCM 音频格式和 WebSocket 消息协议；修改前后端交互时必须同步更新 `static/index.html`、`server.py` 和 `qwen_realtime.py`。
- 不得将 API Key、录音、会话转录或可识别用户的信息加入源码、夹具、测试输出或文档。
