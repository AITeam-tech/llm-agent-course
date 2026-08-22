# 严格拆分 ASR + LLM + TTS 语音助手 Demo

这是一个基于阿里云百炼的可运行 Python CLI Demo。它明确拆分三个模型调用：

```text
麦克风 PCM → Fun-ASR WebSocket → 最终文本
             → 百炼 Chat Completions → 流式文本
             → Qwen-TTS-Realtime WebSocket → PCM 播放
```

项目不会调用 Qwen-Audio Realtime 一体化接口。

## 1. 使用的阿里云能力和接口

网页版默认创建机器人：**电商智能语音客服机器人**（机器人 ID：`ecommerce-voice-customer-service`）。它绑定一个电商客服角色提示词，支持商品咨询、订单查询、物流售后以及语音/文本双通道。当前 Demo 不连接真实订单数据库，机器人不会编造库存、价格、订单或物流状态。

机器人接口：

```text
GET /api/robots
GET /api/robots/{robot_id}
WebSocket /ws?robot_id=ecommerce-voice-customer-service
```

浏览器通过文字或麦克风发送消息时，后端会使用该机器人配置调用下面三种独立能力。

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

下面按“个人快速验证”和“团队/生产环境”分别说明。第一次跑 Demo 建议使用主账号、华北 2（北京）、默认业务空间，路径最短。

### 2.1 选择地域并确定业务空间

