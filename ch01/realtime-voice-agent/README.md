# 阿里云智能语音机器人 MVP

这个项目用一个按住说话的浏览器页面跑通最小闭环：

```text
浏览器 PCM 音频 -> 阿里云 NLS ASR -> 百炼通义千问 -> 阿里云 NLS TTS -> 浏览器播放
```

## 本地运行

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

首次验证页面和协议时，把 `.env` 中的 `DEMO_MODE` 设为 `true`，然后启动：

```bash
python server.py
```

打开 <http://127.0.0.1:8000>，点击连接并授权麦克风。演示模式会返回模拟识别文本、模拟 Qwen 流式文本和可听见的测试音。

## 接入真实阿里云服务

将 `DEMO_MODE` 改为 `false`，填写：

- NLS 控制台创建的 `NLS_APP_KEY`
- RAM 用户的 `ALIYUN_ACCESS_KEY_ID` 和 `ALIYUN_ACCESS_KEY_SECRET`
- 百炼控制台的 `DASHSCOPE_API_KEY`

RAM 用户只授予语音识别、语音合成和百炼调用所需的最小权限。AccessKey 和 API Key 只放在后端 `.env`，不要写入前端。

浏览器上传 16 kHz、单声道、16-bit PCM；NLS TTS 默认返回 24 kHz、单声道 PCM。当前 MVP 在用户松开按钮后才提交 ASR，下一步再改成实时中间识别和句子级 TTS。

## 冒烟测试

```bash
python test_api.py
```

测试只使用本地演示服务，不会调用外部 API。
