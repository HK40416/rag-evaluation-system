"""
性价比矩阵（Day 25）

单看质量分或单看成本都会做错决策。矩阵同时放质量、单次成本、P95 延迟，
用「质量分 / 单次成本」算单位成本质量，但先排除质量不达标和长尾延迟的方案。
"""


def _round(value, digits=2):
    return round(float(value), digits)


def build_matrix(rows: list) -> dict:
    """输入方案列表，输出带结论的矩阵

    每个方案字段：name / model / quality_score / cost_per_request / p95_latency_ms
    """
    if not rows:
        return {"rows": [], "best": None, "note": "没有可对比的方案"}

    prepared = []
    for row in rows:
        quality = float(row["quality_score"])
        cost = float(row["cost_per_request"])
        p95 = float(row["p95_latency_ms"])
        prepared.append({
            "name": row.get("name") or row.get("model") or "未命名",
            "model": row.get("model", ""),
            "quality_score": quality,
            "cost_per_request": cost,
            "cost_per_1000_requests": _round(cost * 1000, 2),
            "p95_latency_ms": p95,
            "quality_per_yuan": _round(quality / cost, 1) if cost > 0 else None,
        })

    # 只有质量达标且延迟可接受的方案才有资格竞争「性价比最优」
    eligible = [row for row in prepared
                if row["quality_score"] >= 90
                and row["p95_latency_ms"] <= 3000
                and row["quality_per_yuan"] is not None]
    best = max(eligible, key=lambda row: row["quality_per_yuan"]) if eligible else None

    for row in prepared:
        if row["p95_latency_ms"] > 3000:
            verdict = "延迟高，需异步化"
        elif row["quality_score"] < 90:
            verdict = "质量偏低，适合简单场景"
        elif best and row["name"] == best["name"]:
            verdict = "性价比最优"
        elif best and row["quality_score"] >= best["quality_score"] \
                and row["cost_per_request"] > best["cost_per_request"] * 2:
            verdict = "提升有限，成本偏高"
        else:
            verdict = "可选，但性价比低于最优"
        row["verdict"] = verdict

    return {
        "rows": prepared,
        "best": best["name"] if best else None,
        "note": ("最优方案需同时满足质量 >= 90、P95 <= 3000ms；"
                 "否则先解决质量或延迟，再谈成本"),
    }


def optimization_suggestions(matrix: dict, simple_share: float = 0.7,
                             compression_ratio: float = 0.3,
                             cache_hit: float = 0.25,
                             input_cost_share: float = 0.7) -> list:
    """至少给出 3 条降本建议，并用当前矩阵估算节省比例"""
    rows = matrix.get("rows") or []
    if not rows:
        return []

    cheapest = min(rows, key=lambda row: row["cost_per_request"])
    # 质量相同的价格场景里，用更高价格作为「强模型」代理，便于估算路由收益
    strongest = max(rows, key=lambda row: (row["quality_score"],
                                           row["cost_per_request"]))
    suggestions = []

    # 1. 按难度路由：简单问题走便宜模型，复杂问题走强模型
    if strongest["cost_per_request"] > 0:
        routed = (simple_share * cheapest["cost_per_request"]
                  + (1 - simple_share) * strongest["cost_per_request"])
        saving = max(0.0, 1 - routed / strongest["cost_per_request"])
        suggestions.append({
            "title": "按问题难度两段式路由",
            "detail": ("%d%% 简单问题走 %s，其余走 %s；"
                       "假设简单问题占比与质量不变"
                       % (simple_share * 100, cheapest["name"], strongest["name"])),
            "estimated_saving_pct": _round(saving * 100, 1),
        })

    # 2. 上下文压缩：减少输入 Token
    suggestions.append({
        "title": "上下文压缩 / 减少 top_k",
        "detail": ("输入 Token 约占成本 %d%%，压缩 %d%% 上下文"
                   % (input_cost_share * 100, compression_ratio * 100)),
        "estimated_saving_pct": _round(
            input_cost_share * compression_ratio * 100, 1),
    })

    # 3. 结果缓存：重复问题直接命中
    suggestions.append({
        "title": "高频问题结果缓存",
        "detail": "假设缓存命中率 %d%%，命中后不再调用模型" % (cache_hit * 100),
        "estimated_saving_pct": _round(cache_hit * 100, 1),
    })

    return suggestions
