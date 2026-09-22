# AGENTS.md

## 项目说明

这是 CH02 独立的电商智能客服项目，在现有管理台和 ASR → LLM → TTS WebSocket 协议上增加业务提示对比、多轮对话和固定用例回归。业务提示围绕催发货、物流咨询、退款和投诉四类任务；没有接入真实订单查询或业务执行接口。

## 环境与启动

- 使用 Python 3.9+；依赖在本项目 `requirements.txt`，虚拟环境在本项目 `.venv/`。所有安装、启动和测试命令在本项目根目录执行，不使用仓库根目录共享环境，不安装兄弟项目或 `chliu`。
- 安装：`python3 -m venv .venv`，激活后执行 `python -m pip install -r requirements.txt`。
- 真实模型配置由本项目 `.env.example` 复制为 `.env` 后填写。程序只加载本项目 `.env`，进程环境变量优先；禁止回退读取仓库根目录或兄弟项目的 `.env`。
- `LLM_API_KEY`、`LLM_MODEL`、`LLM_BASE_URL` 优先，兼容 `DASHSCOPE_API_KEY`、`QWEN_MODEL`、`QWEN_BASE_URL`。未显式配置地址时才根据 `DASHSCOPE_WORKSPACE_ID` 选择工作空间地址，否则使用通用 DashScope 地址。温度与超时由 `LLM_TEMPERATURE`、`LLM_TIMEOUT` 配置。
- `python app.py preview` 为离线消息预览；`python app.py compare --text "..."`、`python app.py chat` 和 `python regression.py` 调用真实模型。
- `python server.py` 启动原语音服务，默认端口 `8010`，浏览器访问 `http://127.0.0.1:8010/`。`DEMO_MODE=true` 仅为语音服务与协议测试提供模拟 ASR、LLM、TTS，不改变文本实验和回归的真实模型调用语义。

## 提示与回归

- `prompts.py` 是所有模型入口共享的业务提示来源。保留 `minimal`、`business` 两版；业务版由任务、追问和边界三部分拼接。语音服务默认 `PROMPT_VERSION=business`，文本入口用 `--prompt` 选择，默认同样为 `business`。
- 不得让旧环境变量 `SYSTEM_PROMPT` 绕过或悄悄覆盖业务边界；修改业务规则应编辑共享提示并重新执行固定用例。
- 模型回复必须区分对话中已有的信息与尚未查询的事实。没有对应工具时，不得声称已查到订单、发起退款、授予优惠或完成转人工。
- 提示对比必须保持输入、模型及采样参数一致。固定用例使用教学合成数据，独立运行两版提示；回归应逐条保存提示全文、原始对话、配置、回复或错误及人工复核依据，接口失败不能丢失已完成结果或跳过后续用例。
- 不使用关键词匹配或预设模型回复宣称业务规则通过。离线测试验证实现流程，真实模型实验采集行为证据，业务合规与效果由人工逐条复核；运行成功与业务通过是不同结果。

## 验证与语音协议

- `DEMO_MODE=true python test_api.py` 用于本地协议冒烟测试；`python -m unittest discover -s tests -v` 用于离线自动检查。
- 浏览器体验面板保持 16 kHz、单声道、16-bit PCM 上传和 24 kHz PCM 播放。
- 文字输入只走 LLM 并显示文本；语音输入必须经过 ASR、LLM、TTS，并显示用户转写、机器人回复和三个阶段状态。
- 连续对话通过停顿检测提交 `commit`；空 ASR 轮次应自动恢复聆听，不中断对话。
- VAD 初始化不能把启动后的最大音量当作噪声基线，否则用户立即开口时会漏掉首轮语音；应保留低音量语音和短句的能量兜底，并对采样率转换做平滑降采样。
- 百炼 ASR 在收到非空 PCM 后若首轮只返回空结果，应使用同一段 PCM 做一次短间隔重试，再向页面报告空识别。
- 连续轮次复用麦克风时必须检查 `MediaStreamTrack.readyState` 和 `MediaStream.active`；音频回调停止时要自动重建采集链路，不能仅依据对象引用是否存在。

## 数据边界

- 不得提交 API Key、Token、用户信息、真实订单、录音、转写、运行数据库、`.env` 或运行日志。
- `reports/` 是本地模型回归输出目录，必须保持忽略。自定义输出目录也不得加入提交；可提交的固定用例只能包含教学合成数据。
- 不输出本机配置的真实值，不将密钥写入模型实验报告。提交前按仓库规则运行密钥扫描。
