"""Text embeddings from the local Ollama embedding model."""

import numpy as np
import ollama

from medassist import config

# nomic-embed-text expects a task prefix on every input.
PREFIXES = {"document": "search_document: ", "query": "search_query: "}
BATCH_SIZE = 32


def embed(texts, kind="document", model=config.EMBED_MODEL):
    """Return an (n, d) float32 array of unit-length embeddings for ``texts``."""
    texts = list(texts)
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    vectors = []
    for start in range(0, len(texts), BATCH_SIZE):
        batch = [PREFIXES[kind] + t for t in texts[start:start + BATCH_SIZE]]
        vectors.extend(ollama.embed(model=model, input=batch, truncate=True)["embeddings"])
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)
