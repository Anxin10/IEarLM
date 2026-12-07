"""
Generate complete 3x2 Ablation Study (6 runs) Chart & CSV:
  Models: gemma3:12b vs medgemma2:e4b
  Configs: Base | Base + ENT Glossary | Base + ENT Glossary + Unreviewed KB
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

RUNS = [
    ("gemma3:12b | Base", "eval_linux_gemma3_12b.json", "#cbd5e1"),
    ("gemma3:12b | Base+Glossary", "eval_linux_gemma3_base_glossary.json", "#64748b"),
    ("gemma3:12b | Base+Glossary+NewKB", "eval_linux_gemma3_glossary_unrev.json", "#1e293b"),
    ("medgemma2:e4b | Base", "eval_linux_medgemma2_e4b.json", "#93c5fd"),
    ("medgemma2:e4b | Base+Glossary", "eval_linux_medgemma2_base_glossary.json", "#2563eb"),
    ("medgemma2:e4b | Base+Glossary+NewKB", "eval_linux_medgemma2_glossary_unrev.json", "#1e3a8a"),
]

METRICS = [
    ("llm_context_precision_with_reference", "Context\nPrecision"),
    ("context_recall", "Context\nRecall"),
    ("faithfulness", "Faithfulness"),
    ("answer_relevancy", "Answer\nRelevancy"),
    ("factual_correctness(mode=f1)", "Factual\nCorrect (F1)"),
    ("noise_sensitivity(mode=relevant)", "Noise Sens.\n(lower=better)"),
]


def main():
    loaded = []
    for label, fname, color in RUNS:
        data = json.load(open(os.path.join(RES_DIR, fname), encoding="utf-8"))
        pq = data["per_question"]
        ret_ms = statistics.mean(q.get("retrieval_time_ms", 0) for q in pq)
        gen_ms = statistics.mean(q.get("generation_time_ms", 0) for q in pq)
        loaded.append({
            "label": label,
            "color": color,
            "scores": data["scores"],
            "ret_ms": round(ret_ms, 1),
            "gen_ms": round(gen_ms, 1),
            "tot_ms": round(ret_ms + gen_ms, 1),
        })

    print("=== COMPLETE 3x2 ABLATION SUMMARY ===")
    for item in loaded:
        s = item["scores"]
        print(
            f"{item['label']:38s} | "
            f"Prec={s.get('llm_context_precision_with_reference',0)*100:5.2f}% "
            f"Rec={s.get('context_recall',0)*100:5.2f}% "
            f"Faith={s.get('faithfulness',0)*100:5.2f}% "
            f"Rel={s.get('answer_relevancy',0)*100:5.2f}% "
            f"F1={s.get('factual_correctness(mode=f1)',0)*100:5.2f}% "
            f"Noise={s.get('noise_sensitivity(mode=relevant)',0)*100:5.2f}% | "
            f"Ret={item['ret_ms']/1000:.2f}s Gen={item['gen_ms']/1000:.2f}s Tot={item['tot_ms']/1000:.2f}s"
        )

    # Save CSV
    csv_path = os.path.join(OUT_DIR, "ablation_3x2_summary.csv")
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["config", "context_precision", "context_recall", "faithfulness", "answer_relevancy", "factual_correctness_f1", "noise_sensitivity", "avg_ret_ms", "avg_gen_ms", "avg_tot_ms"])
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

    # Plot 3x2 Ablation Chart
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    fig, ax = plt.subplots(figsize=(13.5, 5.8), dpi=220)
    x = np.arange(len(METRICS))
    w_bar = 0.13
    offsets = [(i - 2.5) * w_bar for i in range(6)]

    for item, off in zip(loaded, offsets):
        vals = [item["scores"].get(k, 0) * 100 for k, _ in METRICS]
        bars = ax.bar(x + off, vals, w_bar, label=item["label"], color=item["color"])
        for bar in bars:
            h = bar.get_height()
            ax.annotate(f"{h:.1f}", xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=6.4, rotation=90)

    ax.set_ylabel("Score (%)")
    ax.set_title("iEarLM 3x2 Ablation Study: Base vs Base+Glossary vs Base+Glossary+NewKB (gemma3:12b vs medgemma2:e4b)")
    ax.set_xticks(x)
    ax.set_xticklabels([m[1] for m in METRICS], fontsize=9.5)
    ax.set_ylim(0, 115)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend(loc="upper right", fontsize=8.0, ncol=2)
    plt.tight_layout()
    out_png = os.path.join(OUT_DIR, "ablation_3x2_ragas.png")
    plt.savefig(out_png)
    plt.close()
    print("\nSaved:", out_png, "and", csv_path)


if __name__ == "__main__":
    main()
