# iEarLM 離線醫療 RAG 系統升級與效能評估總報告（2026-12-06 ~ 12-07）
主題：MedGemma 2 E4B 導入、檢索／生成分離評估、耳科術語錨定、v2 混合檢索升級、獨立待審查知識庫、PubMedQA 3×3 混淆矩陣與自適應路由 Pareto 分析

---

## 一、專案背景與改動總覽（Docker Linux 環境）
本批次改動於完全一致的 Docker Linux 容器環境（`iear-lm-server-api` + `iear-lm-qdrant` 4,596 筆 `dense` 768 維向量 + `iear-lm-ollama` 升級至 v0.40.21 + NVIDIA RTX 3090 24GB）下進行，確保 Linux 生產環境 100% 可重現。

### 主要系統與程式碼改動
1. **主力模型切換（保留舊模型不刪除）**：
   - 升級 `iear-lm-ollama` 至 `ollama/ollama:latest`（v0.40.21）以支援 Gemma 4 架構，拉取 `medgemma2:e4b`（6.6 GB，GPU 載入僅 ~3.8 GB VRAM），完整保留原主力模型 `gemma3:12b`（8.1 GB）與 `nomic-embed-text`（274 MB）。
   - 於 `rag_pipeline.py`、`docker-compose.yml`、`.env` 將預設模型切為 `medgemma2:e4b`，並新增 `LLM_THINK=false` 控制（避免預設 thinking 模式耗盡輸出 token 與拖慢推論）與 `LLM_TEMPERATURE=0.7` 可調參數。
2. **耳科雙語標準術語對照模組（`ent_glossary.py`）**：
   - 建立 48 組耳科中英臨床術語詞典，採非對稱動態注入：查詢中譯英使用完整詞典、生成階段僅注入最多 6 條高危易錯術語（如膽脂瘤、氣骨導差、聽小骨鏈、耳漏、弛緩部），徹底根除 4B 小模型在冷門繁中單字的誤譯盲區（25 詞中↔英準確率從 60% / 56% 飆升至 **100% / 100%**）。
3. **v2 檢索全面升級（解決 62.7% Retrieval Gap）**：
   - 透過 51 個 Ground Truth 臨床要點覆蓋健檢，發現原純 Dense Top-5 僅覆蓋 25.5%（13/51），有高達 **62.7%（32/51）** 要點明明存在於主庫卻未排進 Top-5。
   - 實作三項升級：① **Multi-Query 子問題拆解**（`ENABLE_MULTI_QUERY=1`）、② 零額外依賴純 Python **Okapi BM25 醫學詞彙混合檢索 + RRF 去重**（`bm25_index.py`，索引 4,407 筆唯一片段，`ENABLE_HYBRID_BM25=1`）、③ 補裝 `einops>=0.8.0` 啟用 Linux Docker 內 **Jina Reranker v2** 跨語言精排。
4. **未經醫師審查文獻獨立隔離分類**：
   - 匯入 24 篇涵蓋 6 類耳疾（耳膜破洞、萎縮性疤痕、耳膜硬化、中耳通氣管、中耳積水 OME、耳膜內縮）之 PubMed/PMC 文獻（4 篇 PMC 開放全文 + 19 篇 PubMed 結構化摘要 + 1 篇 metadata），歸檔於 `docs/10. 待醫師審查文獻 (Unreviewed PubMed)/`（.txt 格式避免混入 PDF 主流程），向量獨立寫入 Qdrant `knowledge_base_unreviewed`（282 筆），與主庫 `knowledge_base`（4,596 筆）完全隔離；預設 `INCLUDE_UNREVIEWED_KB=0`，啟用時自動加上 `[⚠️ 待醫師審查文獻 | 疾病 | PMID]` 標記。
5. **信心感知自適應路由模組（`adaptive_router.py`）**：
   - 實作「動態信心閘道（Confidence-Gated Unreviewed Fallback）」與「自適應雙模式路由（Adaptive Thinking / Model Cascade）」，新增 `rag_answer_with_trace()` 完整記錄路由軌跡。
6. **RAGAS 評估框架升級（`metrics.py`, `dataset.py`, `runner.py`, `run_eval.py`）**：
   - 新增 `--mode retrieval` 與 `--mode generation` 分離評估模式；區分記錄 `generator_llm_model` 與 `eval_llm_model`；新增 `strip_ai_disclaimer()` 自動剝除結尾免責聲明句；預設停用跨語言失效的 `ContextEntityRecall`（原恆為 0%），精簡為 6 項有效指標。

---

## 二、核心實驗結果與數據對照

### 1. 檢索層與生成層分離評估（Decoupled Evaluation，黃金 5 題耳科 RAG）
- **檢索層獨立評估（Retrieval-Only）**：`medgemma2:e4b` 中譯英檢索速度比 `gemma3:12b` 快 **7.41 倍**（0.60s vs 4.48s），Context Precision 提升 **+4.22%**（85.00% vs 80.78%），Context Recall 提升 **+6.67%**（95.00% vs 88.33%）。
- **生成層固定相同 25 個檢索片段（Generation-Only）**：排除檢索差異後，`medgemma2:e4b` 在三大生成指標全面勝出——Faithfulness **60.89% vs 44.61%（+16.28%）**、Answer Relevancy **54.97% vs 52.16%（+2.81%）**、Factual Correctness F1 **50.20% vs 48.60%（+1.60%）**，且純生成快 **1.57 倍**（2.35s vs 3.69s）。

