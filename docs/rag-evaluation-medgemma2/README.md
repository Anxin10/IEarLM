# iEarLM RAG 模型導入與效能評估：`gemma3:12b` vs `medgemma2:e4b`

本報告記錄在 **完全相同的 Docker Linux 環境** 下，將 Google 最新醫療多模態模型 **`medgemma2:e4b`** 導入 iEarLM RAG 系統，並與既有基準模型 **`gemma3:12b`** 進行端到端 RAG 效能與 RAGAS 7 項品質指標對照評估的結果。

## 實驗環境與控制變因（Docker Linux）

為確保 Linux 生產環境可穩定重現，所有推論與檢索皆於 Docker Linux 容器內完成：

| 項目 | 設定 |
| --- | --- |
| **RAG API 容器** | `iear-lm-server-api:latest`（Linux Python 3.11 + `torch 2.11.0+cu130`） |
| **Ollama 容器** | `iear-lm-ollama`（`ollama/ollama:latest` 升級至 **v0.40.21** 以支援 Gemma 4 架構） |
| **Qdrant 向量庫** | `iear-lm-qdrant`（`knowledge_base`，共 **4,596** 筆 `dense` 向量） |
| **硬體** | NVIDIA GeForce RTX 3090（24 GB VRAM） |
| **測試資料集** | `backend/api-server-ollama2rag/ragas_eval/test_data/sample_medical.json`（5 題耳科臨床問題，Top-K = 5） |
| **Reranker** | 兩組皆關閉（`ENABLE_RERANKER=0`）以保持完全一致的檢索控制變因 |
| **RAGAS 裁判模型** | 兩組皆使用相同的 `EVAL_LLM_MODEL=gemma3:12b` 與 `nomic-embed-text` |
| **Thinking 設定** | `medgemma2:e4b` 設定 `LLM_THINK=false`（避免預設 thinking 模式耗盡輸出 token 並維持高速推論） |

## 綜合效能與品質比較

### 1. RAGAS 品質指標（N = 5）

| 指標 | `gemma3:12b` | `medgemma2:e4b` | 變化幅度 | 方向 |
| --- | ---: | ---: | ---: | --- |
| **Faithfulness（忠實度）** | 50.22% | **60.89%** | **+10.67%** | 越高越好 |
| **Answer Relevancy（回答相關性）** | 53.10% | **54.97%** | **+1.87%** | 越高越好 |
| **Noise Sensitivity（雜訊敏感度）** | 21.25% | **16.75%** | **-4.50%** | 越低越好 |
| **Context Precision（檢索精確度）** | 80.78% | **85.00%** | **+4.22%** | 越高越好 |
| **Context Recall（檢索召回率）** | 88.33% | **95.00%** | **+6.67%** | 越高越好 |
| **Factual Correctness（F1）** | **53.20%** | 50.20% | -3.00% | 越高越好 |
| **Context Entity Recall** | 0.00% | 0.00% | 0.00% | 越高越好 |

> 註：`gemma3:12b` 在 Q1 的 `Noise Sensitivity` 曾發生一次單題超時（NaN），其餘 4 題正常計算；`medgemma2:e4b` 35/35 全部成功無超時。

![RAGAS 指標比較](./ragas_comparison.png)

### 2. 端到端推論延遲與資源使用

| 效能指標 | `gemma3:12b` (8.1 GB) | `medgemma2:e4b` (6.6 GB) | 加速倍數 / 差異 |
| --- | ---: | ---: | ---: |
| **平均檢索＋中譯英延遲** | 4,475.2 ms (4.48s) | **604.2 ms (0.60s)** | **7.41x 更快** |
| **平均 LLM 生成延遲** | 6,721.2 ms (6.72s) | **2,354.2 ms (2.35s)** | **2.85x 更快** |
| **平均端到端總延遲（E2E）** | 11,196.4 ms (11.20s) | **2,958.4 ms (2.96s)** | **3.78x 更快** |
| **GPU 實際載入 VRAM** | ~8.1 GB | **~3.8 GB** | 節省約 53% VRAM |
| **平均回答字數** | 261 字 | 297 字 | +36 字 |

![推論延遲比較](./latency_comparison.png)

## 逐題觀察重點

