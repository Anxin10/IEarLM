"""Reproduce figures from the archived five-question RAGAS evaluation."""

import csv
import hashlib
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import PercentFormatter


OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
SOURCE = ROOT / "backend/api-server-ollama2rag/ragas_eval/results/eval_20260429_193634.json"
raw = SOURCE.read_bytes()
data = json.loads(raw)
rows = data["per_question"]
assert len(rows) == data["num_samples"] == 5

metrics = [
    ("llm_context_precision_with_reference", "Context Precision", "higher"),
    ("context_recall", "Context Recall", "higher"),
    ("faithfulness", "Faithfulness", "higher"),
    ("answer_relevancy", "Answer Relevancy", "higher"),
    ("factual_correctness(mode=f1)", "Factual Correctness (F1)", "higher"),
    ("context_entity_recall", "Context Entity Recall", "higher"),
    ("noise_sensitivity(mode=relevant)", "Noise Sensitivity", "lower"),
]
means = {}
for key, _, _ in metrics:
    values = np.array([row[key] for row in rows], dtype=float)
    assert np.all(np.isfinite(values)) and np.all((values >= 0) & (values <= 1))
    means[key] = float(values.mean())
    assert abs(means[key] - data["scores"][key]) <= 0.000051

plt.rcParams.update({
    "font.family": "Microsoft JhengHei",
    "font.size": 11,
    "axes.unicode_minus": False,
    "svg.fonttype": "path",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "figure.facecolor": "white",
    "savefig.facecolor": "white",
})

topics = ["Q1 症狀與耳鏡表現", "Q2 聲音傳導與聽力圖", "Q3 急性處置與衛教", "Q4 慢性併發症與監測", "Q5 進水後小穿孔情境"]
precision, recall = [item[0] for item in metrics[:2]]
retrieval = np.array([[row[precision], row[recall]] for row in rows])
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 5.5), gridspec_kw={"width_ratios": [1, 1.3]})
fig.subplots_adjust(left=0.075, right=0.93, top=0.78, bottom=0.24, wspace=0.75)
fig.suptitle("iEarLM RAG 檢索品質評估", fontsize=17, y=0.97)
fig.text(0.5, 0.89, "2026-04-29 封存紀錄｜5 題耳膜穿孔相關問題｜Top-K = 5｜Reranker 啟用", ha="center", color="#4e5965", fontsize=10)
mean_values = [means[precision], means[recall]]
bars = ax1.bar([0, 1], mean_values, width=0.55, color=["#356b9b", "#379080"])
ax1.set_xticks([0, 1], ["Context\nPrecision", "Context\nRecall"])
ax1.set_ylim(0, 1)
ax1.yaxis.set_major_formatter(PercentFormatter(xmax=1))
ax1.set_ylabel("指標分數（以百分比呈現）")
ax1.set_title("五題算術平均", pad=15)
ax1.set_axisbelow(True)
ax1.grid(axis="y", color="#e5e9ed")
for bar, value in zip(bars, mean_values):
    ax1.text(bar.get_x() + bar.get_width() / 2, value - 0.075, f"{value:.2%}", ha="center", color="white", fontsize=14, fontweight="bold")
im = ax2.imshow(retrieval, vmin=0, vmax=1, cmap="Blues", aspect="auto")
ax2.set_xticks([0, 1], ["Context Precision", "Context Recall"])
ax2.set_yticks(range(5), topics)
ax2.set_title("逐題檢索分數", pad=15)
ax2.tick_params(length=0)
for i in range(5):
    for j in range(2):
        value = retrieval[i, j]
        ax2.text(j, i, f"{value:.2%}", ha="center", va="center", color="white" if value > 0.55 else "#172a3a", fontsize=12)
