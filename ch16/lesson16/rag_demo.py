"""回放第 16 讲的预售苹果订单。运行 python -m lesson16.rag_demo --help。"""

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from .retrieval import JiebaBM25Retriever, build_indexes, hybrid_search_rules, load_and_split_rules
from .shipping import generate_grounded_reply, resolve_deadline

PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_QUERY = "预售苹果最晚哪天发？"
BGE_MODEL = "BAAI/bge-small-zh-v1.5"
BGE_QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："
ORDER = {
    "order_no": "00180624",  # 教学数据，沿用正文中的订单号。
    "product_type": "presale",
    "status": "PENDING_SHIPMENT",
    "final_payment_date": "2026-09-01",
}
PAGES = {
    "published": {"display_status": "published", "published_ship_date": "2026-09-10"},
    "none": {"display_status": "none"},
    "unknown": {"display_status": "unknown"},
    "missing-payment": {"display_status": "none"},
}


def build_llm() -> ChatOpenAI:
    settings = {name: os.getenv(name, "").strip() for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL")}
    if not all(settings.values()):
        raise ValueError("请复制 .env.example 为 .env 并填写 LLM_BASE_URL、LLM_API_KEY、LLM_MODEL")
    mode = os.getenv("LLM_API_MODE", "chat_completions")
    if mode not in {"chat_completions", "responses"}:
        raise ValueError("LLM_API_MODE 只能是 chat_completions 或 responses")
    return ChatOpenAI(
        base_url=settings["LLM_BASE_URL"], api_key=SecretStr(settings["LLM_API_KEY"]),
        model=settings["LLM_MODEL"], use_responses_api=(mode == "responses"),
        timeout=45, max_retries=0,
    )


def show_source(doc: Document) -> dict:
    return {key: doc.metadata[key] for key in ("chunk_id", "source", "product_type", "title_path")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("all", *PAGES), default="all", help="选择商品页和尾款记录场景")
    parser.add_argument("--query", default=DEFAULT_QUERY, help="传入不同的口语问法，观察召回")
    parser.add_argument("--retrieval", choices=("hybrid", "bm25", "vector"), default="hybrid")
    parser.add_argument("--llm", action="store_true", help="按 .env 配置使用兼容 API 组织话术")
    args = parser.parse_args()
    if not args.query.strip():
        parser.error("--query 不能为空")

    load_dotenv(PROJECT_DIR / ".env")
    try:
        llm = build_llm() if args.llm else None
        chunks = load_and_split_rules(PROJECT_DIR / "knowledge")
    except ValueError as exc:
        parser.error(str(exc))

    model_name = os.getenv("EMBEDDING_MODEL", BGE_MODEL)
    query_options = {"normalize_embeddings": True}
    if model_name == BGE_MODEL:
        query_options["prompt"] = BGE_QUERY_PREFIX
    embeddings = HuggingFaceEmbeddings(
        model_name=model_name, model_kwargs={"device": os.getenv("EMBEDDING_DEVICE", "cpu")},
        encode_kwargs={"normalize_embeddings": True}, query_encode_kwargs=query_options,
    )
    bm25_index, vector_store = build_indexes(chunks, embeddings)
    bm25_retriever = JiebaBM25Retriever(bm25_index=bm25_index, chunks=chunks)
    vector_retriever = vector_store.as_retriever(search_kwargs={"k": 3})
    search_result = hybrid_search_rules(
        args.query, ORDER["product_type"], bm25_retriever, vector_retriever, method=args.retrieval,
    )
    evidence = search_result["eligible"]
    case_names = PAGES if args.case == "all" else (args.case,)
    results = {}
    for case in case_names:
        order = ORDER | {"final_payment_date": None} if case == "missing-payment" else ORDER
        decision = resolve_deadline(order, PAGES[case], evidence)
        reply, reply_source = generate_grounded_reply(args.query, decision, evidence, llm)
        results[case] = {"reply_source": reply_source, **reply}

    print(json.dumps({
        "index": {"documents": len({chunk["metadata"]["source"] for chunk in chunks}), "chunks": len(chunks)},
        "retrieval": {name: [show_source(doc) for doc in docs] for name, docs in search_result.items()},
        "replies": results,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