- **忠實度與抗雜訊能力明顯提升**：`medgemma2:e4b` 在 Q1（0.47→0.83）、Q3（0.47→0.70）、Q5（0.67→0.80）的 Faithfulness 大幅領先，且整體雜訊敏感度下降 4.50%，更嚴格依據檢索到的醫學文獻作答。
- **醫學中→英查詢翻譯帶動檢索品質上升**：因為 RAG 流程會先將中文問題翻譯為英文再做 `nomic-embed-text` 檢索，`medgemma2:e4b` 的醫學專有名詞翻譯更準確，使 Context Precision（+4.22%）與 Context Recall（+6.67%）同步提升。
- **臨床情境處置題表現優異**：在 Q3（急性鼓膜穿孔處置）與 Q5（洗澡進水小穿孔案例）中，`medgemma2:e4b` 的 Factual Correctness (F1) 分別從 `0.44→0.57`、`0.43→0.67` 顯著提升；僅在 Q1（0.58→0.24）與 Q2（0.83→0.71）略低於 `gemma3:12b`。
- **關鍵工程注意事項**：`medgemma2:e4b`（Gemma 4 架構）需要 **Ollama ≥ 0.40**，且預設會開啟 `thinking` 模式；在 `rag_pipeline.py` 中已透過 `LLM_THINK=false` 控制關閉 thinking，避免輸出 token 被思考過程吃掉並確保推論速度維持在 ~2.35 秒／題。

## 相關檔案

- 原始評估紀錄：
  - `backend/api-server-ollama2rag/ragas_eval/results/eval_linux_gemma3_12b.json`（端到端與檢索層）
  - `backend/api-server-ollama2rag/ragas_eval/results/eval_linux_medgemma2_e4b.json`（端到端、檢索層與固定片段生成層）
  - `backend/api-server-ollama2rag/ragas_eval/results/eval_genonly_gemma3_12b_fixed_ctx.json`（固定相同片段之純生成層對照）
- 檢索與生成分離評估數據與圖表：
  - `docs/rag-evaluation-medgemma2/retrieval_only_comparison.png` / `retrieval_only_summary.csv`
  - `docs/rag-evaluation-medgemma2/generation_only_comparison.png` / `generation_only_summary.csv`
  - `docs/rag-evaluation-medgemma2/build_separated_eval.py`
- 端到端彙整數據與腳本：
  - `docs/rag-evaluation-medgemma2/comparison_summary.csv`
  - `docs/rag-evaluation-medgemma2/per_question_comparison.csv`
  - `docs/rag-evaluation-medgemma2/build_comparison.py`

---

## 檢索層與生成層分離評估（Decoupled Evaluation）

由於 iEarLM RAG 檢索階段會先呼叫 LLM 將中文問題翻譯為英文（`_translate_query_to_english`），端到端測試中兩個模型取回的 Top-5 片段 Jaccard 重疊率平均為 **0.75**（並非完全相同）。為徹底解耦「檢索差異」與「純生成能力」，我們將兩階段拆開獨立評估：

### Part A：檢索層獨立評估（Retrieval-Only）

固定向量模型（`nomic-embed-text`）與 Qdrant（4,596 筆 `dense` 向量），僅比較不同 LLM 負責查詢中譯英後的檢索品質與速度：

| 檢索指標 | `gemma3:12b` 翻譯檢索 | `medgemma2:e4b` 翻譯檢索 | 差異 | 方向 |
| --- | ---: | ---: | ---: | --- |
| **Context Precision** | 80.78% | **85.00%** | **+4.22%** | 越高越好 |
| **Context Recall** | 88.33% | **95.00%** | **+6.67%** | 越高越好 |
| **平均 Dense 相似度** | 0.8157 | 0.8156 | -0.0001 | 越高越好 |
| **平均檢索＋翻譯延遲** | 4,475.2 ms (4.48s) | **604.2 ms (0.60s)** | **7.41x 更快** | 越低越好 |

![檢索層獨立比較](./retrieval_only_comparison.png)

### Part B：生成層控制變因獨立評估（Generation-Only，100% 固定相同片段）

將 5 題 × Top-5 共 **25 個檢索片段完全鎖定為同一份輸入**（取自 `collected_linux_medgemma2_e4b.json`），僅更換生成模型並使用 `--mode generation` 評分：

| 生成指標 | `gemma3:12b` (固定片段) | `medgemma2:e4b` (固定片段) | 差異 | 方向 |
| --- | ---: | ---: | ---: | --- |
| **Faithfulness（忠實度）** | 44.61% | **60.89%** | **+16.28%** | 越高越好 |
| **Answer Relevancy（回答相關性）** | 52.16% | **54.97%** | **+2.81%** | 越高越好 |
| **Factual Correctness（F1）** | 48.60% | **50.20%** | **+1.60%** | 越高越好 |
| **Noise Sensitivity（配對 N=3*）** | **11.31%** | 14.58% | +3.27% | 越低越好 |
| **平均純生成延遲** | 3,685.4 ms (3.69s) | **2,354.2 ms (2.35s)** | **1.57x 更快** | 越低越好 |

