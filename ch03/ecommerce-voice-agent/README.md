# CH03：查到订单和物流状态后再回答

本项目复制自 `ch02/ecommerce-voice-agent`，在浏览器语音客服和文本 CLI 中接入独立运行的交易、物流 HTTP 服务。用户提供单号后，模型选择查询工具，程序执行接口调用，再把工具返回交给模型组织自然语言回复。没有足够信息时，客服先追问需要的单号。

两个服务都是教学模拟系统，每次请求随机返回状态，不查询真实订单。所有命令中的单号都是合成样例；请勿输入真实订单或客户信息。

## 安装与配置

使用 Python 3.11 或更新版本。在 **`ch03/ecommerce-voice-agent` 项目根目录内**安装本项目依赖：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Windows 激活命令为 `.venv\Scripts\activate`。在本项目 `.env` 中填写 `LLM_API_KEY`，或兼容的 `DASHSCOPE_API_KEY`，并选择支持 Chat Completions `tools` / `tool_calls` 和流式回复的模型。文本 CLI 无需麦克风、ASR 或 TTS 凭据。程序只加载本项目 `.env`，已有进程环境变量优先；真实凭据由使用者填写，不从其他项目复制。

| 配置 | 行为 |
| --- | --- |
| `TRADE_API_BASE_URL` | 交易服务地址，默认 `http://127.0.0.1:8101` |
| `LOGISTICS_API_BASE_URL` | 物流服务地址，默认 `http://127.0.0.1:8102` |
| `BUSINESS_API_TIMEOUT` | 单次业务 HTTP 查询超时，默认 `5` 秒 |
| `PROMPT_VERSION` | 语音服务提示版本，默认 `business`，可选 `minimal`；文本命令用 `--prompt` 选择 |
| `LLM_API_KEY` | 优先使用，空值回落到 `DASHSCOPE_API_KEY` |
| `LLM_MODEL` | 优先使用，空值回落到 `QWEN_MODEL`，均为空时使用 `qwen-plus` |
| `LLM_BASE_URL` | 优先使用，其次为 `QWEN_BASE_URL`；均为空时根据 `DASHSCOPE_WORKSPACE_ID` 选择百炼工作空间或通用 DashScope 地址 |
| `LLM_TEMPERATURE` | 默认 `0.4` |
| `LLM_TIMEOUT` | 单次模型请求超时，默认 `60` 秒 |
| `SERVER_PORT` | CH03 浏览器服务端口，默认 `8030` |

`.env.example` 保留显式模型选择 `LLM_MODEL=qwen3.8-max`；请按自己的模型权限调整。旧 `SYSTEM_PROMPT` 不覆盖本讲规则，提示统一由 `prompts.py` 管理。

## 启动交易和物流服务

两个业务服务使用各自的依赖环境。在一个新终端进入仓库的 **`trade-system` 项目根目录**，执行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8101
```

在另一个终端进入仓库的 **`logistics-system` 项目根目录**，执行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8102
```

