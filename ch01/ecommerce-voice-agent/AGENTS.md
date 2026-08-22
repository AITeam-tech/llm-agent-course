# AGENTS.md

## 项目说明

这是独立的电商智能客服语音机器人项目，复用 Chapter 1 的管理台交互和 ASR → LLM → TTS WebSocket 协议。机器人列表中包含“电商智能客服语音机器人”，其提示词聚焦商品、订单、物流、退款、售后和优惠咨询。

## 本地运行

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

默认端口为 `8010`，打开 `http://127.0.0.1:8010/`。也可以直接打开 `static/index.html`；文件页面会连接 `ws://127.0.0.1:8010/ws`。真实百炼配置只放在本机 `.env`，不可提交或输出。

## 验证

- `DEMO_MODE=true python test_api.py` 用于本地协议冒烟测试。
- 浏览器体验面板必须保持 16 kHz、单声道、16-bit PCM 上传和 24 kHz PCM 播放。
- 文字输入只走 LLM 并显示文本；语音输入必须经过 ASR、LLM、TTS，并显示用户转写、机器人回复和三个阶段状态。
- 连续对话通过停顿检测提交 `commit`；空 ASR 轮次应自动恢复聆听，不中断对话。
- VAD 初始化不能把启动后的最大音量当作噪声基线，否则用户立即开口时会漏掉首轮语音；应保留低音量语音和短句的能量兜底，并对采样率转换做平滑降采样。
- 百炼 ASR 在收到非空 PCM 后若首轮只返回空结果，应使用同一段 PCM 做一次短间隔重试，再向页面报告空识别。
- 连续轮次复用麦克风时必须检查 `MediaStreamTrack.readyState` 和 `MediaStream.active`；音频回调停止时要自动重建采集链路，不能仅依据对象引用是否存在。
- 不得提交 API Key、录音、转写文本、`.env` 或运行日志。
