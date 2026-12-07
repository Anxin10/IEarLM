import os
import uuid
import time
import hashlib
from typing import Optional
import requests
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels
from ent_glossary import format_glossary_hint, is_glossary_enabled
from bm25_index import QdrantBM25Index
from adaptive_router import (
    get_confidence_gate_config,
    select_generation_route,
    should_fallback_unreviewed,
)

RERANKER_ENABLED_BY_ENV = os.getenv("ENABLE_RERANKER", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}

try:
    import torch
    from sentence_transformers import CrossEncoder
    RERANKER_MODEL_NAME = 'jinaai/jina-reranker-v2-base-multilingual'

    if not RERANKER_ENABLED_BY_ENV:
        print("[RAG] Reranker disabled by ENABLE_RERANKER")
        reranker_model = None
    else:
        print(f"[RAG] Loading CrossEncoder model: {RERANKER_MODEL_NAME}")

        def _load_cross_encoder():
            model_options = {
                "dtype": torch.float32,
                "attn_implementation": "eager",
            }
            try:
                # Newer sentence-transformers expects model_kwargs.
                return CrossEncoder(
                    RERANKER_MODEL_NAME,
                    model_kwargs=model_options,
                    trust_remote_code=True,
                )
            except TypeError as exc:
                if "model_kwargs" not in str(exc):
                    raise

            try:
                # Older sentence-transformers uses automodel_args but can still pass
                # modern Transformers kwargs through to from_pretrained.
                return CrossEncoder(
                    RERANKER_MODEL_NAME,
                    automodel_args=model_options,
                    trust_remote_code=True,
                )
            except TypeError as exc:
                if "dtype" not in str(exc):
                    raise

            # Final fallback for older Transformers builds that still require
            # torch_dtype. This may emit a deprecation warning but keeps the model
            # load working on older environments.
            return CrossEncoder(
                RERANKER_MODEL_NAME,
                automodel_args={
                    "torch_dtype": torch.float32,
                    "attn_implementation": "eager",
                },
                trust_remote_code=True,
            )

        reranker_model = _load_cross_encoder()
        print("[RAG] CrossEncoder loaded successfully")
except ImportError:
    print("[RAG Warning] sentence-transformers not installed. Reranking will be disabled.")
    reranker_model = None
except Exception as e:
    print(f"[RAG Error] Failed to load CrossEncoder: {e}")
    reranker_model = None


