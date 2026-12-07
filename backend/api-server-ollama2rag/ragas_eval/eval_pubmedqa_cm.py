"""
PubMedQA 3x3 混淆矩陣基準評測腳本（Docker Linux Ollama 環境）
比較 gemma3:12b vs medgemma2:e4b 在：
  - Closed-book (無 RAG / 無文獻上下文)
  - With-Context (有 PubMed 檢索文獻上下文)
四組配置於 50 題 PubMedQA（yes / no / maybe）之：
  - 3x3 混淆矩陣
  - Accuracy, Macro-F1, Weighted-F1, Per-class Precision/Recall/F1
  - 平均推論延遲與吞吐量
"""

import json
import os
import re
import statistics
import time
from datetime import datetime
import requests


OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434/api/generate")
DATASET_PATH = os.getenv("PUBMEDQA_DATASET", "/ragas_eval/pubmedqa/data/pubmedqa_testset.json")
OUTPUT_PATH = os.getenv("PUBMEDQA_OUTPUT", "/ragas_eval/results/pubmedqa_cm_benchmark.json")

LABELS = ["yes", "no", "maybe"]
MODELS = [
    ("gemma3:12b", False),
    ("medgemma2:e4b", True),
]


def call_ollama(model: str, supports_think: bool, prompt: str) -> dict:
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": 32,
            "num_ctx": 4096,
        },
    }
    if supports_think:
        payload["think"] = False
    t0 = time.time()
    r = requests.post(OLLAMA_URL, json=payload, timeout=120)
    r.raise_for_status()
    dt_ms = round((time.time() - t0) * 1000, 1)
    j = r.json()
    return {
        "raw": (j.get("response") or "").strip(),
        "latency_ms": dt_ms,
    }


def parse_decision(raw: str) -> str:
    text = (raw or "").strip().lower()
    # Look for explicit first token or keyword
    first_word = re.split(r"[\s\.,:;!?\n]+", text)[0] if text else ""
    if first_word in LABELS:
        return first_word
    # Fallback regex search
    m = re.search(r"\b(yes|no|maybe)\b", text)
    if m:
        return m.group(1)
    return "maybe"  # conservative fallback if unparseable


def build_prompt(question: str, contexts: list, use_context: bool) -> str:
    if use_context:
        ctx_str = "\n".join(contexts)
        return (
            "You are a clinical researcher. Based ONLY on the following PubMed abstract excerpts, "
            "answer the research question with strictly ONE word: 'yes', 'no', or 'maybe'.\n"
            "Do not output any explanation or punctuation.\n\n"
            f"Abstract Context:\n{ctx_str}\n\n"
            f"Question: {question}\n"
            "Answer (yes/no/maybe):"
        )
    return (
        "You are a clinical researcher. Based on your medical knowledge, "
        "answer the following biomedical research question with strictly ONE word: 'yes', 'no', or 'maybe'.\n"
        "Do not output any explanation or punctuation.\n\n"
        f"Question: {question}\n"
        "Answer (yes/no/maybe):"
    )


def compute_metrics(y_true: list, y_pred: list) -> dict:
    idx = {lbl: i for i, lbl in enumerate(LABELS)}
    cm = [[0, 0, 0] for _ in range(3)]
    for t, p in zip(y_true, y_pred):
        cm[idx[t]][idx[p]] += 1

    total = len(y_true)
    correct = sum(cm[i][i] for i in range(3))
    accuracy = correct / total if total else 0.0

    per_class = {}
    f1s = []
    weighted_f1_sum = 0.0
    for i, lbl in enumerate(LABELS):
        tp = cm[i][i]
        fp = sum(cm[r][i] for r in range(3)) - tp
        fn = sum(cm[i][c] for c in range(3)) - tp
        support = sum(cm[i])
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        per_class[lbl] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "support": support,
        }
        f1s.append(f1)
        weighted_f1_sum += f1 * support

    return {
        "labels": LABELS,
        "confusion_matrix": cm,
        "accuracy": round(accuracy, 4),
        "macro_f1": round(sum(f1s) / 3.0, 4),
        "weighted_f1": round(weighted_f1_sum / total, 4) if total else 0.0,
        "per_class": per_class,
        "n_samples": total,
    }


def main():
    with open(DATASET_PATH, encoding="utf-8") as f:
        data = json.load(f)

    results = {
        "timestamp": datetime.now().isoformat(),
        "dataset": DATASET_PATH,
        "n_samples": len(data),
        "labels": LABELS,
        "runs": {},
    }

    for model, supports_think in MODELS:
        # Warmup
        _ = call_ollama(model, supports_think, "Answer yes.")
        for use_context in (False, True):
            mode_name = "with_rag_context" if use_context else "no_rag_closedbook"
            run_key = f"{model}__{mode_name}"
            print(f"\n=== Running {run_key} ({len(data)} samples) ===")

            y_true, y_pred, latencies, details = [], [], [], []
            for idx, item in enumerate(data, start=1):
                gt = item["pubmedqa_meta"]["final_decision"].strip().lower()
                prompt = build_prompt(item["question"], item.get("contexts", []), use_context)
                res = call_ollama(model, supports_think, prompt)
                pred = parse_decision(res["raw"])
                y_true.append(gt)
                y_pred.append(pred)
                latencies.append(res["latency_ms"])
                details.append({
                    "index": idx,
                    "gt": gt,
                    "pred": pred,
                    "raw": res["raw"],
                    "correct": gt == pred,
                    "latency_ms": res["latency_ms"],
                })

            metrics = compute_metrics(y_true, y_pred)
            metrics["avg_latency_ms"] = round(statistics.mean(latencies), 1)
            print(
                f"  Accuracy={metrics['accuracy']*100:.2f}% | "
                f"Macro-F1={metrics['macro_f1']*100:.2f}% | "
                f"Avg Latency={metrics['avg_latency_ms']} ms"
            )
            print(f"  CM (rows=gt yes/no/maybe, cols=pred yes/no/maybe): {metrics['confusion_matrix']}")
            results["runs"][run_key] = {
                "model": model,
                "use_context": use_context,
                "metrics": metrics,
                "details": details,
            }

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved PubMedQA CM benchmark to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
