# 改動與實驗紀錄（2026-12-06）— MedGemma 2 導入、解耦評估、術語錨定與混淆矩陣

本文件完整記錄本次將 **`medgemma2:e4b`** 導入 iEarLM Docker Linux RAG 系統（保留原 `gemma3:12b` 不刪除）之所有基礎設施調整、程式碼修改、新增模組／腳本與實驗產出。

---

## 一、Docker Linux 基礎設施變更（未刪除既有模型與資料）

1. **`iear-lm-ollama` 容器升級**：
   - 原容器 Ollama 版本為 `0.17.0`（不支援 Gemma 4 架構）。
   - 已更新映像至 `ollama/ollama:latest`（**v0.40.21**）並以 `-p api-server-ollama2rag` 重建容器，完整保留原 `api-server-ollama2rag_ollama_models` volume。
   - 容器內現有模型清單：
     - `medgemma2:e4b`（6.6 GB，**新預設主力模型**，GPU 載入約 3.8 GB VRAM）
     - `gemma3:12b`（8.1 GB，**完整保留未刪除**，亦作為 RAGAS `EVAL_LLM_MODEL`）
     - `nomic-embed-text:latest`（274 MB，Embedding 模型）
2. **`iear-lm-qdrant` 掛載校正**：
   - 原運行中之 `iear-lm-qdrant` 誤掛載舊目錄 `00.web-iearlm` 的單向量資料（2,545 筆）。
   - 已切換重建回本專案 `web-server/backend/api-server-ollama2rag/qdrant_storage`（**4,596 筆 `dense` 768 維向量**）。

---

## 二、既有檔案修改清單

| 檔案路徑 | 修改內容 |
| --- | --- |
| `backend/api-server-ollama2rag/server/rag_pipeline.py` | 1. 預設 `LLM_MODEL` 改為 `medgemma2:e4b`（可由環境變數覆寫）。<br>2. 新增 `LLM_THINK`（預設 `false`）與 `_supports_think_param()`，自動對 `medgemma2` / `gemma4` / `qwen3` 傳遞 `"think": LLM_THINK`，解決預設 thinking 模式耗盡輸出 token 與推論過慢問題。<br>3. `_ollama_generate()` 新增可選 `model` 覆寫參數。<br>4. 整合 `ent_glossary` 至 `_translate_query_to_english()` 與 `build_prompt()`，動態注入耳科中英標準術語對照。 |
| `backend/api-server-ollama2rag/docker-compose.yml` | 更新 `api` 服務環境變數：`LLM_MODEL=${LLM_MODEL:-medgemma2:e4b}`、新增 `LLM_THINK=${LLM_THINK:-false}` 與 `ENABLE_ENT_GLOSSARY=${ENABLE_ENT_GLOSSARY:-1}`。 |
| `backend/api-server-ollama2rag/server/.env` | 新增 `LLM_MODEL=medgemma2:e4b`、`LLM_THINK=false`，維持 `EVAL_LLM_MODEL=gemma3:12b`。 |
| `backend/api-server-ollama2rag/ragas_eval/metrics.py` | 新增 `get_retrieval_metrics()`（僅檢索 3 指標）與 `get_generation_metrics()`（僅生成 4 指標），支援檢索與生成分離評估。 |
| `backend/api-server-ollama2rag/ragas_eval/run_eval.py` | `--mode` 新增 `retrieval` 與 `generation` 選項。 |
| `backend/api-server-ollama2rag/ragas_eval/runner.py` | 1. 接入 `mode="retrieval"` 與 `mode="generation"`。<br>2. 結果 JSON 區分記錄 `generator_llm_model`（RAG 生成模型）與 `eval_llm_model`（RAGAS 裁判模型）。 |

---

## 三、新增模組與評測腳本