fig.colorbar(im, ax=ax2, fraction=0.045, pad=0.05, format=PercentFormatter(xmax=1))
fig.text(0.075, 0.095, "分數來自既有 RAGAS 評估，未重新執行推論；檢索分數不等同回答正確率。", fontsize=10, color="#4e5965")
fig.text(0.075, 0.045, "資料範圍為 5 題；此圖為指標熱圖，並非 TP／FP／FN／TN 混淆矩陣。", fontsize=10, color="#4e5965")
for suffix in ["png", "svg"]:
    fig.savefig(OUT / f"retrieval_metrics.{suffix}", dpi=300)
plt.close(fig)

fig, ax = plt.subplots(figsize=(10.4, 6.8))
fig.subplots_adjust(left=0.31, right=0.94, top=0.80, bottom=0.24)
fig.suptitle("iEarLM RAGAS 全指標評估", fontsize=17, y=0.97)
fig.text(0.5, 0.90, "同一次五題評估的平均分數｜↑ 越高越好；↓ 越低越好", ha="center", color="#4e5965", fontsize=10)
labels = [f"{label} {'↓' if direction == 'lower' else '↑'}" for _, label, direction in metrics]
values = [means[key] for key, _, _ in metrics]
colors = ["#b87935" if direction == "lower" else "#356b9b" for _, _, direction in metrics]
bars = ax.barh(range(len(metrics)), values, height=0.58, color=colors)
ax.set_yticks(range(len(metrics)), labels)
ax.invert_yaxis()
ax.set_xlim(0, 1)
ax.xaxis.set_major_formatter(PercentFormatter(xmax=1))
ax.set_xlabel("指標分數（以百分比呈現）")
ax.set_axisbelow(True)
ax.grid(axis="x", color="#e5e9ed")
for bar, value in zip(bars, values):
    inside = value > 0.87
    ax.text(value - 0.018 if inside else value + 0.014, bar.get_y() + bar.get_height() / 2, f"{value:.2%}", va="center", ha="right" if inside else "left", color="white" if inside else "#20364a", fontsize=11)
fig.text(0.055, 0.12, "Context Entity Recall = 0 為原始紀錄值；不同指標不可直接視為同一種準確率。", fontsize=10, color="#4e5965")
fig.text(0.055, 0.075, "資料僅含 5 題，無重複試驗或信賴區間；知識庫重複片段警告詳見附檔說明。", fontsize=10, color="#4e5965")
fig.text(0.055, 0.03, "來源：eval_20260429_193634.json；本圖重製既有評估，並非新的實驗結果。", fontsize=9, color="#4e5965")
for suffix in ["png", "svg"]:
    fig.savefig(OUT / f"all_metrics.{suffix}", dpi=300)
plt.close(fig)

with (OUT / "per_question_metrics.csv").open("w", encoding="utf-8-sig", newline="") as stream:
    writer = csv.writer(stream)
    writer.writerow(["question_id", "question"] + [key for key, _, _ in metrics])
    for index, row in enumerate(rows, 1):
        writer.writerow([f"Q{index}", row["user_input"]] + [row[key] for key, _, _ in metrics])
with (OUT / "aggregate_metrics.csv").open("w", encoding="utf-8-sig", newline="") as stream:
    writer = csv.writer(stream)
    writer.writerow(["metric", "direction", "mean_from_questions", "archived_rounded_mean", "sample_count"])
    for key, _, direction in metrics:
        writer.writerow([key, direction, means[key], data["scores"][key], len(rows)])

metadata = {key: data[key] for key in ["timestamp", "num_samples", "eval_top_k", "llm_model", "embed_model", "reranker_enabled", "reranker_model", "has_ground_truth", "comparison_hygiene"]}
metadata.update({"source_relative_path": SOURCE.relative_to(ROOT).as_posix(), "source_sha256": hashlib.sha256(raw).hexdigest(), "visualization_only": True, "scores": data["scores"]})
(OUT / "source_metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("Verified 5 questions and 7 means against archived scores; generated 2 PNG + 2 SVG figures, 2 CSV tables and source metadata.")
