"""按标题切分规则，用 BM25 和向量召回候选，再按商品类型过滤。"""

from pathlib import Path
import jieba
import yaml
from langchain_classic.retrievers.ensemble import EnsembleRetriever
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_text_splitters import MarkdownHeaderTextSplitter
from pydantic import ConfigDict
from rank_bm25 import BM25Okapi
from typing_extensions import TypedDict


class RuleChunk(TypedDict):
    chunk_id: str
    text: str
    metadata: dict


def parse_frontmatter(text: str) -> tuple[dict, str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("规则文件需要 YAML frontmatter")
    end = lines.index("---", 1)
    metadata = yaml.safe_load("\n".join(lines[1:end]))
    if not isinstance(metadata, dict):
        raise ValueError("规则文件的 frontmatter 必须是键值表")
    return metadata, "\n".join(lines[end + 1:])


def load_and_split_rules(knowledge_dir: Path) -> list[RuleChunk]:
    splitter = MarkdownHeaderTextSplitter(headers_to_split_on=[("#", "h1"), ("##", "h2")])
    chunks = []
    for path in sorted(knowledge_dir.glob("*.md")):
        frontmatter, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        product_type = frontmatter.get("product_type")
        if not isinstance(product_type, str) or not product_type.strip():
            raise ValueError(f"{path.name} 缺少 product_type")
        tags = frontmatter.get("tags", [])
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise ValueError(f"{path.name} 的 tags 必须是字符串列表")

        documents = splitter.split_text(body)
        deadline_rule = frontmatter.get("deadline")
        if deadline_rule is not None:
            if product_type != "presale" or not isinstance(deadline_rule, dict):
                raise ValueError(f"{path.name} 的 deadline 必须是预售规则配置")
            days = deadline_rule.get("fallback_days")
            section = deadline_rule.get("section")
            rule_sections = [doc for doc in documents if doc.metadata.get("h2") == section]
            if not isinstance(section, str) or type(days) is not int or days <= 0 or len(rule_sections) != 1:
                raise ValueError(f"{path.name} 需要唯一的发货时限小节和正整数 fallback_days")
            # 规则原文也要能支撑这两个分支，避免配置改了，引用还是旧的条款。
            rule_text = rule_sections[0].page_content
            if ("以商品详情页公示的发货日期为准" not in rule_text
                    or f"没有单独公示日期时，用户支付尾款成功后 {days} 天内" not in rule_text):
                raise ValueError(f"{path.name} 的发货规则原文和 deadline 配置不一致")

        for idx, doc in enumerate(documents, start=1):
            title_path = " > ".join(doc.metadata[key] for key in ("h1", "h2") if key in doc.metadata)
            chunk_id = f"{path.stem}#{idx}"
            metadata = {
                "chunk_id": chunk_id,
                "source": path.name,
                "product_type": product_type,
                "tags": tags,
                "title_path": title_path,
            }
            if deadline_rule is not None and doc is rule_sections[0]:
                metadata["fallback_days"] = days
            chunks.append({"chunk_id": chunk_id, "text": f"{title_path}\n{doc.page_content}", "metadata": metadata})

    return chunks


def tokenize(text: str) -> list[str]:
    return [word for word in jieba.cut_for_search(text) if any(char.isalnum() for char in word)]


def build_indexes(chunks: list[RuleChunk], embed_model: Embeddings) -> tuple[BM25Okapi, InMemoryVectorStore]:
    if not chunks:
        raise ValueError("知识库没有可索引的规则片段")

    bm25_index = BM25Okapi([tokenize(chunk["text"]) for chunk in chunks])
    vector_store = InMemoryVectorStore(embedding=embed_model)
    vector_store.add_texts(
        texts=[chunk["text"] for chunk in chunks],
        metadatas=[chunk["metadata"] for chunk in chunks],
        ids=[chunk["chunk_id"] for chunk in chunks],
    )
    return bm25_index, vector_store


class JiebaBM25Retriever(BaseRetriever):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    bm25_index: BM25Okapi
    chunks: list[RuleChunk]
    k: int = 3

    def _get_relevant_documents(self, query: str) -> list[Document]:
        tokens = tokenize(query)
        if not tokens:
            return []
        scores = self.bm25_index.get_scores(tokens)
        # 语料较小时，命中文档的 BM25 得分也可能为零。用词面匹配判断是否入候选。
        query_terms = set(tokens)
        matched = [i for i, terms in enumerate(self.bm25_index.doc_freqs) if terms.keys() & query_terms]
        top_indices = sorted(matched, key=lambda i: scores[i], reverse=True)[:self.k]
        return [
            Document(id=self.chunks[i]["chunk_id"], page_content=self.chunks[i]["text"],
                     metadata=self.chunks[i]["metadata"])
            for i in top_indices
        ]


def hybrid_search_rules(
    query: str,
    product_type: str,
    bm25_retriever: BaseRetriever,
    vector_retriever: BaseRetriever,
    weights: tuple[float, float] = (0.4, 0.6),
    *,
    method: str = "hybrid",
) -> dict[str, list[Document]]:
    if method not in {"hybrid", "bm25", "vector"}:
        raise ValueError("未知检索方式")
    bm25_docs = bm25_retriever.invoke(query) if method != "vector" else []
    vector_docs = vector_retriever.invoke(query) if method != "bm25" else []
    if method == "hybrid":
        ensemble = EnsembleRetriever(
            retrievers=[bm25_retriever, vector_retriever], weights=list(weights), id_key="chunk_id",
        )
        # 日志和融合共用一次召回结果，避免在线多算一次向量。
        fused = ensemble.weighted_reciprocal_rank([bm25_docs, vector_docs])
    else:
        fused = bm25_docs or vector_docs

    return {
        "bm25_top": bm25_docs,
        "vector_top": vector_docs,
        "fused": fused,
        "eligible": [doc for doc in fused if doc.metadata["product_type"] == product_type],
        "excluded": [doc for doc in fused if doc.metadata["product_type"] != product_type],
    }
