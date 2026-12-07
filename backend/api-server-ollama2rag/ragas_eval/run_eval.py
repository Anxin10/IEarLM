"""
RAGAS 評估模組 — CLI 入口

用法：
    # 使用預設測試資料跑核心指標
    python -m ragas_eval.run_eval

    # 指定測試資料和全量指標
    python -m ragas_eval.run_eval --dataset path/to/test.json --mode all

    # 只驗證配置（不跑評估）
    python -m ragas_eval.run_eval --dry-run

    # 測試單一問題
    python -m ragas_eval.run_eval --question "急性中耳炎的主要症狀？"

    # 從 RAG pipeline 收集資料並存檔（不跑評估）
    python -m ragas_eval.run_eval --collect-only --dataset path/to/questions.json
"""

import argparse
import sys
import os

# 確保 server/ 在 sys.path 中（供 rag_pipeline import 用）
SERVER_DIR = os.path.join(os.path.dirname(__file__), "..", "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)


def main():
    parser = argparse.ArgumentParser(
        description="RAGAS RAG Pipeline 評估工具 — IEarLM",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
範例:
  python -m ragas_eval.run_eval                          # 預設測試資料 + 核心指標
  python -m ragas_eval.run_eval --mode all               # 全部 7 個指標
  python -m ragas_eval.run_eval --dry-run                # 只驗證配置
  python -m ragas_eval.run_eval --question "什麼是膽脂瘤？"  # 單題評估
  python -m ragas_eval.run_eval --collect-only            # 只收集資料不評估
        """,
    )

    parser.add_argument(
        "--dataset",
        type=str,
        default=None,
        help="測試資料 JSON 檔路徑（預設使用 test_data/sample_medical.json）",
    )
    parser.add_argument(
        "--mode",
        choices=["core", "advanced", "retrieval", "generation", "all"],
        default="core",
        help="指標模式: core=核心5個, advanced=進階2個, retrieval=僅檢索3個, generation=僅生成4個, all=全部7個 （預設: core）",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="檢索 top_k 個知識片段（預設: 5）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只驗證配置（LLM/Embedding 連線），不實際執行評估",
    )
    parser.add_argument(
        "--question",
        type=str,
        default=None,
        help="對單一問題進行快速評估",
    )
    parser.add_argument(
        "--ground-truth",
        type=str,
        default=None,
        help="單題評估時的參考答案（搭配 --question 使用）",
    )
    parser.add_argument(
        "--collect-only",
        action="store_true",
        help="只從 RAG pipeline 收集資料（不跑評估），結果存入 results/",
    )
    parser.add_argument(
        "--no-auto-collect",
        action="store_true",
        help="不自動從 RAG pipeline 收集缺少的 contexts/answer",
    )

    args = parser.parse_args()

    # 載入 .env
    from dotenv import load_dotenv
    load_dotenv(os.path.join(SERVER_DIR, ".env"))

    from .runner import run_evaluation, run_single_question
    from .dataset import load_test_data, collect_from_rag_pipeline, save_test_data

    # === 單題評估 ===
    if args.question:
        print(f"\n🔬 單題評估: {args.question}")
        result = run_single_question(
            question=args.question,
            ground_truth=args.ground_truth,
            top_k=args.top_k,
            mode=args.mode,
        )
        return

    # === 只收集資料 ===
    if args.collect_only:
        dataset_path = args.dataset or os.path.join(
            os.path.dirname(__file__), "test_data", "sample_medical.json"
        )
        data = load_test_data(dataset_path)
        questions = [item["question"] for item in data]

        print(f"\n📡 從 RAG pipeline 收集 {len(questions)} 個問題的回答和 contexts...")
        collected = collect_from_rag_pipeline(questions, args.top_k)

        # 合併 ground_truth
        for orig, coll in zip(data, collected):
            if orig.get("ground_truth"):
                coll["ground_truth"] = orig["ground_truth"]

        output_path = os.path.join(
            os.path.dirname(__file__), "results", "collected_data.json"
        )
        save_test_data(collected, output_path)
        print(f"\n✅ 收集完成! 結果存入: {output_path}")
        return

    # === 完整評估 ===
    result = run_evaluation(
        test_data_path=args.dataset,
        mode=args.mode,
        auto_collect=not args.no_auto_collect,
        top_k=args.top_k,
        dry_run=args.dry_run,
    )

    # 非互動模式下的退出碼
    if result.get("status") == "error":
        sys.exit(1)


if __name__ == "__main__":
    main()
