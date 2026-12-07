"""
信心感知自適應醫療 RAG 路由模組（Confidence-Aware Adaptive Medical RAG）

整合兩項核心機制：
  1. 動態信心閘道（Confidence-Gated Unreviewed Fallback）：
     依據主庫 Jina Reranker v2 最高相關性分數 s_max 與門檻 tau_kb 比較：
       - s_max >= tau_kb：主庫已有高信心文獻 → 不觸發待審查庫，避免雜訊污染。
       - s_max <  tau_kb：主庫覆蓋不足（如新疾病：中耳通氣管、萎縮性疤痕、耳膜內縮）
                          → 自動觸發 knowledge_base_unreviewed 補撈，並保留 [⚠️ 待醫師審查] 標記。

  2. 自適應雙模式路由（Adaptive Thinking / Model Cascade）：
     依據檢索信心分數 s_max 與問題臨床複雜度，動態選擇推論路徑：
       - Fast Path：medgemma2:e4b (think=false)，低延遲（~1.5–2.5s）。
       - Deep Path：低信心或複雜鑑別題時，依 ADAPTIVE_CASCADE_MODE 自動切換：
           * "thinking"      → medgemma2:e4b (think=true) 深度臨床推理
           * "model_cascade" → 升級至 CASCADE_FALLBACK_MODEL（預設 gemma3:12b）
           * "off"           → 固定使用 Fast Path
"""

import os
from typing import Any, Dict, List, Optional, Tuple


COMPLEXITY_TRIGGERS = (
    "鑑別",
    "比較",
    "差異",
    "併發症",
    "禁忌",
    "處置與衛教",
    "differential",
    "versus",
    "vs",
    "complication",
    "contraindicat",
)


def get_confidence_gate_config() -> Dict[str, Any]:
    return {
        "gate_unreviewed_enabled": os.getenv("CONFIDENCE_GATE_UNREVIEWED", "0").strip().lower()
        in {"1", "true", "yes", "on"},
        "unreviewed_threshold": float(os.getenv("UNREVIEWED_FALLBACK_THRESHOLD", "0.45")),
        "cascade_mode": os.getenv("ADAPTIVE_CASCADE_MODE", "off").strip().lower(),
        "cascade_threshold": float(os.getenv("CASCADE_CONFIDENCE_THRESHOLD", "0.40")),
        "cascade_fallback_model": os.getenv("CASCADE_FALLBACK_MODEL", "gemma3:12b").strip(),
    }


def extract_top_confidence(records: List[Dict[str, Any]]) -> Tuple[float, str]:
    """
    從檢索結果提取最高信心分數。優先採用 Jina Reranker 分數（0~1），
    若 Reranker 未啟用則回退至 Dense cosine 相似度。
    """
    if not records:
        return 0.0, "none"

    rerank_scores = [r["rerank_score"] for r in records if r.get("rerank_score") is not None]
    if rerank_scores:
        return float(max(rerank_scores)), "rerank"

    dense_scores = [r["dense_score"] for r in records if r.get("dense_score") is not None]
    if dense_scores:
        return float(max(dense_scores)), "dense"

    return 0.0, "none"


def should_fallback_unreviewed(
    records: List[Dict[str, Any]],
    threshold: Optional[float] = None,
) -> Tuple[bool, float, str]:
    """
    判斷是否應觸發待審查知識庫 Fallback。
    Returns: (triggered, top_score, score_type)
    """
    cfg = get_confidence_gate_config()
    tau = cfg["unreviewed_threshold"] if threshold is None else threshold
    top_score, score_type = extract_top_confidence(records)
    return (top_score < tau), top_score, score_type


def is_complex_clinical_query(question: str) -> bool:
    """輕量啟發式判斷：是否屬於多問句或複雜鑑別／處置問題。"""
    q = (question or "").strip()
    q_marks = q.count("？") + q.count("?")
    if q_marks >= 2:
        return True
    low = q.lower()
    return any(tok in low for tok in COMPLEXITY_TRIGGERS)


def select_generation_route(
    question: str,
    records: List[Dict[str, Any]],
    default_model: str,
    default_think: bool,
    cascade_mode: Optional[str] = None,
    confidence_threshold: Optional[float] = None,
) -> Dict[str, Any]:
    """
    決策推論路由，回傳目標模型、think 設定與完整決策軌跡。
    """
    cfg = get_confidence_gate_config()
    mode = (cascade_mode or cfg["cascade_mode"]).lower()
    tau = cfg["cascade_threshold"] if confidence_threshold is None else confidence_threshold
    top_score, score_type = extract_top_confidence(records)
    complex_q = is_complex_clinical_query(question)

    route_info = {
        "cascade_mode": mode,
        "top_score": round(top_score, 4),
        "score_type": score_type,
        "confidence_threshold": tau,
        "is_complex_query": complex_q,
        "route": "fast",
        "target_model": default_model,
        "target_think": default_think,
        "reason": "default_fast_path",
    }

    if mode == "off":
        return route_info

    low_conf = top_score < tau
    # 當 Reranker 可用時，以檢索信心分數作為主要閘道（避免多問句全部觸發）
    should_escalate = low_conf if score_type == "rerank" else (low_conf or complex_q)
    if not should_escalate:
        return route_info

    reason = "low_retrieval_confidence" if low_conf else "complex_clinical_query"
    if mode == "thinking":
        route_info.update({
            "route": "deep_thinking",
            "target_model": default_model,
            "target_think": True,
            "reason": reason,
        })
    elif mode == "model_cascade":
        route_info.update({
            "route": "deep_model_cascade",
            "target_model": cfg["cascade_fallback_model"],
            "target_think": False,
            "reason": reason,
        })
    return route_info
