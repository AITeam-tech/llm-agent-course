# 在 IntelliJ IDEA 中手动启动电商智能客服语音机器人

本文针对 Windows + IntelliJ IDEA，启动目录为当前项目：

```text
G:\course\src\llm-agent-course\ecommerce-voice-agent
```

不要选择同级的 `ch01/ecommerce-voice-agent`，也不要选择 `voice-agent-demo`；它们是不同项目。

## 1. 打开项目

1. 启动 IntelliJ IDEA。
2. 选择 **File → Open**。
3. 选择仓库目录 `G:\course\src\llm-agent-course`。
4. 在左侧 Project 面板展开 `ecommerce-voice-agent`。

如果 IDEA 没有 Python 支持，请先在 **Settings → Plugins** 安装并启用 Python 插件，然后重启 IDEA。

## 2. 配置 Python 解释器

打开 **File → Settings → Project: llm-agent-course → Python Interpreter**。

推荐使用项目自己的虚拟环境：

1. 点击 **Add Interpreter → Add Local Interpreter → Virtualenv**。
2. Location 填写：

   ```text
   G:\course\src\llm-agent-course\ecommerce-voice-agent\.venv
   ```

3. Base interpreter 选择 Python 3.11 或更高版本。
4. 点击 **OK**。

如果 `.venv` 尚未创建，也可以在 IDEA 底部 Terminal 执行：

```powershell
cd G:\course\src\llm-agent-course\ecommerce-voice-agent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ..\requirements.txt
```

然后回到 Python Interpreter，选择刚创建的 `.venv`。

## 3. 检查本地配置文件

项目目录中必须存在：

```text
ecommerce-voice-agent\.env
```

至少包含以下配置（值填写你自己的百炼配置）：

```env
DEMO_MODE=false
DASHSCOPE_API_KEY=你的百炼API_KEY
DASHSCOPE_WORKSPACE_ID=你的业务空间ID
ASR_MODEL=qwen-audio-3.0-asr-flash-streaming
LLM_MODEL=qwen3.8-max
TTS_MODEL=qwen3-tts-flash-realtime
TTS_VOICE=Cherry
SYSTEM_PROMPT_FILE=prompts/ecommerce_customer_system.txt
SERVER_PORT=8020
```

提示词独立放在：

```text
ecommerce-voice-agent\prompts\ecommerce_customer_system.txt
```

不要把真实 API Key 写进 `.env.example`、代码、截图或提交记录。若 API Key 曾出现在截图或聊天中，应先在百炼控制台撤销并重新创建。

## 4. 创建 IDEA 启动配置

1. 点击右上角运行配置下拉框。
2. 选择 **Edit Configurations...**。
3. 点击左上角 **+ → Python**。
4. 按下表填写：

| 项目 | 值 |
|---|---|
| Name | `ecommerce-voice-agent-8020` |
| Python interpreter | 选择项目 `.venv` |
| Script path | `G:\course\src\llm-agent-course\ecommerce-voice-agent\server.py` |
| Working directory | `G:\course\src\llm-agent-course\ecommerce-voice-agent` |
| Python parameters | 留空 |
| Environment variables | 可留空，项目会从工作目录自动读取 `.env` |

5. 点击 **Apply → OK**。

如果你的 IDEA 版本提供 **Paths to .env files**，可以将其设置为：

```text
G:\course\src\llm-agent-course\ecommerce-voice-agent\.env
```

不要同时配置另一个项目的 `.env`。

## 5. 启动服务

1. 确认右上角选中 `ecommerce-voice-agent-8020`。
2. 点击绿色三角形 **Run**，或按 `Shift+F10`。
3. IDEA 的 Run 窗口出现类似日志即表示启动成功：

   ```text
   Uvicorn running on http://0.0.0.0:8020
   ```

如果提示端口被占用，先在旧服务窗口按 `Ctrl+C` 停止旧进程，再重新运行；同一时间只能启动一个 8020 服务。

## 6. 验证真实模型模式

在浏览器访问：

```text
http://127.0.0.1:8020/health
```

真实模型应返回：

```json
{"status":"ok","mode":"aliyun-bailian"}
```

如果返回 `demo`，说明 `DEMO_MODE` 仍为 `true` 或 IDEA 没有读取目标项目的 `.env`。

如果返回 `configuration-required`，检查 `DASHSCOPE_API_KEY` 和 `DASHSCOPE_WORKSPACE_ID` 是否同时填写。

## 7. 在网页中测试

1. 打开 `http://127.0.0.1:8020/`。
2. 点击 **体验机器人**。
3. 看到“阿里云语音服务已就绪”后：
   - 文字：输入问题，点击 **发送**；
   - 语音：点击 **开始对话**，允许麦克风权限，说完后停顿。
4. 语音链路应依次显示 **ASR → LLM → TTS**，页面展示转写和回复，并播放语音。

## 8. 常见问题

- **一直显示演示环境**：检查 Run Configuration 的 Working directory 是否为 `ecommerce-voice-agent`，并确认 `.env` 位于该目录。
- **端口 8020 被占用**：停止旧的 Python/uvicorn 进程后再运行。
- **无法访问麦克风**：使用 `http://127.0.0.1:8020/`，不要直接双击 `static/index.html`；在浏览器权限提示中允许麦克风。
- **提示词没有生效**：确认 `prompts/ecommerce_customer_system.txt` 存在，修改后重启服务或重新建立 WebSocket 连接。
- **百炼调用失败**：确认 API Key、Workspace ID、模型和地域一致，并检查百炼模型调用权限。

## 9. 停止服务

回到 IDEA Run 窗口，点击红色方形 **Stop**，或在运行窗口按 `Ctrl+C`。
