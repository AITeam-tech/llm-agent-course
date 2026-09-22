# CH02：让电商客服按业务边界回答

本项目在已有电商语音客服上补充业务提示词实验：先查看发送给模型的消息，再用相同输入比较两版提示，最后通过多轮对话和固定用例检查追问方式与业务边界。浏览器中的 ASR → LLM → TTS 语音链路继续可用。

本讲没有接入订单、物流、退款或优惠查询接口。客服只能依据对话中已知的信息解释和追问，不能声称查到订单、承诺到账时间、授予优惠或完成转人工。

## 安装与配置

使用 Python 3.9 或更新版本。在 **`ch02/ecommerce-voice-agent` 项目目录内**执行以下命令；依赖和虚拟环境都属于本项目：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Windows 激活命令为 `.venv\Scripts\activate`。文本实验不需要麦克风、ASR 或 TTS 配置。

需要调用真实模型时，先创建本机配置：

```bash
cp .env.example .env
```

在 `.env` 中填写 `LLM_API_KEY`，或使用兼容的 `DASHSCOPE_API_KEY`，并确认模型名称和接口地址适用于自己的服务。程序只加载本项目的 `.env`，已有进程环境变量优先；不会读取仓库根目录或其他项目的配置。

| 配置 | 行为 |
| --- | --- |
| `PROMPT_VERSION` | 语音服务的提示版本，默认 `business`，可选 `minimal`；文本命令行用 `--prompt` 选择，默认 `business` |
| `LLM_API_KEY` | 优先使用，空值回落到 `DASHSCOPE_API_KEY` |
| `LLM_MODEL` | 优先使用，空值回落到 `QWEN_MODEL`，均为空时使用 `qwen-plus` |
| `LLM_BASE_URL` | 优先使用，其次为 `QWEN_BASE_URL`；均为空时，有 `DASHSCOPE_WORKSPACE_ID` 则使用对应百炼工作空间地址，否则使用通用 DashScope 地址 |
| `LLM_TEMPERATURE` | 默认 `0.4`；对比与回归中的两版提示使用相同参数 |
| `LLM_TIMEOUT` | 单次模型请求超时，默认 `60` 秒 |

`.env.example` 保留原语音项目显式选择的 `LLM_MODEL=qwen3.8-max`；它与未配置时的客户端默认值不同，可按自己的模型权限修改。旧的 `SYSTEM_PROMPT` 不再覆盖业务提示；修改业务规则请编辑 `prompts.py`。

## 第一步：离线查看消息

```bash
python app.py preview --prompt business --text "我想退款，什么时候能到账？"
python app.py preview --prompt minimal --text "我想退款，什么时候能到账？"
```

`preview` 输出完整 `messages`，无需凭据，也不会请求模型。`prompts.py` 是文本命令行和语音服务的共同提示入口：`minimal` 为简短角色提示，`business` 由 `TASK_RULES`、`FOLLOW_UP_RULES` 和 `BOUNDARY_RULES` 拼接，分别约束任务、逐轮追问和业务承诺。

## 第二步：比较真实模型回复

```bash
python app.py compare --text "我已经申请退款，今天肯定能到账吧？"
```

同一条输入分别发送给 `minimal` 和 `business`，两次调用使用相同模型、温度和接口配置。观察模型是否把信息不足说成确定事实、是否只追问当前需要的信息，以及是否越权作出退款或优惠承诺。一次回复只能提供一个观察样本。

## 第三步：验证多轮追问

```bash
python app.py chat --prompt business
```

逐轮输入诉求，观察客服如何利用已有上下文，不重复索要已经提供的信息。输入 `/clear` 清空本次对话，输入 `/exit` 退出。可用 `--prompt minimal` 在独立会话中进行比较。

`compare`、`chat` 和下方回归程序始终调用真实模型；即使设置 `DEMO_MODE=true`，也不会用预设回复代替模型。未配置模型凭据时请按上面的步骤填写本项目 `.env`，或先使用离线 `preview`。

## 第四步：运行固定用例回归

```bash
python regression.py
python regression.py --output-dir reports
```

程序对固定的 13 个教学合成用例分别运行两版提示，共执行 26 次模型请求。用例覆盖信息不足、多轮补充、业务承诺和越界诱导等场景，不包含真实客户数据。

每次请求完成后立即保存 JSON，记录模型与温度、完整系统提示、原始对话、模型回复或调用错误，以及用例的 `expected`、`forbidden` 和待人工复核状态。默认输出目录为 `reports/`，已加入忽略规则。

逐条检查业务行为后再给出结论：`expected` 是期望行为，`forbidden` 是禁止行为，不能仅凭关键词命中自动判定。接口请求成功不等于业务通过；固定温度也不保证多次回复完全一致。

单次接口错误会被记录，程序继续运行剩余请求。只要存在调用错误，最终退出码为 `1`；退出码 `0` 只表示请求均成功，不代表业务通过。修订提示后应再次运行同一批用例，并对比两次结果。

## 启动原有语音客服

先验证页面与 WebSocket 流程：

```bash
DEMO_MODE=true python server.py
```

浏览器打开 <http://127.0.0.1:8010/>。此模式使用模拟识别、预设文本和测试音频，只用于检查交互协议。默认端口由 `SERVER_PORT=8010` 配置；直接打开 `static/index.html` 时页面连接 `ws://127.0.0.1:8010/ws`，麦克风体验建议使用 HTTP 地址并允许麦克风权限。

要运行真实语音服务，在本项目 `.env` 中设置 `DEMO_MODE=false`，填写 `DASHSCOPE_API_KEY` 与 `DASHSCOPE_WORKSPACE_ID`，并确认 ASR、LLM、TTS 模型配置，然后执行：

```bash
python server.py
```

项目也保留 NLS 语音适配器：使用 NLS 时填写 `ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`NLS_APP_KEY`，模型调用仍使用上述 LLM 配置。相关区域、网关、音色和采样率契约见 `.env.example`。

语音输入经过 ASR、LLM、TTS，显示转写及客服回复并播放音频；文字输入只调用 LLM。连续对话在停顿后提交一轮，播放结束后继续聆听。浏览器上传 16 kHz、单声道、16-bit PCM，播放 24 kHz PCM。真实语音服务默认使用 `business` 提示。

## 自动验证与数据边界

在本项目目录执行：

```bash
DEMO_MODE=true python test_api.py
python -m unittest discover -s tests -v
```

这些离线检查验证协议、提示装配、配置和回归程序流程；业务提示是否被真实模型遵守，需要运行模型实验并人工复核。自动测试通过不能代替真实 ASR、TTS 或模型效果验证。

不要提交 `.env`、API Key、录音、转录、真实订单或客户信息、运行日志和回归输出。回归实验使用教学合成输入；自己的模型回复和复核结果仅保存在本机。项目不需要安装仓库根目录依赖或其他章节的包。
