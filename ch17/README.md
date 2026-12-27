# 第 17 讲 · 权限校验

[课程正文](第17讲正文.md) · [课程大纲](课程大纲.md)

在本目录运行，使用 Python 3.9+ 和标准库。

```sh
python3 -m lesson17.authorization_demo --case query
python3 -m lesson17.authorization_demo --case submit
python3 -m lesson17.authorization_demo
python3 -m unittest discover -s lesson17 -v
```

`query` 比较本人、他人、不存在和未核验的查询结果。`submit` 回放确认订单、确认操作和重复送达。还可以用 `changed`、`expired` 和 `concurrent` 检查服务端复核、确认有效期和申请条数。

本目录可单独拷贝运行。会话、订单、金额和时钟是教学数据，申请表随进程初始化。退款回执仅表示提交待审核申请。仓库根目录的 Python 忽略规则已覆盖缓存和虚拟环境，实验无需配置外部服务。
