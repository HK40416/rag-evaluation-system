"""
成本与性能报告 CLI（Day 25）

两种用法：
1. 跑真实链路：采集 20 条黄金集的延迟 + Token，按模型价格算成本，生成性价比矩阵
   python scripts/cost_report.py --dataset golden --limit 20 --model gpt-4o-mini
2. 分析已有方案：直接对一份方案 JSON 做矩阵与建议
   python scripts/cost_report.py --matrix-input schemes.json

注意：无 LLM_API_KEY 时走 mock 生成，Token 由文本估算并标记 token_source=estimated；
质量分是当前 mock 链路的分，不代表真实模型水平。
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from analysis.cost_matrix import build_matrix, optimization_suggestions
from analysis.latency import cost_stats, latency_stats
from evaluation.cost_tracker import MODEL_PRICE, record_generation
from scripts.run_eval import build_report, collect, load_cases


def build_cost_records(cases: list, precomputed: list, model: str) -> list:
    """按真实 prompt 结构估算 Token；有 usage 时应改用 record_generation 的 usage 分支"""
    from prompts.qa_prompt import build_messages

    records = []
    for case, item in zip(cases, precomputed):
        context_text = "\n\n---\n\n".join(item["contexts"]) or "（无相关资料）"
        messages = build_messages(context_text, case["question"])
        prompt_text = "\n".join(message.get("content", "") for message in messages)
        records.append(record_generation(
            model=model,
            prompt_text=prompt_text,
            answer=item["answer"],
            latency_ms=item["duration_ms"],
        ))
    return records


def _price_matrix(records: list, quality_score: float, p95_latency_ms: float) -> list:
    """同一 token 用量套不同模型价格：回答的是「这个用量选哪家更划算」"""
    rows = []
    for model, price in MODEL_PRICE.items():
        costs = [
            record.input_tokens / 1000 * price["input"]
            + record.output_tokens / 1000 * price["output"]
            for record in records
        ]
        rows.append({
            "name": model,
            "model": model,
            "quality_score": round(quality_score, 2),
            "cost_per_request": round(sum(costs) / len(costs), 6),
            "p95_latency_ms": p95_latency_ms,
        })

    # 第 4 个方案：gpt-4o-mini + 上下文压缩 30% + 缓存命中 25%
    # 成本因子 = 缓存 0.75 ×（输入占 70% × 压缩后 70% + 输出 30%）= 0.5925
    mini_cost = next(row["cost_per_request"] for row in rows
                     if row["name"] == "gpt-4o-mini")
    rows.append({
        "name": "gpt-4o-mini(压缩+缓存)",
        "model": "gpt-4o-mini",
        "quality_score": round(quality_score, 2),
        "cost_per_request": round(mini_cost * 0.5925, 6),
        "p95_latency_ms": p95_latency_ms,
    })
    return rows


def _print_matrix(matrix: dict, suggestions: list) -> None:
    print("-" * 78)
    print("%-16s %8s %12s %12s %12s  %s"
          % ("方案", "质量", "单次成本", "千次成本", "P95(ms)", "结论"))
    for row in matrix["rows"]:
        print("%-16s %8.2f %12.6f %12.2f %12.1f  %s"
              % (row["name"], row["quality_score"], row["cost_per_request"],
                 row["cost_per_1000_requests"], row["p95_latency_ms"],
                 row["verdict"]))
    print("最优方案: %s" % (matrix["best"] or "无（质量或延迟未达标）"))
    print("-" * 78)
    for item in suggestions:
        print("[降本建议] %s：%s，预计节省 %.1f%%"
              % (item["title"], item["detail"], item["estimated_saving_pct"]))


def main(argv: list = None) -> int:
    parser = argparse.ArgumentParser(description="成本与性能评测")
    parser.add_argument("--dataset", default="golden")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--model", default="gpt-4o-mini", choices=list(MODEL_PRICE))
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--no-semantic", action="store_true")
    parser.add_argument("--matrix-input", default=None,
                        help="直接分析方案 JSON（跳过真实评测）")
    parser.add_argument("--output", default="reports/cost_perf_v1.json")
    args = parser.parse_args(argv)

    if args.matrix_input:
        with open(args.matrix_input, encoding="utf-8") as f:
            rows = json.load(f)
        matrix = build_matrix(rows)
        suggestions = optimization_suggestions(matrix)
        _print_matrix(matrix, suggestions)
        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "source": args.matrix_input,
            "matrix": matrix,
            "suggestions": suggestions,
        }
    else:
        cases = load_cases(args.dataset)
        if args.limit:
            cases = cases[:args.limit]
        if not cases:
            print("[ERROR] 数据集为空: %s" % args.dataset)
            return 2

        print("预热模型（不计入统计）...")
        from app.rag import ask

        ask(cases[0]["question"])
        print("采集 %d 条真实链路数据..." % len(cases))

        precomputed = collect(cases, concurrency=args.concurrency)
        records = build_cost_records(cases, precomputed, args.model)
        durations = [item["duration_ms"] for item in precomputed]

        latency = latency_stats(durations)
        cost = cost_stats(records)
        report = build_report(cases, precomputed, args.dataset, "cost-probe",
                              use_semantic=not args.no_semantic)
        quality_score = report["total_score"]

        rows = _price_matrix(records, quality_score, latency["p95"])
        matrix = build_matrix(rows)
        suggestions = optimization_suggestions(matrix)

        sources = {record.token_source for record in records}
        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "dataset": args.dataset,
            "case_count": len(cases),
            "selected_model": args.model,
            "token_source": ("estimated" if "estimated" in sources else "usage"),
            "quality_score": quality_score,
            "latency": latency,
            "cost": cost,
            "monthly_cost_at_10k_per_day": round(
                cost["avg_cost_per_request"] * 10000 * 30, 2),
            "matrix": matrix,
            "suggestions": suggestions,
            "notes": [
                "Token 由 prompt / answer 文本估算；有真实 usage 时替换为 usage",
                "P95 为本地并发链路延迟，不含公网模型网络延迟",
                "同一 Token 用量套不同模型价格，质量分相同，不代表真实模型质量对比",
            ],
        }
        print("平均延迟 %.1fms / P95 %.1fms / P99 %.1fms"
              % (latency["avg"], latency["p95"], latency["p99"]))
        print("平均 Token 输入 %.1f / 输出 %.1f"
              % (cost["avg_input_tokens"], cost["avg_output_tokens"]))
        print("单次成本 ¥%.6f / 千次 ¥%.2f"
              % (cost["avg_cost_per_request"], cost["cost_per_1000_requests"]))
        print("质量分 %.2f" % quality_score)

    _print_matrix(matrix, suggestions)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print("报告已保存: %s" % output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