# ==========================================================
# 環境設定（Docker / Local）
# ==========================================================
QDRANT_HOST = os.getenv("QDRANT_HOST", "qdrant")
QDRANT_PORT = int(os.getenv("QDRANT_PORT", "6333"))
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "knowledge_base")
QDRANT_UNREVIEWED_COLLECTION = os.getenv("QDRANT_UNREVIEWED_COLLECTION", "knowledge_base_unreviewed")
INCLUDE_UNREVIEWED_KB = os.getenv("INCLUDE_UNREVIEWED_KB", "0").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
ENABLE_MULTI_QUERY = os.getenv("ENABLE_MULTI_QUERY", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
ENABLE_HYBRID_BM25 = os.getenv("ENABLE_HYBRID_BM25", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
_bm25_index = QdrantBM25Index()

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "ollama")
OLLAMA_PORT = int(os.getenv("OLLAMA_PORT", "11434"))
# 預設使用 medgemma2:e4b 模型，如需更換可透過環境變數 LLM_MODEL 覆寫（例如 gemma3:12b）
LLM_MODEL   = os.getenv("LLM_MODEL", "medgemma2:e4b")
LLM_THINK   = os.getenv("LLM_THINK", "false").strip().lower() in {"1", "true", "yes", "on"}
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.7"))
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")

print(f"[RAG] Qdrant → {QDRANT_HOST}:{QDRANT_PORT}")
print(f"[RAG] Ollama → {OLLAMA_HOST}:{OLLAMA_PORT} (model={LLM_MODEL}, think={LLM_THINK}, temp={LLM_TEMPERATURE})")



# ==========================================================
# Qdrant
# ==========================================================
qdrant = QdrantClient(
    host=QDRANT_HOST,
    port=QDRANT_PORT,
    prefer_grpc=False,
    timeout=10,
)

# 啟動時先確保 collection 存在，避免每次請求都重複確認
def ensure_collection(vector_size: int = 768):
    collections = qdrant.get_collections().collections
    names = [c.name for c in collections]
    if QDRANT_COLLECTION not in names:
        qdrant.create_collection(
            collection_name=QDRANT_COLLECTION,
            vectors_config={
                "dense": qmodels.VectorParams(
                    size=vector_size,
                    distance=qmodels.Distance.COSINE
                )
            },
            sparse_vectors_config={
                "sparse": qmodels.SparseVectorParams(
                    index=qmodels.SparseIndexParams(on_disk=True)
                )
            }
        )


# 啟動時先確保 collection 存在，避免每次請求都重複確認
def _ensure_on_start():
    try:
        ensure_collection()
    except Exception as e:
        print(f"[RAG] ensure_collection on start failed: {e}")

_ensure_on_start()


# ==========================================================
# Ollama Embedding
# ==========================================================
def _ollama_embed(text: str):
    """
    使用 Ollama 生成文本嵌入向量
    注意：Ollama embeddings API 使用 'prompt' 參數（不是 'input'）
    """
    url = f"http://{OLLAMA_HOST}:{OLLAMA_PORT}/api/embeddings"
    payload = {"model": EMBED_MODEL, "prompt": text}
    try:
        # 增加超時時間，因為模型首次加載可能需要較長時間
        r = requests.post(url, json=payload, timeout=120)
        r.raise_for_status()
        result = r.json()
        # 檢查響應格式：可能是 {"embedding": [...]} 或 {"embeddings": [[...]]}
        if "embedding" in result:
            return result["embedding"]
        elif "embeddings" in result and len(result["embeddings"]) > 0:
            return result["embeddings"][0]
        else:
            raise ValueError(f"無法從 Ollama 響應中提取嵌入向量: {result}")
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 404:
            raise ValueError(
                f"Ollama embeddings API 返回 404。請確認：\n"
                f"1. 模型 '{EMBED_MODEL}' 已下載（運行: docker exec {OLLAMA_HOST} ollama pull {EMBED_MODEL}）\n"
                f"2. Ollama 服務正在運行（檢查: docker ps | grep ollama）\n"
                f"3. API 端點正確: {url}"
            ) from e
        raise
    except requests.exceptions.Timeout:
        raise ValueError(
            f"Ollama embeddings API 請求超時。這可能是因為：\n"
            f"1. 模型 '{EMBED_MODEL}' 正在首次加載（需要較長時間）\n"
            f"2. Ollama 服務響應緩慢\n"
            f"請稍後再試，或檢查 Ollama 日誌: docker logs {OLLAMA_HOST}"
        )


# ==========================================================
# Ollama Generate
# ==========================================================
def _supports_think_param(model_name: str) -> bool:
    """回傳模型是否支援 Ollama `think` 參數（如 MedGemma 2 / Gemma 4 / Qwen 3）。"""
    lowered = (model_name or "").lower()
    return any(prefix in lowered for prefix in ("medgemma2", "gemma4", "qwen3"))


def _ollama_generate(
    prompt: str,
    max_retries: int = 3,
    base_delay: float = 1.0,
    model: Optional[str] = None,
    think: Optional[bool] = None,
) -> str:
    """
    呼叫 Ollama 產生回覆，預設限制輸出長度，避免在資源較小的機器上耗時過久。
    使用指數退避（Exponential Backoff）重試機制處理偶發的連線問題。
    
    Args:
        prompt: 輸入提示詞
        max_retries: 最大重試次數（預設 3 次）
        base_delay: 基礎延遲時間（秒），預設 1 秒
        model: 可選的模型名稱覆寫（預設使用 LLM_MODEL）
        think: 可選的 thinking 開關覆寫（預設使用 LLM_THINK）
        
    Returns:
        LLM 生成的回應文本
    """
    target_model = model or LLM_MODEL
    target_think = LLM_THINK if think is None else think
    url = f"http://{OLLAMA_HOST}:{OLLAMA_PORT}/api/generate"
    payload = {
        "model": target_model,
        "prompt": prompt,
        "stream": False,
        "options": {
            # 增加最大預測 token 數，允許更完整的回答
            "num_predict": 2048,  # 增加到 2048 以支持更長的回答
            # 臨床 RAG 預設使用低溫（0.15）以降低隨機幻覺與波動，可由 LLM_TEMPERATURE 覆寫
            "temperature": LLM_TEMPERATURE,
            # 其他優化參數
            "num_ctx": 4096,  # 增加上下文窗口大小以支持更長的上下文
        },
    }
    if _supports_think_param(target_model):
        payload["think"] = target_think
    
    last_exception = None
    for attempt in range(max_retries):
        try:
            req_timeout = 240 if target_think else 120
            r = requests.post(url, json=payload, timeout=req_timeout)
            r.raise_for_status()
            result = r.json()
            # 檢查響應格式
            if "response" in result:
                return result["response"].strip()
            else:
                raise ValueError(f"無法從 Ollama 響應中提取回應: {result}")
                
        except requests.exceptions.ConnectionError as e:
            last_exception = e
            if attempt < max_retries - 1:
                # 指數退避：delay = base_delay * (2 ^ attempt)
                delay = base_delay * (2 ** attempt)
                print(f"[Ollama] 連線錯誤（嘗試 {attempt + 1}/{max_retries}），{delay:.1f} 秒後重試...")
                time.sleep(delay)
            else:
                print(f"[Ollama] 連線失敗：已重試 {max_retries} 次仍無法連接")
                raise ConnectionError(
                    f"無法連接到 Ollama 服務（{OLLAMA_HOST}:{OLLAMA_PORT}）。\n"
                    f"已重試 {max_retries} 次仍失敗。請確認：\n"
                    f"1. Ollama 服務正在運行（檢查: docker ps | grep ollama）\n"
                    f"2. 服務地址正確: {url}"
                ) from e
                
        except requests.exceptions.Timeout as e:
            last_exception = e
            if attempt < max_retries - 1:
                delay = base_delay * (2 ** attempt)
                print(f"[Ollama] 請求超時（嘗試 {attempt + 1}/{max_retries}），{delay:.1f} 秒後重試...")
                time.sleep(delay)
            else:
                print(f"[Ollama] 請求超時：已重試 {max_retries} 次")
                raise TimeoutError(
                    f"Ollama 服務響應超時。\n"
                    f"已重試 {max_retries} 次仍超時。這可能是因為：\n"
                    f"1. 模型正在首次加載（需要較長時間）\n"
                    f"2. 服務器負載過高\n"
                    f"請稍後再試或檢查 Ollama 日誌"
                ) from e
                
        except requests.exceptions.HTTPError as e:
            # HTTP 錯誤（如 404）通常不會因為重試而解決，直接拋出
            if e.response.status_code == 404:
                raise ValueError(
                    f"Ollama generate API 返回 404。請確認：\n"
                    f"1. 模型 '{LLM_MODEL}' 已下載（運行: docker exec {OLLAMA_HOST} ollama pull {LLM_MODEL}）\n"
                    f"2. 模型名稱正確（檢查: docker exec {OLLAMA_HOST} ollama list）\n"
                    f"3. Ollama 服務正在運行（檢查: docker ps | grep ollama）\n"
                    f"4. API 端點正確: {url}"
                ) from e
            # 其他 HTTP 錯誤也進行重試
            last_exception = e
            if attempt < max_retries - 1:
                delay = base_delay * (2 ** attempt)
                print(f"[Ollama] HTTP 錯誤 {e.response.status_code}（嘗試 {attempt + 1}/{max_retries}），{delay:.1f} 秒後重試...")
                time.sleep(delay)
            else:
                raise
    
    # 如果所有重試都失敗，拋出最後一個異常
    if last_exception:
        raise last_exception
    raise RuntimeError("未知錯誤：重試機制未能處理異常")


# ==========================================================
# 新增文件
# ==========================================================
def _content_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", errors="ignore")).hexdigest()


def _build_chunk_id(source: Optional[str], text: str) -> str:
    basis = f"{source or 'unknown'}\n{text}"
    return _content_hash(basis)


def is_reranker_enabled() -> bool:
    return reranker_model is not None


def get_reranker_model_name() -> Optional[str]:
    return RERANKER_MODEL_NAME


def add_document(text: str, metadata: dict):
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="ignore")

    vec = _ollama_embed(text)
    
    # 確保 metadata 包含 folder_id
    final_metadata = dict(metadata or {})
    if "folder_id" not in final_metadata:
        final_metadata["folder_id"] = "root"
    if "chunk_id" not in final_metadata:
        final_metadata["chunk_id"] = _build_chunk_id(final_metadata.get("source"), text)
    if "content_hash" not in final_metadata:
        final_metadata["content_hash"] = _content_hash(text)

    ensure_collection()
    
    # 為了相容 V4 建立的雙向量 Collection，這裡必須使用具名向量 "dense"
    vector_payload = {
        "dense": vec
    }

    qdrant.upsert(
        collection_name=QDRANT_COLLECTION,
        points=[
            qmodels.PointStruct(
                id=str(uuid.uuid4()),
                vector=vector_payload,
                payload={"text": text, **final_metadata}
            )
        ]
    )


