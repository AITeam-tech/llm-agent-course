from __future__ import annotations

import json

from .config import Settings
from .embeddings import BailianModels


def main() -> None:
    settings = Settings.from_env()
    models = BailianModels(settings)
    vectors = models.embed_documents(["预售商品支付尾款成功后多久发货？"])
    scores = models.rerank(
        "预售商品什么时候发货？",
        [
            "预售商品支付尾款成功后 7 天内完成发货。",
            "现货商品付款后 48 小时内完成发货。",
        ],
    )
    if len(vectors) != 1 or len(vectors[0]) != settings.embedding_dimensions:
        raise SystemExit("Embedding verification failed: unexpected vector dimension")
    if len(scores) != 2:
        raise SystemExit("Reranker verification failed: unexpected score count")
    print(
        json.dumps(
            {
                "embedding_model": settings.embedding_model_id,
                "embedding_dimensions": len(vectors[0]),
                "reranker_model": settings.reranker_model_id,
                "reranker_scores": scores,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
