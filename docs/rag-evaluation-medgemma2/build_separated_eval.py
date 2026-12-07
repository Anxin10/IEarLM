"""
Generate separated Retrieval-Only vs Generation-Only (Fixed Contexts)
analysis, CSVs, and publication-ready charts for gemma3:12b vs medgemma2:e4b.
"""

import csv
import json
import math
import os
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RESULTS_DIR = os.path.join(REPO_ROOT, "backend", "api-server-ollama2rag", "ragas_eval", "results")
OUT_DIR = os.path.dirname(os.path.abspath(__file__))


def is_valid(v):
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def main():
    with open(os.path.join(RESULTS_DIR, "eval_linux_gemma3_12b.json"), encoding="utf-8") as f:
        ret_g3 = json.load(f)
    with open(os.path.join(RESULTS_DIR, "eval_linux_medgemma2_e4b.json"), encoding="utf-8") as f:
        ret_mg = json.load(f)
    with open(os.path.join(RESULTS_DIR, "eval_genonly_gemma3_12b_fixed_ctx.json"), encoding="utf-8") as f:
        gen_g3 = json.load(f)
    gen_mg = ret_mg  # Uses the exact same fixed contexts!

    # ==========================================================
    # Part A: Retrieval-Only Analysis
    # ==========================================================
    overlaps = []
    g3_dense_means, mg_dense_means = [], []
    g3_ret_ms, mg_ret_ms = [], []
    for i in range(5):
        q1 = ret_g3["per_question"][i]
        q2 = ret_mg["per_question"][i]
        ids1 = set(q1.get("chunk_ids") or [])
        ids2 = set(q2.get("chunk_ids") or [])
        overlap = len(ids1 & ids2) / max(len(ids1 | ids2), 1)
        overlaps.append(overlap)
        d1 = [r["dense_score"] for r in q1.get("context_records", []) if r.get("dense_score") is not None]
        d2 = [r["dense_score"] for r in q2.get("context_records", []) if r.get("dense_score") is not None]
        g3_dense_means.append(statistics.mean(d1) if d1 else 0.0)
        mg_dense_means.append(statistics.mean(d2) if d2 else 0.0)
        g3_ret_ms.append(q1.get("retrieval_time_ms", 0))
        mg_ret_ms.append(q2.get("retrieval_time_ms", 0))

    print("=== [PART A] RETRIEVAL-ONLY COMPARISON ===")
    print(f"Context Precision : gemma3={ret_g3['scores']['llm_context_precision_with_reference']:.4f} vs medgemma2={ret_mg['scores']['llm_context_precision_with_reference']:.4f}")
    print(f"Context Recall    : gemma3={ret_g3['scores']['context_recall']:.4f} vs medgemma2={ret_mg['scores']['context_recall']:.4f}")
    print(f"Avg Dense Score   : gemma3={statistics.mean(g3_dense_means):.4f} vs medgemma2={statistics.mean(mg_dense_means):.4f}")
    print(f"Top-5 Jaccard Overlap across queries: {[round(x, 2) for x in overlaps]} (avg={statistics.mean(overlaps):.2f})")
    print(f"Avg Retrieval+Translate Latency: gemma3={statistics.mean(g3_ret_ms):.1f}ms vs medgemma2={statistics.mean(mg_ret_ms):.1f}ms ({statistics.mean(g3_ret_ms)/statistics.mean(mg_ret_ms):.2f}x)")

    # ==========================================================
    # Part B: Generation-Only Analysis (100% Fixed Identical Contexts)
    # ==========================================================
    g3_gen_ms = [q.get("generation_time_ms", 0) for q in gen_g3["per_question"]]
    mg_gen_ms = [q.get("generation_time_ms", 0) for q in gen_mg["per_question"]]

    # Check exact matched valid subset for noise_sensitivity
    ns_key = "noise_sensitivity(mode=relevant)"
    matched_ns_g3, matched_ns_mg = [], []
    print("\n=== [PART B] GENERATION-ONLY (FIXED CONTEXTS) PER-QUESTION ===")
    for i in range(5):
        q1 = gen_g3["per_question"][i]
        q2 = gen_mg["per_question"][i]
        # Verify identical contexts
        assert q1["retrieved_contexts"] == q2["retrieved_contexts"], f"Q{i+1} contexts mismatch!"
        ns1, ns2 = q1.get(ns_key), q2.get(ns_key)
        if is_valid(ns1) and is_valid(ns2):
            matched_ns_g3.append(ns1)
            matched_ns_mg.append(ns2)
        print(
            f"Q{i+1}: "
            f"gemma3[gen={q1['generation_time_ms']}ms faith={q1.get('faithfulness')} rel={q1.get('answer_relevancy')} f1={q1.get('factual_correctness(mode=f1)')} noise={ns1}] | "
            f"medgemma2[gen={q2['generation_time_ms']}ms faith={q2.get('faithfulness')} rel={q2.get('answer_relevancy')} f1={q2.get('factual_correctness(mode=f1)')} noise={ns2}]"
        )

    matched_ns_g3_avg = round(statistics.mean(matched_ns_g3), 4) if matched_ns_g3 else float("nan")
    matched_ns_mg_avg = round(statistics.mean(matched_ns_mg), 4) if matched_ns_mg else float("nan")
    print("\n=== [PART B] GENERATION-ONLY SUMMARY ===")
    print(f"Faithfulness       : gemma3={gen_g3['scores']['faithfulness']:.4f} vs medgemma2={gen_mg['scores']['faithfulness']:.4f}")
    print(f"Answer Relevancy   : gemma3={gen_g3['scores']['answer_relevancy']:.4f} vs medgemma2={gen_mg['scores']['answer_relevancy']:.4f}")
    print(f"Factual Correct F1 : gemma3={gen_g3['scores']['factual_correctness(mode=f1)']:.4f} vs medgemma2={gen_mg['scores']['factual_correctness(mode=f1)']:.4f}")
    print(f"Noise Sens (all)   : gemma3={gen_g3['scores'][ns_key]:.4f} (n={len(matched_ns_g3)}/5) vs medgemma2={gen_mg['scores'][ns_key]:.4f} (n=5/5)")
    print(f"Noise Sens (paired): gemma3={matched_ns_g3_avg:.4f} vs medgemma2={matched_ns_mg_avg:.4f} (n={len(matched_ns_g3)} matched questions)")
    print(f"Avg Generation Time: gemma3={statistics.mean(g3_gen_ms):.1f}ms vs medgemma2={statistics.mean(mg_gen_ms):.1f}ms ({statistics.mean(g3_gen_ms)/statistics.mean(mg_gen_ms):.2f}x)")

    # Save separated CSVs
    with open(os.path.join(OUT_DIR, "retrieval_only_summary.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["metric", "gemma3_12b", "medgemma2_e4b", "delta", "direction"])
        w.writerow(["context_precision", ret_g3["scores"]["llm_context_precision_with_reference"], ret_mg["scores"]["llm_context_precision_with_reference"], round(ret_mg["scores"]["llm_context_precision_with_reference"] - ret_g3["scores"]["llm_context_precision_with_reference"], 4), "higher"])
        w.writerow(["context_recall", ret_g3["scores"]["context_recall"], ret_mg["scores"]["context_recall"], round(ret_mg["scores"]["context_recall"] - ret_g3["scores"]["context_recall"], 4), "higher"])
        w.writerow(["avg_dense_score", round(statistics.mean(g3_dense_means), 4), round(statistics.mean(mg_dense_means), 4), round(statistics.mean(mg_dense_means) - statistics.mean(g3_dense_means), 4), "higher"])
        w.writerow(["avg_retrieval_translate_ms", round(statistics.mean(g3_ret_ms), 1), round(statistics.mean(mg_ret_ms), 1), round(statistics.mean(mg_ret_ms) - statistics.mean(g3_ret_ms), 1), "lower"])

    with open(os.path.join(OUT_DIR, "generation_only_summary.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["metric", "gemma3_12b_fixed_ctx", "medgemma2_e4b_fixed_ctx", "delta", "direction", "note"])
        w.writerow(["faithfulness", gen_g3["scores"]["faithfulness"], gen_mg["scores"]["faithfulness"], round(gen_mg["scores"]["faithfulness"] - gen_g3["scores"]["faithfulness"], 4), "higher", "N=5 fixed contexts"])
        w.writerow(["answer_relevancy", gen_g3["scores"]["answer_relevancy"], gen_mg["scores"]["answer_relevancy"], round(gen_mg["scores"]["answer_relevancy"] - gen_g3["scores"]["answer_relevancy"], 4), "higher", "N=5 fixed contexts"])
        w.writerow(["factual_correctness_f1", gen_g3["scores"]["factual_correctness(mode=f1)"], gen_mg["scores"]["factual_correctness(mode=f1)"], round(gen_mg["scores"]["factual_correctness(mode=f1)"] - gen_g3["scores"]["factual_correctness(mode=f1)"], 4), "higher", "N=5 fixed contexts"])
        w.writerow(["noise_sensitivity_paired", matched_ns_g3_avg, matched_ns_mg_avg, round(matched_ns_mg_avg - matched_ns_g3_avg, 4), "lower", f"Paired N={len(matched_ns_g3)} valid questions"])
        w.writerow(["avg_generation_ms", round(statistics.mean(g3_gen_ms), 1), round(statistics.mean(mg_gen_ms), 1), round(statistics.mean(mg_gen_ms) - statistics.mean(g3_gen_ms), 1), "lower", "N=5 fixed contexts"])

    # Chart A: Retrieval-Only Comparison
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.6), dpi=200)
    r_labels = ["Context Precision", "Context Recall", "Avg Dense Score"]
    r_g3 = [ret_g3["scores"]["llm_context_precision_with_reference"] * 100, ret_g3["scores"]["context_recall"] * 100, statistics.mean(g3_dense_means) * 100]
    r_mg = [ret_mg["scores"]["llm_context_precision_with_reference"] * 100, ret_mg["scores"]["context_recall"] * 100, statistics.mean(mg_dense_means) * 100]
    xr = np.arange(len(r_labels))
    b1 = ax1.bar(xr - 0.18, r_g3, 0.36, label="gemma3:12b", color="#64748b")
    b2 = ax1.bar(xr + 0.18, r_mg, 0.36, label="medgemma2:e4b", color="#2563eb")
    ax1.set_title("Retrieval Quality (Query Translate + Dense Search)")
    ax1.set_ylabel("Score (%)")
    ax1.set_xticks(xr)
    ax1.set_xticklabels(r_labels)
    ax1.set_ylim(0, 108)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.legend()
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax1.annotate(f"{h:.1f}%", xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8)

    xq = np.arange(5)
    ax2.bar(xq - 0.18, [v / 1000 for v in g3_ret_ms], 0.36, label=f"gemma3:12b (avg {statistics.mean(g3_ret_ms)/1000:.2f}s)", color="#64748b")
    ax2.bar(xq + 0.18, [v / 1000 for v in mg_ret_ms], 0.36, label=f"medgemma2:e4b (avg {statistics.mean(mg_ret_ms)/1000:.2f}s)", color="#2563eb")
    ax2.set_title("Retrieval + Query Translation Latency (s)")
    ax2.set_ylabel("Seconds (lower is better)")
    ax2.set_xticks(xq)
    ax2.set_xticklabels([f"Q{i+1}" for i in range(5)])
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "retrieval_only_comparison.png"))
    plt.close()

    # Chart B: Generation-Only Comparison (Fixed Identical Contexts)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.8), dpi=200)
    g_labels = ["Faithfulness", "Answer\nRelevancy", "Factual\nCorrect (F1)", f"Noise Sens.\n(paired n={len(matched_ns_g3)}, ↓)"]
    g_g3 = [gen_g3["scores"]["faithfulness"] * 100, gen_g3["scores"]["answer_relevancy"] * 100, gen_g3["scores"]["factual_correctness(mode=f1)"] * 100, matched_ns_g3_avg * 100]
    g_mg = [gen_mg["scores"]["faithfulness"] * 100, gen_mg["scores"]["answer_relevancy"] * 100, gen_mg["scores"]["factual_correctness(mode=f1)"] * 100, matched_ns_mg_avg * 100]
    xg = np.arange(len(g_labels))
    b1 = ax1.bar(xg - 0.18, g_g3, 0.36, label="gemma3:12b (fixed ctx)", color="#64748b")
    b2 = ax1.bar(xg + 0.18, g_mg, 0.36, label="medgemma2:e4b (fixed ctx)", color="#2563eb")
    ax1.set_title("Generation-Only Quality (100% Identical Contexts)")
    ax1.set_ylabel("Score (%)")
    ax1.set_xticks(xg)
    ax1.set_xticklabels(g_labels, fontsize=9)
    ax1.set_ylim(0, 80)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.legend()
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax1.annotate(f"{h:.1f}%", xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8)

    ax2.bar(xq - 0.18, [v / 1000 for v in g3_gen_ms], 0.36, label=f"gemma3:12b (avg {statistics.mean(g3_gen_ms)/1000:.2f}s)", color="#64748b")
    ax2.bar(xq + 0.18, [v / 1000 for v in mg_gen_ms], 0.36, label=f"medgemma2:e4b (avg {statistics.mean(mg_gen_ms)/1000:.2f}s)", color="#2563eb")
    ax2.set_title("Pure LLM Generation Latency on Identical Contexts (s)")
    ax2.set_ylabel("Seconds (lower is better)")
    ax2.set_xticks(xq)
    ax2.set_xticklabels([f"Q{i+1}" for i in range(5)])
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "generation_only_comparison.png"))
    plt.close()
    print("\nSaved separated charts & CSVs to:", OUT_DIR)


if __name__ == "__main__":
    main()
