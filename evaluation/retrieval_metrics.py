# -*- coding: utf-8 -*-
"""TraceRAG 专用检索指标

平台原有 metrics/rag.py 与 evaluation/rag_evaluator.py 覆盖的是
"忠实度 / 上下文精度 / 上下文召回 / 答案相关性"，
它们都以「标准答案文本」做语义相似度匹配，缺少排序位置感和拒答能力评估。

本模块补四类平台没有的能力：

1. 排序敏感性指标：Recall@K / Precision@K / MRR / nDCG@K
   —— 同一批 golden set 上比较 top_k=3 vs 5、chunk_size=250 vs 500，
      看「命中片段排在第几位」，而不只是「有没有召回」。
2. Hit@1 / Hit@3
   —— 面试里最常问的"你 top1 命中率多少"。
3. 拒答能力：rejection_rate / false_answer_rate
   —— 问知识库里没有的问题时，系统是优雅拒答还是硬编答案。
      这是 RAG 系统上线前必须过的一关，平台原指标完全不覆盖。
4. 引用准确率：citation_accuracy
   —— 回答给出的出处，是否真的支撑了答案（回答里的关键实体能否在引用片段中找到）。

判定「命中」的方式：golden set 里每条用例标注 expected_contexts（期望命中的原文片段），
用语义相似度匹配到检索结果的位置，再据此算各项排序指标。
"""
import math
import re
from typing import Optional


# ==================== 命中判定 ====================

def _norm(text: str) -> str:
    """归一化：去空白、统一小写，便于片段比对"""
    return re.sub(r"\s+", "", (text or "")).lower()


def match_positions(contexts: list, expected: list, threshold: float = 0.75,
                    similarity_fn=None) -> list:
    """返回每个 expected 片段在 contexts 中最先命中的位置（1-based），未命中为 None

    contexts: 检索回来的片段正文列表，按相关度降序
    expected: golden set 标注的期望片段正文列表
    similarity_fn: (a, b) -> float，缺省用字符级重合度（无需模型，快）
    """
    if not expected:
        return []
    if not contexts:
        return [None] * len(expected)

    sim = similarity_fn or char_overlap_similarity
    positions = []
    for exp in expected:
        best_pos, best_score = None, threshold
        exp_n = _norm(exp)
        for pos, ctx in enumerate(contexts, start=1):
            ctx_n = _norm(ctx)
            if not ctx_n or not exp_n:
                continue
            # 先做低成本包含判定，命中即止
            if exp_n in ctx_n or ctx_n in exp_n:
                best_pos, best_score = pos, 1.0
                break
            score = sim(exp_n, ctx_n)
            if score >= best_score and (best_pos is None or score > best_score):
                best_pos, best_score = pos, score
        positions.append(best_pos)
    return positions


def char_overlap_similarity(a: str, b: str) -> float:
    """字符 2-gram Jaccard，轻量替代语义模型（用于快速命中判定）"""
    if not a or not b:
        return 0.0
    if len(a) < 2 or len(b) < 2:
        return 1.0 if a == b else 0.0
    grams_a = {a[i:i + 2] for i in range(len(a) - 1)}
    grams_b = {b[i:i + 2] for i in range(len(b) - 1)}
    inter = len(grams_a & grams_b)
    union = len(grams_a | grams_b)
    return inter / union if union else 0.0


# ==================== 排序指标 ====================

def recall_at_k(positions: list, k: int) -> float:
    """前 K 个结果里命中了几条期望片段 / 期望片段总数"""
    if not positions:
        return 1.0
    hit = sum(1 for p in positions if p is not None and p <= k)
    return hit / len(positions)


def precision_at_k(positions: list, k: int) -> float:
    """前 K 个结果里，命中期望片段的条数 / K（惩罚返回一堆无关内容）"""
    if k <= 0:
        return 0.0
    hit = sum(1 for p in positions if p is not None and p <= k)
    return min(hit, k) / k


def hit_at_k(positions: list, k: int = 1) -> float:
    """前 K 里是否至少有 1 条命中（0/1）"""
    if not positions:
        return 1.0
    return 1.0 if any(p is not None and p <= k for p in positions) else 0.0


def mrr(positions: list) -> float:
    """Mean Reciprocal Rank：第一个命中的位置的倒数"""
    hits = [p for p in positions if p is not None]
    if not hits:
        return 0.0
    return 1.0 / min(hits)


def ndcg_at_k(positions: list, k: int) -> float:
    """nDCG@K：位置越靠前得分越高，用对数折损"""
    if not positions:
        return 1.0
    dcg = 0.0
    for p in positions:
        if p is not None and p <= k:
            dcg += 1.0 / math.log2(p + 1)
    ideal_hits = min(len(positions), k)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(ideal_hits))
    return dcg / idcg if idcg else 0.0


# ==================== 拒答能力 ====================

_NEGATIVE_MARKERS = (
    "未找到", "没有找到", "未检索", "无法回答", "无法确定", "不知道",
    "资料中没有", "没有相关", "无相关信息", "抱歉", "无法提供",
    "没有提及", "未提及", "不在知识库", "请提供更多",
)


def is_rejection(answer: str) -> bool:
    """判断回答是否为拒答（知识库无相关内容时的正确行为）"""
    text = (answer or "").strip()
    if not text:
        return True
    low = text.lower()
    return any(marker in low for marker in _NEGATIVE_MARKERS)


