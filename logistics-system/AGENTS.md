# 物流系统项目规则

## 项目边界

- 本目录是独立的物流状态模拟服务，入口为 `server.py`，不依赖交易系统或其他章节项目。
- 使用 Python 3.11+、FastAPI 与 Uvicorn；运行依赖维护在 `requirements.txt`，测试依赖维护在 `requirements-dev.txt`。
- 安装、启动和测试命令均在本目录执行，虚拟环境放在本目录 `.venv/`。

## 配置、启动与测试

- 当前服务不需要环境变量、`.env`、密钥或外部服务；不要为无消费者的配置增加依赖。
- 安装运行依赖：`python3 -m venv .venv`，随后执行 `.venv/bin/python -m pip install -r requirements.txt`。
- 启动：`.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8102`。此端口只属于本项目，可以通过启动参数覆盖。
- 安装测试依赖：`.venv/bin/python -m pip install -r requirements-dev.txt`。
- 执行测试：`.venv/bin/python -m pytest -q`；使用 FastAPI TestClient 验证 HTTP 契约。

## 接口与数据规则

- 查询入口为 `GET /api/logistics/status`，`logistics_no` 必填，`order_no` 可选；两个编号均匹配 `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`，禁止静默清洗或截断非法编号。
- 状态码与中文名称保持一一对应；查询时间必须携带 UTC 时区，`mock` 必须为 `true`。
- 每次有效请求独立调用随机选择函数；允许重复和状态倒退，不实现持久化或真实单据关联校验。模拟结果使用 `Cache-Control: no-store`。
- 随机行为测试应替换随机选择函数并断言调用次数与返回值，不通过多次请求碰撞概率判断随机性。
- 新增或修改状态时，同步更新枚举、中文名称、README 和 HTTP 契约测试。
- 本服务仅使用虚构单号，不接入真实物流商，不提交真实订单、物流记录、个人信息、日志、运行数据库或虚拟环境。
