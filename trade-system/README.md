# 交易系统

一个独立运行的交易状态模拟服务。输入交易单号，每次查询都会随机返回一个订单状态，可用于课程演示和智能体查单接口联调。

## 安装与启动

需要 Python 3.11 或更高版本。以下命令均在本目录 `trade-system` 内执行，不使用仓库根目录或其他项目的依赖环境。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8101
```

无需 `.env`、API Key、数据库或外部服务。需要修改监听地址或端口时，直接调整 `--host` / `--port` 参数。

启动后打开 [接口调试文档](http://127.0.0.1:8101/docs)，可在页面填写交易单号并调用接口。OpenAPI 契约位于 `/openapi.json`。

## 查询订单状态

`GET /api/orders/status`

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `order_no` | 是 | 交易单号，1～64 位，以英文字母或数字开头，其余字符允许英文字母、数字、下划线、连字符 |

```bash
curl 'http://127.0.0.1:8101/api/orders/status?order_no=ORDER_DEMO_001'
```

示例响应（状态和查询时间以实际返回为准）：

```json
{
  "order_no": "ORDER_DEMO_001",
  "status": "SHIPPED",
  "status_name": "已发货",
  "queried_at": "2026-09-25T08:00:00Z",
  "mock": true
}
```

| 状态码 | 中文名称 |
| --- | --- |
| `PENDING_PAYMENT` | 待支付 |
| `PAID` | 已支付 |
| `SHIPPED` | 已发货 |
| `COMPLETED` | 已完成 |
| `CANCELLED` | 已取消 |
| `REFUNDED` | 已退款 |

缺少单号、空单号、超长单号或含非法字符时返回 HTTP 422，具体原因在响应的 `detail` 字段中。合法单号均返回模拟状态，不检查订单是否真实存在。`queried_at` 是本次查询的 UTC 时间，并非订单更新时间。

每次请求重新抽取状态，同一单号可能连续返回相同状态，也可能返回不符合真实业务流转顺序的状态。响应带有 `mock: true` 和 `Cache-Control: no-store`，不持久化查询结果，也不调用物流系统。

## 健康检查

```bash
curl 'http://127.0.0.1:8101/health'
```

返回 `{"status":"ok","service":"trade-system"}`。

## 测试

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

测试通过 HTTP 接口验证正常查询、输入校验和每次请求重新抽取状态，不依赖外部网络或真实订单数据。