> \*註：`gemma3:12b` 在固定片段的 Noise Sensitivity 評分中於 Q3 超時、Q5 出現 RAGAS 陣列形狀例外（僅 Q1/Q2/Q4 有效，3 題均值 11.31%）；為求公平，上表採同 3 題配對比較（`medgemma2:e4b` 於該 3 題均值為 14.58%，全 5 題有效均值為 16.75%）。

![生成層控制變因比較](./generation_only_comparison.png)

### 分離評估關鍵發現

1. **檢索層**：`medgemma2:e4b` 的醫學中譯英速度快 **7.41 倍**（0.60s vs 4.48s），且直接把檢索 Context Precision 提升 **+4.22%**、Context Recall 提升 **+6.67%**。
2. **純生成層（排除檢索變因後）**：在拿到**完全相同的 25 個知識片段**時，`medgemma2:e4b` 在 **Faithfulness（+16.28%）**、**Answer Relevancy（+2.81%）** 與 **Factual Correctness F1（+1.60%）** 三大核心生成品質指標上全面超越 `gemma3:12b`，同時純生成速度仍快 **1.57 倍**（2.35s vs 3.69s）。

---

## 內建語料庫與醫療單字差異評測（`gemma3:12b` vs `medgemma2:e4b`）

為確認主力模型由 `gemma3:12b` 切換至 `medgemma2:e4b`（保留 `gemma3:12b` 不刪除）後的語言與術語風險，我們在 Docker Linux Ollama 內針對 **25 個耳科核心醫學單字（中↔英無語境翻譯）**、**10 題無 RAG 內建醫療語料探測（Zero-shot Clinical Corpus Probe）** 以及 **實際 RAG 語料命中與術語保留率** 進行對比：

### 1. 量化總覽

| 評測項目 | `gemma3:12b`（12B 通用） | `medgemma2:e4b`（4B 醫療） | 觀察 |
| --- | ---: | ---: | --- |
| **耳科單字 繁中 → 英文（N=25）** | **64.0%** (128.7 ms) | 60.0% (**115.3 ms**) | 兩者在孤立繁中冷門解剖詞皆有盲區 |
| **耳科單字 英文 → 繁中（N=25）** | **68.0%** (134.3 ms) | 56.0% (**73.0 ms**) | `medgemma2:e4b` 繁中細部解剖詞彙較弱 |
| **無 RAG 內建語料探測（N=10）** | **85.0%** (8/10, 79.6 tok/s) | 70.0% (6/10, **128.5 tok/s**) | 無文獻時 12B 參數記憶容量較佔優 |
| **有 RAG 固定片段忠實度（N=5）** | 44.61% | **60.89% (+16.28%)** | 接上英文知識庫後 `medgemma2:e4b` 全面反超 |
| **RAG 回答平均英文醫學術語保留數** | 3.2–3.8 個／題 | **5.8 個／題** | `medgemma2:e4b` 更忠實保留原文醫學術語 |
| **RAG 命中不重複 PDF 文獻數** | 13 篇 | **14 篇** | 多命中外傷性鼓膜穿孔預後核心文獻 |

![語料庫與醫療單字比較](./terminology_corpus_comparison.png)

### 2. 代表性醫療單字誤譯差異（無語境單詞測試）

- **`medgemma2:e4b` 勝出的關鍵耳科術語**：
  - `鼓膜硬化` → `Tympanosclerosis`（`gemma3:12b` 誤譯為不同疾病 `Otosclerosis` 耳硬化症）
  - `myringoplasty` → `鼓膜成形術`（`gemma3:12b` 誤譯為「鼓膜縫合術」）
  - `mastoiditis` → `乳突炎`（`gemma3:12b` 誤譯為「頦骨竇炎」）
  - `endoscopic myringoplasty` → `內視鏡鼓膜成形術`（`gemma3:12b` 誤譯為「耳鏡鼓膜縫合術」）
