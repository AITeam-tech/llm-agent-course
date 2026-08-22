# voice-agent-demo 项目规则

## 目标

这是一个严格拆分 ASR、LLM、TTS 的 Python 语音助手 Demo。ASR、LLM、TTS 必须通过独立客户端调用，不能改用 Qwen-Audio Realtime 一体化接口。

## 运行环境

- Python 3.11+（推荐 3.12）。
- 安装：`python -m venv .venv`，然后执行 `pip install -r requirements.txt`。
- CLI 启动：在项目根目录执行 `python -m voice_agent_demo.cli`，或设置 `PYTHONPATH=src` 后执行同一命令。
- 网页启动：设置 `PYTHONPATH=src` 后执行 `python -m voice_agent_demo.server --host 127.0.0.1 --port 8000`，浏览器访问 `http://127.0.0.1:8000/`。
- 测试：`python -m unittest discover -s tests -v`。

## 配置与数据边界

- 从 `.env.example` 创建本地 `.env`，只填写自己的百炼 API Key 和 Workspace ID。
- `.env`、录音、转写文本、日志、临时音频和密钥不得提交。
- 音频输入为 16 kHz PCM16 单声道；TTS 输出为 24 kHz PCM16 单声道。
- 所有阿里云调用均在后端完成，前端或命令行客户端不得暴露 API Key。

## 接口边界

- ASR：Fun-ASR/Qwen-Audio-3.0-ASR-Flash-Streaming WebSocket。
- LLM：百炼 OpenAI 兼容 Chat Completions。
- TTS：Qwen-TTS-Realtime WebSocket。
- `orchestrator.py` 只负责路由、上下文、句子切分和队列，不实现模型协议。
- `robots.py` 保存机器人身份和业务提示词；新增机器人时必须同时提供唯一 ID、能力标签、音色和安全边界，且不得把真实订单/客户数据写入仓库。
