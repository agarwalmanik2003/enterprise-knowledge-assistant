"""Local cross-encoder with explicit passage overflow handling."""

from dataclasses import replace
from functools import cached_property
from math import isfinite

from app.ingestion.loader import DATA_DIR
from .models import SearchResult


class Reranker:
    def __init__(self, batch_size: int = 8, device: str = "cpu"):
        if batch_size < 1:
            raise ValueError("Batch size must be positive.")
        self.batch_size = batch_size
        self.device = device

    @cached_property
    def components(self):
        from huggingface_hub import snapshot_download
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        path = snapshot_download(
            "BAAI/bge-reranker-base", revision="2cfc18c9415c912f9d8155881c133215df768a70",
            cache_dir=str(DATA_DIR.parent / ".cache/hub"),
            allow_patterns=["*.json", "sentencepiece.bpe.model", "model.safetensors"],
        )
        tokenizer = AutoTokenizer.from_pretrained(path)
        model = AutoModelForSequenceClassification.from_pretrained(path)
        return tokenizer, model.to(self.device).eval()

    def scores(self, query: str, passages: list[str]) -> list[float]:
        import torch

        tokenizer, model = self.components
        limit = min(tokenizer.model_max_length, 512)
        available = limit - len(tokenizer.encode(query, add_special_tokens=False))
        available -= tokenizer.num_special_tokens_to_add(pair=True)
        if available < 1:
            raise ValueError("Query leaves no room for a reranker passage.")
        inputs = tokenizer(
            [query] * len(passages), passages, truncation="only_second", max_length=limit,
            stride=min(48, available - 1), return_overflowing_tokens=True,
        )
        owners = inputs.pop("overflow_to_sample_mapping")
        best = [float("-inf")] * len(passages)
        # Group similar lengths to reduce CPU work on padding.
        order = sorted(range(len(owners)), key=lambda i: len(inputs["input_ids"][i]))
        with torch.inference_mode():
            for start in range(0, len(order), self.batch_size):
                indexes = order[start:start + self.batch_size]
                windows = [{key: values[i] for key, values in inputs.items()} for i in indexes]
                batch = tokenizer.pad(windows, return_tensors="pt").to(self.device)
                logits = model(**batch).logits.flatten().tolist()
                for index, score in zip(indexes, logits, strict=True):
                    if not isfinite(score):
                        raise ValueError("Invalid reranker logit.")
                    owner = owners[index]
                    best[owner] = max(best[owner], score)
        return best

    def rerank(self, query: str, candidates: list[SearchResult]) -> list[SearchResult]:
        if not candidates:
            return []
        passages = ["\n".join([r.title, *r.heading_path, r.content]) for r in candidates]
        scores = self.scores(query, passages)
        if not all(isfinite(s) for s in scores):
            raise ValueError("Missing or invalid reranker score.")
        ranked = [replace(r, reranker_score=s) for r, s in zip(candidates, scores, strict=True)]
        return sorted(ranked, key=lambda r: -r.reranker_score)
