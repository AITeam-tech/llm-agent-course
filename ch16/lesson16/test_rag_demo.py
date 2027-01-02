"""回归正文的发货分支和证据边界，运行时不下载模型或请求 API。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage

from .rag_demo import DEFAULT_QUERY, ORDER, PAGES, PROJECT_DIR
from .retrieval import JiebaBM25Retriever, build_indexes, hybrid_search_rules, load_and_split_rules
from .shipping import generate_grounded_reply, resolve_deadline


class FixedEmbeddings(Embeddings):
    def embed_documents(self, texts):
        # 让预售条款排在前面，同时给向量召回留下一个不适用候选。
        return [[1.0, 0.0] if text.startswith("预售") else [0.0, 1.0] for text in texts]

    def embed_query(self, text):
        return [1.0, 0.0]


class ShippingRagTests(TestCase):
    def setUp(self):
        self.chunks = load_and_split_rules(PROJECT_DIR / "knowledge")
        bm25, vector_store = build_indexes(self.chunks, FixedEmbeddings())
        self.bm25 = JiebaBM25Retriever(bm25_index=bm25, chunks=self.chunks)
        self.vector = vector_store.as_retriever(search_kwargs={"k": 3})
        self.result = hybrid_search_rules(DEFAULT_QUERY, "presale", self.bm25, self.vector)
        self.evidence = self.result["eligible"]

    def test_fusion_and_filter_use_chunk_ids(self):
        self.assertEqual(len(self.chunks), 5)
        self.assertEqual({doc.metadata["chunk_id"] for doc in self.evidence},
                         {"presale-shipping#1", "presale-shipping#2"})
        ids = [doc.metadata["chunk_id"] for doc in self.result["fused"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(self.result["excluded"])
        self.assertTrue(all(doc.metadata["product_type"] != "presale" for doc in self.result["excluded"]))
        self.assertEqual(self.bm25.invoke("quasarxyz"), [])

    def test_published_no_publication_unknown_and_missing_payment(self):
        cases = (
            (ORDER, PAGES["published"], "2026-09-10"),
            (ORDER, PAGES["none"], "2026-09-08"),
            (ORDER, PAGES["unknown"], None),
            (ORDER | {"final_payment_date": None}, PAGES["missing-payment"], None),
            (ORDER | {"final_payment_date": None}, PAGES["published"], "2026-09-10"),
            (ORDER, {"display_status": "published"}, None),
            (ORDER, {"display_status": "none", "published_ship_date": "2026-09-10"}, None),
        )
        for order, page, expected in cases:
            with self.subTest(order=order, page=page):
                decision = resolve_deadline(order, page, self.evidence)
                reply, _ = generate_grounded_reply(DEFAULT_QUERY, decision, self.evidence)
                self.assertEqual(reply["deadline"], expected)

    def test_missing_or_inapplicable_evidence_does_not_support_a_date(self):
        special = [doc for doc in self.evidence if doc.metadata["chunk_id"] == "presale-shipping#2"]
        for evidence in ([], special, self.result["excluded"]):
            with self.subTest(evidence=evidence):
                decision = resolve_deadline(ORDER, PAGES["none"], evidence)
                self.assertIsNone(decision.deadline)
                self.assertEqual(decision.citations, ())

    def test_drops_previous_decision_if_its_citation_is_no_longer_in_evidence(self):
        decision = resolve_deadline(ORDER, PAGES["none"], self.evidence)
        llm = Mock()
        reply, source = generate_grounded_reply(DEFAULT_QUERY, decision, [], llm)
        self.assertEqual(source, "template")
        self.assertIsNone(reply["deadline"])
        self.assertEqual(reply["citations"], [])
        llm.invoke.assert_not_called()

    def test_rebuilding_index_applies_updated_rule_and_detects_drift(self):
        filename = "presale-shipping.md"
        original = (PROJECT_DIR / "knowledge" / filename).read_text(encoding="utf-8")
        with TemporaryDirectory() as directory:
            rule_path = Path(directory) / filename
            revised = original.replace("fallback_days: 7", "fallback_days: 5")
            rule_path.write_text(revised, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "原文和 deadline 配置不一致"):
                load_and_split_rules(rule_path.parent)
            rule_path.write_text(revised.replace("后 7 天内", "后 5 天内"), encoding="utf-8")
            chunks = load_and_split_rules(rule_path.parent)
            bm25, store = build_indexes(chunks, FixedEmbeddings())
            results = hybrid_search_rules(DEFAULT_QUERY, "presale", JiebaBM25Retriever(bm25_index=bm25, chunks=chunks),
                                          store.as_retriever())
            decision = resolve_deadline(ORDER, PAGES["none"], results["eligible"])
            self.assertEqual(decision.deadline.isoformat(), "2026-09-06")

    def test_rejects_wrong_date_or_citations_even_when_model_responds(self):
        decision = resolve_deadline(ORDER, PAGES["none"], self.evidence)
        for text, citations in (
            ("48 小时内发货。", ["presale-shipping#1"]),
            ("您这单最晚九月八号发货。", ["presale-shipping#1"]),
            (decision.spoken_options[0], ["invented#1"]),
            (decision.spoken_options[0], []),
            (decision.spoken_options[0], ["presale-shipping#2"]),
        ):
            with self.subTest(text=text, citations=citations):
                llm = Mock()
                llm.invoke.return_value = AIMessage(content=json.dumps({"spoken_reply": text, "citations": citations}))
                reply, source = generate_grounded_reply(DEFAULT_QUERY, decision, self.evidence, llm)
                self.assertEqual(source, "invalid_reply")
                self.assertEqual(reply["spoken_reply"], decision.spoken_options[0])
                self.assertEqual(reply["citations"], ["presale-shipping#1"])

    def test_accepts_only_spoken_text_and_citations_from_current_decision(self):
        decision = resolve_deadline(ORDER, PAGES["none"], self.evidence)
        spoken = decision.spoken_options[1]
        llm = Mock()
        llm.invoke.return_value = AIMessage(content=json.dumps({"spoken_reply": spoken, "citations": decision.citations}))
        reply, source = generate_grounded_reply(DEFAULT_QUERY, decision, self.evidence, llm)
        self.assertEqual(source, "llm")
        self.assertEqual(reply["spoken_reply"], spoken)
        self.assertEqual(reply["citations"], ["presale-shipping#1"])