def rejection_metrics(cases: list, results: list) -> dict:
    """拒答场景指标

    cases 中 expected_behavior.no_answer = True 表示该题目的正确行为是「拒答」。
    - rejection_rate: 该拒答的题里，真的拒答了的比例（越高越好）
    - false_answer_rate: 该拒答却硬答了的比例（越低越好，即幻觉风险）
    """
    need_reject = [c for c in cases
                   if (c.get("expected_behavior") or {}).get("no_answer")]
    if not need_reject:
        return {"rejection_rate": None, "false_answer_rate": None,
                "rejection_cases": 0}

    answer_map = {r.get("case_id"): (r.get("answer") or "") for r in results}
    rejected = sum(1 for c in need_reject
                   if is_rejection(answer_map.get(c.get("id"), "")))
    total = len(need_reject)
    return {
        "rejection_rate": round(rejected / total, 4),
        "false_answer_rate": round((total - rejected) / total, 4),
        "rejection_cases": total,
    }


# ==================== 引用准确率 ====================

_ENTITY_RE = re.compile(r"[\u4e00-\u9fa5]{2,6}|[A-Za-z]{3,}")


def citation_accuracy(answer: str, sources: list,
                      min_cover: float = 0.5) -> Optional[float]:
    """引用准确率：回答里的关键实体，能在引用片段中找到的比例

    sources 为 adapters.tracerag_client.parse_docs 的输出（含 content）。
    无引用片段时返回 None（不参与均值，避免"没检索到"被算成"引用错误"）。
    """
    if not sources:
        return None
    cited_text = _norm(" ".join(s.get("content", "") for s in sources))
    if not cited_text:
        return None

    entities = [e for e in _ENTITY_RE.findall(answer or "")]
    if not entities:
        return None
    covered = sum(1 for e in entities if _norm(e) in cited_text)
    ratio = covered / len(entities)
    return round(1.0 if ratio >= min_cover else ratio, 4)


# ==================== 汇总入口 ====================

def evaluate_batch(cases: list, results: list, top_k: int = 3,
                   similarity_fn=None) -> dict:
    """对一批结果算全部检索/拒答/引用指标，返回可直接落库的扁平 dict

    cases: [{id, question, expected_contexts?, expected_behavior?}]
    results: [{case_id, answer, contexts, sources?}]
    """
    by_id = {c.get("id"): c for c in cases}
    per_case = []
    for r in results:
        case = by_id.get(r.get("case_id")) or {}
        expected = case.get("expected_contexts") or []
        positions = match_positions(r.get("contexts") or [], expected,
                                    similarity_fn=similarity_fn)
        row = {
            "case_id": r.get("case_id"),
            "recall_at_k": recall_at_k(positions, top_k),
            "precision_at_k": precision_at_k(positions, top_k),
            "hit_at_1": hit_at_k(positions, 1),
            "hit_at_k": hit_at_k(positions, top_k),
            "mrr": mrr(positions),
            "ndcg_at_k": ndcg_at_k(positions, top_k),
        }
        if expected:
            row["citation_accuracy"] = citation_accuracy(
                r.get("answer") or "", r.get("sources") or [])
        per_case.append(row)

    def _mean(key):
        vals = [row[key] for row in per_case if row.get(key) is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    summary = {
        "recall_at_k": _mean("recall_at_k"),
        "precision_at_k": _mean("precision_at_k"),
        "hit_at_1": _mean("hit_at_1"),
        "hit_at_k": _mean("hit_at_k"),
        "mrr": _mean("mrr"),
        "ndcg_at_k": _mean("ndcg_at_k"),
        "citation_accuracy": _mean("citation_accuracy"),
        "evaluated_cases": len(per_case),
    }
    # 固定 K 的指标：对比 top_k=3/5/8 时，若 K 跟着参数变，
    # Recall@K 就失去可比性（K 越大越容易「命中」）。
    # 这里额外给出 K=1/3/5 的固定口径，横比时只看这几个。
    summary.update(_fixed_k_metrics(results, cases, similarity_fn))
    summary.update(rejection_metrics(cases, results))
    return {"summary": summary, "per_case": per_case}


def _fixed_k_metrics(results: list, cases: list, similarity_fn=None) -> dict:
    """K 固定的召回/排序指标：K=1/3/5 各算一遍，供跨参数横比"""
    by_id = {c.get("id"): c for c in cases}
    positions_by_case = []
    for r in results:
        case = by_id.get(r.get("case_id")) or {}
        expected = case.get("expected_contexts") or []
        if not expected:
            continue
        positions_by_case.append(
            match_positions(r.get("contexts") or [], expected,
                            similarity_fn=similarity_fn))

    out = {}
    if not positions_by_case:
        return out
    for k in (1, 3, 5):
        recalls = [recall_at_k(p, k) for p in positions_by_case]
        hits = [hit_at_k(p, k) for p in positions_by_case]
        out["recall_at_%d" % k] = round(sum(recalls) / len(recalls), 4)
        out["hit_at_%d" % k] = round(sum(hits) / len(hits), 4)
    return out


if __name__ == "__main__":
    demo_ctx = [
        "机器学习是人工智能的核心技术之一，它使计算机能够从数据中学习。",
        "深度学习是机器学习的子领域，使用多层神经网络。",
        "今天的天气不错。",
    ]
    demo_exp = ["机器学习是人工智能的核心技术之一，它使计算机能够从数据中学习。"]
    pos = match_positions(demo_ctx, demo_exp)
    print("positions:", pos)
    print("Recall@1:", recall_at_k(pos, 1), "MRR:", mrr(pos),
          "nDCG@3:", round(ndcg_at_k(pos, 3), 4))
    print("reject:", is_rejection("抱歉，资料中没有相关信息。"))