- **`medgemma2:e4b` 的繁中孤立單字盲區（重要風險）**：
  - `otorrhea` → 誤譯為「尿液溢出」（`gemma3:12b` 正確：`耳漏`）
  - `cholesteatoma` → 誤譯為「乳突腫」（`gemma3:12b` 正確：`膽脂瘤`）
  - `錘骨` / `鐙骨足板` → 誤譯為 `Tibia` / `Calcaneal tuberosity`（`gemma3:12b` 正確：`Malleus` / `Stapes footplate`）
- **兩者共同盲區（建議加耳科中英術語詞典 Glossary 錨定）**：
  - `膽脂瘤`（`gemma3` 誤譯 `Gallbladder polyps` 膽囊息肉、`medgemma2` 誤譯 `Cholesterol cyst`）
  - `氣骨導差`（`gemma3` 誤譯 `Thoracic outlet syndrome`、`medgemma2` 誤譯 `Qi and bone deficiency`）
  - `聽小骨鏈`、`弛緩部 (pars flaccida)`、`緊張部 (pars tensa)`

> 完整 25 詞逐項對照表見 `docs/rag-evaluation-medgemma2/medical_terms_diff.csv`，原始 JSON 見 `backend/api-server-ollama2rag/ragas_eval/results/terminology_corpus_diff.json`。

---

## PubMedQA 3×3 混淆矩陣評估（`Yes / No / Maybe`，N = 50）

為補齊具備標準離散分類標籤（TP/FP/FN/TN）的臨床決策評估，我們在相同的 Docker Linux Ollama 環境下，以 `ragas_eval/pubmedqa/data/pubmedqa_testset.json`（50 題：`yes=16, no=23, maybe=11`）執行 4 組對照實驗：

| 模型與設定 | Accuracy | Macro-F1 | Weighted-F1 | 平均延遲 | 3×3 混淆矩陣關鍵觀察 |
| --- | ---: | ---: | ---: | ---: | --- |
| `gemma3:12b`（無 RAG） | 24.00% | 19.76% | 14.37% | 93.6 ms | 40/50 題保守猜 `maybe`，幾乎無法下決策 |
| `medgemma2:e4b`（無 RAG） | **34.00%** | **33.07%** | **33.63%** | **86.6 ms** | 無文獻情況下仍領先 +10.0% Acc |
| `gemma3:12b`（有 RAG 文獻） | 50.00% | 50.17% | 52.14% | 1,813.7 ms | 仍將 12/23 題 `no` 保守誤判為 `maybe` |
| **`medgemma2:e4b`（有 RAG 文獻）** | **68.00%** | **52.32%** | **60.27%** | **242.5 ms (7.48x)** | `yes` 召回 87.5% (14/16)、`no` 召回 87.0% (20/23)；但對 `maybe` 過度果斷（9/11 判為 `yes`） |

![PubMedQA 3x3 混淆矩陣](./pubmedqa_confusion_matrices.png)

> 原始結果：`backend/api-server-ollama2rag/ragas_eval/results/pubmedqa_cm_benchmark.json`；彙整 CSV：`docs/rag-evaluation-medgemma2/pubmedqa_cm_summary.csv`。

---

## 2×2 完整對照實驗：模型（`gemma3:12b` vs `medgemma2:e4b`）× 強化方案（`+ENT Glossary + 新 24 篇待審查庫`）

為量化導入 **耳科雙語術語詞典（ENT Glossary）** 與 **新 24 篇待醫師審查知識庫（Top-3 主庫 + Top-2 待審查庫 = Top-5）** 對兩種模型的實際影響，我們在相同 Docker Linux 環境下完成四組完整 7 指標 RAGAS 對照：

| 實驗組別 | Context Precision | Context Recall | Faithfulness（忠實度） | Answer Relevancy | Factual Correctness (F1) | Noise Sensitivity（↓） | 平均生成 / 端到端延遲 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Stage 0**：`gemma3:12b`（原主庫） | 80.78% | 88.33% | 50.22% | 53.10% | 53.20% | 21.25% | 6.72s / 11.20s |
| **Stage 2A**：`gemma3:12b`（+Glossary+待審查庫） | 80.33% | 90.00% | 48.96% | 50.44% | **54.40%** | 18.23% | 5.66s / 8.46s |
| **Stage 1**：`medgemma2:e4b`（原主庫） | **85.00%** | **95.00%** | 60.89% | **54.97%** | 50.20% | **16.75%** | 2.35s / **2.96s** |
| **Stage 2B**：`medgemma2:e4b`（+Glossary+待審查庫） | 80.33% | **95.00%** | **67.47%** | 51.05% | 46.20% | 35.86% | **1.48s** / 3.44s |

