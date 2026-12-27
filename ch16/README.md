# 第 16 讲 · 知识检索

[课程正文](第16讲正文.md) · [课程大纲](课程大纲.md)

在本目录运行，使用 Python 3.9+ 和标准库。

```sh
python3 -m lesson16.retrieval_demo --case filter
python3 -m lesson16.retrieval_demo
python3 -m unittest discover -s lesson16 -v
```

`filter` 显示排在第一的现货片段怎样被排除。用 `published`、`balance` 和 `unknown` 对照公示日期、尾款起算和公示情况未知。每次回放从固定的虚构订单与本地规则文件开始。关键词排序、融合与条件筛选在程序中执行，语义候选是固定教学输入，话术由代码按证据生成。

本目录可单独拷贝运行。规则和订单均为教学数据。仓库根目录的 Python 忽略规则已覆盖缓存和虚拟环境，实验无需配置外部服务。
