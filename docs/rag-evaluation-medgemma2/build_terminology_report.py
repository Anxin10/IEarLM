"""
Analyze terminology_corpus_diff.json and generate comparison chart + summary CSV.
"""

import csv
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
JSON_PATH = os.path.join(REPO_ROOT, "backend", "api-server-ollama2rag", "ragas_eval", "results", "terminology_corpus_diff.json")
OUT_DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    with open(JSON_PATH, encoding="utf-8") as f:
        d = json.load(f)

    g = d["models"]["gemma3:12b"]
    m = d["models"]["medgemma2:e4b"]

    print("=== ZH->EN DIFFS ===")
    for r1, r2 in zip(g["zh2en"], m["zh2en"]):
        if not (r1["correct"] and r2["correct"]):
            print(f"{r1['zh']} [exp={r1['expected']}]: gemma3=({r1['correct']}) {r1['output']!r} | medgemma2=({r2['correct']}) {r2['output']!r}")

    print("\n=== EN->ZH DIFFS ===")
    for r1, r2 in zip(g["en2zh"], m["en2zh"]):
        if not (r1["correct"] and r2["correct"]) or r1["simplified_chars"] or r2["simplified_chars"]:
            print(f"{r1['en']} [exp={r1['expected']}]: gemma3=({r1['correct']}, simp={r1['simplified_chars']}) {r1['output']!r} | medgemma2=({r2['correct']}, simp={r2['simplified_chars']}) {r2['output']!r}")

    print("\n=== CORPUS PROBE DIFFS ===")
    for p1, p2 in zip(g["probes"], m["probes"]):
        print(f"{p1['id']} ({p1['topic']}): gemma3={p1['concept_score']} (pass={p1['full_pass']}, simp={p1['simplified_chars']}) | medgemma2={p2['concept_score']} (pass={p2['full_pass']}, simp={p2['simplified_chars']})")
        if not (p1["full_pass"] and p2["full_pass"]):
            print(f"  gemma3   : {p1['output'][:140]}")
            print(f"  medgemma2: {p2['output'][:140]}")

    print("\n=== RAG CORPUS ANALYSIS ===")
    print(json.dumps(d.get("rag_corpus_analysis", {}), ensure_ascii=False, indent=2))

    # Write CSV for all 25 terms
    with open(os.path.join(OUT_DIR, "medical_terms_diff.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["zh_term", "en_expected", "gemma3_zh2en", "gemma3_zh2en_ok", "medgemma2_zh2en", "medgemma2_zh2en_ok", "gemma3_en2zh", "gemma3_en2zh_ok", "medgemma2_en2zh", "medgemma2_en2zh_ok"])
        for z1, z2, e1, e2 in zip(g["zh2en"], m["zh2en"], g["en2zh"], m["en2zh"]):
            w.writerow([z1["zh"], z1["expected"], z1["output"], z1["correct"], z2["output"], z2["correct"], e1["output"], e1["correct"], e2["output"], e2["correct"]])

    # Chart: Terminology & Corpus Probe vs RAG Faithfulness
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.6), dpi=200)

    labels = ["ZH->EN Terms\n(N=25)", "EN->ZH Terms\n(N=25)", "No-RAG Corpus\nProbe (N=10)", "With-RAG\nFaithfulness (Fixed)"]
    g_vals = [g["summary"]["zh2en_accuracy"] * 100, g["summary"]["en2zh_accuracy"] * 100, g["summary"]["corpus_probe_avg_score"] * 100, 44.61]
    m_vals = [m["summary"]["zh2en_accuracy"] * 100, m["summary"]["en2zh_accuracy"] * 100, m["summary"]["corpus_probe_avg_score"] * 100, 60.89]
    x = np.arange(len(labels))
    b1 = ax1.bar(x - 0.18, g_vals, 0.36, label="gemma3:12b (12B General)", color="#64748b")
    b2 = ax1.bar(x + 0.18, m_vals, 0.36, label="medgemma2:e4b (4B Medical)", color="#2563eb")
    ax1.set_title("Zero-Shot Terminology/Corpus vs RAG Grounding")
    ax1.set_ylabel("Score (%)")
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.5)
    ax1.set_ylim(0, 105)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.legend()
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax1.annotate(f"{h:.1f}%", xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8)

    # Speed subplot
    s_labels = ["ZH->EN\nLatency (ms)", "EN->ZH\nLatency (ms)", "Corpus Probe\nLatency (ms)"]
    gs = [g["summary"]["zh2en_avg_ms"], g["summary"]["en2zh_avg_ms"], g["summary"]["corpus_probe_avg_ms"]]
    ms = [m["summary"]["zh2en_avg_ms"], m["summary"]["en2zh_avg_ms"], m["summary"]["corpus_probe_avg_ms"]]
    xs = np.arange(len(s_labels))
    b1 = ax2.bar(xs - 0.18, gs, 0.36, label=f"gemma3:12b ({g['summary']['corpus_probe_avg_tok_s']} tok/s)", color="#64748b")
    b2 = ax2.bar(xs + 0.18, ms, 0.36, label=f"medgemma2:e4b ({m['summary']['corpus_probe_avg_tok_s']} tok/s)", color="#2563eb")
    ax2.set_title("Inference Latency (ms, lower is better)")
    ax2.set_ylabel("Milliseconds")
    ax2.set_xticks(xs)
    ax2.set_xticklabels(s_labels, fontsize=8.5)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.legend()
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax2.annotate(f"{h:.0f}", xy=(bar.get_x() + bar.get_width() / 2, h), xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8)

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "terminology_corpus_comparison.png"))
    plt.close()
    print("\nSaved chart and medical_terms_diff.csv to", OUT_DIR)


if __name__ == "__main__":
    main()
