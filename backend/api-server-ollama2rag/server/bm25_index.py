"""
輕量級純 Python Okapi BM25 醫學詞彙檢索引擎（零額外依賴）

用途：
  從 Qdrant `knowledge_base` 懶載入所有文字片段建立記憶體內 BM25 倒排索引，
  與 Dense 向量檢索透過 RRF（Reciprocal Rank Fusion）融合，
  補救純 Dense 向量對精準醫學名詞（如 quinolone、aminoglycoside、air-bone gap、
  tympanosclerosis、cholesteatoma）稀釋的問題。
"""

import math
import re
from collections import Counter
from typing import Dict, List, Optional


_TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "can", "may", "will", "into", "such",
    "than", "then", "also", "been", "being", "their", "these", "those", "when",
    "where", "which", "what", "who", "how", "why", "its", "our", "your", "they",
    "them", "all", "any", "each", "more", "most", "other", "some", "only", "very",
    "between", "during", "after", "before", "under", "over", "about", "through",
    "patients", "patient", "study", "studies", "results", "clinical", "common",
}


def tokenize_medical(text: str) -> List[str]:
    """抽取英文醫學詞彙（保留連字號複合詞如 air-bone、non-epi，同時拆出子詞）。"""
    tokens = []
    for raw in _TOKEN_RE.findall((text or "").lower()):
        if len(raw) <= 1 or raw in _STOPWORDS:
            continue
        tokens.append(raw)
        if "-" in raw:
            for part in raw.split("-"):
                if len(part) > 1 and part not in _STOPWORDS:
                    tokens.append(part)
    return tokens


class QdrantBM25Index:
    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self._docs: List[Dict] = []
        self._tf: List[Counter] = []
        self._doc_lens: List[int] = []
        self._avgdl: float = 1.0
        self._idf: Dict[str, float] = {}
        self._loaded_collection: Optional[str] = None

    def invalidate(self):
        self._docs = []
        self._tf = []
        self._doc_lens = []
        self._idf = {}
        self._loaded_collection = None

    def ensure_loaded(self, qdrant_client, collection_name: str):
        if self._loaded_collection == collection_name and self._docs:
            return

        docs = []
        tf_list = []
        doc_lens = []
        df = Counter()
        seen_hashes = set()

        offset = None
        while True:
            points, offset = qdrant_client.scroll(
                collection_name=collection_name,
                limit=500,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for point in points:
                payload = point.payload or {}
                text = (payload.get("text") or "").strip()
                if not text:
                    continue
                # 建索引時同步去重，避免重複 chunk 干擾 IDF 與結果
                norm_key = " ".join(text.split())
                if norm_key in seen_hashes:
                    continue
                seen_hashes.add(norm_key)

                tokens = tokenize_medical(text)
                if not tokens:
                    continue
                counts = Counter(tokens)
                for tok in counts.keys():
                    df[tok] += 1

                docs.append({
                    "text": text,
                    "source": payload.get("source"),
                    "chunk_id": payload.get("chunk_id"),
                    "point_id": str(point.id),
                })
                tf_list.append(counts)
                doc_lens.append(len(tokens))

            if offset is None:
                break

        n_docs = len(docs)
        self._docs = docs
        self._tf = tf_list
        self._doc_lens = doc_lens
        self._avgdl = (sum(doc_lens) / n_docs) if n_docs else 1.0
        self._idf = {
            tok: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
            for tok, freq in df.items()
        }
        self._loaded_collection = collection_name
        print(f"[BM25] Indexed {n_docs} unique chunks from '{collection_name}' ({len(self._idf)} terms)")

    def search(self, query: str, top_k: int = 25) -> List[Dict]:
        if not self._docs:
            return []
        q_tokens = tokenize_medical(query)
        if not q_tokens:
            return []

        scored = []
        k1 = self.k1
        b = self.b
        avgdl = self._avgdl

        for idx, counts in enumerate(self._tf):
            dl = self._doc_lens[idx]
            score = 0.0
            for tok in q_tokens:
                freq = counts.get(tok)
                if not freq:
                    continue
                idf = self._idf.get(tok, 0.0)
                denom = freq + k1 * (1.0 - b + b * dl / avgdl)
                score += idf * (freq * (k1 + 1.0)) / denom
            if score > 0.0:
                scored.append((score, idx))

        scored.sort(key=lambda x: x[0], reverse=True)
        results = []
        for score, idx in scored[:top_k]:
            doc = self._docs[idx]
            results.append({
                "text": doc["text"],
                "source": doc["source"],
                "chunk_id": doc["chunk_id"],
                "point_id": doc["point_id"],
                "dense_score": None,
                "bm25_score": float(score),
                "rerank_score": None,
            })
        return results
