# TraceRAG 评测工作台

一套跑在自己项目上的 RAG 质量评测：用固定题集反复拷问 TraceRAG 的问答接口，把「答得对不对」变成分数、曲线和可以横向对比的实验记录。

上游是 [caixinshu/ai-eval-platform](https://github.com/caixinshu/ai-eval-platform)。我没有推倒重写，而是把它改造成能评测我自己那套知识库问答系统的样子，并把跑出来的实验数据一起留在仓库里 —— 打开 `data/eval_platform.db` 就能看到五组参数实验的原始记录，不用信我嘴上的数字。

---

## 结论先摆在这

- 50 条题（40 条检索问答 + 10 条应当拒答），五组参数，最高 **98.8**。
- 分数最高的两档是 `chunk 500 / top_k 5` 和 `chunk 250 / top_k 8`，并列。
- 同一组合重跑会差 ±0.4 —— 语义相似度这一项本身有噪声，所以看组间差异，别纠结小数点后一位。
- 这 98.8 不是线上得分：实验跑的是 bge-large + 1200 条语料子集，线上是 bge-small + 10861 条全量语料。它的意义是「同一把尺子下，哪组参数更好」。

## 它到底能回答什么

三个问题，一个比一个难：

1. **这次改动有没有把原来答对的问题答坏？** —— 固定题集重跑，逐条对比，能下钻到具体是哪道题、错在哪。
2. **参数怎么选？** —— chunk_size 和 top_k 组合着跑，横向比较，不靠拍脑袋。
3. **线上到底行不行？** —— 把真实流量的回答抽出来打分，而不是等用户来骂。

## 一道题在系统里怎么走完

```
题库(tracerag_golden.json)
   → 建 run：target=tracerag、用哪个索引版本、top_k 几
   → 适配器 POST /api/chat/knowledge_base_chat（SSE）
   → 把逐 token 的流拼成完整 answer，再从 docs 里剥出引用片段当 contexts
   → 四路打分：规则命中 / 语义相似度 / 检索命中 / 拒答行为
   → 落 SQLite，出报告，可导出 JSON / HTML
```

关键在第三步。TraceRAG 的回答是流式的，最后一条消息才带引用；适配器要处理「流到一半断了」「召回为空只回了句未找到相关文档」这些真实情况，否则评测跑出来的全是空答案。为此每条用例都用一个独立的 `conversation_id`，防止上一题的历史把下一题带偏。

## 五组参数实验（原始记录在库里）

| 索引版本 | chunk_size | top_k | 总分 |
| --- | --- | --- | --- |
| wiki_c250 | 250 | 3 | 98.6 |
| wiki_c250 | 250 | 5 | 98.6 |
| wiki_c250 | 250 | 8 | 98.8 |
| wiki_c500 | 500 | 3 | 98.6 |
| wiki_c500 | 500 | 5 | 98.8 |

看表能得出两个不那么好看的结论：**分数很挤**，五组落在 2 分区间内，说明这套题集对参数不敏感，真要比出高下得换更难的题；**top_k 调大不一定更好**，250 那档从 3 到 8 只挪了 0.2，还被复跑噪声吃掉一半。这种「实验没做出差异」的结论，比硬凑一个漂亮数字有用。

## 相对上游，我动了哪些地方

- **新增 `adapters/tracerag_client.py`**：把 TraceRAG 的 SSE 问答封成平台约定的 `qa_func` 契约，解析 `出处 [1] [file](url)` 这种引用格式，拿不到相似度分数就退化成正文匹配。
- **重做缓存键 `build_cache_tag`**：上游只哈希「问题 + Prompt 版本」，不同 top_k 会命中同一份缓存，四组参数跑出来一模一样。现在把 target、知识库版本、top_k、chunk_size、索引版本一起进标签。
- **新增 `frontend/pages/sweep.html`**：参数对比页，一次建多组 run，结果并排看。
- **加只读开关 `READONLY_DEMO`**：展示站模式下新建和重跑统一 403，历史结果照常浏览。
- **新增 `Dockerfile.lite`**：只装 6 个运行时依赖，镜像 279MB、容器常驻约 71MB，4G 内存的机器能安稳跑。
- **附了一份示例库 `data/eval_platform.db`**：四个数据集（tracerag_golden 50 / golden_set 55 / adversarial_set 25 / edge_set 17）+ 五组实验 run，克隆下来直接有东西看。
- **CI 配置挪到 `docs/ci/*.example`**：只作参考，默认不启用。

## 三个踩过的坑

**缓存键少了一个维度，整轮实验白跑。** 这不是小 bug —— 它让「参数对比」这个功能本身失效，而且界面上看不出来，四组分数一模一样时人才会怀疑。教训是：凡是进缓存的键，必须把所有影响输出的入参都列一遍。

**上游的依赖在 4G 机器上装不下。** chromadb + sentence-transformers + PostgreSQL，光 torch 就是几百 MB。改成精简镜像后，代价是 `demo` target 用不了 —— 镜像里没有 embedding 运行时，只能评 TraceRAG 这种外部服务。

**前端 API 路径是写死的绝对 `/api/...`。** 想挂到已有站点的子路径下会和 TraceRAG 的 `/api` 打架，最后给它单独开了 8100 端口，前端一行没改。

## 跑起来

最省事的一条路（4G 内存可用）：

```bash
docker build -f Dockerfile.lite -t ai-eval:lite .
docker run -d --name ai-eval --restart unless-stopped \
  -p 8100:8000 \
  -v $PWD/data:/app/data \
  --memory 512m \
  ai-eval:lite
```

浏览器打开 `http://<host>:8100/`，历史 run 和报告都在。想让「新建评测」真正可用，需要换回上游完整的 `Dockerfile`（带 embedding 与数据库依赖），并把 `backend/routers/runs.py` 里的 `READONLY_DEMO` 关掉。

## 目录速查

```
adapters/       TraceRAG 适配层（本项目新增）
backend/        FastAPI 接口 + 异步评测任务 + 只读守卫
engine/         执行引擎：并发、重试、缓存、断点续跑
metrics/        评分器：规则 / 语义 / 检索 / 安全
frontend/       静态页：概览、数据集、发起评测、任务、结果、参数对比、监控
eval_datasets/  题集 JSON（含 tracerag_golden.json）
data/           示例 SQLite 库（含五组实验记录）
scripts/        建集、导入、跑批、门禁、报告、成本
docs/           架构、指标词典、方法论、CI 配置参考
tests/          pytest 用例
```

## 已知限制（写清楚，免得误会）

- 高分的口径是子集实验，**不能当线上 SLA**。
- `Dockerfile.lite` 不含 embedding 运行时，`demo` target 不可用。
- 只读模式默认开着，部署出来是展示站，不是可写的多租户平台。
- SQLite 单机存储，没做并发写入设计；多人同时建 run 会排队。
- 没有账号体系，靠「后端只读」兜底，不靠前端藏按钮。

## 上游与边界

评测体系、执行引擎、门禁、灰度、监控、成本这些能力来自上游项目，我没有删改它们的核心逻辑；这个仓库的价值在于**换了一个真实的被测目标**，并且把参数实验、缓存键修复、精简部署这些工程问题解决掉、留下证据。

上游仓库：<https://github.com/caixinshu/ai-eval-platform>。二次开发部分如上所列，不声称自研。
