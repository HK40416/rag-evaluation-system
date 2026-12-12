"""成本与性能评测测试（Day 25）"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from analysis.cost_matrix import build_matrix, optimization_suggestions
from analysis.latency import cost_stats, latency_stats
from evaluation.cost_tracker import (CostRecord, estimate_tokens, measure_call,
                                     record_generation)
from scripts.cost_report import build_cost_records
from scripts.cost_report import main as cost_main


def test_estimate_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("退款政策") == 4
    assert estimate_tokens("hello world") == 3
    assert estimate_tokens("退款 policy") >= 3


def test_cost_record_price():
    record = CostRecord("gpt-4o-mini", 1000, 500, 800)
    assert record.total_tokens == 1500
    assert round(record.cost, 4) == 0.0033          # 0.0011 + 0.0022
    assert CostRecord("unknown-model", 1000, 1000, 10).cost == 0


def test_record_generation_estimated_and_usage():
    estimated = record_generation("deepseek-chat", "退款政策是什么", "支持 7 天退款", 120)
    assert estimated.token_source == "estimated"
    assert estimated.input_tokens > 0 and estimated.output_tokens > 0

    real = record_generation("deepseek-chat", "ignored", "ignored", 90,
                             usage={"prompt_tokens": 120, "completion_tokens": 30})
    assert real.token_source == "usage"
    assert (real.input_tokens, real.output_tokens) == (120, 30)


def test_measure_call_extracts_usage():
    def fake_llm():
        return {"model": "gpt-4o-mini", "content": "ok",
                "usage": {"prompt_tokens": 80, "completion_tokens": 20}}

    resp, record = measure_call(fake_llm)
    assert resp["content"] == "ok"
    assert record.model == "gpt-4o-mini"
    assert record.input_tokens == 80 and record.output_tokens == 20
    assert record.latency_ms >= 0


def test_latency_percentiles():
    stats = latency_stats([100, 200, 300, 400, 500])
    assert stats["avg"] == 300.0
    assert stats["p50"] == 300.0
    assert stats["p90"] == 460.0
    assert stats["p95"] == 480.0
    assert stats["p99"] == 496.0
    assert stats["max"] == 500.0
    assert stats["count"] == 5
    assert latency_stats([]) == {}


def test_latency_rejects_negative():
    try:
        latency_stats([100, -1])
    except ValueError:
        pass
    else:
        raise AssertionError("负延迟应该报错")


def test_cost_stats():
    records = [
        CostRecord("gpt-4o-mini", 1000, 500, 100),
        CostRecord("gpt-4o-mini", 2000, 0, 120),
    ]
    stats = cost_stats(records)
    assert stats["request_count"] == 2
    assert stats["avg_input_tokens"] == 1500.0
    assert stats["avg_output_tokens"] == 250.0
    assert stats["total_input_tokens"] == 3000
    assert stats["avg_cost_per_request"] == 0.00275
    assert stats["cost_per_1000_requests"] == 2.75
    assert cost_stats([]) == {}


def _matrix_rows():
    return [
        {"name": "模型 A", "quality_score": 92, "cost_per_request": 0.008,
         "p95_latency_ms": 1200},
        {"name": "模型 B", "quality_score": 95, "cost_per_request": 0.035,
         "p95_latency_ms": 2800},
        {"name": "模型 C", "quality_score": 88, "cost_per_request": 0.002,
         "p95_latency_ms": 600},
        {"name": "模型 D", "quality_score": 96, "cost_per_request": 0.020,
         "p95_latency_ms": 3500},
    ]


def test_matrix_conclusions():
    matrix = build_matrix(_matrix_rows())
    verdicts = {row["name"]: row["verdict"] for row in matrix["rows"]}
    assert matrix["best"] == "模型 A"
    assert verdicts["模型 A"] == "性价比最优"
    assert verdicts["模型 B"] == "提升有限，成本偏高"
    assert verdicts["模型 C"] == "质量偏低，适合简单场景"
    assert verdicts["模型 D"] == "延迟高，需异步化"
    assert matrix["rows"][0]["cost_per_1000_requests"] == 8.0
    assert matrix["rows"][0]["quality_per_yuan"] == 11500.0


def test_matrix_empty_and_suggestions():
    assert build_matrix([])["best"] is None
    suggestions = optimization_suggestions(build_matrix(_matrix_rows()))
    assert len(suggestions) >= 3
    for item in suggestions:
        assert 0 <= item["estimated_saving_pct"] <= 100
    routing = next(item for item in suggestions
                   if item["title"] == "按问题难度两段式路由")
    assert routing["estimated_saving_pct"] > 0


def test_build_cost_records_uses_prompt_and_answer():
    cases = [{"id": "c1", "question": "退款政策是什么"}]
    precomputed = [{
        "question": "退款政策是什么",
        "answer": "支持 7 天无理由退款。",
        "contexts": ["支持 7 天无理由退款，商品不影响二次销售。"],
        "duration_ms": 150.0,
        "error": None,
    }]
    records = build_cost_records(cases, precomputed, "gpt-4o-mini")
    assert len(records) == 1
    assert records[0].token_source == "estimated"
    assert records[0].input_tokens > records[0].output_tokens
    assert records[0].latency_ms == 150


def test_cost_cli_matrix_input(tmp_path):
    source = tmp_path / "schemes.json"
    output = tmp_path / "report.json"
    source.write_text(json.dumps(_matrix_rows(), ensure_ascii=False),
                      encoding="utf-8")

    code = cost_main(["--matrix-input", str(source), "--output", str(output)])
    assert code == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["matrix"]["best"] == "模型 A"
    assert len(payload["suggestions"]) >= 3
