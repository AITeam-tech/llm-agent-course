
# Dify Chatflow 截图索引

本索引记录第四节新增的 Chatflow 截图及其教学用途。截图按“创建应用、选择节点、配置回答、运行验证”的顺序排列，文件名直接说明画面内容。

## 4.1 创建应用与选择节点

创建空白应用时选择 Chatflow。它适合带有对话历史的多轮交互；本节不使用一次性任务为主的 Workflow。

![创建空白 Chatflow 应用](18-chatflow-create-blank-app.png)

进入编辑器后，从节点面板添加本节真正用到的 LLM 和 Knowledge Retrieval。LLM 节点负责查询改写和基于证据生成回答，Knowledge Retrieval 负责查询知识库并返回候选证据；其他节点不在这里展开。

![添加 LLM 和 Knowledge Retrieval 节点](19-chatflow-add-core-nodes.png)

## 4.2.3 LLM 基于证据回答

回答节点的配置面板展示三类输入：上下文接收 Knowledge Retrieval 的结果，System 规定只能依据证据回答，User 传入用户当前问题和文件变量。

![LLM 基于证据回答节点配置](20-chatflow-answer-node-config.png)

## 4.3 运行结果与引用

回答与引用细节图展示两轮对话的最终文本和来源，用于检查答案是否保留规则中的条件和时限。引用列表中出现邻近业务文档时，只能说明候选和展示链路可见，不能据此证明元数据过滤或引用精度已经通过验收。

![回答与引用详情](22-chatflow-answer-result-citations.png)
