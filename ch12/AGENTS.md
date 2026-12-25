# 第 12 讲 · 面对开放问题时决定下一步怎么做

- 在 `ch12` 目录执行命令。安装 Python 3.9 或更高版本即可，回放、选择器和测试只使用标准库，不需要外部服务或凭据。
- 运行 `python3 lesson12/agent_demo.py` 查看 15 组固定场景，运行 `python3 lesson12/agent_demo.py --case shipped` 查看工作流重查后回到 Agent 决策循环的场景。
- 用 `python3 -m unittest discover -s lesson12 -p 'test*.py' -v` 运行离线测试。修改决策或流程时，同时核对动作提议、应用执行、查询次数、写入次数和申请条数。
- 用 `python3 lesson12/build_agent_preview.py` 生成本地 `lesson12/12-agent.html`。该脚本需要可选的 Python-Markdown，页面只展示 Python 回放生成的快照。
- `lesson12/agent_demo.py` 复用同仓库 `ch11/lesson11/workflow_demo.py` 的虚构订单工作流。所有订单、物流、用户回答和申请数据都在内存中构造，禁止接入真实订单、物流系统、电话录音、客户数据或凭据。
- `model_choice.py` 只有在用户显式配置 `LESSON12_CHAT_URL`、`LESSON12_MODEL` 和必要的 `LESSON12_API_KEY` 后才会请求兼容的对话模型服务。默认测试和回放不访问网络，不把密钥写入仓库。
