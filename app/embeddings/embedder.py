"""Local BGE inference and a reproducible, atomic JSON export."""

import json
from dataclasses import asdict, dataclass
from functools import cached_property
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter
from typing import Any

import numpy as np
from numpy.typing import NDArray

from app.config import EmbeddingSettings, load_embedding_settings
from app.ingestion.chunker import Chunk, chunk_documents, embedding_prefix
from app.ingestion.loader import DATA_DIR, load_documents

REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
OUTPUT = DATA_DIR / "processed/embeddings.json"
FloatArray = NDArray[np.float32]


@dataclass
class EmbeddedChunk:
    chunk: Chunk
    embedding: list[float]
    model: str
    dimension: int
    input_sha256: str


def embedding_text(chunk: Chunk) -> str:
    return embedding_prefix(chunk.title, chunk.heading_path) + chunk.content


def validate_vector(vector: FloatArray, dimension: int = 384) -> None:
    if vector.shape != (dimension,) or not np.isfinite(vector).all():
        raise ValueError(f"Expected {dimension} finite values.")
    if not np.isclose(np.linalg.norm(vector), 1.0, atol=1e-4):
        raise ValueError("Expected a nonzero unit vector.")


def cosine_similarity(left: FloatArray, right: FloatArray) -> float:
    """For validated unit vectors the dot product equals cosine similarity."""
    validate_vector(left)
    validate_vector(right)
    return float(left @ right)


class EmbeddingModel:
    def __init__(self, settings: EmbeddingSettings | None = None, *, model: Any = None):
        self.settings = settings or load_embedding_settings()
        self._provided_model = model

    @cached_property
    def model(self) -> Any:
        """Load the pinned snapshot once per wrapper, or use a test double."""
        if self._provided_model is not None:
            return self._provided_model
        from huggingface_hub import snapshot_download
        from sentence_transformers import SentenceTransformer

        name = self.settings.model
        if name == EmbeddingSettings.model:
            name = snapshot_download(
                name, revision=REVISION, cache_dir=str(DATA_DIR.parent / ".cache/hub"),
                allow_patterns=["*.json", "vocab.txt", "model.safetensors"],
            )
        model = SentenceTransformer(name, device=self.settings.device)
        if model.get_embedding_dimension() != self.settings.dimension:
            raise ValueError("Configured dimension does not match the model.")
        return model.float()

    def _encode(self, texts: list[str], ids: list[str]) -> FloatArray:
        settings = self.settings
        if not texts:
            return np.empty((0, settings.dimension), dtype=np.float32)
        if any(not text.strip() for text in texts):
            raise ValueError("Cannot embed blank text.")
        limit = min(512, self.model.max_seq_length)
        for label, text in zip(ids, texts, strict=True):
            tokens = self.model.tokenizer(text, add_special_tokens=True,
                                          truncation=False, verbose=False)["input_ids"]
            if len(tokens) > limit:
                raise ValueError(f"{label}: {len(tokens)} tokens exceed limit {limit}.")

        # SentenceTransformer batches internally and restores the input order.
        result = self.model.encode(
            texts, batch_size=settings.batch_size, normalize_embeddings=True,
            convert_to_numpy=True, show_progress_bar=False,
        )
        vectors = np.asarray(result, dtype=np.float32)
        if vectors.shape != (len(texts), settings.dimension):
            raise ValueError(f"Unexpected embedding batch shape: {vectors.shape}")
        for vector in vectors:
            validate_vector(vector, settings.dimension)
        return vectors

    def embed_documents(self, texts: list[str]) -> FloatArray:
        return self._encode(texts, [f"Document {i}" for i in range(len(texts))])

    def embed_query(self, query: str) -> FloatArray:
        if not query.strip():
            raise ValueError("Query cannot be blank.")
        instruction = self.settings.query_instruction.strip()
        text = f"{instruction} {query}" if instruction else query
        return self._encode([text], ["Query"])[0]

    def embed_chunks(self, chunks: list[Chunk]) -> list[EmbeddedChunk]:
        texts = [embedding_text(chunk) for chunk in chunks]
        vectors = self._encode(texts, [chunk.chunk_id for chunk in chunks])
        return [
            EmbeddedChunk(chunk, vector.tolist(), self.settings.model, self.settings.dimension,
                          sha256(text.encode("utf-8")).hexdigest())
            for chunk, vector, text in zip(chunks, vectors, texts, strict=True)
        ]


def export_embeddings(records: list[EmbeddedChunk], path: Path = OUTPUT) -> None:
    """Replace the destination only after serialization and close succeed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as stream:
        temporary = Path(stream.name)
        try:
            json.dump([asdict(record) for record in records], stream,
                      ensure_ascii=False, allow_nan=False)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def demonstrate(model: EmbeddingModel) -> tuple[float, float]:
    query = model.embed_query("How do I set up my Okta account?")
    setup, leave = model.embed_documents([
        "To set up your Okta account, open the activation email and enroll your device.",
        "Employees should request annual leave in advance and obtain manager approval.",
    ])
    return cosine_similarity(query, setup), cosine_similarity(query, leave)


def main() -> None:
    start = perf_counter()
    model = EmbeddingModel()
    chunks = chunk_documents(load_documents())
    records = model.embed_chunks(chunks)
    setup, leave = demonstrate(model)
    export_embeddings(records)
    print(f"{model.settings.model} | {model.settings.dimension} dimensions | {model.settings.device}")
    print(f"{len(chunks)} chunks | {len(records)} vectors | {perf_counter() - start:.2f} seconds")
    print("Passed input length, shape, finite value and unit norm checks.")
    print(f"Okta setup: {setup:.6f} | Leave policy: {leave:.6f}")
    print(f"Saved {OUTPUT}")


if __name__ == "__main__":
    main()
