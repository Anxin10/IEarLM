"""
Generate comparison CSV and publication-ready charts for
gemma3:12b vs medgemma2:e4b under the identical Docker Linux RAG environment.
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
RESULTS_DIR = os.path.join(REPO_ROOT, "backend", "api-server-ollama2rag", "ragas_eval", "results")
SAMPLE_PATH = os.path.join(REPO_ROOT, "backend", "api-server-ollama2rag", "ragas_eval", "test_data", "sample_medical.json")
OUT_DIR = os.path.dirname(os.path.abspath(__file__))


def summarize_latency(eval_data, sample_meta):
    pq = eval_data["per_question"]
    ret = [q.get("retrieval_time_ms", 0) for q in pq]
    gen = [q.get("generation_time_ms", 0) for q in pq]
    tot = [r + g for r, g in zip(ret, gen)]
    chars = [len(q.get("response", "") or "") for q in pq]
    kw_rates = []
    for q, meta in zip(pq, sample_meta):
        resp = (q.get("response") or "").lower()
        kws = meta.get("keywords", [])
        hits = sum(1 for k in kws if k.lower() in resp)
        kw_rates.append(hits / len(kws) if kws else 0.0)
    return {
        "ret_ms": ret,
        "gen_ms": gen,
        "tot_ms": tot,
        "chars": chars,
        "kw_rates": kw_rates,
        "avg_ret_ms": round(statistics.mean(ret), 1),
        "avg_gen_ms": round(statistics.mean(gen), 1),
        "avg_tot_ms": round(statistics.mean(tot), 1),
        "avg_chars": round(statistics.mean(chars), 1),
        "avg_kw_rate": round(statistics.mean(kw_rates), 4),
    }


def main():
    with open(os.path.join(RESULTS_DIR, "eval_linux_gemma3_12b.json"), encoding="utf-8") as f:
        g3 = json.load(f)
    with open(os.path.join(RESULTS_DIR, "eval_linux_medgemma2_e4b.json"), encoding="utf-8") as f:
        mg = json.load(f)
    with open(SAMPLE_PATH, encoding="utf-8") as f:
        sample_meta = json.load(f)

    lat_g3 = summarize_latency(g3, sample_meta)
    lat_mg = summarize_latency(mg, sample_meta)

    print("=== LATENCY & RESPONSE SUMMARY ===")
    print("gemma3:12b   :", {k: v for k, v in lat_g3.items() if k.startswith("avg_")})
    print("medgemma2:e4b:", {k: v for k, v in lat_mg.items() if k.startswith("avg_")})
    print("Speedup (retrieval+translate):", round(lat_g3["avg_ret_ms"] / lat_mg["avg_ret_ms"], 2), "x")
    print("Speedup (generation)         :", round(lat_g3["avg_gen_ms"] / lat_mg["avg_gen_ms"], 2), "x")
    print("Speedup (total E2E)          :", round(lat_g3["avg_tot_ms"] / lat_mg["avg_tot_ms"], 2), "x")

    print("\n=== PER-QUESTION DETAILS ===")
    per_q_rows = []
    for i in range(5):
        q_g3 = g3["per_question"][i]
        q_mg = mg["per_question"][i]
        print(f"Q{i+1}:")
        print(
            f"  gemma3:12b    ret={q_g3.get('retrieval_time_ms')}ms gen={q_g3.get('generation_time_ms')}ms "
            f"faith={q_g3.get('faithfulness')} rel={q_g3.get('answer_relevancy')} "
            f"f1={q_g3.get('factual_correctness(mode=f1)')} noise={q_g3.get('noise_sensitivity(mode=relevant)')} "
            f"prec={q_g3.get('llm_context_precision_with_reference')} rec={q_g3.get('context_recall')}"
        )
        print(
            f"  medgemma2:e4b ret={q_mg.get('retrieval_time_ms')}ms gen={q_mg.get('generation_time_ms')}ms "
            f"faith={q_mg.get('faithfulness')} rel={q_mg.get('answer_relevancy')} "
            f"f1={q_mg.get('factual_correctness(mode=f1)')} noise={q_mg.get('noise_sensitivity(mode=relevant)')} "
            f"prec={q_mg.get('llm_context_precision_with_reference')} rec={q_mg.get('context_recall')}"
        )
        per_q_rows.append({
            "question_id": f"Q{i+1}",
            "gemma3_ret_ms": q_g3.get("retrieval_time_ms"),
            "medgemma2_ret_ms": q_mg.get("retrieval_time_ms"),
            "gemma3_gen_ms": q_g3.get("generation_time_ms"),
            "medgemma2_gen_ms": q_mg.get("generation_time_ms"),
            "gemma3_faithfulness": q_g3.get("faithfulness"),
            "medgemma2_faithfulness": q_mg.get("faithfulness"),
            "gemma3_relevancy": q_g3.get("answer_relevancy"),
            "medgemma2_relevancy": q_mg.get("answer_relevancy"),
            "gemma3_factual_f1": q_g3.get("factual_correctness(mode=f1)"),
            "medgemma2_factual_f1": q_mg.get("factual_correctness(mode=f1)"),
            "gemma3_noise": q_g3.get("noise_sensitivity(mode=relevant)"),
            "medgemma2_noise": q_mg.get("noise_sensitivity(mode=relevant)"),
        })

    metrics_info = [
        ("llm_context_precision_with_reference", "Context Precision", "higher"),
        ("context_recall", "Context Recall", "higher"),
        ("faithfulness", "Faithfulness", "higher"),
        ("answer_relevancy", "Answer Relevancy", "higher"),
        ("factual_correctness(mode=f1)", "Factual Correctness (F1)", "higher"),
        ("noise_sensitivity(mode=relevant)", "Noise Sensitivity\n(lower=better)", "lower"),
    ]

    with open(os.path.join(OUT_DIR, "comparison_summary.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["metric", "label", "direction", "gemma3_12b", "medgemma2_e4b", "delta"])
        for key, label, direction in metrics_info:
            v1 = g3["scores"].get(key, 0.0)
            v2 = mg["scores"].get(key, 0.0)
            w.writerow([key, label.replace("\n", " "), direction, round(v1, 4), round(v2, 4), round(v2 - v1, 4)])
        w.writerow(["avg_retrieval_time_ms", "Avg Retrieval+Translate (ms)", "lower", lat_g3["avg_ret_ms"], lat_mg["avg_ret_ms"], round(lat_mg["avg_ret_ms"] - lat_g3["avg_ret_ms"], 1)])
        w.writerow(["avg_generation_time_ms", "Avg Generation (ms)", "lower", lat_g3["avg_gen_ms"], lat_mg["avg_gen_ms"], round(lat_mg["avg_gen_ms"] - lat_g3["avg_gen_ms"], 1)])
        w.writerow(["avg_total_e2e_ms", "Avg Total E2E (ms)", "lower", lat_g3["avg_tot_ms"], lat_mg["avg_tot_ms"], round(lat_mg["avg_tot_ms"] - lat_g3["avg_tot_ms"], 1)])
        w.writerow(["avg_keyword_hit_rate", "Avg Medical Keyword Hit Rate", "higher", lat_g3["avg_kw_rate"], lat_mg["avg_kw_rate"], round(lat_mg["avg_kw_rate"] - lat_g3["avg_kw_rate"], 4)])

    with open(os.path.join(OUT_DIR, "per_question_comparison.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(per_q_rows[0].keys()))
        w.writeheader()
        w.writerows(per_q_rows)

    # Chart 1: RAGAS Metrics Comparison
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    fig, ax = plt.subplots(figsize=(10.5, 5.2), dpi=200)
    labels = [m[1] for m in metrics_info]
    g3_vals = [g3["scores"].get(m[0], 0.0) * 100 for m in metrics_info]
    mg_vals = [mg["scores"].get(m[0], 0.0) * 100 for m in metrics_info]
    x = np.arange(len(labels))
    w_bar = 0.36
    b1 = ax.bar(x - w_bar / 2, g3_vals, w_bar, label="gemma3:12b (8.1 GB)", color="#64748b")
    b2 = ax.bar(x + w_bar / 2, mg_vals, w_bar, label="medgemma2:e4b (6.6 GB, think=false)", color="#2563eb")
    ax.set_ylabel("Score (%)")
    ax.set_title("iEarLM Docker Linux RAG Comparison: gemma3:12b vs medgemma2:e4b (RAGAS, N=5)")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=15, ha="right", fontsize=9)
    ax.set_ylim(0, 108)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend()
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.annotate(f"{h:.1f}%", xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8)
    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "ragas_comparison.png"))
    plt.close()

    # Chart 2: Latency Comparison
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.6), dpi=200)
    qs = [f"Q{i+1}" for i in range(5)]
    xq = np.arange(5)
    ax1.bar(xq - 0.18, [v / 1000 for v in lat_g3["tot_ms"]], 0.36, label="gemma3:12b", color="#64748b")
    ax1.bar(xq + 0.18, [v / 1000 for v in lat_mg["tot_ms"]], 0.36, label="medgemma2:e4b", color="#2563eb")
    ax1.set_title("Per-Question Total RAG Latency (s)")
    ax1.set_ylabel("Seconds (lower is better)")
    ax1.set_xticks(xq)
    ax1.set_xticklabels(qs)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.legend()

    cats = ["Retrieval+Translate", "LLM Generation", "Total E2E"]
    xc = np.arange(3)
    g3_avg = [lat_g3["avg_ret_ms"] / 1000, lat_g3["avg_gen_ms"] / 1000, lat_g3["avg_tot_ms"] / 1000]
    mg_avg = [lat_mg["avg_ret_ms"] / 1000, lat_mg["avg_gen_ms"] / 1000, lat_mg["avg_tot_ms"] / 1000]
    b1 = ax2.bar(xc - 0.18, g3_avg, 0.36, label="gemma3:12b", color="#64748b")
    b2 = ax2.bar(xc + 0.18, mg_avg, 0.36, label="medgemma2:e4b", color="#2563eb")
    ax2.set_title("Average Latency Breakdown (s)")
    ax2.set_ylabel("Seconds (lower is better)")
    ax2.set_xticks(xc)
    ax2.set_xticklabels(cats)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.legend()
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax2.annotate(f"{h:.2f}s", xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8)
    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "latency_comparison.png"))
    plt.close()
    print("\nSaved CSV and charts to:", OUT_DIR)


if __name__ == "__main__":
    main()
