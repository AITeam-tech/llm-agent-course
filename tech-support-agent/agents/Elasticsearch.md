# Elasticsearch

本项目仅支持 macOS。Elasticsearch 只是 RAG 知识索引与检索的可选依赖；跳过它不影响前端、SQLite、基础 API、已配置的远程 LLM 聊天或 Tablestore 长期记忆。仓库中的 `docker-compose.elasticsearch.yml` 已与默认 `ELASTICSEARCH_URL=http://localhost:9200` 对齐，适合本地开发。

## 前置条件

- 只在需要 RAG 时安装并启动 Docker Desktop；安装前必须获得用户明确同意。
- Compose 使用 Elastic 官方 `9.4.3` 多架构镜像，Apple Silicon 与 Intel 设备均无需修改镜像名。

检查 Docker：

```bash
docker --version
docker compose version
```

若任一命令失败，可回到[启动与测试](./启动与测试.md)按 Skill 询问用户后安装/启动 Docker Desktop，或选择跳过 ES 仅启动基础能力。

## 启动与验证

日常启动由 [`macos-local-dev` Skill](./skills/macos-local-dev/SKILL.md) 的 `agents/scripts/start-dev.sh` 统一管理。Agent 在 Docker 不可用时必须先询问用户，再通过 `TECH_SUPPORT_ES_MODE=install|skip|require` 传递单次选择；该变量不写入 `.env`。以下命令仅用于排障或单独管理 ES：

```bash
docker compose -f docker-compose.elasticsearch.yml up -d
docker compose -f docker-compose.elasticsearch.yml ps
curl http://localhost:9200/_cluster/health
```

健康检查的 `status` 为 `yellow` 或 `green` 即表示单节点可用。Compose 仅绑定 `127.0.0.1:9200`，并使用 Docker volume 保存索引数据。

查看失败原因：

```bash
docker compose -f docker-compose.elasticsearch.yml logs elasticsearch
```

## 初始化或重建知识索引

在后端依赖安装完成后执行：

```bash
cd backend
PYTHONPATH=src uv run python -m tech_support_agent.index_knowledge
```

重建内置知识：

```bash
PYTHONPATH=src uv run python -m tech_support_agent.index_knowledge --full-rebuild
```

导入指定目录或文件中的 `.md`、`.txt` 知识源：

```bash
PYTHONPATH=src uv run python -m tech_support_agent.index_knowledge --source /path/to/knowledge
```

`--full-rebuild` 会先写入版本化物理索引，成功后再切换别名。后端启动时也会尝试初始化索引；ES 晚于后端启动时，重启后端或执行以上索引命令。

## 停止与清理

```bash
docker compose -f docker-compose.elasticsearch.yml down
```

只有确实要删除本地索引数据时才执行：

```bash
docker compose -f docker-compose.elasticsearch.yml down -v
```

不要使用 Elastic `start-local` 脚本替代本 Compose，除非同步修改项目的 HTTPS、认证和证书配置；该脚本的默认策略与当前项目 HTTP、无认证的本地配置不同。