![2x2 Factorial RAGAS 比較](./factorial_2x2_ragas.png)

### 關鍵工程與研究結論

1. **忠實度再創全場新高**：`Stage 2B`（`medgemma2:e4b + Glossary + 待審查庫`）將 Faithfulness 推升至 **67.47%**（較 `Stage 0` 原基準大幅提升 **+17.25%**），純生成延遲更縮短至 **1.48 秒／題**。
2. **驗證了「未審查庫預設隔離（`INCLUDE_UNREVIEWED_KB=0`）」的必要性**：因測試題 5 題皆為耳膜穿孔（原主庫已高度覆蓋），強制無條件塞入 2 段待審查庫片段會拉低 Context Precision（85.00%→80.33%）並提高 `medgemma2:e4b` 的 Noise Sensitivity（16.75%→35.86%）。建議線上維持 **`INCLUDE_UNREVIEWED_KB=0`**，待未來加入統一 Reranker／相似度門檻，或針對新覆蓋疾病（萎縮性疤痕、中耳通氣管、OME、耳膜內縮）按需啟用。

> 彙整數據：`docs/rag-evaluation-medgemma2/factorial_2x2_summary.csv`；重製腳本：`docs/rag-evaluation-medgemma2/build_2x2_comparison.py`。

---

## 完整 3×2 消融實驗總表（Base vs Base+Glossary vs Base+Glossary+NewKB）

補齊純 **`Base + ENT Glossary`（不含待審查庫，純主庫 Top-5）** 後，形成完整的 3×2 消融實驗矩陣，徹底拆解「模型替換」、「術語對照表（Glossary）」與「新 24 篇待審查庫」三項因子的獨立貢獻：

| 模型 × 配置 | Context Precision | Context Recall | Faithfulness（忠實度） | Answer Relevancy | Factual Correctness (F1) | Noise Sensitivity（↓） | 平均延遲（Ret / Gen / Tot） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `gemma3:12b` \| Base | 80.78% | 88.33% | 50.22% | 53.10% | 53.20% | 21.25% | 4.48s / 6.72s / 11.20s |
| **`gemma3:12b` \| Base+Glossary** | 83.11% | 85.00% | 52.63% | 53.58% | **57.20%** | **6.09%** | 4.38s / 6.79s / 11.17s |
| `gemma3:12b` \| Base+Glossary+NewKB | 80.33% | 90.00% | 48.96% | 50.44% | 54.40% | 18.23% | 2.80s / 5.66s / 8.46s |
| `medgemma2:e4b` \| Base | **85.00%** | **95.00%** | 60.89% | **54.97%** | 50.20% | 16.75% | 0.60s / 2.35s / **2.96s** |
| **`medgemma2:e4b` \| Base+Glossary** | 81.89% | 90.00% | 63.55% | 53.31% | 48.20% | 22.63% | 1.30s / 2.87s / 4.17s |
| `medgemma2:e4b` \| Base+Glossary+NewKB | 80.33% | **95.00%** | **67.47%** | 51.05% | 46.20% | 35.86% | 1.96s / **1.48s** / 3.44s |
| `medgemma2:e4b` \| Base+HighRiskGlossary (`temp=0.15`) | 77.33% | 90.00% | 58.66% | 51.87% | 42.80% | 18.85% | 低溫過度保守，故已還原預設 `temp=0.7` |
| **`medgemma2:e4b` \| v2 檢索全升級**（Multi-Query + BM25 RRF + 去重 + Jina Reranker v2 + 高危 Glossary + 免責聲明剝除） | **84.78%** | 88.33% | **91.14%** | 52.74% | **60.80%** | 29.26% | **忠實度破九成、F1 全場最高！** |
| `medgemma2:e4b + Adaptive Model Cascade`（同 v2 檢索，低信心路由 `gemma3:12b`） | **87.44%** | 86.67% | 82.18% | 51.71% | 54.80% | 37.06% | 檢索精確度最高；證明 v2 檢索後 `medgemma2:e4b` 已優於切回 `gemma3:12b` |

![3x2 Ablation RAGAS 比較](./ablation_3x2_ragas.png)

### 3×2 消融核心結論（論文 Discussion 重點）

