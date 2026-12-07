"""
Generate publication-ready figures for:
  1. Confidence-Gated Unreviewed Fallback Threshold Sweep (confidence_gate_sweep.png)
  2. Adaptive Thinking / Model Cascade Pareto Frontier (adaptive_cascade_pareto.png)
"""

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


def main():
    gate = json.load(open(os.path.join(RES_DIR, "confidence_gate_sweep.json"), encoding="utf-8"))
    pareto = json.load(open(os.path.join(RES_DIR, "adaptive_pareto_pubmedqa.json"), encoding="utf-8"))

    print("=== [A] CONFIDENCE GATE PER-QUERY SCORES ===")
    for q in gate["queries"]:
        delta = q["unrev_top_score"] - q["main_top_score"]
        print(f"  {q['id']} ({q['domain']:13s} | {q['disease']}): main={q['main_top_score']:.4f} | unrev={q['unrev_top_score']:.4f} | delta={delta:+.4f}")

    print("\n=== [A] THRESHOLD SWEEP ===")
    for s in gate["sweep"]:
        print(f"  tau={s['tau']:.2f} | NoiseFree={s['in_domain_noise_free']*100:5.1f}% | FallbackRecall={s['fallback_recall']*100:5.1f}% | GateF1={s['gate_f1']*100:5.1f}%")

    print("\n=== [B] ADAPTIVE PARETO SUMMARY (PubMedQA N=50) ===")
    sm = pareto["single_models"]
    for name, m in sm.items():
        print(f"  Single [{name:16s}]: Acc={m['accuracy']*100:5.2f}% | Macro-F1={m['macro_f1']*100:5.2f}% | Latency={m['avg_latency_ms']:7.1f} ms")
    print("\n  Cascade (Fast medgemma2 -> Deep medgemma2 think=True):")
    for pt in pareto["cascade_thinking_curve"]:
        print(f"    deep_ratio={pt['deep_ratio']*100:5.0f}% | Acc={pt['accuracy']*100:5.2f}% | Macro-F1={pt['macro_f1']*100:5.2f}% | Latency={pt['avg_latency_ms']:7.1f} ms")

    # ----------------------------------------------------------
    # Figure 1: Confidence-Gate Threshold Sweep + Per-Query Margin
    # ----------------------------------------------------------
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.8), dpi=220)

    taus = [s["tau"] for s in gate["sweep"]]
    nf = [s["in_domain_noise_free"] * 100 for s in gate["sweep"]]
    rec = [s["fallback_recall"] * 100 for s in gate["sweep"]]
    gf1 = [s["gate_f1"] * 100 for s in gate["sweep"]]

    ax1.plot(taus, nf, "o-", color="#2563eb", lw=2, label="In-Domain Noise-Free Rate (%)")
    ax1.plot(taus, rec, "s-", color="#dc2626", lw=2, label="New-Disease Fallback Recall (%)")
    ax1.plot(taus, gf1, "^--", color="#059669", lw=2, label="Gate F1 (%)")
    ax1.set_title("Confidence-Gate Threshold Sweep (Jina Reranker v2)")
    ax1.set_xlabel("Confidence Threshold tau (fallback if main_top < tau)")
    ax1.set_ylabel("Percentage (%)")
    ax1.set_ylim(-5, 108)
    ax1.grid(True, linestyle="--", alpha=0.35)
    ax1.legend(fontsize=8.5)

    q_ids = [q["id"] for q in gate["queries"]]
    main_s = [q["main_top_score"] for q in gate["queries"]]
    unrev_s = [q["unrev_top_score"] for q in gate["queries"]]
    xq = np.arange(len(q_ids))
    ax2.bar(xq - 0.18, main_s, 0.36, label="Main KB Top Rerank Score", color="#475569")
    ax2.bar(xq + 0.18, unrev_s, 0.36, label="Unreviewed KB Top Rerank Score", color="#f59e0b")
    ax2.axvline(4.5, color="#94a3b8", linestyle=":", lw=1.5)
    ax2.text(2.0, 0.92, "In-Domain (Main KB)", ha="center", fontsize=8.5, color="#334155")
    ax2.text(7.0, 0.92, "New Diseases (Unreviewed KB)", ha="center", fontsize=8.5, color="#b45309")
    ax2.set_title("Main KB vs Unreviewed KB Reranker Confidence (N=10)")
    ax2.set_ylabel("Jina Reranker v2 Score")
    ax2.set_xticks(xq)
    ax2.set_xticklabels(q_ids)
    ax2.set_ylim(0, 1.02)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.legend(fontsize=8.5)

    plt.tight_layout()
    fig1_path = os.path.join(OUT_DIR, "confidence_gate_sweep.png")
    plt.savefig(fig1_path)
    plt.close()

    # ----------------------------------------------------------
    # Figure 2: Adaptive Thinking / Model Cascade Pareto Frontier
    # ----------------------------------------------------------
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.8), dpi=220)

    c_think = pareto["cascade_thinking_curve"]
    c_g3 = pareto["cascade_gemma3_curve"]

    # Subplot 1: Macro-F1 vs Latency (Pareto Frontier!)
    ax1.plot([p["avg_latency_ms"] / 1000 for p in c_think], [p["macro_f1"] * 100 for p in c_think], "o-", color="#2563eb", lw=2.2, label="Adaptive Cascade: medgemma2 (Fast -> Think)")
    ax1.plot([p["avg_latency_ms"] / 1000 for p in c_g3], [p["macro_f1"] * 100 for p in c_g3], "s--", color="#64748b", lw=1.8, label="Model Cascade: medgemma2 -> gemma3:12b")
    for p in c_think:
        ax1.annotate(f"{int(p['deep_ratio']*100)}%", xy=(p["avg_latency_ms"] / 1000, p["macro_f1"] * 100), xytext=(4, 4), textcoords="offset points", fontsize=8, color="#1d4ed8")
    ax1.scatter([sm["gemma3_12b"]["avg_latency_ms"] / 1000], [sm["gemma3_12b"]["macro_f1"] * 100], s=90, marker="D", color="#dc2626", zorder=5, label="Single gemma3:12b (1.85s, 50.2%)")
    ax1.set_title("Pareto Curve: Macro-F1 vs Average Latency (PubMedQA N=50)")
    ax1.set_xlabel("Average Latency per Query (seconds, lower is better)")
    ax1.set_ylabel("Macro-F1 (%)")
    ax1.grid(True, linestyle="--", alpha=0.35)
    ax1.legend(fontsize=8, loc="lower right")

    # Subplot 2: Accuracy vs Latency
    ax2.plot([p["avg_latency_ms"] / 1000 for p in c_think], [p["accuracy"] * 100 for p in c_think], "o-", color="#2563eb", lw=2.2, label="Adaptive Cascade: medgemma2 (Fast -> Think)")
    ax2.plot([p["avg_latency_ms"] / 1000 for p in c_g3], [p["accuracy"] * 100 for p in c_g3], "s--", color="#64748b", lw=1.8, label="Model Cascade: medgemma2 -> gemma3:12b")
    for p in c_think:
        ax2.annotate(f"{int(p['deep_ratio']*100)}%", xy=(p["avg_latency_ms"] / 1000, p["accuracy"] * 100), xytext=(4, 4), textcoords="offset points", fontsize=8, color="#1d4ed8")
    ax2.scatter([sm["gemma3_12b"]["avg_latency_ms"] / 1000], [sm["gemma3_12b"]["accuracy"] * 100], s=90, marker="D", color="#dc2626", zorder=5, label="Single gemma3:12b (1.85s, 50.0%)")
    ax2.set_title("Pareto Curve: Accuracy vs Average Latency (PubMedQA N=50)")
    ax2.set_xlabel("Average Latency per Query (seconds, lower is better)")
    ax2.set_ylabel("Accuracy (%)")
    ax2.grid(True, linestyle="--", alpha=0.35)
    ax2.legend(fontsize=8, loc="lower right")

    plt.tight_layout()
    fig2_path = os.path.join(OUT_DIR, "adaptive_cascade_pareto.png")
    plt.savefig(fig2_path)
    plt.close()

    print("\nSaved:", fig1_path, "and", fig2_path)


if __name__ == "__main__":
    main()
