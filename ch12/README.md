# 第 12 讲 · 面对开放问题时决定下一步怎么做

这一讲在第 11 讲催发货工作流之上增加 Agent 决策循环。程序每次把用户目标、当前证据和可用动作交给选择器，应用检查提议后再执行。查到新结果就继续选择，缺少用户安排时追问，进入催发货流程后仍由工作流负责确认和写入。

## 运行回放

无需联网、安装第三方依赖或配置密钥。所有命令在 `ch12` 目录执行。

```bash
cd ch12
python3 lesson12/agent_demo.py --case shipped
python3 lesson12/agent_demo.py
```

`shipped` 展示用户要求催发货后，工作流重查发现订单已经发货，流程退出并把结果交回 Agent，随后继续查物流和追问使用时间。完整回放包含 15 个场景，覆盖以下边界。

| 场景 | 观察重点 |
| --- | --- |
| `noon`、`inside`、`evening` | 同一预计送达时段遇到不同截止时间时，建议如何变化 |
| `change`、`known` | 用户改口或开头已给出时间时，哪些查询和追问可以复用或跳过 |
| `ambiguous`、`no_link`、`no_eta` | 订单不明确、订单与运单没有可信对应关系、没有预计时段时，程序停在哪里 |
| `decline`、`remind`、`cancel` | 拒绝催发货、确认提交和确认取消的工作流分支 |
| `shipped`、`timeout` | 重查发现已发货、最新查单超时时，能否沿着原目标继续决策 |
| `repeat`、`bypass` | 重复查单和直接提交提议如何在执行前被拦截 |

## 运行测试和生成离线页

```bash
python3 -m unittest discover -s lesson12 -p 'test*.py' -v
python3 lesson12/build_agent_preview.py
```

生成的 `lesson12/12-agent.html` 是离线阅读页，包含逐步回放控件和两幅 SVG 图示。它由同一份 Python 回放快照生成，修改脚本后需要重新运行构建命令。

## 可选的模型选择器

先离线查看模型会收到的第一步输入，不发出网络请求。

```bash
python3 lesson12/model_choice.py --case noon --show-prompt
```

如需请求兼容的对话模型服务，在运行环境设置 `LESSON12_CHAT_URL`、`LESSON12_MODEL`，远程服务还需要 `LESSON12_API_KEY`。模型每次只返回一个动作名，订单编号、运单编号、工具执行、确认和最终话术仍由应用和模拟服务控制。不要把密钥写进仓库。

## 实验边界

本讲只处理同一个周五、同一已核对订单和一个包裹。订单、物流和申请表都是内存中的虚构数据，不覆盖真实权限、跨日与时区、并发、音频播放或跨进程去重。
