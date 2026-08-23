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

首次验证本地闭环可将 `.env` 中的 `DEMO_MODE` 设为 `true`；演示模式使用浏览器 ASR 和语音播报，不会播放滴滴模拟音。真实百炼模式填写 `DASHSCOPE_API_KEY` 和 `DASHSCOPE_WORKSPACE_ID`，真实配置只保存在本机 `.env`。

## 测试

```bash
DEMO_MODE=true python test_api.py
```

## 目录位置

本项目与 `ch01` 同级，是整个课程交付和启动时应优先使用的版本；`ch01/ecommerce-voice-agent` 保留为章节演进版本。
