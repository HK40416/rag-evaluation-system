"""
延迟与成本统计（Day 25）

延迟看分布而不是均值：P95 才能暴露长尾，长尾决定用户投诉。
成本看单次、千次和 Token 结构，才能判断优化空间在输入还是输出。
"""


def percentile(values: list, p: float) -> float:
    """线性插值百分位，与 numpy.percentile 默认算法一致"""
    if not values:
        raise ValueError("空列表没有百分位")
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * p
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction)


def latency_stats(durations_ms: list) -> dict:
    """P50 / P90 / P95 / P99 + 最大值；负数延迟直接报错"""
    values = [float(value) for value in durations_ms if value is not None]
    if not values:
        return {}
    if any(value < 0 for value in values):
        raise ValueError("延迟不能为负")

    return {
        "count": len(values),
        "avg": round(sum(values) / len(values), 1),
        "p50": round(percentile(values, 0.50), 1),
        "p90": round(percentile(values, 0.90), 1),
        "p95": round(percentile(values, 0.95), 1),
        "p99": round(percentile(values, 0.99), 1),
        "max": round(max(values), 1),
    }


def _field(record, name):
    return record.get(name) if isinstance(record, dict) else getattr(record, name)


def cost_stats(records: list) -> dict:
    """单次成本 / 千次成本 / 输入输出 Token 分布"""
    if not records:
        return {}

    costs = [float(_field(record, "cost")) for record in records]
    tokens_in = [_field(record, "input_tokens") for record in records]
    tokens_out = [_field(record, "output_tokens") for record in records]
    count = len(records)

    return {
        "request_count": count,
        "avg_cost_per_request": round(sum(costs) / count, 5),
        "total_cost": round(sum(costs), 4),
        "cost_per_1000_requests": round(sum(costs) / count * 1000, 2),
        "avg_input_tokens": round(sum(tokens_in) / count, 1),
        "avg_output_tokens": round(sum(tokens_out) / count, 1),
        "total_input_tokens": int(sum(tokens_in)),
        "total_output_tokens": int(sum(tokens_out)),
    }