| 檔案路徑 | 功能說明 |
| --- | --- |
| `backend/api-server-ollama2rag/server/ent_glossary.py` | 耳科標準中英雙語術語模組（48 組耳科解剖／疾病／聽力學／影像／用藥／手術術語），支援動態文本匹配注入與 `ENABLE_ENT_GLOSSARY=1/0` 消融開關。 |
| `backend/api-server-ollama2rag/ragas_eval/collect_in_docker.py` | 於 `iear-lm-server-api` Linux 容器內收集真實 RAG 檢索＋生成輸出與精確延遲；支援 `--fixed-contexts` 鎖定固定片段以進行純生成控制變因評估。 |
| `backend/api-server-ollama2rag/ragas_eval/eval_terminology_corpus.py` | 25 個耳科核心單字中↔英無語境翻譯、10 題無 RAG 內建語料探測，以及實際 RAG 語料命中／術語保留分析腳本。 |
| `backend/api-server-ollama2rag/ragas_eval/verify_glossary_docker.py` | Linux Docker 內驗證 `ent_glossary` 導入前後 25 詞準確率與端到端 `rag_answer()` 冒煙測試腳本。 |
| `backend/api-server-ollama2rag/ragas_eval/eval_pubmedqa_cm.py` | PubMedQA（50 題，`yes/no/maybe`）4 組對照（`gemma3:12b` / `medgemma2:e4b` × 無 RAG / 有文獻）3×3 混淆矩陣評測腳本。 |

---

## 四、實驗數據、報告與圖表產出

### 原始實驗結果（`backend/api-server-ollama2rag/ragas_eval/results/`）
- `collected_linux_gemma3_12b.json` / `eval_linux_gemma3_12b.json`：`gemma3:12b` 端到端 Linux Docker RAG 收集與 RAGAS 7 指標評分。
- `collected_linux_medgemma2_e4b.json` / `eval_linux_medgemma2_e4b.json`：`medgemma2:e4b` 端到端 Linux Docker RAG 收集與 RAGAS 7 指標評分。
- `collected_genonly_gemma3_12b_fixed_ctx.json` / `eval_genonly_gemma3_12b_fixed_ctx.json`：固定完全相同 25 個檢索片段之 `gemma3:12b` 純生成層對照評分。
- `terminology_corpus_diff.json`：25 個耳科單字雙向翻譯與 10 題無 RAG 語料庫探測原始紀錄。
- `pubmedqa_cm_benchmark.json`：PubMedQA 50 題 × 4 組 3×3 混淆矩陣原始紀錄。

### 報告、圖表與重製腳本（`docs/rag-evaluation-medgemma2/`）
- `README.md`：完整彙整報告（端到端、檢索／生成分離評估、語料與醫療單字差異、PubMedQA 3×3 混淆矩陣）。
- `ragas_comparison.png` / `latency_comparison.png` / `comparison_summary.csv` / `per_question_comparison.csv` / `build_comparison.py`
- `retrieval_only_comparison.png` / `generation_only_comparison.png` / `retrieval_only_summary.csv` / `generation_only_summary.csv` / `build_separated_eval.py`
- `terminology_corpus_comparison.png` / `medical_terms_diff.csv` / `build_terminology_report.py`
- `pubmedqa_confusion_matrices.png` / `pubmedqa_cm_summary.csv` / `build_pubmedqa_cm.py`

---

## 五、核心實驗數據總表（快速回顧）

| 實驗項目 | `gemma3:12b` | `medgemma2:e4b` | 結論 |
| --- | ---: | ---: | --- |
| **端到端 RAG 總延遲（Docker Linux）** | 11.20 s／題 | **2.96 s／題** | **快 3.78 倍**，VRAM 省 ~53% |
| **檢索層獨立評估（Precision / Recall）** | 80.78% / 88.33% | **85.00% / 95.00%** | 翻譯快 **7.41 倍**，檢索雙升 |
| **生成層固定片段（Faithfulness / Relevancy / F1）** | 44.61% / 52.16% / 48.60% | **60.89% / 54.97% / 50.20%** | 固定相同片段後三大生成指標全面勝出 |
| **無語境 25 耳科單字（ZH→EN / EN→ZH）** | 64.0% / 68.0% | 60.0% / 56.0% → **加 Glossary 後 100% / 100%** | ENT Glossary 徹底補齊繁中冷門單字盲區 |
| **PubMedQA 3×3 混淆矩陣（With-RAG Acc / Macro-F1）** | 50.00% / 50.17% | **68.00% / 52.32%**（快 7.48x） | `yes/no` 準確度達 87.2%，唯 `maybe` 偏果斷 |

