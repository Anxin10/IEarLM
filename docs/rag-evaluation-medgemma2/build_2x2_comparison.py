"""
Generate 2x2 Factorial RAGAS + Latency Comparison Chart & CSV:
  - Stage 0 : gemma3:12b (Base KB)
  - Stage 1 : medgemma2:e4b (Base KB)
  - Stage 2A: gemma3:12b + ENT Glossary + Unreviewed KB
  - Stage 2B: medgemma2:e4b + ENT Glossary + Unreviewed KB
"""

import csv
import json
import os
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RES_DIR = os.path.join(REPO_ROOT, "backend", "api-server-ollama2rag", "ragas_eval", "results")
OUT_DIR = os.path.dirname(os.path.abspath(__file__))

STAGES = [
    ("Stage 0: gemma3:12b (Base)", "eval_linux_gemma3_12b.json", "#94a3b8"),
    ("Stage 2A: gemma3:12b (+Glossary+NewKB)", "eval_linux_gemma3_glossary_unrev.json", "#475569"),
    ("Stage 1: medgemma2:e4b (Base)", "eval_linux_medgemma2_e4b.json", "#60a5fa"),
    ("Stage 2B: medgemma2:e4b (+Glossary+NewKB)", "eval_linux_medgemma2_glossary_unrev.json", "#1d4ed8"),
]

METRICS = [
    ("llm_context_precision_with_reference", "Context\nPrecision", "higher"),
    ("context_recall", "Context\nRecall", "higher"),
    ("faithfulness", "Faithfulness", "higher"),
    ("answer_relevancy", "Answer\nRelevancy", "higher"),
    ("factual_correctness(mode=f1)", "Factual\nCorrect (F1)", "higher"),
    ("noise_sensitivity(mode=relevant)", "Noise Sens.\n(lower=better)", "lower"),
]


def main():
    loaded = []
    for label, fname, color in STAGES:
        data = json.load(open(os.path.join(RES_DIR, fname), encoding="utf-8"))
        pq = data["per_question"]
        ret_ms = statistics.mean(q.get("retrieval_time_ms", 0) for q in pq)
        gen_ms = statistics.mean(q.get("generation_time_ms", 0) for q in pq)
        tot_ms = ret_ms + gen_ms
        loaded.append({
            "label": label,
            "color": color,
            "scores": data["scores"],
            "ret_ms": round(ret_ms, 1),
            "gen_ms": round(gen_ms, 1),
            "tot_ms": round(tot_ms, 1),
        })

    print("=== 2x2 FACTORIAL SUMMARY ===")
    for item in loaded:
        s = item["scores"]
        print(
            f"{item['label']:45s} | "
            f"Prec={s.get('llm_context_precision_with_reference',0)*100:5.2f}% "
            f"Rec={s.get('context_recall',0)*100:5.2f}% "
            f"Faith={s.get('faithfulness',0)*100:5.2f}% "
            f"Rel={s.get('answer_relevancy',0)*100:5.2f}% "
            f"F1={s.get('factual_correctness(mode=f1)',0)*100:5.2f}% "
            f"Noise={s.get('noise_sensitivity(mode=relevant)',0)*100:5.2f}% | "
            f"Ret={item['ret_ms']/1000:.2f}s Gen={item['gen_ms']/1000:.2f}s Tot={item['tot_ms']/1000:.2f}s"
        )

    # Save CSV
    csv_path = os.path.join(OUT_DIR, "factorial_2x2_summary.csv")
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["stage", "context_precision", "context_recall", "faithfulness", "answer_relevancy", "factual_correctness_f1", "noise_sensitivity", "avg_ret_ms", "avg_gen_ms", "avg_tot_ms"])
        for item in loaded:
            s = item["scores"]
            w.writerow([
                item["label"],
                s.get("llm_context_precision_with_reference", 0),
                s.get("context_recall", 0),
                s.get("faithfulness", 0),
                s.get("answer_relevancy", 0),
                s.get("factual_correctness(mode=f1)", 0),
                s.get("noise_sensitivity(mode=relevant)", 0),
                item["ret_ms"],
                item["gen_ms"],
                item["tot_ms"],
            ])

    # Plot 2x2 RAGAS comparison
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    fig, ax = plt.subplots(figsize=(12, 5.6), dpi=220)
    x = np.arange(len(METRICS))
    w_bar = 0.19
    offsets = [-1.5 * w_bar, -0.5 * w_bar, 0.5 * w_bar, 1.5 * w_bar]

    for item, off in zip(loaded, offsets):
        vals = [item["scores"].get(k, 0) * 100 for k, _, _ in METRICS]
        bars = ax.bar(x + off, vals, w_bar, label=item["label"], color=item["color"])
        for bar in bars:
            h = bar.get_height()
            ax.annotate(f"{h:.1f}", xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=7.2)

    ax.set_ylabel("Score (%)")
    ax.set_title("iEarLM 2x2 Factorial RAG Comparison: Model (gemma3 vs medgemma2) x Enhancement (+Glossary +24 Unreviewed Papers)")
    ax.set_xticks(x)
    ax.set_xticklabels([m[1] for m in METRICS], fontsize=9.5)
    ax.set_ylim(0, 112)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend(loc="upper right", fontsize=8.5, ncol=2)
    plt.tight_layout()
    out_png = os.path.join(OUT_DIR, "factorial_2x2_ragas.png")
    plt.savefig(out_png)
    plt.close()
    print("\nSaved:", out_png, "and", csv_path)


if __name__ == "__main__":
    main()
