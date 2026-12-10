"""Open-source embedding model wrapper (sentence-transformers, CPU friendly).

Default: BAAI/bge-small-en-v1.5 (33M parameters, 384 dimensions, about 130 MB).
Indexing uses passage mode; querying uses query mode with the model's
recommended instruction prefix. Both must use the same model."""

from __future__ import annotations

import threading

from app.core.config import get_settings


class EmbeddingModel:
    _instance: "EmbeddingModel | None" = None
    _guard = threading.Lock()

    def __init__(self, model_name: str, threads: int, query_prefix: str, dim: int) -> None:
        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(threads)
        self.model_name = model_name
        self.dim = dim
        self._query_prefix = query_prefix
        self._model = SentenceTransformer(model_name, device="cpu")
        get_dim = getattr(self._model, "get_embedding_dimension", None) or self._model.get_sentence_embedding_dimension
        produced = get_dim()
        if produced != dim:
            raise ValueError(f"model produces {produced}-dim vectors but EMBEDDING_DIM={dim}")

    @classmethod
    def shared(cls) -> "EmbeddingModel":
        """One model per process. Loading is slow, so it happens once."""
        with cls._guard:
            if cls._instance is None:
                s = get_settings()
                cls._instance = cls(
                    s.embedding_model, s.embedding_threads, s.embedding_query_prefix, s.embedding_dim
                )
            return cls._instance

    def embed(self, texts: list[str], input_type: str = "passage") -> list[list[float]]:
        if input_type == "query":
            texts = [self._query_prefix + t for t in texts]
        vectors = self._model.encode(
            texts,
            batch_size=get_settings().embedding_batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [v.tolist() for v in vectors]
