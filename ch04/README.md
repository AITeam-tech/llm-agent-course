# Chapter 4: RAG Customer Service

This is a self-contained implementation of the RAG chapter. It turns shipping
rules in `knowledge/` into Elasticsearch chunks, retrieves them with BM25 plus
vector KNN and RRF, reranks candidates with BGE Reranker Base, then asks an
OpenAI-compatible model to answer only from the retrieved evidence.

## Stack

- FastAPI and Pydantic for the API
- Elasticsearch Serverless（Elasticsearch 8.17 API）for BM25, dense vectors, and RRF
- `BAAI/bge-m3` for 1024-dimensional embeddings
- `BAAI/bge-reranker-base` for second-stage reranking
- LangChain OpenAI for evidence-grounded answer generation

The code automatically selects CUDA, Apple MPS, or CPU. It therefore runs on
Windows and macOS; CPU works everywhere but model downloads and inference are
slower. The default Hugging Face endpoint is `https://hf-mirror.com`; set
`HF_ENDPOINT` in the ignored `.env` when another model mirror is required.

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

The second command uses a real Elasticsearch, downloads real BGE models when
needed, and calls the configured remote LLM. It prints only index counts,
retrieval mode, citation file names, and answer length. It never prints
credentials.

`.env`, model downloads, virtual environments, and runtime logs are local data
and are ignored by Git.