### 2. 黃金五題系統演進里程碑（純主庫 Top-5，相同裁判 `gemma3:12b`）
- **原基準 `gemma3:12b`（純 Dense）**：Precision 80.78% | Recall 88.33% | Faithfulness 50.22% | Relevancy 53.10% | F1 53.20% | Noise 21.25% | 延遲 11.20s
- **`gemma3:12b + Base + ENT Glossary`**：Precision 83.11% | Recall 85.00% | Faithfulness 52.63% | Relevancy 53.58% | F1 57.20% | Noise **6.09%** | 延遲 11.17s
- **`medgemma2:e4b`（純 Dense）**：Precision 85.00% | Recall **95.00%** | Faithfulness 60.89% | Relevancy **54.97%** | F1 50.20% | Noise 16.75% | 延遲 **2.96s**
- **🏆 冠軍版 `medgemma2:e4b` + v2 檢索全升級（Multi-Query + BM25 RRF + 去重 + Jina Reranker v2 + 高危 Glossary + 免責聲明剝除）**：Precision 84.78% | Recall 88.33% | **Faithfulness 91.14%（+40.92% 破九成！）** | Relevancy 52.74% | **Factual Correctness F1 60.80%（全場最高！）** | Noise 29.26% | 延遲 ~6.0s
- **`medgemma2:e4b + Adaptive Model Cascade`（低信心路由 `gemma3:12b`）**：Precision **87.44%** | Recall 86.67% | Faithfulness 82.18% | Relevancy 51.71% | F1 54.80% | Noise 37.06%（證明 v2 檢索後 `medgemma2:e4b` 本身表現已優於切回 `gemma3:12b`）

### 3. 醫療單字與內建語料庫差異（無 RAG vs 有 RAG）
- 無 RAG 時，12B 通用模型 `gemma3:12b` 靠參數量記住較多中文醫學單字與百科知識（單字 ZH→EN 64%、EN→ZH 68%、10 題無 RAG 語料探測 85% vs `medgemma2:e4b` 的 60%、56%、70%）。
- 典型無語境誤譯：`medgemma2:e4b` 曾將 `otorrhea` 誤譯為「尿液溢出」、`cholesteatoma` 誤譯為「乳突腫」；`gemma3:12b` 則將 `膽脂瘤` 誤譯為「Gallbladder polyps（膽囊息肉）」、`鼓膜硬化` 誤譯為「Otosclerosis（耳硬化症）」。
- 導入 `ent_glossary.py` 後，`medgemma2:e4b` 的 25 個耳科核心單字雙向翻譯準確率雙雙達到 **100.0%（25/25）**，且接上 RAG 英文知識庫後忠實度高達 **91.14%**、每題平均保留 5.8 個英文醫學術語。

### 4. PubMedQA 3×3 混淆矩陣與自適應 Thinking Pareto 曲線（N = 50，`yes/no/maybe`，二次重現 100% 一致）
- `gemma3:12b`（無 RAG）：Accuracy 24.00% | Macro-F1 19.76% | 93.6ms
- `medgemma2:e4b`（無 RAG）：Accuracy 34.00% | Macro-F1 33.07% | 86.6ms
- `gemma3:12b`（有 RAG 文獻）：Accuracy 50.00% | Macro-F1 50.17% | 1,846.8ms
- `medgemma2:e4b (think=False)`（有 RAG 文獻）：Accuracy 68.00% | Macro-F1 52.32% | **242.7ms（快 7.6 倍）**，但對 `maybe` 過度果斷（9/11 判為 `yes`）
- `medgemma2:e4b (think=True)`（有 RAG 文獻）：Accuracy 66.00% | Macro-F1 63.43% | 8,616.1ms（`maybe` 召回升至 54.5%，但慢 35.5 倍）
- **🔥 Adaptive Thinking Cascade（僅 40% 最長／複雜摘要路由至 `think=True`）**：**Accuracy 76.00% | Macro-F1 69.67% | 4.24s**——形成 Super-Pareto 甜蜜點，Accuracy 與 Macro-F1 同時超越所有單模型，延遲僅為全開 Thinking 的一半！

### 5. 動態信心閘道門檻掃描（10 題混合耳科題，Jina Reranker v2）
- 5 題主庫強項題（耳膜穿孔）有 4/5 題 `main_top >> unrev_top`（差值 -0.14 至 -0.30）；
- 3 題主庫真正缺資料之新疾病題（成人 OME `0.72 vs 0.44`、萎縮性疤痕 `0.45 vs 0.36`、通氣管共識 `0.53 vs 0.45`）待審查庫分數顯著領先，驗證了「預設隔離 `INCLUDE_UNREVIEWED_KB=0`、僅在信心差值達標時按需補撈」的臨床安全架構。

---

## 三、最終上線配置與後續研究建議
- **線上預設配置**：`LLM_MODEL=medgemma2:e4b`、`LLM_THINK=false`、`LLM_TEMPERATURE=0.7`、`ENABLE_MULTI_QUERY=1`、`ENABLE_HYBRID_BM25=1`、`ENABLE_RERANKER=1`、`ENABLE_ENT_GLOSSARY=1`、`INCLUDE_UNREVIEWED_KB=0`、`ADAPTIVE_CASCADE_MODE=off`。
- **後續建議**：將自建耳科黃金測試集從 5 題擴充至 30–50 題（涵蓋耳膜穿孔、急慢性中耳炎、耳膜硬化、膽脂瘤），並優先將待審查庫中臨床濃縮度極高的 `PMID:32491810`（StatPearls）與 `PMID:38286491`（CMAJ 2024）送醫師審查轉入主庫。
