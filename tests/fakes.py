"""Shared test doubles: documents and a deterministic, offline stand-in for the embedding model."""

import re
import zlib

import numpy as np

from medassist.rag.europepmc import Document

DIM = 4096


def fake_embed(texts, kind="document"):
    """Bag-of-words hashing: texts sharing words get similar vectors. No Ollama needed."""
    rows = []
    for text in texts:
        vector = np.zeros(DIM, dtype=np.float32)
        for word in re.findall(r"[a-z]{3,}", text.lower()):
            vector[zlib.crc32(word.encode()) % DIM] += 1
        norm = np.linalg.norm(vector)
        rows.append(vector / norm if norm else vector)
    return np.asarray(rows, dtype=np.float32)


def broken_embed(texts, kind="document"):
    raise ConnectionError("Ollama is not running")


def doc(doc_id, title, abstract="", kind="article", year=2024, venue="Test Journal"):
    return Document(doc_id, kind, title, abstract or title, "A. Author", venue, year,
                    f"https://example.org/{doc_id}")