1. 打开[百炼控制台](https://bailian.console.aliyun.com/)，登录阿里云账号。
2. 在控制台顶部地域选择器选择“华北 2（北京）”。不要先在新加坡创建 Key，再调用北京域名。
3. 点击页面右上角的业务空间/设置图标，查看当前业务空间。
4. 复制当前空间的 **Workspace ID**，写入本地 `.env` 的 `DASHSCOPE_WORKSPACE_ID`。
5. 如果需要查看主账号下所有空间：在右上角进入“业务空间管理”，查看“Workspace ID”列。该页面需要主账号或拥有 `AliyunBailianFullAccess` 的 RAM 用户。

本 Demo 使用的 Workspace ID 必须来自华北 2（北京），并且与 API Key 的归属业务空间一致。北京地域的模型 URL 形如：

```text
https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/...
```

### 2.2 创建百炼 API Key

1. 打开[百炼 API Key 管理页](https://bailian.console.aliyun.com/?tab=model#/api-key)。
2. 确认页面地域仍是“华北 2（北京）”。
3. 切换到“API Key”页签，点击“创建 API Key”。
4. 在弹窗中设置：
   - **归属账号**：个人 Demo 选阿里云主账号；团队项目可在页面提供该选项时选择指定 RAM 用户。
   - **归属业务空间**：快速验证选“默认业务空间”；生产环境选专门的 `project-prod` 子业务空间。
   - **权限**：开发阶段可选“全部”；生产阶段建议切换“自定义”，只允许固定出口 IP 和所需模型。
5. 点击“确定”，在列表中找到新 Key，点击复制图标。Key 通常只显示一次，丢失后只能重新创建。
6. 在项目目录执行：

```powershell
Copy-Item .env.example .env
# 用编辑器打开 .env，填写：
# DASHSCOPE_API_KEY=sk-真实Key
# DASHSCOPE_WORKSPACE_ID=真实WorkspaceId
```

7. API Key 不得写入前端、代码仓库、日志或截图。项目的 `.gitignore` 已忽略 `.env`。

注意：API Key 的调用权限由它所属业务空间决定。同一个空间通常不需要为 ASR、Chat、TTS 分别创建 Key。北京地域新创建的 Key 可能默认归属主账号，以控制台实际显示为准。

### 2.3 开通模型

1. 打开[百炼模型广场](https://bailian.console.aliyun.com/?tab=model#/model-market)。
2. 搜索并打开以下模型卡片：

   ```text
   qwen-audio-3.0-asr-flash-streaming
   或 fun-asr-realtime
   qwen3.8-max（也可换成已授权的其他 Chat 模型）
   qwen3-tts-flash-realtime
   ```

3. 在模型卡片中点击页面显示的“开通”“立即使用”或“免费试用”，按页面提示完成服务授权和计费确认。不同账号的按钮名称可能不同。
4. 如果使用默认业务空间，标准模型通常默认可调用；如果使用子业务空间，继续执行下面的授权步骤。
5. 进入百炼右上角的全局管理入口，选择“华北 2（北京）”和目标子业务空间。
6. 打开该空间的“模型列表”，依次搜索三个模型。
7. 在每个模型的“模型授权”区域，把“模型调用”开关打开；如只做调用，不需要打开“模型训练”或“模型部署”。
8. 保存后回到 API Key 管理页，确认 Key 的归属业务空间就是刚授权的空间。

子业务空间的模型授权必须由超级管理员操作。默认业务空间无法按模型关闭权限，适合 Demo；生产环境建议按开发、测试、生产分别建立空间并授权。

### 2.4 RAM 子账号操作

如果只跑个人 Demo，可以跳过本节。团队环境建议按以下方式配置：

#### 创建或准备 RAM 用户

1. 打开 [RAM 控制台](https://ram.console.aliyun.com/roles)。
2. 进入“身份管理 → 用户”，点击“创建用户”。
3. 创建团队成员对应的 RAM 用户。应用实际调用模型时使用百炼 API Key，不要把 RAM AccessKey 写进应用。

#### 设置百炼超级管理员（仅管理员执行）

1. 在 RAM 用户详情的“权限管理”中，添加系统策略 `AliyunBailianFullAccess`。
2. 重新登录百炼控制台，在右上角全局管理入口确认该用户可以切换地域和管理业务空间。
3. 如果组织使用新版策略名称，按控制台提供的 `AliyunBailianControlFullAccess` 等价管理策略执行。

#### 给 RAM 用户授予业务空间权限

1. 使用主账号或超级管理员登录百炼。
2. 右上角进入“账号管理”。
3. 找到目标 RAM 用户，点击“权限管理”。
4. 如果该用户需要管理空间，切换到“其他”页签，勾选“管理员”。
5. 如果该用户只需要在控制台体验模型，勾选“模型体验-操作”。
6. 如果该用户需要管理 API Key，勾选“API Key”。
7. 如果只通过应用后端调用模型，重点是：为目标业务空间开通模型调用权限，并在该空间创建/分配 API Key；控制台页面权限不会自动改变 API Key 的模型权限。

#### 生产环境建议

- `project-dev`、`project-test`、`project-prod` 分开建业务空间。
- 生产空间只打开 ASR、指定 Chat、TTS 的“模型调用”。
- API Key 设置固定出口 IP 白名单。
- 应用服务器只读取 `DASHSCOPE_API_KEY` 和 `DASHSCOPE_WORKSPACE_ID`，不保存 RAM AccessKey。

### 2.5 配置完成后的三步验证

先验证 LLM，因为它不需要准备音频：

```powershell
# Invoke-RestMethod 读取的是当前 PowerShell 进程环境变量；
# 如果只写了 .env，请在当前窗口临时设置下面三项。
$env:DASHSCOPE_API_KEY = "sk-真实Key"
$env:DASHSCOPE_WORKSPACE_ID = "真实WorkspaceId"
$env:LLM_MODEL = "qwen3.8-max"

$headers = @{
  Authorization = "Bearer $env:DASHSCOPE_API_KEY"
  "Content-Type" = "application/json"
}
$body = @{
  model = $env:LLM_MODEL
  messages = @(
    @{ role = "user"; content = "只回复：配置成功" }
  )
} | ConvertTo-Json -Depth 5

Invoke-RestMethod `
  -Method Post `
  -Uri "https://${env:DASHSCOPE_WORKSPACE_ID}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions" `
  -Headers $headers `
  -Body $body
```

然后启动项目：

```powershell
$env:PYTHONPATH = "src"
python -m voice_agent_demo.cli
```

如果当前机器没有可用麦克风，可先使用文本模式验证 LLM + TTS：

```powershell
$env:PYTHONPATH = "src"
python -m voice_agent_demo.cli --text
```

在 `用户>` 后输入问题并回车，输入 `/quit` 退出。文本模式不调用 ASR，但仍调用百炼 Chat API 和独立 TTS WebSocket。

看到以下现象，说明三段链路均已接通：

1. ASR 收到 `task-started`，说话后出现 `result-generated`。
2. LLM 产生中文流式回复。
3. TTS 收到 `response.audio.delta`，扬声器播放声音。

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

### 4.1 启动网页版

网页端由本地 FastAPI 服务提供，API Key 只在后端读取，浏览器不会接触百炼凭据：

```powershell
$env:PYTHONPATH = "src"
python -m voice_agent_demo.server --host 127.0.0.1 --port 8000
```

打开[http://127.0.0.1:8000/](http://127.0.0.1:8000/)。页面提供两种交互：

- 文字输入：浏览器文本 → 后端 LLM → 独立 TTS → 浏览器播放 PCM。
- 麦克风输入：浏览器 PCM16 → 后端 Fun-ASR → 最终文本 → LLM → 独立 TTS → 浏览器播放 PCM。

浏览器首次点击“开始说话”时会请求麦克风权限。ASR 会在收到第一帧麦克风音频时懒启动；只使用文字输入不会创建 ASR 任务，因此不会因无音频而超时。

如果启动后端时看到 `Address already in use`，说明 8000 端口被占用，换一个端口：

```powershell
python -m voice_agent_demo.server --host 127.0.0.1 --port 8001
```

然后打开[http://127.0.0.1:8001/](http://127.0.0.1:8001/)。

启动后对着默认麦克风说话。程序会显示 ASR 文本、LLM 文本，并通过系统默认扬声器播放 TTS 音频。按 `Ctrl+C` 退出。

如果系统没有默认麦克风或扬声器，先执行下面命令查看设备：

```powershell
$py = "C:\Users\suboya\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
& $py -c "import sounddevice as sd; print(sd.query_devices())"
```

再在 `.env` 中填写设备编号，例如：

```env
AUDIO_INPUT_DEVICE=10
AUDIO_OUTPUT_DEVICE=1
AUDIO_OUTPUT_CHANNELS=2
```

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
