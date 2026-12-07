"""
RAGAS 評估模組 — 指標定義

定義所有 RAG 評估指標，分為三層：
  - 核心指標（Core）：每次評估必跑
  - 進階指標（Advanced）：視需要啟用
  - 全量指標（All）：包含所有指標
"""

import os

from ragas.metrics import (
    Faithfulness,
    ResponseRelevancy,
    LLMContextPrecisionWithoutReference,
    LLMContextPrecisionWithReference,
    LLMContextRecall,
    NoiseSensitivity,
    ContextEntityRecall,
    FactualCorrectness,
)


def _include_entity_recall() -> bool:
    """
    ContextEntityRecall 採表層字串交集，在跨語言（繁中 GT vs 英文文獻）場景下幾乎恆為 0%，
    預設關閉以節省評估時間；若評估純英文單語資料集可設 RAGAS_INCLUDE_ENTITY_RECALL=1 開啟。
    """
    return os.getenv("RAGAS_INCLUDE_ENTITY_RECALL", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def get_core_metrics(has_ground_truth: bool = True):
    """
    取得核心指標（5 個必跑指標）

    Args:
        has_ground_truth: 測試資料是否包含 ground_truth（參考答案）
            - True:  使用 LLMContextPrecisionWithReference + LLMContextRecall
            - False: 使用 LLMContextPrecisionWithoutReference（不需要 ground_truth）

    Returns:
        list of metric instances
    """
    metrics = [
        # 1. Faithfulness — 回答是否忠於檢索到的 context（偵測幻覺）
        Faithfulness(),

        # 2. Response Relevancy — 回答是否切題
        ResponseRelevancy(),

        # 3. Noise Sensitivity — 模型是否容易被無關 context 干擾
        NoiseSensitivity(),
    ]

    if has_ground_truth:
        # 4. Context Precision — 檢索到的 context 是否精確（有 ground_truth 版本）
        metrics.append(LLMContextPrecisionWithReference())
        # 5. Context Recall — 檢索是否涵蓋所有必要資訊
        metrics.append(LLMContextRecall())
    else:
        # 無 ground_truth 時，使用不需要參考答案的版本
        metrics.append(LLMContextPrecisionWithoutReference())

    return metrics


def get_advanced_metrics():
    """
    取得進階指標（視需要啟用）

    Returns:
        list of metric instances
    """
    metrics = [
        # Factual Correctness — 答案的事實正確性（替代 Nvidia 的 Answer Accuracy）
        FactualCorrectness(),
    ]
    if _include_entity_recall():
        metrics.insert(0, ContextEntityRecall())
    return metrics


def get_retrieval_metrics(has_ground_truth: bool = True):
    """
    取得「檢索層」獨立評估指標（只評估檢索到的 contexts 品質，不依賴生成答案）
    """
    if has_ground_truth:
        metrics = [
            LLMContextPrecisionWithReference(),
            LLMContextRecall(),
        ]
        if _include_entity_recall():
            metrics.append(ContextEntityRecall())
        return metrics
    return [
        LLMContextPrecisionWithoutReference(),
    ]


def get_generation_metrics(has_ground_truth: bool = True):
    """
    取得「生成層」獨立評估指標（在固定相同 contexts 下，純粹評估 LLM 生成品質）
    """
    metrics = [
        Faithfulness(),
        ResponseRelevancy(),
    ]
    if has_ground_truth:
        metrics.append(FactualCorrectness())
        metrics.append(NoiseSensitivity())
    return metrics


def get_all_metrics(has_ground_truth: bool = True):
    """
    取得全部指標（核心 + 進階）

    Args:
        has_ground_truth: 測試資料是否包含 ground_truth

    Returns:
        list of all metric instances
    """
    return get_core_metrics(has_ground_truth) + get_advanced_metrics()


# ==========================================================
# 指標說明對照表（用於報告輸出）
# ==========================================================
METRIC_DESCRIPTIONS = {
    "faithfulness": {
        "name_zh": "忠實度",
        "name_en": "Faithfulness",
        "description": "回答是否忠實於檢索到的知識片段（context），偵測 LLM 幻覺。",
        "range": "0.0 ~ 1.0（越高越好）",
        "requires_ground_truth": False,
    },
    "response_relevancy": {
        "name_zh": "回覆相關性",
        "name_en": "Response Relevancy",
        "description": "回答是否與使用者問題相關、切題。",
        "range": "0.0 ~ 1.0（越高越好）",
        "requires_ground_truth": False,
    },
    "llm_context_precision_with_reference": {
        "name_zh": "上下文精確度（有參考）",
        "name_en": "Context Precision (with reference)",
        "description": "檢索到的 context 中有多少是真正相關的（排除雜訊），使用 ground_truth 判斷。",
        "range": "0.0 ~ 1.0（越高越好）",
        "requires_ground_truth": True,
    },
    "llm_context_precision_without_reference": {
        "name_zh": "上下文精確度（無參考）",
        "name_en": "Context Precision (without reference)",
        "description": "檢索到的 context 中有多少是與問題相關的，不需要 ground_truth。",
        "range": "0.0 ~ 1.0（越高越好）",
        "requires_ground_truth": False,
    },
    "llm_context_recall": {
        "name_zh": "上下文召回率",
        "name_en": "Context Recall",
        "description": "檢索是否涵蓋了回答問題所需的所有必要資訊。",
        "range": "0.0 ~ 1.0（越高越好）",
        "requires_ground_truth": True,
    },
    "noise_sensitivity": {
        "name_zh": "雜訊敏感度",
        "name_en": "Noise Sensitivity",
        "description": "模型是否容易被檢索到的無關 context（雜訊）干擾，產生錯誤回答。",
        "range": "0.0 ~ 1.0（越低越好 — 越不敏感越好）",
        "requires_ground_truth": True,
    },
    "context_entity_recall": {
        "name_zh": "上下文實體召回率",
        "name_en": "Context Entities Recall",
        "description": "檢索到的 context 是否包含預期答案中的關鍵醫學實體。",
        "range": "0.0 ~ 1.0（越高越好）",
        "requires_ground_truth": True,
    },
    "factual_correctness": {
        "name_zh": "事實正確性",
        "name_en": "Factual Correctness",
        "description": "回答的事實是否正確（與 ground_truth 比較）。替代 Nvidia 的 Answer Accuracy。",
        "range": "0.0 ~ 1.0（越高越好）",
        "requires_ground_truth": True,
    },
}
