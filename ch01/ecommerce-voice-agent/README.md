# 电商智能客服语音机器人

这是一个独立可运行的阿里云百炼语音客服 Demo，沿用原型页面的“工作台 / 机器人 / 体验抽屉”交互，并在“机器人”中增加“电商智能客服语音机器人”。

## 能力

- 语音输入：浏览器 PCM → Fun-ASR → Qwen LLM → Qwen-TTS，页面显示 ASR 转写和客服回复并播放语音。
- 文字输入：浏览器 → Qwen LLM，页面显示客服文本，不触发 TTS。
- 电商场景：商品咨询、订单状态、物流、退款、售后和优惠活动。
- 连续对话：点击“开始对话”后持续监听，停顿自动提交；回答播放完成后自动进入下一轮。

## 启动

在仓库根目录创建并安装共享环境：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

再进入本项目启动：

```bash
cd ch01/ecommerce-voice-agent
cp .env.example .env
python server.py
```

浏览器访问 <http://127.0.0.1:8010/>。如果直接双击 `static/index.html`，它会连接 `ws://127.0.0.1:8010/ws`；使用麦克风时建议通过 HTTP 地址访问并允许麦克风权限。

首次可将 `.env` 的 `DEMO_MODE` 设为 `true` 验证本地协议；真实服务填写 `DASHSCOPE_API_KEY` 和 `DASHSCOPE_WORKSPACE_ID`。

## 测试

```bash
DEMO_MODE=true python test_api.py
```
