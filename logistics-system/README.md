# 物流系统

独立运行的 FastAPI 模拟服务。输入物流单号及可选交易单号，每次查询随机返回一个物流状态，方便课程演示与接口联调。

## 安装与启动

需要 Python 3.11 或更高版本。以下命令均在本项目根目录 `logistics-system/` 执行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8102
```

不需要 `.env`、API Key、数据库或其他项目。默认地址为 `http://127.0.0.1:8102`；开发时可在启动命令末尾添加 `--reload`。端口被占用时，在启动命令中修改 `--port`，并同步修改调用地址。

- 交互接口文档：[Swagger UI](http://127.0.0.1:8102/docs)
- 接口定义：[OpenAPI JSON](http://127.0.0.1:8102/openapi.json)
- 健康检查：[GET /health](http://127.0.0.1:8102/health)，返回 `{"status":"ok","service":"logistics-system"}`。

## 查询物流状态

`GET /api/logistics/status`

| 查询参数 | 必填 | 约束 |
| --- | --- | --- |
| `logistics_no` | 是 | 物流单号，1–64 位，以英文字母或数字开头，仅允许英文字母、数字、下划线和连字符 |
| `order_no` | 否 | 交易单号，填写时格式要求与物流单号相同；省略时返回 `null` |

两个编号的格式均为 `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`。空字符串不等同于省略参数；必填项缺失或任一编号格式非法时，返回 HTTP `422`，错误详情位于 `detail` 字段。

```bash
curl --get 'http://127.0.0.1:8102/api/logistics/status' \
  --data-urlencode 'logistics_no=SF_DEMO_001' \
  --data-urlencode 'order_no=ORDER_DEMO_001'
```

也可以只传物流单号：

```bash
curl 'http://127.0.0.1:8102/api/logistics/status?logistics_no=SF_DEMO_001'
```

成功响应示例（状态及查询时间以实际返回为准）：

```json
{
  "logistics_no": "SF_DEMO_001",
  "order_no": "ORDER_DEMO_001",
  "status": "IN_TRANSIT",
  "status_name": "运输中",
  "queried_at": "2026-09-25T08:00:00Z",
  "mock": true
}
```

`queried_at` 为带 UTC 时区的 ISO 8601 时间；`mock` 固定为 `true`。响应包含 `Cache-Control: no-store`，避免缓存模拟结果。

| `status` | `status_name` |
| --- | --- |
| `PENDING_PICKUP` | 待揽收 |
| `PICKED_UP` | 已揽收 |
| `IN_TRANSIT` | 运输中 |
| `OUT_FOR_DELIVERY` | 派送中 |
| `DELIVERED` | 已签收 |
| `EXCEPTION` | 物流异常 |

每次有效请求独立随机选择状态，连续请求可能返回相同状态，也可能出现状态倒退。服务不会校验单号是否真实存在、交易单号与物流单号是否关联，不模拟状态流转，不存储订单或物流历史。所有示例使用虚构单号；请勿输入真实客户数据。

## 测试

仍在本项目根目录执行：

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

测试通过 HTTP 接口验证响应字段、状态映射、编号边界、健康检查与接口文档，并替换随机选择函数验证每次请求都会生成状态，不依赖随机概率。
