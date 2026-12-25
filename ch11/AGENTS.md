# 第 11 讲 · 催发货工作流

- 在本目录执行命令。安装 Python 3.9 或更高版本即可，全部脚本只使用标准库，无需安装依赖、配置环境变量或启动外部服务。
- 运行 `python3 lesson11/workflow_demo.py` 查看场景结果。运行 `python3 lesson11/build_replay.py` 生成本地回放页。
- 用 `python3 -m unittest discover -s lesson11 -p 'test_workflow_demo.py' -v` 运行测试。修改场景时同时核对状态、提交调用次数、申请条数和回执，避免仅按话术判断结果。
- 回放页面从 `workflow_demo.replay` 读取事件。所有状态转换都在 Python 中完成，页面仅展示快照。修改流程后重新生成页面并核对回放。
- 只使用虚构订单和内存中的模拟服务。每个场景独立初始化，操作编号只在本次模拟中有效。禁止接入真实订单、电话录音、客户数据或凭据。