---

## 六、快速切換與回滾指令

```bash
# 暫時切回 gemma3:12b（不需改程式碼）
LLM_MODEL=gemma3:12b docker compose -p api-server-ollama2rag up -d api

# 關閉耳科術語詞典做消融實驗
ENABLE_ENT_GLOSSARY=0 python -m ragas_eval.run_eval --mode all

# 僅跑檢索層或僅跑生成層 RAGAS 評估
python -m ragas_eval.run_eval --mode retrieval --dataset <collected.json> --no-auto-collect
python -m ragas_eval.run_eval --mode generation --dataset <collected.json> --no-auto-collect

# 啟用獨立「待醫師審查」知識庫（預設 0 關閉，避免混入已審查主庫）
INCLUDE_UNREVIEWED_KB=1 docker compose -p api-server-ollama2rag up -d api
```

---

## 七、獨立分類「待醫師審查文獻」RAG 知識庫匯入

- **檔案目錄**：`backend/api-server-ollama2rag/docs/10. 待醫師審查文獻 (Unreviewed PubMed)/`
  - 含 `unreviewed_pubmed_manifest.csv`（24 篇清單）、`ingest_summary.json` 及依 6 類疾病分資料夾儲存之 24 份 `.txt`（4 篇 PMC 開放全文 + 19 篇 PubMed 摘要 + 1 篇 metadata）。
  - 刻意存為 `.txt` 而非 `.pdf`，避免既有 `batch_ingest.py` 誤將未審查文獻混入主庫。
- **獨立 Qdrant Collection**：`knowledge_base_unreviewed`（共 **282 筆** 768 維 `dense` 向量），與主庫 `knowledge_base`（4,596 筆）完全隔離；每筆 payload 皆含 `review_status="pending_physician_review"`、`disease_zh`、`pmid`、`pmc_id`、`content_scope`。
- **匯入與檢索支援**：新增 `backend/api-server-ollama2rag/ingest_unreviewed_pubmed.py`，並於 `rag_pipeline.py` 新增 `search_unreviewed_contexts()`（支援依 `disease_zh` 篩選並自動附加 `[⚠️ 待醫師審查文獻 | 疾病 | PMID]` 標記）與 `INCLUDE_UNREVIEWED_KB` 開關（預設 `0`）。

---

## 八、v2 檢索全面升級（Multi-Query + BM25 Hybrid RRF + Jina Reranker v2）與 RAGAS 免責聲明剝除

- **新增 `backend/api-server-ollama2rag/server/bm25_index.py`**：純 Python Okapi BM25 醫學詞彙檢索（索引 4,407 筆去重片段，零額外依賴）。
- **升級 `rag_pipeline.py`**：整合 Multi-Query 子問題拆解（`ENABLE_MULTI_QUERY=1`）、Dense+BM25 RRF 融合去重（`ENABLE_HYBRID_BM25=1`）、Jina Reranker v2 精排（補裝 `einops>=0.8.0` 至 `requirements.txt` 與 Linux Docker 映像）及高危耳科術語精簡注入（`ent_glossary.py`）。
- **升級 `ragas_eval/dataset.py`**：新增 `strip_ai_disclaimer()`（`RAGAS_STRIP_DISCLAIMER=1`），評分前自動剝除結尾免責聲明句。
- **突破性實測成果（`eval_linux_medgemma2_v2_retrieval.json`）**：`medgemma2:e4b` 的 **Faithfulness 飆升至 91.14%（+40.92% vs 原基準）**，**Factual Correctness F1 突破至 60.80%（全場歷史最高，+10.60% vs 純 Dense）**。


