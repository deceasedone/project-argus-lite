"""Split article text into overlapping word-count windows.

Overlap matters here: a fact that straddles a chunk boundary is otherwise
retrievable from neither side. 50 words is enough to carry a sentence across.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List


@dataclass
class Chunk:
    index: int
    text: str
    word_count: int


def chunk_text(text: str, target_words: int = 250, overlap_words: int = 50) -> List[Chunk]:
    words = (text or "").split()
    if not words:
        return []

    if len(words) <= target_words:
        return [Chunk(index=0, text=text.strip(), word_count=len(words))]

    step = max(1, target_words - overlap_words)
    chunks: List[Chunk] = []
    start = 0
    index = 0
    while start < len(words):
        piece = words[start : start + target_words]
        chunks.append(Chunk(index=index, text=" ".join(piece), word_count=len(piece)))
        if start + target_words >= len(words):
            break
        start += step
        index += 1
    return chunks
