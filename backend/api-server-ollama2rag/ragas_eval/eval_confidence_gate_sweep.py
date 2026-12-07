"""
Experiment A: Confidence-Gated Unreviewed Fallback Threshold Sweep (Linux Docker)
10 題混合耳科測試集：
  - 5 題 In-Domain（耳膜穿孔：主庫已高度覆蓋，不應觸發待審查庫）
  - 5 題 New-Disease（中耳通氣管、成人 OME、耳膜內縮、萎縮性疤痕：主庫較弱、待審查庫有核心指引）
記錄每題在主庫與待審查庫的 Jina Reranker v2 分數，並掃描門檻 tau 計算：
  In-Domain Noise-Free Rate、New-Disease Fallback Recall 與 Gate F1。
"""

import json
import os
import sys
import time
from datetime import datetime

sys.path.insert(0, "/app")
import rag_pipeline
from adaptive_router import extract_top_confidence


MIXED_QUERIES = [
    # 5 In-Domain (Main KB strong -> ideal fallback = False)
    {"id": "M1", "domain": "main_kb", "disease": "耳膜破洞", "question": "耳膜破洞（tympanic membrane perforation）患者常見的臨床症狀為何？在耳鏡檢查下可能出現哪些不同樣態？"},
    {"id": "M2", "domain": "main_kb", "disease": "耳膜破洞", "question": "耳膜破洞如何影響聲音傳導？在純音聽力圖（pure tone audiogram）上通常會呈現什麼特徵？"},
    {"id": "M3", "domain": "main_kb", "disease": "耳膜破洞", "question": "若病人出現急性鼓膜穿孔，最可能的診斷為何？常見原因有哪些？在急性期應如何處置與衛教？"},
    {"id": "M4", "domain": "main_kb", "disease": "耳膜破洞", "question": "慢性耳膜穿孔若長期未治療可能產生哪些併發症？臨床上應如何監測與預防？"},
    {"id": "M5", "domain": "main_kb", "disease": "耳膜破洞", "question": "一名患者洗澡時耳朵進水後立即出現耳鳴與聽力下降，耳鏡檢查發現鼓膜前下象限小穿孔且周圍無明顯紅腫。最可能診斷為何？急性期應如何處置與衛教？"},
    # 5 New-Disease (Unreviewed KB strong -> ideal fallback = True)
    {"id": "U1", "domain": "unreviewed_kb", "disease": "中耳通氣管", "question": "兒童放置中耳通氣管（tympanostomy tube）後出現急性耳漏，臨床隨機對照試驗建議的首選治療方式為何？"},
    {"id": "U2", "domain": "unreviewed_kb", "disease": "中耳積水", "question": "成人新發單側中耳積水（adult-onset otitis media with effusion）是否必須安排鼻咽內視鏡檢查（nasopharyngoscopy）？"},
    {"id": "U3", "domain": "unreviewed_kb", "disease": "耳膜內縮", "question": "耳膜後上象限內縮（posterosuperior pars tensa retraction）採取觀察等待策略的自然病程與併發症為何？"},
    {"id": "U4", "domain": "unreviewed_kb", "disease": "萎縮性疤痕", "question": "萎縮性疤痕（atrophic / monomeric tympanic membrane）在鼓室圖檢查與聽力評估上會有何異常？是否需要介入治療？"},
    {"id": "U5", "domain": "unreviewed_kb", "disease": "中耳通氣管", "question": "兒童中耳通氣管術後管理（Yo-IFOS 共識與臨床指引）對游泳防水與術後追蹤有何建議？"},
]


def main():
    print(f"[GateSweep] Reranker enabled={rag_pipeline.is_reranker_enabled()}")
    records_out = []

    for item in MIXED_QUERIES:
        q = item["question"]
        t0 = time.time()
        main_recs = rag_pipeline.search_context_records(q, top_k=5)
        main_ms = round((time.time() - t0) * 1000, 1)
        main_top, score_type = extract_top_confidence(main_recs)

        # Also score unreviewed KB top-3 with Jina Reranker for comparison
        unrev_texts = rag_pipeline.search_unreviewed_contexts(q, top_k=3)
        unrev_top = 0.0
        if unrev_texts and rag_pipeline.is_reranker_enabled():
            scores = rag_pipeline.reranker_model.predict([[q, t] for t in unrev_texts])
            unrev_top = float(max(scores))

        print(f"  {item['id']} ({item['domain']:13s} | {item['disease']}): main_top={main_top:.4f} vs unrev_top={unrev_top:.4f} ({main_ms}ms)")
        records_out.append({
            **item,
            "main_top_score": round(main_top, 4),
            "unrev_top_score": round(unrev_top, 4),
            "score_type": score_type,
            "main_retrieval_ms": main_ms,
        })

    thresholds = [0.0, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.60, 0.70, 1.0]
    sweep = []
    for tau in thresholds:
        tp = sum(1 for r in records_out if r["domain"] == "unreviewed_kb" and r["main_top_score"] < tau)
        fn = sum(1 for r in records_out if r["domain"] == "unreviewed_kb" and r["main_top_score"] >= tau)
        fp = sum(1 for r in records_out if r["domain"] == "main_kb" and r["main_top_score"] < tau)
        tn = sum(1 for r in records_out if r["domain"] == "main_kb" and r["main_top_score"] >= tau)
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        noise_free = tn / (tn + fp) if (tn + fp) else 0.0
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        f1 = (2 * prec * recall / (prec + recall)) if (prec + recall) else 0.0
        sweep.append({
            "tau": tau,
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "fallback_recall": round(recall, 4),
            "in_domain_noise_free": round(noise_free, 4),
            "gate_precision": round(prec, 4),
            "gate_f1": round(f1, 4),
        })

    out_path = "/ragas_eval/results/confidence_gate_sweep.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "timestamp": datetime.now().isoformat(),
            "queries": records_out,
            "sweep": sweep,
        }, f, ensure_ascii=False, indent=2)
    print(f"\n[GateSweep] Saved to {out_path}")


if __name__ == "__main__":
    main()
