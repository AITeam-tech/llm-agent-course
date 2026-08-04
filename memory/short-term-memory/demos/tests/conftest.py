import os


# 测试只验证配置和会话流程，不向外部模型发起请求。
os.environ.setdefault("DASHSCOPE_API_KEY", "test-only-placeholder")
