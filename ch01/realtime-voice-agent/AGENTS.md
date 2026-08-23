# AGENTS.md

## 项目说明

这是 Chapter 1 的实时语音对话示例。`server.py` 提供浏览器页面与 `/ws` WebSocket，默认按“百炼 Fun-ASR -> 百炼 Qwen Chat -> 百炼 Qwen-TTS”完成连续语音对话；配置缺失时才回退到旧版 NLS 适配器或显式 `DEMO_MODE` 模拟服务。

## 本地启动

依赖清单与虚拟环境统一放在仓库根目录。先在仓库根目录执行：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

再进入本目录执行：

```bash
cp .env.example .env
python server.py
```

首次可将 `.env` 中的 `DEMO_MODE` 设为 `true`，无需云凭据即可验证浏览器、WebSocket、状态机和音频播放。使用真实服务时填写 NLS 的 `ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`NLS_APP_KEY`，以及百炼的 `DASHSCOPE_API_KEY`。然后打开 `http://127.0.0.1:8000` 并授权浏览器使用麦克风。端口冲突时，在 `.env` 中设置 `SERVER_PORT` 后重启。

真实 `.env` 只保留在本机，不能读取后输出、提交或复制到测试、日志、文档和聊天记录。可提交的仅是 `.env.example`。可选项包括 `QWEN_MODEL`、`QWEN_BASE_URL`、`TTS_VOICE`、`TTS_SAMPLE_RATE` 与 `SERVER_PORT`。

## 验证与修改

- `python test_api.py` 是本地协议冒烟测试，默认使用 `DEMO_MODE=true`，不会访问外部服务。
- 每轮 LLM 调用会通过根目录安装的 `chliu` 包组织系统规则、任务状态、结构化会话摘要、关键历史、有效工具结果和本轮转写。订单候选与已确认订单必须分离；当前项目没有订单工具，禁止从语音转写或模型输出推断“已确认订单”。真实验收记录必须由用户提供并先脱敏，不能加入仓库。
- 每轮 LLM 调用固定使用 `chliu` 处理后的完整消息。日志只记录原始与处理后消息的数量、字符量、排除数量、工具数量和供应商聚合 usage，不得记录转写、消息正文或其他用户数据。
- 基础启动验证为运行 `python server.py` 后确认首页可访问。
- `static/index.html` 是无构建步骤的单文件管理台；运营数据仅用于界面演示，语音体验抽屉复用 `/ws` 协议。修改页面时需要同时验证桌面和移动端布局。
- 保持浏览器上传 16 kHz 单声道 PCM、TTS 返回 24 kHz PCM 和 WebSocket 消息协议；修改前后端交互时必须同步更新 `static/index.html`、`server.py`、`aliyun_speech.py` 和 `qwen_llm.py`。体验抽屉的音色切换使用 `/ws` 的 `voice.update` 消息，并在下一轮回复生效。
- 体验面板点击麦克风进入连续对话，前端以停顿检测自动发送 `commit`，回复完成后再开始下一轮；文字输入使用 `/ws` 的 `text` 消息，明确跳过 ASR 和 TTS，仅返回文本，语音输入仍必须经过 ASR → LLM → TTS 三段链路，页面要展示两种模式的文本内容和三个阶段状态。
- 浏览器 TTS 的 `AudioContext` 必须在用户点击“开始对话”时预激活，不能只在异步音频帧到达后创建，否则部分浏览器会静音播放。
- 连续对话的停顿检测要允许较低音量的麦克风输入；用户点击“结束对话”时若当前轮已检测到语音，必须先发送 `commit`，不能丢弃音频缓冲。
- 连续对话每轮暂停采集时应复用麦克风 `AudioContext`，不要反复销毁并重建采集图；WebSocket 文本事件与二进制 TTS 帧要按到达顺序串行处理，收到 `assistant.done` 后再启动下一轮监听。
- 端点检测要先采集短暂噪声基线并忽略音频上下文启动瞬态，至少连续多帧超过自适应阈值后才标记为语音，避免静音误提交同时兼容低音量输入。
- 连续对话中的空 ASR 结果使用稳定的 `asr.empty` 错误码；前端应将其视为可恢复的静音轮次，清理本轮状态后继续监听，不要用红色错误打断用户。
- 百炼同步 WebSocket ASR/TTS 客户端必须通过 `asyncio.to_thread` 调用，不能在 FastAPI 协程中直接 `await` 同步返回值；页面收到 `aliyun-bailian` ready 事件后应显示真实服务状态。
- 不得将 API Key、录音、会话转录或可识别用户的信息加入源码、夹具、测试输出或文档。