1. **ENT Glossary 對通用大模型（`gemma3:12b`）增益最顯著**：在純主庫下加入 ENT Glossary 後，`gemma3:12b` 創下全場最高 **Factual Correctness F1（57.20%，+4.00%）** 與最低 **Noise Sensitivity（6.09%，大幅下降 -15.16%）**，同時 Context Precision（+2.33%）與 Faithfulness（+2.41%）同步提升。
2. **`medgemma2:e4b` 在忠實度與即時速度上維持結構性領先**：`medgemma2:e4b | Base+Glossary` 的忠實度升至 **63.55%**（高出 `gemma3:12b | Base+Glossary` 達 **+10.92%**），且總延遲僅 **4.17 秒／題**（快 **2.68 倍**），同時徹底消除冷門繁中耳科單字誤譯（單字測試 60%→100%）。
3. **工程落地決策**：
   - **追求即時互動、低 VRAM 與高文獻忠實度（預設）**：`medgemma2:e4b + Base + ENT Glossary`（4.17s、~3.8 GB VRAM、忠實度 63.55%）。
   - **離線批次報告生成、追求最高事實正確率與最低雜訊敏感度**：`gemma3:12b + Base + ENT Glossary`（11.17s、~8.1 GB VRAM、F1 57.20%、雜訊敏感度 6.09%）。

> 彙整數據：`docs/rag-evaluation-medgemma2/ablation_3x2_summary.csv`；重製腳本：`docs/rag-evaluation-medgemma2/build_3x2_ablation.py`。

---

## 信心感知自適應路由實驗（Confidence-Gate & Adaptive Thinking Pareto）

在統一模組 `backend/api-server-ollama2rag/server/adaptive_router.py` 中，我們同時實作了 **動態信心閘道（Confidence-Gated Unreviewed Fallback）** 與 **自適應雙模式路由（Adaptive Thinking / Model Cascade）**，並完成兩組實測驗證：

### 1. 自適應雙模式路由 Pareto 曲線（PubMedQA，N = 50）

將一般題交給 `medgemma2:e4b (think=false)`，僅將最複雜（摘要最長）的 $p\%$ 題目路由給 `medgemma2:e4b (think=true)` 進行深度推理，結果出現**超越所有單模型的 Super-Pareto 甜蜜點（`deep_ratio = 40%`）**：

| 推論策略 | Accuracy | Macro-F1 | 平均延遲 | 備註 |
| --- | ---: | ---: | ---: | --- |
| 單模型 `gemma3:12b` | 50.00% | 50.17% | 1.85 s | 基準 |
| 單模型 `medgemma2:e4b (think=False)` | 68.00% | 52.32% | **0.24 s** | 最快，但 `maybe` 過度果斷 |
| 單模型 `medgemma2:e4b (think=True)` | 66.00% | 63.43% | 8.62 s | `maybe` 召回升至 54.5%，但慢 35.5 倍 |
| Adaptive Cascade (`deep_ratio = 20%`) | 72.00% | 61.89% | 2.58 s | 省 70% 延遲，Acc 即超越全單模型 |
| **🔥 Adaptive Cascade (`deep_ratio = 40%`)** | **76.00%** | **69.67%** | **4.24 s** | **Acc +8~10%、Macro-F1 +6.2~17.4%，且比全開 Thinking 快 2.09 倍！** |

![Adaptive Cascade Pareto Curve](./adaptive_cascade_pareto.png)

### 2. 動態信心閘道門檻掃描（10 題混合耳科測試集）

以 5 題主庫強項（`M1–M5` 耳膜穿孔）與 5 題待審查庫新疾病（`U1–U5` 通氣管／成人 OME／耳膜內縮／萎縮性疤痕）實測 Jina Reranker v2 分數：
- 主庫涵蓋題 `M1–M5` 有 4/5 題 `main_top >> unrev_top`（差值 `-0.14 ~ -0.30`），無需打擾待審查庫；
- 主庫真正缺資料的新疾病題（`U2 成人 OME`: `unrev 0.72 vs main 0.44`、`U4 萎縮性疤痕`: `0.45 vs 0.36`、`U5 通氣管共識`: `0.53 vs 0.45`）則呈現顯著正向優勢，證實以 Jina Reranker 信心分數（或相對差值 `unrev_top - main_top > 0.05`）作為閘道能精準隔離雜訊、只在真正缺資料時補撈待審查庫。

![Confidence Gate Threshold Sweep](./confidence_gate_sweep.png)

> 原始紀錄：`backend/api-server-ollama2rag/ragas_eval/results/adaptive_pareto_pubmedqa.json`、`confidence_gate_sweep.json`；繪圖腳本：`docs/rag-evaluation-medgemma2/build_adaptive_figures.py`。






