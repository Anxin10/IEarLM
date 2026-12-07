# 🩺 IEAR-LM — Intelligent Ear Analysis & Medical RAG System

<div align="center">

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg?logo=python&logoColor=white)
![MedGemma 2](https://img.shields.io/badge/LLM-MedGemma%202%20E4B-4285F4.svg?logo=google&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-0.40%2B-000000.svg)
![Qdrant](https://img.shields.io/badge/VectorDB-Qdrant-DC244C.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688.svg?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB.svg?logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Deploy-Docker%20Linux-2496ED.svg?logo=docker&logoColor=white)

**離線可部署的耳科智慧輔助診斷系統 — 整合 YOLOv7-seg 耳鏡病灶分割、MedGemma 2 跨語言混合醫療 RAG 與臨床報告生成**

[📊 MedGemma 2 完整評測報告](docs/rag-evaluation-medgemma2/README.md) • [📝 最新改動紀錄](docs/rag-evaluation-medgemma2/CHANGELOG_2026-12-06.md) • [📖 系統完整文檔](docs/README.md) • [🚀 快速開始](docs/QUICK_START.md)

</div>

---

## ✨ 最新重大升級（2026-12）— MedGemma 2 E4B + v2 混合檢索 RAG

本版本於完全一致的 **Docker Linux（RTX 3090 24GB）** 環境下完成核心 LLM 與 RAG 管線全面升級：

- 🧠 **導入 Google MedGemma 2 E4B（基於 Gemma 4）**：升級 Docker Ollama 至 `v0.40.21`，預設切換為 `medgemma2:e4b`（完整保留原 `gemma3:12b` 供隨時切換），GPU 顯存佔用由 `8.1 GB` 降至 **`~3.8 GB`（省 53%）**，純推論速度最高達 **128.5 tok/s**。
- 🔍 **v2 混合檢索管線**：整合 **Multi-Query 臨床子問題拆解** + **純 Python Okapi BM25 詞彙檢索與 Dense RRF 融合去重**（`bm25_index.py`）+ **Jina Reranker v2 跨語言精排**，解決複合臨床題 62.7% 檢索漏檢瓶頸。
- 🏷️ **非對稱耳科雙語術語錨定（`ent_glossary.py`）**：48 組耳科中英臨床詞典（查詢端全詞典、生成端僅注入高危易錯詞），將 `medgemma2:e4b` 的 25 個耳科核心單字雙向翻譯準確率由 **60% / 56% 提升至 100% / 100%**。
- 🛡️ **待醫師審查文獻隔離架構**：新增 24 篇涵蓋 6 類耳疾（耳膜破洞、萎縮性疤痕、耳膜硬化、中耳通氣管、OME、耳膜內縮）之 PubMed/PMC 文獻，完全隔離儲存於獨立 Qdrant Collection `knowledge_base_unreviewed`（預設關閉 `INCLUDE_UNREVIEWED_KB=0`），不汙染已審查主庫。
- 🔀 **信心感知自適應路由（`adaptive_router.py`）**：支援 **動態信心閘道（Confidence-Gated Fallback）** 與 **自適應雙模式路由（Adaptive Thinking / Model Cascade）**。

---

## 📊 效能與品質實測摘要（Docker Linux 同環境對照）

### 1. 黃金五題耳科 RAG 系統演進（RAGAS，純主庫 Top-5，裁判 `gemma3:12b`）

| 系統演進版本 | Context Precision | Context Recall | Faithfulness（忠實度） | Answer Relevancy | Factual Correctness (F1) | 平均端到端延遲 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **原系統基準**：`gemma3:12b`（純 Dense） | 80.78% | 88.33% | 50.22% | 53.10% | 53.20% | 11.20 s |
| **換模型**：`medgemma2:e4b`（純 Dense） | 85.00% | **95.00%** | 60.89% | **54.97%** | 50.20% | **2.96 s**（快 3.78x） |
| **🏆 冠軍版：`medgemma2:e4b` + v2 混合檢索 + 高危 Glossary** | **84.78%** | 88.33% | **91.14% (+40.9%)** | 52.74% | **60.80% (+7.6%)** | ~6.0 s（快 1.87x） |

<details>
<summary>📈 點擊展開 3×2 消融實驗比較圖（Base vs Base+Glossary vs Base+Glossary+NewKB）</summary>

![3x2 Ablation Study](docs/rag-evaluation-medgemma2/ablation_3x2_ragas.png)

</details>

### 2. PubMedQA 3×3 混淆矩陣與自適應 Thinking Pareto 曲線（N = 50，`Yes / No / Maybe`）

| 推論策略（With-RAG Context） | Accuracy | Macro-F1 | 平均延遲 | 說明 |
| :--- | :---: | :---: | :---: | :--- |
| `gemma3:12b` | 50.00% | 50.17% | 1.85 s | 偏保守，常將 `no` 誤判為 `maybe` |
| `medgemma2:e4b (think=False)` | 68.00% | 52.32% | **0.24 s** | `yes/no` 準確率達 87.2%，速度最快（7.6x） |
| `medgemma2:e4b (think=True)` | 66.00% | 63.43% | 8.62 s | `maybe` 召回升至 54.5%，但延遲高 35.5x |
| **🔥 Adaptive Thinking Cascade（40% 複雜題路由）** | **76.00%** | **69.67%** | **4.24 s** | **Super-Pareto 甜蜜點：同時超越所有單模型且省一半延遲** |

<details>
<summary>📊 點擊展開 PubMedQA 3×3 混淆矩陣與 Pareto 曲線圖</summary>

![PubMedQA 3x3 Confusion Matrices](docs/rag-evaluation-medgemma2/pubmedqa_confusion_matrices.png)

![Adaptive Cascade Pareto Curve](docs/rag-evaluation-medgemma2/adaptive_cascade_pareto.png)

</details>

> 完整實驗數據（含檢索／生成分離評估、25 詞醫療單字對照、動態信心閘道門檻掃描與重製腳本）請見 [docs/rag-evaluation-medgemma2/README.md](docs/rag-evaluation-medgemma2/README.md)。

---

## 🧩 核心功能

- **AI 耳鏡影像分割與檢測**：基於 YOLOv7-seg 模型，支援動態圓形自動裁切與外耳道 (EAC) / 耳膜 (TM) 病徵辨識。
- **跨語言混合醫療 RAG 問答**：整合 `MedGemma 2 E4B`、Multi-Query、Okapi BM25 + Qdrant Dense RRF、Jina Reranker v2 與耳科雙語術語詞典。
- **病患與個案管理**：以 SQLModel (SQLite) 完整記錄病患歷史、檢測影像與病理特徵（SQL Persistence for EAC/TM Findings）。
- **即時耳鏡串流與語音輔助**：支援數位耳鏡 UDP 串流擷取、離線 STT 語音轉文字與富文本診斷報告一鍵匯出。

---

## 🏗️ 專案架構

```text
web-server/
├── frontend/                              # 前端 Web 應用（React 19 + TypeScript + Vite）
├── backend/
│   ├── api-server-yolov7seg/              # YOLOv7-seg 圖像分割檢測 API (Port 5000 / 8222)
│   └── api-server-ollama2rag/             # RAG 知識庫與個案管理 API (Port 9000)
│       ├── docker-compose.yml             # Docker Linux 完整編排（Qdrant + Ollama + API + STT）
│       ├── batch_ingest.py                # 主知識庫 PDF 批次匯入工具
│       ├── ingest_unreviewed_pubmed.py    # 待醫師審查 PubMed/PMC 獨立隔離匯入工具
│       ├── server/
│       │   ├── app.py                     # FastAPI 核心服務
│       │   ├── rag_pipeline.py            # v2 混合 RAG 管線（Multi-Query + BM25 + Reranker + Router）
│       │   ├── bm25_index.py              # 輕量純 Python Okapi BM25 醫學詞彙檢索
│       │   ├── ent_glossary.py            # 48 組耳科雙語標準術語對照模組
│       │   └── adaptive_router.py         # 動態信心閘道與自適應雙模式路由
│       └── ragas_eval/                    # RAGAS 分離評估、醫療術語與 PubMedQA 混淆矩陣基準套件
├── deploy/                                # Linux 部署與服務管理腳本
├── docs/
│   ├── rag-evaluation-medgemma2/          # MedGemma 2 導入、消融實驗、混淆矩陣與 Pareto 完整報告
│   ├── rag-evaluation-20260429/           # 歷史 RAG 基準封存
│   ├── README.md                          # 系統完整技術說明
│   ├── QUICK_START.md                     # 快速入門指南
│   └── SQL_SCHEMA.md                      # 資料庫架構與 ER 圖
├── CONTRIBUTING.md
├── LICENSE
└── README.md
```

---

## 🚀 快速開始（Docker Linux）

### 1. 啟動 RAG 後端與模型容器
```bash
cd backend/api-server-ollama2rag
docker compose up -d

# 首次啟動拉取預設模型（需 Ollama >= 0.40 以支援 MedGemma 2 / Gemma 4）
docker exec iear-lm-ollama ollama pull medgemma2:e4b
docker exec iear-lm-ollama ollama pull nomic-embed-text
```

### 2. 關鍵環境變數開關（支援一鍵切換與消融實驗）

| 環境變數 | 預設值 | 說明 |
| :--- | :---: | :--- |
| `LLM_MODEL` | `medgemma2:e4b` | 主力生成模型（可切回 `gemma3:12b`） |
| `LLM_THINK` | `false` | 控制 MedGemma 2 / Gemma 4 thinking 模式開關 |
| `LLM_TEMPERATURE` | `0.7` | 生成溫度 |
| `ENABLE_MULTI_QUERY` | `1` | Multi-Query 臨床子問題拆解 |
| `ENABLE_HYBRID_BM25` | `1` | Okapi BM25 + Dense RRF 混合檢索去重 |
| `ENABLE_RERANKER` | `1` | Jina Reranker v2 跨語言重排序 |
| `ENABLE_ENT_GLOSSARY` | `1` | 耳科中英雙語標準術語動態錨定 |
| `INCLUDE_UNREVIEWED_KB` | `0` | 是否納入獨立待審查庫（預設關閉確保臨床安全） |
| `CONFIDENCE_GATE_UNREVIEWED` | `0` | 啟用 Jina 信心分數動態閘道補撈待審查庫 |
| `ADAPTIVE_CASCADE_MODE` | `off` | 自適應路由模式（`off` / `thinking` / `model_cascade`） |

### 3. 啟動前端應用
```bash
cd frontend
npm install
npm run dev
```

---

## 📚 服務埠號與文檔導航

| 服務模組 | 連接埠 | 說明 |
| :--- | :---: | :--- |
| **Frontend Web** | `3000` | React 19 + Vite 前端介面 |
| **YOLOv7-seg API** | `5000` / `8222` | 耳鏡影像檢測與分割服務 |
| **RAG & Case API** | `9000` | 個案管理、v2 混合 RAG 與耳鏡串流 API |
| **Qdrant Vector DB** | `6333` | `knowledge_base`（已審查）與 `knowledge_base_unreviewed`（隔離） |
| **Ollama LLM** | `11434` | 本地推論引擎（`medgemma2:e4b`、`gemma3:12b`、`nomic-embed-text`） |

- 📊 [MedGemma 2 完整評測與消融報告](docs/rag-evaluation-medgemma2/README.md)
- 📝 [2026-12 改動與實驗紀錄](docs/rag-evaluation-medgemma2/CHANGELOG_2026-12-06.md)
- 📖 [完整專案說明](docs/README.md) • [快速開始指南](docs/QUICK_START.md) • [SQL 架構](docs/SQL_SCHEMA.md)

---

## 📄 許可證與聯繫方式

本專案採用 [MIT License](LICENSE) 開源授權。
- **維護者**：Anxin10
- **GitHub**：[https://github.com/Anxin10/IEarLM](https://github.com/Anxin10/IEarLM)
- **問題回報**：[GitHub Issues](https://github.com/Anxin10/IEarLM/issues)
