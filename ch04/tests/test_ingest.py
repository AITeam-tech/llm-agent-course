from __future__ import annotations

from pathlib import Path

from ch04_rag.ingest import chunk_document, load_markdown_documents, token_count


def test_markdown_loader_reads_front_matter_and_chunks_by_headings(tmp_path: Path):
    source = tmp_path / "policy.md"
    source.write_text(
        "---\nproduct_type: presale\ntags: [预售, 发货]\n---\n\n# 预售规则\n\n## 发货时间\n\n"
        "用户支付尾款成功后 7 天内发货。",
        encoding="utf-8",
    )
    document = load_markdown_documents([source])[0]
    chunks = chunk_document(document, token_limit=80, overlap_tokens=8)

    assert document.product_type == "presale"
    assert document.tags == ["预售", "发货"]
    assert chunks[0].section_path == "预售规则 > 发货时间"
    assert "7 天内发货" in chunks[0].content
    assert token_count(chunks[0].content) <= 80


def test_chunking_keeps_overlap_for_long_markdown(tmp_path: Path):
    source = tmp_path / "long.md"
    source.write_text("# 规则\n\n" + "。".join(["预售商品支付尾款后发货"] * 30), encoding="utf-8")
    document = load_markdown_documents([source])[0]
    chunks = chunk_document(document, token_limit=80, overlap_tokens=10)

    assert len(chunks) > 1
    assert chunks[0].content[-5:] in chunks[1].content
