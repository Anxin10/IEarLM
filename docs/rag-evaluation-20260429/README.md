# iEarLM 五題 RAG 評估圖與數據

本資料夾將 2026-04-29 19:36:34 的既有 RAGAS 評估紀錄製成圖表，沒有重新呼叫模型，也沒有新增或推估實驗數值。資料來源為 `backend/api-server-ollama2rag/ragas_eval/results/eval_20260429_193634.json`。

## 輸出檔案

- `retrieval_metrics.png`／`.svg`：檢索分數平均與五題逐題熱圖。
- `all_metrics.png`／`.svg`：同次評估的七項平均指標，保留零分及較低分項目。
- `per_question_metrics.csv`：五題完整題目及七項原始分數。
- `aggregate_metrics.csv`：由逐題計算的平均、封存平均及指標方向。
- `source_metadata.json`：來源 SHA-256、模型設定與原紀錄的比較警告。
- `build_figures.py`：重製圖表用程式。

PNG 為 300 dpi；SVG 文字轉為向量路徑，適合放大與插入論文。

## 評估設定

題數為 5，均為耳膜穿孔相關問題；Top-K 為 5。生成模型為 `gemma3:12b`，嵌入模型為 `nomic-embed-text`，Jina `jina-reranker-v2-base-multilingual` 重排序已啟用。紀錄含參考答案，但本文未獨立驗證其建立流程或判分者可靠性。

| 指標 | 五題平均 | 方向 |
| --- | ---: | --- |
| Context Precision | 81.33% | 越高越好 |
| Context Recall | 93.33% | 越高越好 |
| Faithfulness | 69.41% | 越高越好 |
| Answer Relevancy | 49.80% | 越高越好 |
| Factual Correctness（F1） | 42.80% | 越高越好 |
| Context Entity Recall | 0.00% | 越高越好 |
| Noise Sensitivity（relevant） | 43.59% | 越低越好 |

圖上百分比為 0–1 指標乘以 100，並非全部都表示分類準確率。Context Precision 包含檢索排序資訊，不應解釋為「81.33% 的片段相關」；Context Recall 衡量參考答案資訊被檢索內容覆蓋的程度。指標定義參考 [RAGAS Context Precision](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_precision/)、[Context Recall](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_recall/) 與 [Noise Sensitivity](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/noise_sensitivity/)。

## 論文圖說建議

圖 X　iEarLM 在五題耳膜穿孔相關問題之初步 RAG 檢索評估。左圖為 Context Precision 與 Context Recall 之算術平均，分別為 81.33% 與 93.33%；右圖呈現逐題分數。測試設定為 Top-K＝5，並啟用 Jina 重排序。結果僅反映本組題目，不代表臨床診斷準確率。

圖 Y　同次五題評估之 RAGAS 七項平均指標。箭頭標示指標方向，其中 Noise Sensitivity 越低越好，其餘指標越高越好。檢索分數與回答品質分別評估；高 Context Recall 不等同生成答案具有同等程度的正確性。

## 使用限制

1. 此批結果僅含五題，未提供重複試驗、信賴區間或獨立臨床驗證，不宜推廣為所有耳科病徵的整體效能。
2. 原紀錄包含知識庫重複片段警告：31 組同來源重複片段、37 個額外重複實例，並強烈建議在版本比較前重建乾淨知識庫。本次忠實保留封存結果，沒有清理後重新評估，因此不製作版本優劣比較圖。
3. Context Entity Recall＝0 為原紀錄值；本次未重新檢查實體抽取或判分原因，不能據此直接認定系統完全未檢索到醫學實體。
4. 沒有 TP／FP／FN／TN 或完整的片段相關性標註。這些圖為平均指標圖與逐題熱圖，不能稱為混淆矩陣。製作檢索二元混淆矩陣前，須先定義評估候選集合、人工相關性標準與每個候選的是否取回判定；未取回但相關的片段也必須有標註。
5. 本次未修改論文 DOCX 或服務程式。