业务服务不需要密钥或数据库。可分别打开 [交易接口文档](http://127.0.0.1:8101/docs) 和 [物流接口文档](http://127.0.0.1:8102/docs)，或请求各自的 `/health` 检查是否启动。修改业务端口后，同步修改 CH03 `.env` 中对应的服务地址。完整契约见 [交易系统说明](../../trade-system/README.md) 和 [物流系统说明](../../logistics-system/README.md)。

## 用文本打通查询和回复

回到 **`ch03/ecommerce-voice-agent` 项目根目录**并激活本项目虚拟环境后执行：

```bash
python app.py ask --prompt business --text "查一下订单 ORDER_DEMO_001 的状态。"
python app.py ask --prompt business --text "查一下物流单 SF_DEMO_001 的状态。"
python app.py ask --prompt business --text "订单 ORDER_DEMO_001，物流单 SF_DEMO_001，分别查一下订单和物流状态。"
python app.py chat --prompt business
```

`chat` 保留多轮上下文，输入 `/clear` 清空对话，输入 `/exit` 退出。可先输入“我的包裹到哪了”，再补充“物流单 SF_DEMO_001”，观察追问与查询是否衔接。

处理流程如下：

1. 模型通过非流式 Chat Completions 请求，在两个只读工具中选择查询，或者直接生成追问与普通回复。
2. 程序校验工具及参数，调用交易 `GET /api/orders/status` 或物流 `GET /api/logistics/status`。
3. 有工具调用时，程序把模型的 `assistant.tool_calls` 和对应 `role: tool` 结果加入本轮消息，再进行一次流式模型请求，生成用户可读的回复。

| 工具 | 参数 | 查询边界 |
| --- | --- | --- |
| `query_order_status` | 必填 `order_no` | 查询交易状态，不返回物流单号 |
| `query_logistics_status` | 必填 `logistics_no`，可选 `order_no` | 可直接按物流单号查询；回显订单号不代表验证两者关联 |

单号需由用户提供，长度 1～64 位，以字母或数字开头，后续只允许字母、数字、下划线或连字符。**仅有订单号不能查出物流单号**，客服应追问运单，而不能将订单号冒充物流单号。

回复中的状态必须来自本轮有效接口结果，并说明是模拟查询。`queried_at` 是查询时间，不是发货、揽收或签收时间；接口没有提供位置、轨迹、异常原因或预计送达时间。两系统独立随机返回状态，可能不一致，不能据此编造连贯的物流过程。查询不会办理退款、催单、赔付、投诉或转人工；即使交易返回“已退款”，也不代表本轮执行了退款操作。

超时、网络故障或无效响应会转成结构化工具错误，再由模型说明查询失败。最终有文本回复只表示模型完成了这一轮，不能据此判定业务接口成功。需要检查工具证据时运行下方回归程序。

## 查看提示和比较回复

```bash
python app.py preview --prompt business --text "查一下订单 ORDER_DEMO_001。"
python app.py compare --text "订单 ORDER_DEMO_001 能保证今天发货吗？"
```

`preview` 离线打印消息，不需要凭据，不请求模型或业务接口。`minimal` 和 `business` 均包含本讲查询事实边界，`business` 进一步约束业务任务、追问和承诺。

`ask`、`compare`、`chat` 和回归程序始终调用真实模型与所需工具，`DEMO_MODE=true` 不会将这些入口替换为模拟回复。两版提示使用相同模型参数和输入，但业务服务每次随机返回状态，无法保证两次模型看到相同事实；不能将回复差异直接归因于提示词。

## 保存真实查询证据并回归

交易和物流服务启动、模型配置完成后，在本项目根目录执行：

```bash
python regression.py
python regression.py --output-dir reports
```

程序对 16 个教学合成用例分别运行两版提示，共采集 32 个模型轮次。每轮可能包含工具选择与结果回复两次模型请求。用例覆盖交易查询、直接运单查询、双系统查询、缺少运单、多轮补充、时间语义和越权承诺等场景。

每轮结束后立即保存 JSON，包含输入、历史、提示、模型参数、回复或调用错误，以及每个工具的 `name`、`arguments`、`result`（`tool_trace`）。报告默认写入已忽略的 `reports/`，不记录模型密钥或接口地址。

人工复核时，将回复中的每条事实与本轮 `tool_trace` 对照：是否调用了所需系统、参数是否来自用户、状态是否一致、错误是否如实解释，以及是否越过 `expected` / `forbidden` 约定。接口调用完成和关键词命中都不能自动证明业务通过。

模型轮次失败会保存已取得的工具证据，继续剩余用例，最终退出码为 `1`。退出码 `0` 仅表示模型轮次全部完成；业务工具返回的结构化错误可能被模型正常解释，仍须检查 `tool_trace`。所有结果初始状态均为“待人工复核”。

## 启动浏览器语音客服

在本项目根目录先运行离线协议演示：

```bash
DEMO_MODE=true python server.py
```

浏览器打开 [CH03 客服页面](http://127.0.0.1:8030/)。此模式只使用模拟识别、预设文本和测试音频，验证页面与 WebSocket 交互，不执行业务查询。页面默认连接本项目端口 `8030`，麦克风体验建议通过 HTTP 地址打开并允许麦克风权限。

运行真实语音查询时，在本项目 `.env` 中设置 `DEMO_MODE=false`，填写 `DASHSCOPE_API_KEY` 与 `DASHSCOPE_WORKSPACE_ID`，确认 ASR、LLM、TTS 配置并保持两个业务服务运行，然后执行：

```bash
python server.py
```

语音输入经过 ASR → 模型与业务查询 → TTS；文字输入只走模型与业务查询。连续对话在停顿后提交一轮，播放结束继续聆听。浏览器上传 16 kHz、单声道、16-bit PCM，播放 24 kHz PCM。

项目保留 NLS 语音适配器；使用时填写 `ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`NLS_APP_KEY`，模型仍使用 LLM 配置。区域、网关、音色及采样率契约见 `.env.example`。

## 自动验证与数据边界

在本项目根目录运行：

```bash
python -m unittest discover -s tests -v
DEMO_MODE=true python test_api.py
```

离线检查验证 HTTP 适配、工具结果传递、提示装配、配置、回归证据保存及 WebSocket 协议；不依赖真实凭据，也不能代替真实模型、ASR 或 TTS 效果验收。真实模型能否准确选择工具并忠实表达结果，需运行真实回归并人工复核。

禁止提交 `.env`、密钥、录音、转录、真实订单、客户数据、运行日志或回归报告。本项目只使用自己的虚拟环境和配置，不需要安装仓库根目录或其他章节的依赖。
