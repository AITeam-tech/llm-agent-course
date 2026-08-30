# 阿里云智能语音机器人 MVP

这个项目提供一套智能语音机器人管理台原型，并在“机器人”页面内置“智能客服语音机器人”体验面板，支持点击开始/结束的连续对话。默认优先读取同仓库 `voice-agent-demo/.env` 中的百炼配置，使用真实 Fun-ASR、Qwen Chat 和 Qwen-TTS；只有显式设置 `DEMO_MODE=true` 时才使用模拟识别和提示音：

```text
浏览器 PCM 音频 -> 阿里云 NLS ASR -> 百炼通义千问 -> 阿里云 NLS TTS -> 浏览器播放
```

## 本地运行

在仓库根目录创建并安装共享环境：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

然后进入本项目并创建本地配置：

```bash
cd ch01/realtime-voice-agent
cp .env.example .env
```

首次验证页面和协议时，把 `.env` 中的 `DEMO_MODE` 设为 `true`，然后启动：

```bash
python server.py
```

打开 <http://127.0.0.1:8000>，进入“机器人”页面后点击“智能客服语音机器人 → 立即体验”，连接服务并授权麦克风。点击“开始对话”后，浏览器会持续采集音频，在检测到停顿时自动提交一句话；回答结束后会继续监听，点击“结束对话”退出。面板会分别展示 ASR、LLM、TTS 三个阶段，并始终显示用户转写和助手文本。语音输入会播放 TTS；文字输入只返回文本，不播放 TTS。连接后可在抽屉顶部切换思悦、思诚、思佳三种音色，设置会从下一轮回复开始生效。

如果直接双击 `static/index.html` 打开文件页面，文字输入可以通过 `ws://127.0.0.1:8000/ws` 连接本地服务；要使用浏览器麦克风，请优先通过上面的 HTTP 地址访问，以满足浏览器的安全上下文要求。

管理台中的运营数据为界面演示数据，不会写入后端，也不会发起真实外呼。

## 上下文组织与裁剪

每轮调用 Qwen 前，服务会使用根目录的 `chliu` 包组织系统规则、任务状态、结构化会话摘要、关键历史、有效工具结果和当前转写。该模块不会从转写中猜测订单、身份或工具结果；订单候选必须经过真实业务工具校验后才可成为已确认订单。清空对话会同时清空该连接的上下文状态。

每轮调用固定使用 `chliu` 去重并裁剪历史。服务日志会输出原始与处理后消息的数量、字符量、排除数量、工具数量以及供应商聚合 usage，用于比较上下文规模；为保护用户数据，日志不包含转写或消息正文。

要分析你的真实会话，请先在仓库外保存脱敏记录，再使用 `chliu` 的 `lesson07` / `lesson08` 命令生成上下文或报告。不要将客户数据、录音、完整转写或工具返回提交到仓库。

## 接入真实阿里云服务

将 `DEMO_MODE` 保持为 `false`（或删除该变量），填写百炼配置：

- `DASHSCOPE_API_KEY`
- `DASHSCOPE_WORKSPACE_ID`
- 可选的 `ASR_MODEL`、`LLM_MODEL`、`TTS_MODEL`、`TTS_VOICE`

如果使用本项目自己的 `.env`，也可以填写旧版 NLS 配置：

- NLS 控制台创建的 `NLS_APP_KEY`
- RAM 用户的 `ALIYUN_ACCESS_KEY_ID` 和 `ALIYUN_ACCESS_KEY_SECRET`
- 百炼控制台的 `DASHSCOPE_API_KEY`

RAM 用户只授予语音识别、语音合成和百炼调用所需的最小权限。AccessKey 和 API Key 只放在后端 `.env`，不要写入前端。

浏览器上传 16 kHz、单声道、16-bit PCM；NLS TTS 默认返回 24 kHz、单声道 PCM。前端使用简单能量阈值检测停顿，不依赖额外 VAD 服务；生产环境可替换为更精确的端点检测组件。

## 冒烟测试

```bash
python test_api.py
```

测试只使用本地演示服务，不会调用外部 API。
