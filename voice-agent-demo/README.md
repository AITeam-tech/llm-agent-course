# 严格拆分 ASR + LLM + TTS 语音助手 Demo

这是一个基于阿里云百炼的可运行 Python CLI Demo。它明确拆分三个模型调用：

```text
麦克风 PCM → Fun-ASR WebSocket → 最终文本
             → 百炼 Chat Completions → 流式文本
             → Qwen-TTS-Realtime WebSocket → PCM 播放
```

项目不会调用 Qwen-Audio Realtime 一体化接口。

## 1. 使用的阿里云能力和接口

| 模块 | 百炼能力 | 接口 | 本项目文件 |
| --- | --- | --- | --- |
| ASR | Qwen-Audio-3.0-ASR-Flash-Streaming / Fun-ASR-Realtime | `wss://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference` | `clients/asr.py` |
| LLM | Qwen Chat 模型 | `POST https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions` | `clients/llm.py` |
| TTS | Qwen-TTS-Realtime | `wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime` | `clients/tts.py` |

### ASR 调用流程

1. WebSocket 握手，携带 `Authorization` 和 `X-DashScope-WorkSpace`。
2. 发送 `run-task`，等待 `task-started`。
3. 发送 16 kHz、16 bit、单声道 PCM 二进制帧。
4. 读取 `result-generated`。
5. 只有 `payload.output.sentence.sentence_end=true` 时才提交给 LLM。
6. 结束时发送 `finish-task`。

### LLM 调用流程

使用 OpenAI 兼容协议，`stream=true`。LLM 的输入永远是文本，不接收原始音频。

### TTS 调用流程

1. 连接 `qwen3-tts-flash-realtime`。
2. 发送 `session.update`，设置 `voice=Cherry`、`mode=commit`、`sample_rate=24000`。
3. 每个 LLM 完整句子发送 `input_text_buffer.append` 和 `input_text_buffer.commit`。
4. 接收 `response.audio.delta`，Base64 解码后播放 PCM。

## 2. 需要在阿里云上完成的操作

1. 登录百炼控制台，选择华北 2（北京）地域。
2. 创建 API Key。
3. 在业务空间详情页复制 Workspace ID。
4. 开通或授权以下模型：
   - `qwen-audio-3.0-asr-flash-streaming` 或 `fun-asr-realtime`
   - 一个可用的 Chat 模型，例如 `qwen3.8-max`
   - `qwen3-tts-flash-realtime`
5. 如果使用 RAM 子账号，给该账号授予对应模型调用权限。
6. 确认业务空间和 API Key 属于同一地域。

官方文档：

- [Fun-ASR WebSocket API](https://help.aliyun.com/zh/model-studio/fun-asr-realtime-websocket-api)
- [Fun-ASR 客户端事件](https://help.aliyun.com/zh/model-studio/fun-asr-client-events)
- [Fun-ASR 服务端事件](https://help.aliyun.com/zh/model-studio/fun-asr-server-events)
- [百炼 OpenAI 兼容 Chat API](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions)
- [Qwen-TTS-Realtime WebSocket API](https://help.aliyun.com/zh/model-studio/interactive-process-of-qwen-tts-realtime-synthesis)
- [Qwen-TTS 客户端事件](https://help.aliyun.com/zh/model-studio/qwen-tts-realtime-client-events)

## 3. 本地配置

```powershell
cd voice-agent-demo
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

编辑 `.env`，至少填写：

```env
DASHSCOPE_API_KEY=sk-真实Key
DASHSCOPE_WORKSPACE_ID=真实WorkspaceId
```

不要提交 `.env`、录音、转写文本或日志。

## 4. 启动

```powershell
$env:PYTHONPATH = "src"
python -m voice_agent_demo.cli
```

启动后对着默认麦克风说话。程序会显示 ASR 文本、LLM 文本，并通过系统默认扬声器播放 TTS 音频。按 `Ctrl+C` 退出。

## 5. 编码接口

核心内部接口如下：

```python
class FunAsrRealtimeClient:
    def start(self) -> None: ...
    def send_audio(self, pcm16: bytes) -> None: ...
    def finish(self) -> None: ...
    def close(self) -> None: ...

class QwenChatClient:
    def stream_reply(self, user_text: str, history) -> Iterator[str]: ...

class QwenTtsRealtimeClient:
    def start(self) -> None: ...
    def speak(self, text: str) -> None: ...
    def clear(self) -> None: ...
    def close(self) -> None: ...

class VoiceOrchestrator:
    def submit_asr_final(self, text: str) -> None: ...
```

这些接口使三个模块可以独立替换：例如将 Fun-ASR 换成录音文件识别，将 Qwen Chat 换成其他百炼模型，或将 TTS 换成 HTTP 版 `qwen3-tts-flash`，不需要修改编排器。

## 6. 测试和检查

不配置 API Key 也可以运行编排器单元测试：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

提交前在仓库根目录运行：

```powershell
pre-commit run --all-files
```
