"""
Plot publication-ready 2x2 grid of 3x3 PubMedQA Confusion Matrices
(gemma3:12b vs medgemma2:e4b, No-RAG vs With-RAG) and export CSV summary.
"""

import csv
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
JSON_PATH = os.path.join(REPO_ROOT, "backend", "api-server-ollama2rag", "ragas_eval", "results", "pubmedqa_cm_benchmark.json")
OUT_DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    with open(JSON_PATH, encoding="utf-8") as f:
        data = json.load(f)

    labels = data["labels"]
    panels = [
        ("gemma3:12b__no_rag_closedbook", "gemma3:12b (No-RAG / Closed-Book)"),
        ("medgemma2:e4b__no_rag_closedbook", "medgemma2:e4b (No-RAG / Closed-Book)"),
        ("gemma3:12b__with_rag_context", "gemma3:12b (With-RAG Context)"),
        ("medgemma2:e4b__with_rag_context", "medgemma2:e4b (With-RAG Context)"),
    ]

    # Export CSV summary
    with open(os.path.join(OUT_DIR, "pubmedqa_cm_summary.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["run", "model", "use_context", "accuracy", "macro_f1", "weighted_f1", "yes_f1", "no_f1", "maybe_f1", "avg_latency_ms"])
        for key, _ in panels:
            r = data["runs"][key]
            m = r["metrics"]
            w.writerow([
                key,
                r["model"],
                r["use_context"],
                m["accuracy"],
                m["macro_f1"],
                m["weighted_f1"],
                m["per_class"]["yes"]["f1"],
                m["per_class"]["no"]["f1"],
                m["per_class"]["maybe"]["f1"],
                m["avg_latency_ms"],
            ])

    # Plot 2x2 grid of 3x3 confusion matrices
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 9.0), dpi=220)
    vmax = max(max(max(row) for row in data["runs"][k]["metrics"]["confusion_matrix"]) for k, _ in panels)

    for ax, (key, title) in zip(axes.flat, panels):
        m = data["runs"][key]["metrics"]
        cm = np.array(m["confusion_matrix"])
        im = ax.imshow(cm, interpolation="nearest", cmap="Blues", vmin=0, vmax=vmax)
        ax.set_title(
            f"{title}\nAcc={m['accuracy']*100:.1f}% | Macro-F1={m['macro_f1']*100:.1f}% | {m['avg_latency_ms']:.0f}ms",
            fontsize=10,
            pad=8,
        )
        tick_marks = np.arange(len(labels))
        ax.set_xticks(tick_marks)
        ax.set_xticklabels(labels, fontsize=9.5)
        ax.set_yticks(tick_marks)
        ax.set_yticklabels(labels, fontsize=9.5)
        ax.set_xlabel("Predicted Label", fontsize=9.5)
        ax.set_ylabel("Ground-Truth Label", fontsize=9.5)

        thresh = vmax * 0.52
        for i in range(cm.shape[0]):
            row_sum = cm[i].sum()
            for j in range(cm.shape[1]):
                pct = (cm[i, j] / row_sum * 100) if row_sum > 0 else 0.0
                ax.text(
                    j,
                    i,
                    f"{cm[i, j]}\n({pct:.0f}%)",
                    ha="center",
                    va="center",
                    color="white" if cm[i, j] > thresh else "#0f172a",
                    fontsize=9.5,
                    fontweight="bold" if i == j else "normal",
                )

    fig.suptitle("PubMedQA (N=50) 3x3 Confusion Matrices: gemma3:12b vs medgemma2:e4b", fontsize=12.5, fontweight="bold", y=0.98)
    plt.tight_layout(rect=[0, 0, 1, 0.95])
    out_png = os.path.join(OUT_DIR, "pubmedqa_confusion_matrices.png")
    plt.savefig(out_png)
    plt.close()
    print("Saved:", out_png)


if __name__ == "__main__":
    main()
