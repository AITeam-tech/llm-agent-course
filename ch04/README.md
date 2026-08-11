# Chapter 4: RAG Customer Service

This is a self-contained implementation of the RAG chapter. It turns shipping
rules in `knowledge/` into Elasticsearch chunks, retrieves them with BM25 plus
vector KNN and RRF, reranks candidates with Alibaba Cloud Bailian, then asks an
OpenAI-compatible model to answer only from the retrieved evidence.

## Stack

- FastAPI and Pydantic for the API
- Elasticsearch Serverless（Elasticsearch 8.17 API）for BM25, dense vectors, and RRF
- `qwen3.7-text-embedding` through the Bailian OpenAI-compatible embedding API
- `qwen3-rerank` through the Bailian compatible reranking API
- LangChain OpenAI for evidence-grounded answer generation

Set `LLM_API_KEY` and `LLM_BASE_URL` to the same Bailian workspace. The base
URL must end in `/compatible-mode/v1`; the application derives the reranking
endpoint from it. `EMBEDDING_DIMENSIONS` defaults to 1024. Optional
`EMBEDDING_NORMALIZATION`, `PRODUCT_TYPES`, and
`QUERY_PROTECTED_ENTITY_PATTERNS` configure vector preprocessing, the API
product-type registry, and immutable query entity patterns.

## Run

课程使用阿里云 Elasticsearch Serverless。将 Serverless 公网地址、用户名和密码配置到
`.env`：

```dotenv
ELASTICSEARCH_URL=https://你的Serverless公网地址
ELASTICSEARCH_USERNAME=你的用户名
ELASTICSEARCH_PASSWORD=你的密码
```

```bash
cp .env.example .env
uv sync --extra dev
uv run python -m ch04_rag.verify_models
uv run python -m ch04_rag.index_knowledge --source knowledge --full-rebuild
uv run uvicorn ch04_rag.app:app --host 127.0.0.1 --port 8014
```

`LLM_REMOTE_ENABLED=true` and all `LLM_*` values are required before calling
the real Chat API.

```bash
curl -sS http://127.0.0.1:8014/healthz
curl -sS http://127.0.0.1:8014/api/v1/chat \
  -H 'content-type: application/json' \
  -d '{"message":"我买的预售商品什么时候发货？","product_type":"presale"}'
```

## Validation

```bash
uv run pytest
uv run python -m ch04_rag.real_e2e
```

The second command uses a real Elasticsearch, calls the configured Bailian
models and remote LLM. It prints only index counts,
retrieval mode, citation file names, and answer length. It never prints
credentials.

`.env`, virtual environments, and runtime logs are local data
and are ignored by Git.