# ==========================================================
# 列出與刪除
# ==========================================================
def list_sources(limit: int = 2000) -> list[str]:
    """列出向量庫中目前的來源檔名（payload['source']）"""
    ensure_collection()
    seen = set()
    offset = None

    while True:
        points, next_page = qdrant.scroll(
            collection_name=QDRANT_COLLECTION,
            limit=256,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        for p in points:
            src = (p.payload or {}).get("source")
            if src:
                seen.add(src)
            if len(seen) >= limit:
                break

        if not next_page or len(seen) >= limit:
            break
        offset = next_page

    return sorted(seen)


def get_file_stats(filename: str) -> dict:
    """獲取文件的統計信息（chunks 數量、tokens 估算、GB 大小、分類類別）"""
    ensure_collection()
    
    # 獲取 collection 信息以獲取向量大小
    try:
        collection_info = qdrant.get_collection(QDRANT_COLLECTION)
        vector_size = collection_info.config.params.vectors.size if hasattr(collection_info.config.params, 'vectors') else 768
    except:
        vector_size = 768  # 默認值
    
    points, _ = qdrant.scroll(
        collection_name=QDRANT_COLLECTION,
        limit=10000,
        scroll_filter=qmodels.Filter(
            must=[qmodels.FieldCondition(key="source", match=qmodels.MatchValue(value=filename))]
        ),
        with_payload=True,
        with_vectors=False,
    )
    
    chunk_count = len(points)
    # 估算 tokens：每個 chunk 平均約 100 tokens（根據 chunk_size=400, overlap=80 估算）
    estimated_tokens = chunk_count * 100
    
    # 計算向量大小（GB）
    # 每個向量：vector_size * 4 bytes (float32) + payload 開銷（約 100 bytes）
    vector_bytes_per_point = vector_size * 4 + 100
    total_vector_bytes = chunk_count * vector_bytes_per_point
    total_vector_gb = total_vector_bytes / (1024 ** 3)
    
    # 從文件擴展名推斷分類類別
    file_ext = os.path.splitext(filename)[1].lower() if filename else ""
    category_map = {
        '.pdf': 'PDF',
        '.txt': 'TXT',
        '.doc': 'DOC',
        '.docx': 'DOCX',
        '.md': 'MARKDOWN',
        '.html': 'HTML',
        '.htm': 'HTML',
    }
    category = category_map.get(file_ext, 'UNKNOWN')
    
    # 嘗試從 payload 中獲取分類類別（如果有的話）
    if points and len(points) > 0:
        first_point = points[0]
        if first_point.payload and 'category' in first_point.payload:
            category = first_point.payload['category']
    
    return {
        "filename": filename,
        "chunk_count": chunk_count,
        "estimated_tokens": estimated_tokens,
        "vector_size_gb": total_vector_gb,
        "category": category
    }


def get_collection_stats() -> dict:
    """獲取 collection 的統計信息（總點數、向量大小等）"""
    ensure_collection()
    try:
        collection_info = qdrant.get_collection(QDRANT_COLLECTION)
        
        # 獲取總點數
        points_count = collection_info.points_count
        
        # 獲取向量維度（通常是 768）
        vector_size = collection_info.config.params.vectors.size if hasattr(collection_info.config.params, 'vectors') else 768
        
        # 計算向量數據大小（GB）
        # 每個向量：vector_size * 4 bytes (float32) + payload 開銷（約 100 bytes）
        vector_bytes_per_point = vector_size * 4 + 100
        total_vector_bytes = points_count * vector_bytes_per_point
        total_vector_gb = total_vector_bytes / (1024 ** 3)
        
        return {
            "points_count": points_count,
            "vector_size": vector_size,
            "total_vector_bytes": total_vector_bytes,
            "total_vector_gb": total_vector_gb
        }
    except Exception as e:
        print(f"[RAG] 獲取 collection 統計信息失敗: {e}")
        return {
            "points_count": 0,
            "vector_size": 768,
            "total_vector_bytes": 0,
            "total_vector_gb": 0.0
        }


def delete_by_source(filename: str):
    """根據 payload['source'] 刪除該檔案的所有 chunks"""
    ensure_collection()
    # 使用 FilterSelector 來正確刪除符合條件的點
    qdrant.delete(
        collection_name=QDRANT_COLLECTION,
        points_selector=qmodels.FilterSelector(
            filter=qmodels.Filter(
                must=[qmodels.FieldCondition(key="source", match=qmodels.MatchValue(value=filename))]
            )
        ),
        wait=True  # 等待刪除操作完成
    )


# ==========================================================
# Query 翻譯（中文 → 英文）
# ==========================================================
def get_collection_duplicate_diagnostics(limit: Optional[int] = None) -> dict:
    """Scan the collection and summarize duplicate chunks/source ingests."""
    ensure_collection()

    points_scanned = 0
    source_counts = {}
    content_hash_counts = {}
    source_chunk_counts = {}
    duplicate_examples = []
    offset = None

    while True:
        batch_limit = 256
        if limit is not None:
            remaining = limit - points_scanned
            if remaining <= 0:
                break
            batch_limit = min(batch_limit, remaining)

        points, next_page = qdrant.scroll(
            collection_name=QDRANT_COLLECTION,
            limit=batch_limit,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        if not points:
            break

        for point in points:
            points_scanned += 1
            payload = point.payload or {}
            text = payload.get("text", "")
            if not text:
                continue

            source = payload.get("source") or "unknown"
            chunk_id = payload.get("chunk_id") or _build_chunk_id(source, text)
            content_hash = payload.get("content_hash") or _content_hash(text)

            source_counts[source] = source_counts.get(source, 0) + 1
            content_hash_counts[content_hash] = content_hash_counts.get(content_hash, 0) + 1

            pair_key = (source, chunk_id)
            source_chunk_counts[pair_key] = source_chunk_counts.get(pair_key, 0) + 1
            if source_chunk_counts[pair_key] == 2 and len(duplicate_examples) < 10:
                duplicate_examples.append({
                    "source": source,
                    "chunk_id": chunk_id,
                    "point_id": str(point.id),
                    "text_preview": text[:200],
                })

        if not next_page:
            break
        offset = next_page

    duplicate_chunk_groups = sum(1 for count in content_hash_counts.values() if count > 1)
    duplicate_chunk_instances = sum(count - 1 for count in content_hash_counts.values() if count > 1)
    duplicate_source_chunk_groups = sum(1 for count in source_chunk_counts.values() if count > 1)
    duplicate_source_chunk_instances = sum(count - 1 for count in source_chunk_counts.values() if count > 1)

    duplicate_sources = []
    for source, point_count in sorted(source_counts.items(), key=lambda item: item[1], reverse=True):
        repeated_groups = 0
        repeated_instances = 0
        for (pair_source, _), count in source_chunk_counts.items():
            if pair_source != source or count <= 1:
                continue
            repeated_groups += 1
            repeated_instances += count - 1
        if repeated_groups:
            duplicate_sources.append({
                "source": source,
                "point_count": point_count,
                "duplicate_chunk_groups": repeated_groups,
                "duplicate_chunk_instances": repeated_instances,
            })

    return {
        "collection_name": QDRANT_COLLECTION,
        "points_scanned": points_scanned,
        "unique_sources": len(source_counts),
        "duplicate_chunk_groups": duplicate_chunk_groups,
        "duplicate_chunk_instances": duplicate_chunk_instances,
        "duplicate_source_chunk_groups": duplicate_source_chunk_groups,
        "duplicate_source_chunk_instances": duplicate_source_chunk_instances,
        "duplicate_sources": duplicate_sources[:20],
        "duplicate_examples": duplicate_examples,
        "rebuild_recommended": duplicate_source_chunk_groups > 0,
    }


def _decompose_query_to_english_subqueries(query: str, max_subqueries: int = 3) -> list[str]:
    """
    針對複合臨床問題（例如同時問診斷、病因、處置、衛教、聽力圖），
    透過 LLM + 耳科術語詞典拆解為 2–3 個精準的英文醫學檢索子查詢。
    """
    main_en = _translate_query_to_english(query)
    if not ENABLE_MULTI_QUERY:
        return [main_en]

    try:
        glossary_hint = format_glossary_hint(query, direction="zh2en", max_entries=12)
        prompt = (
            "Decompose the following clinical otology question into 2 to 3 focused, independent "
            "English biomedical search queries so each sub-query targets a distinct clinical aspect "
            "(e.g., symptoms/otoscopy, audiometry/air-bone gap, pharmacology/ototoxic ear drops, "
            "complications/cholesteatoma/facial nerve, or patient precautions/watchful waiting).\n"
            "Output ONLY one concise English search query per line, no numbering, no explanations.\n\n"
            f"{glossary_hint}"
            f"Question: {query}"
        )
        raw = _ollama_generate(prompt)
        lines = []
        for line in raw.splitlines():
            cleaned = line.strip().lstrip("0123456789.-*•) ").strip().strip('"').strip("'")
            if len(cleaned) >= 12 and cleaned.lower() != main_en.lower():
                lines.append(cleaned)
        subqueries = [main_en] + lines[: max(0, max_subqueries - 1)]
        print(f"[RAG MultiQuery] Generated {len(subqueries)} sub-queries: {subqueries}")
        return subqueries
    except Exception as exc:
        print(f"[RAG MultiQuery] Decomposition failed ({exc}), falling back to single query")
        return [main_en]


def search_context_records(query: str, top_k: int = 5):
    """
    Return retrieved context records with payload metadata preserved.
    Supports:
      1. Multi-Query sub-question decomposition (ENABLE_MULTI_QUERY=1)
      2. Hybrid Dense + BM25 Reciprocal Rank Fusion (ENABLE_HYBRID_BM25=1)
      3. Strict content-hash deduplication (no duplicate chunks in Top-K)
      4. Cross-Encoder Reranking via Jina Reranker v2 (ENABLE_RERANKER=1)
    """
    ensure_collection()

    print(f"[RAG Search] Query: '{query[:150]}...'")

    subqueries = _decompose_query_to_english_subqueries(query, max_subqueries=3)
    per_query_fetch = max(25, top_k * 5) if len(subqueries) > 1 else max(50, top_k * 5)

    if ENABLE_HYBRID_BM25:
        _bm25_index.ensure_loaded(qdrant, QDRANT_COLLECTION)

    # Reciprocal Rank Fusion (RRF) across all sub-queries & Dense+BM25 lists
    rrf_k = 60.0
    fused_by_hash = {}

    def _accumulate(records: list[dict], source_type: str):
        for rank, rec in enumerate(records, start=1):
            text = rec.get("text", "")
            if not text:
                continue
            chash = _content_hash(text)
            if chash not in fused_by_hash:
                fused_by_hash[chash] = {
                    "text": text,
                    "source": rec.get("source"),
                    "chunk_id": rec.get("chunk_id") or _build_chunk_id(rec.get("source"), text),
                    "point_id": rec.get("point_id"),
                    "dense_score": rec.get("dense_score"),
                    "bm25_score": rec.get("bm25_score"),
                    "rrf_score": 0.0,
                    "rerank_score": None,
                }
            entry = fused_by_hash[chash]
            entry["rrf_score"] += 1.0 / (rrf_k + rank)
            if source_type == "dense" and rec.get("dense_score") is not None:
                if entry["dense_score"] is None or rec["dense_score"] > entry["dense_score"]:
                    entry["dense_score"] = rec["dense_score"]
            if source_type == "bm25" and rec.get("bm25_score") is not None:
                if entry["bm25_score"] is None or rec["bm25_score"] > entry["bm25_score"]:
                    entry["bm25_score"] = rec["bm25_score"]

    for sq in subqueries:
        q_vec = _ollama_embed(sq)
        hits = qdrant.search(
            collection_name=QDRANT_COLLECTION,
            query_vector=qmodels.NamedVector(name="dense", vector=q_vec),
            limit=per_query_fetch,
            score_threshold=0.0,
        )
        dense_recs = []
        for hit in hits:
            payload = hit.payload or {}
            text = payload.get("text", "")
            if not text:
                continue
            dense_recs.append({
                "text": text,
                "source": payload.get("source"),
                "chunk_id": payload.get("chunk_id") or _build_chunk_id(payload.get("source"), text),
                "point_id": str(hit.id),
                "dense_score": float(hit.score) if hit.score is not None else None,
            })
        _accumulate(dense_recs, "dense")

        if ENABLE_HYBRID_BM25:
            bm25_recs = _bm25_index.search(sq, top_k=per_query_fetch)
            _accumulate(bm25_recs, "bm25")

    initial_records = sorted(
        fused_by_hash.values(),
        key=lambda r: (r["rrf_score"], r["dense_score"] or 0.0),
        reverse=True,
    )

    if not initial_records:
        print(f"[RAG Search] Query: '{query[:50]}...', retrieved 0 contexts")
        return []

    # Cap candidate pool for Cross-Encoder reranking to top-40 fused unique chunks
    rerank_pool = initial_records[:40]
    if is_reranker_enabled():
        print(f"[RAG Rerank] Scoring {len(rerank_pool)} fused unique hits with {RERANKER_MODEL_NAME}")
        pairs = [[query, record["text"]] for record in rerank_pool]
        scores = reranker_model.predict(pairs)
        for record, score in zip(rerank_pool, scores):
            record["rerank_score"] = float(score)
        rerank_pool.sort(
            key=lambda record: (
                record["rerank_score"] is not None,
                record["rerank_score"] if record["rerank_score"] is not None else float("-inf"),
            ),
            reverse=True,
        )
    else:
        print("[RAG Search] Reranker disabled, returning RRF fused results")

    results = rerank_pool[:top_k]
    for index, record in enumerate(results, start=1):
        dense_score = record["dense_score"] if record["dense_score"] is not None else 0.0
        bm25_score = record["bm25_score"] if record["bm25_score"] is not None else 0.0
        if record["rerank_score"] is not None:
            print(
                f"[RAG Search] Rank {index}: rerank={record['rerank_score']:.4f}, "
                f"rrf={record['rrf_score']:.4f}, dense={dense_score:.4f}, bm25={bm25_score:.2f}, len={len(record['text'])}"
            )
        else:
            print(
                f"[RAG Search] Rank {index}: rrf={record['rrf_score']:.4f}, "
                f"dense={dense_score:.4f}, bm25={bm25_score:.2f}, len={len(record['text'])}"
            )

    print(f"[RAG Search] Query: '{query[:50]}...', returning {len(results)} unique contexts")
    return results


def _translate_query_to_english(query: str) -> str:
    """
    若 query 含中文，自動翻譯成英文以提升 embedding 檢索精度。
    
    原因：知識庫 PDF 為英文，nomic-embed-text 是英文模型，
    中文 query 直接 embed 會因為向量空間不對齊而導致檢索失準。
    翻譯後用英文 query embed，可大幅提高 Dense 檢索的命中率。
    原始中文 query 仍會傳給 Reranker（Jina v2 原生支援跨語言）。
    """
    # 檢測是否含中文
    has_chinese = any('\u4e00' <= char <= '\u9fff' for char in query)
    if not has_chinese:
        return query
    
    try:
        glossary_hint = format_glossary_hint(query, direction="zh2en", max_entries=12)
        prompt = (
            "Translate the following medical question from Chinese to English. "
            "Keep all medical terminology accurate. "
            "Output ONLY the English translation, nothing else.\n\n"
            f"{glossary_hint}"
            f"{query}"
        )
        english_query = _ollama_generate(prompt)
        # 清理：移除可能的引號包裹
        english_query = english_query.strip().strip('"').strip("'").strip()
        
        if english_query and len(english_query) > 10:
            print(f"[RAG Translate] 中→英: '{english_query[:120]}'")
            return english_query
        else:
            print(f"[RAG Translate] 翻譯結果太短，使用原始 query")
            return query
    except Exception as e:
        print(f"[RAG Translate] 翻譯失敗 ({e})，使用原始 query")
        return query


# ==========================================================
# 搜尋
# ==========================================================
def search_contexts(query: str, top_k: int = 5):
    """
    搜索相關知識片段（委派至 search_context_records，統一享有 Multi-Query + Hybrid BM25 + RRF 去重 + Jina Reranker v2）
    """
    records = search_context_records(query, top_k)
    return [rec["text"] for rec in records]


# ==========================================================
# Prompt（簡短通用版）
# ==========================================================
def build_prompt(question: str, contexts: list[str]) -> str:
    context_block = "\n\n---\n\n".join(contexts) if contexts else "（無可用知識片段）"
    
    # 檢測問題語言（簡單檢測：如果包含中文字符，使用中文；否則使用英文）
    has_chinese = any('\u4e00' <= char <= '\u9fff' for char in question)
    response_lang = "繁體中文" if has_chinese else "English"
    glossary_block = format_glossary_hint(
        f"{question}\n{context_block}",
        direction="rag",
        max_entries=16,
    ) if has_chinese else ""
    
    return f"""你現在是一位耳鼻喉科專科醫師，也是嚴謹的醫學助理，專精於耳鼻喉學與臨床病理學知識整合。請用{response_lang}回答使用者的問題。回答必須簡潔明瞭（控制在200字以內），直接針對問題要點，不要冗長描述。

{glossary_block}【知識片段(可能為英文)】
{context_block}

【使用者問題】
{question}

# Task Workflow(請依照此步驟思考與撰寫)：
#1. 根據問題語言使用{response_lang}回答（中文問題用中文回答，英文問題用英文回答）。
#2. 回答必須簡潔（200字以內），直接針對問題要點，不要冗長或重複。
#3. 保留醫學專有名詞的英文原文（例如 tympanic membrane, otitis media）。
#4. 僅根據題目要求的項目作答，不得加入題目未要求的診斷、原因、治療或過度延伸內容。
#5. 如果問題要求列出病因，需回答『臨床症狀』和『耳鏡下不同病因的描述』（標註主要情況、罕見情況）。
#6. 如果知識片段中沒有答案，請誠實告知。
#7. 在最後面加入「此答覆為生成式AI回答不是醫生」或 "This response is generated by AI and not a doctor"。

重要：回答必須簡潔（200字以內），直接回答問題核心，避免冗長描述。"""


# ==========================================================
# 待醫師審查知識庫（獨立 Collection）檢索
# ==========================================================
def search_unreviewed_contexts(
    query: str,
    top_k: int = 3,
    disease_zh: Optional[str] = None,
) -> list[str]:
    """
    從獨立的 `knowledge_base_unreviewed` 檢索尚未經醫師審查的 PubMed/PMC 文獻片段，
    並自動加上 `[⚠️ 待醫師審查文獻 | 疾病 | PMID]` 前綴標記，避免與已審查主知識庫混淆。
    """
    existing = [c.name for c in qdrant.get_collections().collections]
    if QDRANT_UNREVIEWED_COLLECTION not in existing:
        return []

    embed_query = _translate_query_to_english(query)
    q_vec = _ollama_embed(embed_query)

    query_filter = None
    if disease_zh:
        query_filter = qmodels.Filter(
            must=[
                qmodels.FieldCondition(
                    key="disease_zh",
                    match=qmodels.MatchValue(value=disease_zh),
                )
            ]
        )

    hits = qdrant.search(
        collection_name=QDRANT_UNREVIEWED_COLLECTION,
        query_vector=qmodels.NamedVector(name="dense", vector=q_vec),
        query_filter=query_filter,
        limit=top_k,
        score_threshold=0.0,
    )

    results = []
    for hit in hits:
        payload = hit.payload or {}
        text = payload.get("text", "")
        if not text:
            continue
        pmid = payload.get("pmid", "N/A")
        dis = payload.get("disease_zh", "")
        results.append(f"[⚠️ 待醫師審查文獻 | {dis} | PMID:{pmid}] {text}")
    return results


# ==========================================================
# RAG 主流程（含動態信心閘道與自適應雙模式路由）
# ==========================================================
def rag_answer_with_trace(
    question: str,
    top_k: int = 5,
    include_unreviewed: Optional[bool] = None,
    use_confidence_gate: Optional[bool] = None,
    cascade_mode: Optional[str] = None,
):
    """
    進階 RAG 問答流程，回傳 (answer, contexts, trace)。
    - 支援 Confidence-Gated Unreviewed Fallback（僅在主庫最高信心分數 < tau 時才補撈待審查庫）
    - 支援 Adaptive Thinking / Model Cascade（低信心或複雜題自動升級深度推理或切換備援模型）
    """
    cfg = get_confidence_gate_config()
    records = search_context_records(question, top_k)
    ctxs = [rec["text"] for rec in records]

    gate_enabled = cfg["gate_unreviewed_enabled"] if use_confidence_gate is None else use_confidence_gate
    force_unreviewed = INCLUDE_UNREVIEWED_KB if include_unreviewed is None else include_unreviewed
    gate_triggered, top_score, score_type = should_fallback_unreviewed(records)

    unreviewed_used = False
    if force_unreviewed or (gate_enabled and gate_triggered):
        unreviewed_ctxs = search_unreviewed_contexts(question, top_k=max(2, top_k // 2))
        if unreviewed_ctxs:
            ctxs = ctxs + unreviewed_ctxs
            unreviewed_used = True

    route_info = select_generation_route(
        question=question,
        records=records,
        default_model=LLM_MODEL,
        default_think=LLM_THINK,
        cascade_mode=cascade_mode,
    )

    if not ctxs:
        print(f"[RAG Warning] 未找到相關知識片段，問題: '{question[:100]}'")

    prompt = build_prompt(question, ctxs)
    answer = _ollama_generate(
        prompt,
        model=route_info["target_model"],
        think=route_info["target_think"],
    )

    trace = {
        "top_confidence": round(top_score, 4),
        "confidence_type": score_type,
        "confidence_gate_enabled": gate_enabled,
        "confidence_gate_triggered": gate_triggered,
        "unreviewed_kb_used": unreviewed_used,
        "generation_route": route_info,
    }
    return answer, ctxs, trace


def rag_answer(question: str, top_k: int = 5, include_unreviewed: Optional[bool] = None):
    """
    RAG 問答主流程（向後相容介面）
    """
    answer, ctxs, _ = rag_answer_with_trace(
        question=question,
        top_k=top_k,
        include_unreviewed=include_unreviewed,
    )
    return answer, ctxs
