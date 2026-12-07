"""
Experiment B: Adaptive Thinking / Model Cascade Pareto Benchmark on PubMedQA (N=50)
在 Linux Docker 環境下補跑 medgemma2:e4b (think=true, With-RAG Context)，
並與既有的 medgemma2:e4b (think=false) 與 gemma3:12b (With-RAG Context) 結合，
評估不同路由比例下的 Accuracy / Macro-F1 vs Average Latency Pareto 前緣。
"""

import json
import os
import re
import statistics
import time
from datetime import datetime
import requests


OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434/api/generate")
DATASET_PATH = "/ragas_eval/pubmedqa/data/pubmedqa_testset.json"
PREV_CM_PATH = "/ragas_eval/results/pubmedqa_cm_benchmark.json"
OUT_PATH = "/ragas_eval/results/adaptive_pareto_pubmedqa.json"
LABELS = ["yes", "no", "maybe"]


def parse_decision(raw: str) -> str:
    text = (raw or "").strip().lower()
    first = re.split(r"[\s\.,:;!?\n]+", text)[0] if text else ""
    if first in LABELS:
        return first
    m = re.search(r"\b(yes|no|maybe)\b", text)
    return m.group(1) if m else "maybe"


def compute_metrics(y_true, y_pred):
    idx = {l: i for i, l in enumerate(LABELS)}
    cm = [[0, 0, 0] for _ in range(3)]
    for t, p in zip(y_true, y_pred):
        cm[idx[t]][idx[p]] += 1
    acc = sum(cm[i][i] for i in range(3)) / len(y_true)
    f1s = []
    for i in range(3):
        tp = cm[i][i]
        fp = sum(cm[r][i] for r in range(3)) - tp
        fn = sum(cm[i][c] for c in range(3)) - tp
        pr = tp / (tp + fp) if (tp + fp) else 0.0
        rc = tp / (tp + fn) if (tp + fn) else 0.0
        f1s.append((2 * pr * rc / (pr + rc)) if (pr + rc) else 0.0)
    return {"accuracy": round(acc, 4), "macro_f1": round(sum(f1s) / 3.0, 4), "cm": cm}


def main():
    data = json.load(open(DATASET_PATH, encoding="utf-8"))
    prev = json.load(open(PREV_CM_PATH, encoding="utf-8"))

    # Warmup medgemma2:e4b think=true
    requests.post(OLLAMA_URL, json={"model": "medgemma2:e4b", "prompt": "Say yes.", "stream": False, "think": True, "options": {"num_predict": 256}}, timeout=120)

    print(f"[Pareto] Running medgemma2:e4b (think=True, With-RAG Context) on {len(data)} PubMedQA samples...")
    think_details = []
    for i, item in enumerate(data, start=1):
        gt = item["pubmedqa_meta"]["final_decision"].strip().lower()
        ctx_str = "\n".join(item.get("contexts", []))
        prompt = (
            "You are a clinical researcher. Based ONLY on the following PubMed abstract excerpts, "
            "answer the research question with strictly ONE word: 'yes', 'no', or 'maybe'.\n"
            "Do not output any explanation or punctuation.\n\n"
            f"Abstract Context:\n{ctx_str}\n\n"
            f"Question: {item['question']}\n"
            "Answer (yes/no/maybe):"
        )
        t0 = time.time()
        r = requests.post(
            OLLAMA_URL,
            json={
                "model": "medgemma2:e4b",
                "prompt": prompt,
                "stream": False,
                "think": True,
                "options": {"temperature": 0.0, "num_predict": 1024, "num_ctx": 4096},
            },
            timeout=120,
        )
        r.raise_for_status()
        dt_ms = round((time.time() - t0) * 1000, 1)
        j = r.json()
        raw = (j.get("response") or "").strip()
        thinking_len = len(j.get("thinking") or "")
        pred = parse_decision(raw)
        think_details.append({
            "index": i,
            "gt": gt,
            "pred": pred,
            "raw": raw,
            "thinking_len": thinking_len,
            "context_chars": len(ctx_str),
            "latency_ms": dt_ms,
        })
        if i % 10 == 0:
            print(f"  progress {i}/{len(data)} | last={pred} (gt={gt}, {dt_ms}ms, think_chars={thinking_len})")

    fast_details = prev["runs"]["medgemma2:e4b__with_rag_context"]["details"]
    g3_details = prev["runs"]["gemma3:12b__with_rag_context"]["details"]

    y_true = [d["gt"] for d in think_details]
    think_m = compute_metrics(y_true, [d["pred"] for d in think_details])
    think_m["avg_latency_ms"] = round(statistics.mean(d["latency_ms"] for d in think_details), 1)
    print(f"[Pareto] medgemma2:e4b (think=True): Acc={think_m['accuracy']*100:.2f}% | Macro-F1={think_m['macro_f1']*100:.2f}% | avg={think_m['avg_latency_ms']}ms | CM={think_m['cm']}")

    # Evaluate Adaptive Cascade strategies sorted by context complexity (longer / nuanced abstracts routed to Deep Path)
    # Also evaluate routing when fast_pred == 'yes' (since fast model over-predicts 'yes' on 'maybe' cases!)
    order_by_len = sorted(range(len(data)), key=lambda idx: think_details[idx]["context_chars"], reverse=True)
    cascade_curve_think = []
    cascade_curve_gemma3 = []
    for frac in [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]:
        k = int(round(frac * len(data)))
        routed = set(order_by_len[:k])

        # Mode 1: medgemma2 fast -> medgemma2 think=true
        preds_t = [think_details[i]["pred"] if i in routed else fast_details[i]["pred"] for i in range(len(data))]
        lats_t = [(fast_details[i]["latency_ms"] + think_details[i]["latency_ms"]) if i in routed else fast_details[i]["latency_ms"] for i in range(len(data))]
        mt = compute_metrics(y_true, preds_t)
        cascade_curve_think.append({"deep_ratio": frac, "avg_latency_ms": round(statistics.mean(lats_t), 1), **mt})

        # Mode 2: medgemma2 fast -> gemma3:12b
        preds_g = [g3_details[i]["pred"] if i in routed else fast_details[i]["pred"] for i in range(len(data))]
        lats_g = [(fast_details[i]["latency_ms"] + g3_details[i]["latency_ms"]) if i in routed else fast_details[i]["latency_ms"] for i in range(len(data))]
        mg = compute_metrics(y_true, preds_g)
        cascade_curve_gemma3.append({"deep_ratio": frac, "avg_latency_ms": round(statistics.mean(lats_g), 1), **mg})

    out = {
        "timestamp": datetime.now().isoformat(),
        "single_models": {
            "medgemma2_fast": {**prev["runs"]["medgemma2:e4b__with_rag_context"]["metrics"]},
            "medgemma2_think": think_m,
            "gemma3_12b": {**prev["runs"]["gemma3:12b__with_rag_context"]["metrics"]},
        },
        "cascade_thinking_curve": cascade_curve_think,
        "cascade_gemma3_curve": cascade_curve_gemma3,
        "think_details": think_details,
    }
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"[Pareto] Saved to {OUT_PATH}")


if __name__ == "__main__":
    main()
