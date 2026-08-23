# AGENTS.md

## 项目说明

这是课程仓库根目录下的最终版电商智能客服语音机器人，严格拆分 ASR → LLM → TTS，复用管理台和体验抽屉交互。它与 `ch01` 同级，项目依赖、配置和运行数据均限定在本目录。

## 本地运行

在本目录执行：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r ../requirements.txt
cp .env.example .env
python server.py
```

默认端口为 `8020`，打开 `http://127.0.0.1:8020/`。真实百炼配置只放在本目录 `.env`，不可提交或输出；没有 `.env` 时从 `.env.example` 创建并填写。

## 验证

- `DEMO_MODE=true python test_api.py` 用于本地协议冒烟测试。
- 浏览器上传必须为 16 kHz、单声道、16-bit PCM，TTS 播放为 24 kHz PCM。
- 文字输入只走 LLM 并显示文本；语音输入必须显示 ASR 转写、LLM 回复并播放 TTS。
- 连续轮次必须检查麦克风音轨存活状态；音频回调停止时自动重建采集链路。
- 演示模式不得把模拟 PCM 音调当作语音输出；浏览器端使用 `speechSynthesis` 播报演示文本，真实百炼模式才播放 Qwen-TTS PCM。
- 演示模式优先使用浏览器 `SpeechRecognition` 生成本轮转写并以语音模式继续处理；浏览器不支持时才回退到 MockASR。
- 真实百炼模式必须同时配置 `DASHSCOPE_API_KEY` 与 `DASHSCOPE_WORKSPACE_ID`；只配置其中一个时，服务应返回明确的配置错误，不得静默回退到 NLS。
- 多行客服提示词放在项目内 `prompts/` 的 UTF-8 文本文件中，通过 `SYSTEM_PROMPT_FILE` 加载；不得把 API Key、订单或客户数据写入提示词文件。
- 不得提交 API Key、录音、转写文本、`.env`、运行日志或缓存。
