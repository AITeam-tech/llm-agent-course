from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from ch04_rag.ingest import chunk_document, load_markdown_documents, token_count


def _assert_fragment_provenance(chunk, raw: str) -> None:
    assert chunk.fragments
    for fragment in chunk.fragments:
        content_start, content_end = fragment.content_span
        source_start, source_end = fragment.source_span
        assert chunk.content[content_start:content_end] == raw[source_start:source_end]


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
    raw = source.read_text(encoding="utf-8")
    assert document.source_version == sha256(raw.encode("utf-8")).hexdigest()
    assert [fragment.section_path for fragment in chunks[0].fragments] == ["预售规则 > 发货时间"]
    assert "7 天内发货" in chunks[0].content
    assert token_count(chunks[0].content) <= 80
    _assert_fragment_provenance(chunks[0], raw)
    assert chunks[0].embedding_text.startswith("预售规则\n预售规则 > 发货时间")
    assert str(tmp_path) not in document.source_uri


def test_loader_rejects_source_outside_controlled_root(tmp_path: Path):
    source = tmp_path / "outside.md"
    source.write_text("# 规则\n\n内容", encoding="utf-8")

    try:
        load_markdown_documents([source], source_root=tmp_path / "controlled")
    except ValueError as exc:
        assert "outside controlled source root" in str(exc)
    else:
        raise AssertionError("expected an explicit source-root error")


def test_chunking_keeps_overlap_for_long_markdown(tmp_path: Path):
    source = tmp_path / "long.md"
    source.write_text("# 规则\n\n" + "。".join(["预售商品支付尾款后发货"] * 30), encoding="utf-8")
    document = load_markdown_documents([source])[0]
    chunks = chunk_document(document, token_limit=80, overlap_tokens=10)

    assert len(chunks) > 1
    assert chunks[0].content[-5:] in chunks[1].content
    raw = source.read_text(encoding="utf-8")
    for chunk in chunks:
        _assert_fragment_provenance(chunk, raw)


def test_chunking_hard_splits_unpunctuated_text(tmp_path: Path):
    """A sentence with no clause-break punctuation must still respect token_limit."""
    # A 500-character string of CJK characters with no punctuation
    long_text = "预售商品" * 100  # 400 chars, well over 80-token limit
    source = tmp_path / "long_sentence.md"
    source.write_text(f"# 规则\n\n{long_text}", encoding="utf-8")
    document = load_markdown_documents([source])[0]
    chunks = chunk_document(document, token_limit=80, overlap_tokens=8)

    # Should have been split into multiple chunks without error
    assert len(chunks) > 1
    for chunk in chunks:
        assert token_count(chunk.content) <= 80, (
            f"Chunk size {token_count(chunk.content)} exceeds {80}"
        )


def test_chunking_uses_heading_paths_as_default_boundaries(tmp_path: Path):
    source = tmp_path / "sections.md"
    source.write_text(
        "# 规则\n\n## 条件\n\n满足条件后处理。\n\n## 例外\n\n例外情况不处理。",
        encoding="utf-8",
    )
    document = load_markdown_documents([source])[0]
    chunks = chunk_document(document, token_limit=80, overlap_tokens=8)

    assert len(chunks) == 2
    assert [fragment.section_path for fragment in chunks[0].fragments] == ["规则 > 条件"]
    assert [fragment.section_path for fragment in chunks[1].fragments] == ["规则 > 例外"]
    raw = source.read_text(encoding="utf-8")
    for chunk in chunks:
        _assert_fragment_provenance(chunk, raw)


def test_chunking_can_explicitly_merge_sections_with_fragments(tmp_path: Path):
    source = tmp_path / "merged-sections.md"
    source.write_text(
        "# 规则\n\n## 条件\n\n满足条件后处理。\n\n## 例外\n\n例外情况不处理。",
        encoding="utf-8",
    )
    document = load_markdown_documents([source])[0]
    chunks = chunk_document(document, token_limit=80, overlap_tokens=8, merge_sections=True)

    assert len(chunks) == 1
    assert [fragment.section_path for fragment in chunks[0].fragments] == [
        "规则 > 条件",
        "规则 > 例外",
    ]
    _assert_fragment_provenance(chunks[0], source.read_text(encoding="utf-8"))


def test_chunking_never_carries_overlap_across_sections(tmp_path: Path):
    source = tmp_path / "section-boundary.md"
    source.write_text(
        "# 规则\n\n## 条件\n\n" + "甲" * 30 + "\n\n## 例外\n\n" + "乙" * 20,
        encoding="utf-8",
    )
    document = load_markdown_documents([source])[0]
    chunks = chunk_document(document, token_limit=40, overlap_tokens=8)

    assert len(chunks) == 2
    assert "甲" * 30 in chunks[0].content
    assert "甲" not in chunks[1].content
    assert [fragment.section_path for fragment in chunks[1].fragments] == ["规则 > 例外"]
    raw = source.read_text(encoding="utf-8")
    for chunk in chunks:
        _assert_fragment_provenance(chunk, raw)


def test_chunking_splits_long_unbroken_url(tmp_path: Path):
    source = tmp_path / "url.md"
    long_url = "https://example.com/" + "a" * 2000
    source.write_text(f"# 规则\n\n{long_url}", encoding="utf-8")
    document = load_markdown_documents([source])[0]
    chunks = chunk_document(document, token_limit=80, overlap_tokens=8)

    assert len(chunks) > 1
    assert all(token_count(chunk.content) <= 80 for chunk in chunks)


def test_chunking_repeats_markdown_table_header(tmp_path: Path):
    source = tmp_path / "table.md"
    rows = "\n".join(f"| {index} | 预售 | 尾款后 {index} 天 |" for index in range(1, 15))
    source.write_text(
        "# 发货表\n\n| 商品 | 类型 | 时效 |\n| --- | --- | --- |\n" + rows,
        encoding="utf-8",
    )
    document = load_markdown_documents([source])[0]
    chunks = chunk_document(document, token_limit=40, overlap_tokens=0)

    assert len(chunks) > 1
    assert all("| 商品 | 类型 | 时效 |" in chunk.content for chunk in chunks)
    raw = source.read_text(encoding="utf-8")
    assert all(len(chunk.fragments) >= 3 for chunk in chunks)
    for chunk in chunks:
        _assert_fragment_provenance(chunk, raw)
