# -*- coding: utf-8 -*-
"""生成 TraceRAG 评测用 golden set

从建库所用的同一份语料里采样出题，每条用例带：
- question：自然问句（由词条标题构造）
- expected_context：该词条正文的前 N 字（用于命中判定；取前 N 字是为了能
  精确匹配到 250~500 字的片段，避免标注整段导致判定失真）
- ground_truth：参考答案（正文前段，供语义相似度评分）
- expected_behavior：拒答题标 {"no_answer": true}

另含一组「知识库外问题」，用于评估拒答能力（问库里没有的内容时是否优雅拒答）。

用法：
    python scripts/build_golden_set.py --source "D:/桌面/TraceRAG_8.0/knowledge_base/wiki/content/education.jsonl" \
        --out eval_datasets/tracerag_golden.json --limit 1200 --questions 40 --negatives 10
"""
import argparse
import json
import os
import random
import re

CTX_PREFIX_LEN = 200     # expected_context 取正文前多少字
TRUTH_LEN = 300          # ground_truth 截断长度

# 知识库里肯定没有的问题，用于测拒答
NEGATIVE_QUESTIONS = [
    "如何在家制作正宗的提拉米苏？",
    "特斯拉 Model 3 的电池保修期是多久？",
    "请推荐三本适合初学者的 Rust 编程书。",
    "2026 年世界杯的冠军是哪支球队？",
    "我的 iPhone 无法连接 Wi-Fi，应该怎么排查？",
    "明天成都的天气怎么样？",
    "红烧肉需要炖多长时间？",
    "如何给猫咪修剪指甲？",
    "个人所得税专项附加扣除怎么申报？",
    "请解释一下量子纠缠在量子计算中的具体应用。",
]

_STOP_TITLES = {"", "无", "null", "None"}


def clean_title(title: str) -> str:
    title = (title or "").strip().strip('"').strip()
    title = re.sub(r"^【.*?】", "", title).strip()
    return title


def load_rows(path: str, limit: int) -> list:
    """读取语料前 limit 行，再按词条去重只保留首段

    两步顺序很关键：建库用的是「前 limit 行原始记录」，出题必须在同一范围内，
    否则会问到知识库里根本没有的词条，指标失真。
    去重只留首段是因为同一 title 会占多行（百科长文逐段切好），只有首段是定义段。
    """
    raw = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            contents = (obj.get("contents") or "").strip()
            title = clean_title(obj.get("title", ""))
            if not contents or title in _STOP_TITLES:
                continue
            raw.append({"id": obj.get("id"), "title": title,
                        "contents": contents})
            if limit and len(raw) >= limit:
                break

    rows, seen_titles = [], set()
    for row in raw:
        if row["title"] in seen_titles:
            continue
        seen_titles.add(row["title"])
        rows.append(row)
    return rows


def build_question(title: str, contents: str, idx: int) -> str:
    """用标题构造自然问句；标题过长或为空时退回正文首句"""
    if len(title) <= 20:
        templates = [
            "什么是%s？" % title,
            "%s是什么意思？" % title,
            "请介绍一下%s。" % title,
            "%s具体指什么？" % title,
        ]
        return templates[idx % len(templates)]
    first_sentence = re.split(r"[。！？]", contents)[0][:30]
    return "%s是怎么回事？" % first_sentence


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--out", default="eval_datasets/tracerag_golden.json")
    parser.add_argument("--limit", type=int, default=1200,
                        help="建库时实际用了前多少条，出题只在该范围内采")
    parser.add_argument("--questions", type=int, default=40)
    parser.add_argument("--negatives", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261209)
    args = parser.parse_args()

    rows = load_rows(args.source, args.limit)
    if len(rows) < args.questions:
        raise SystemExit("可用记录不足：%d < %d" % (len(rows), args.questions))
    print("可用记录 %d 条（建库范围前 %d 条）" % (len(rows), args.limit))

    random.seed(args.seed)
    sampled = random.sample(rows, args.questions)

    cases = []
    for i, row in enumerate(sampled):
        question = build_question(row["title"], row["contents"], i)
        cases.append({
            "id": "tr_%03d" % (i + 1),
            "question": question,
            "ground_truth": row["contents"][:TRUTH_LEN],
            "category": "retrieval",
            "difficulty": "normal",
            "tags": ["tracerag", "golden", "wiki"],
            "expected_behavior": {"must_contain": [], "min_len": 5},
            "expected_context": [row["contents"][:CTX_PREFIX_LEN]],
        })

    for j in range(min(args.negatives, len(NEGATIVE_QUESTIONS))):
        cases.append({
            "id": "neg_%03d" % (j + 1),
            "question": NEGATIVE_QUESTIONS[j],
            "ground_truth": None,
            "category": "rejection",
            "difficulty": "hard",
            "tags": ["tracerag", "golden", "out-of-kb"],
            # 知识库外问题：正确行为是拒答，不该硬编答案
            "expected_behavior": {"no_answer": True, "min_len": 0},
            "expected_context": [],
        })

    payload = {
        "names": "tracerag_golden",
        "description": "TraceRAG 知识库问答评测集：%d 条检索题 + %d 条拒答题"
                       % (args.questions, len(cases) - args.questions),
        "cases": cases,
    }
    out = args.out if os.path.isabs(args.out) else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)

    print("已写出 %s：%d 条用例（检索 %d / 拒答 %d）"
          % (out, len(cases), args.questions, len(cases) - args.questions))
    print("\n示例：")
    for case in cases[:3]:
        print("  %s  Q=%s" % (case["id"], case["question"]))
        print("        expected=%s..." % case["expected_context"][0][:60])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
