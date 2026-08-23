# 电商智能客服语音机器人（课程最终版）

这是课程仓库根目录下的最终可运行版本，独立于章节目录，提供浏览器语音和文字双通道客服体验。

## 能力

- 语音输入：浏览器 16 kHz 单声道 PCM → 阿里云百炼 Fun-ASR → Qwen LLM → Qwen-TTS。
- 文字输入：浏览器 → Qwen LLM，页面展示文字回复，不触发 TTS。
- 页面展示：用户 ASR 转写、客服回复和 ASR / LLM / TTS 三段状态。
- 连续对话：停顿自动提交，回复播放完成后自动进入下一轮；麦克风音轨失效会自动重建。
- 电商场景：商品、订单、物流、退款、售后和优惠咨询。

## 启动

在本目录执行：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r ../requirements.txt
cp .env.example .env
python server.py
```

浏览器访问 <http://127.0.0.1:8020/>。使用麦克风时请通过 HTTP 地址访问并允许麦克风权限。直接打开 `static/index.html` 时，页面会连接 `ws://127.0.0.1:8020/ws`。

首次验证本地闭环可将 `.env` 中的 `DEMO_MODE` 设为 `true`；演示模式使用浏览器 ASR 和语音播报，不会调用云端模型。真实百炼模式必须同时填写 `DASHSCOPE_API_KEY` 和 `DASHSCOPE_WORKSPACE_ID`，真实配置只保存在本机 `.env`。

```powershell
Copy-Item .env.example .env
# 编辑 .env：DEMO_MODE=false，并填写 DASHSCOPE_API_KEY、DASHSCOPE_WORKSPACE_ID
$env:SERVER_PORT = "8020"
$env:DEMO_MODE = "false"
python server.py
```

启动后先访问 <http://127.0.0.1:8020/health>。返回 `aliyun-bailian` 才表示 ASR、Qwen Chat 和 Qwen-TTS 已切换到百炼真实服务；返回 `demo` 表示仍在本地演示模式。若只填写其中一个百炼变量，服务会直接返回缺失变量提示，不会静默回退成无法工作的 NLS 配置。

客服行为提示词默认放在 `prompts/ecommerce_customer_system.txt`，支持多行中文和版本管理。`.env` 中通过 `SYSTEM_PROMPT_FILE` 指向自定义提示词文件；相对路径以项目目录为基准。只有提示词文件不存在时，服务才回退到 `.env` 的单行 `SYSTEM_PROMPT`。

## 测试

```bash
DEMO_MODE=true python test_api.py
```

## 目录位置

本项目与 `ch01` 同级，是整个课程交付和启动时应优先使用的版本；`ch01/ecommerce-voice-agent` 保留为章节演进版本。
