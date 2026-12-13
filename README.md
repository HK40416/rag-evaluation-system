# RAG Evaluation System

> AI Application Quality Evaluation System for RAG

一套跑在自己项目上的 RAG 质量评测。上游是 [caixinshu/ai-eval-platform](https://github.com/caixinshu/ai-eval-platform)，我把它改造成能评测自建知识库问答系统（TraceRAG）的形态，并把跑出来的实验记录一起留在仓库里 —— 打开 `data/eval_platform.db` 就能看到五组参数实验的原始数据，不用信我嘴上的数字。

评测体系、执行引擎、门禁、灰度、监控、成本这些能力来自上游，我没有删改核心逻辑；这个仓库的价值在于**换了一个真实的被测目标**，并且把参数实验、缓存键修复、精简部署这些工程问题解决掉、留下证据。二次开发部分见「我在这个 fork 上做的事」一节，不声称自研。

---

## 先看结论

| 索引版本 | chunk_size | top_k | 总分 |
| --- | --- | --- | --- |
| wiki_c250 | 250 | 3 | 98.6 |
| wiki_c250 | 250 | 5 | 98.6 |
| wiki_c250 | 250 | 8 | 98.8 |
| wiki_c500 | 500 | 3 | 98.6 |
| wiki_c500 | 500 | 5 | 98.8 |

50 条题（40 条检索问答 + 10 条应当拒答），最高 98.8，由 `chunk 500 / top_k 5` 与 `chunk 250 / top_k 8` 并列拿到。

两个不那么好看的结论：**分数很挤**，五组落在 2 分区间内，说明这套题集对参数不敏感，真要分高下得换更难的题；**top_k 调大不一定更好**，250 那档从 3 到 8 只挪了 0.2，还被复跑噪声吃掉一半。同一组合重跑会差 ±0.4，语义相似度这一项本身有噪声，所以看组间差异，别纠结小数点后一位。

口径也要说清楚：实验跑的是 bge-large + 1200 条语料子集，线上是 bge-small + 10861 条全量语料。98.8 的意义是「同一把尺子下，哪组参数更好」，不是线上 SLA。

## 快速开始

### 方式一：Docker 一键启动（完整能力）

```bash
cp .env.example .env        # LLM_API_KEY 可留空，评测自动走 mock 降级
docker compose up -d --build
docker compose exec api python scripts/import_dataset.py eval_datasets/golden_set.json
```

打开 `http://localhost`（API 文档 `http://localhost:8000/docs`）。首次构建会下载依赖与 embedding 模型，之后重建复用 `model-cache` 卷。

### 方式二：本地开发（SQLite 零配置）

```powershell
$env:HF_ENDPOINT="https://hf-mirror.com"
$env:ANONYMIZED_TELEMETRY="False"

# 1. 三类数据集基线
python scripts\run_baseline.py --dataset golden
python scripts\run_baseline.py --dataset adversarial
python scripts\run_baseline.py --dataset edge

# 2. 结果分析 + HTML 报告
python scripts\run_analysis.py
python scripts\generate_report.py

# 3. 测试（tests/ 下是 pytest 用例，需自行安装 pytest）
python -m pytest tests -q

# 4. 启动平台（前端静态页由后端托管）
python -m uvicorn backend.main:app --port 8000
# 打开 http://localhost:8000/
```

产物：`reports/baseline_*_v1.json`、`reports/analysis_golden_v1.json`、`reports/report_v1.html`。

> 没有配置 `LLM_API_KEY` 时，Judge 与生成会自动降级成规则实现，报告里标注「mock 基线」，平台功能不受影响。

### 方式三：精简镜像（4G 内存机器可用）

```bash
docker build -f Dockerfile.lite -t ai-eval:lite .
docker run -d --name ai-eval --restart unless-stopped \
  -p 8100:8000 \
  -v $PWD/data:/app/data \
  --memory 512m \
  ai-eval:lite
```

访问 `http://<host>:8100/`，历史 run 和报告都在。这个镜像只装 6 个运行时依赖，279MB、容器常驻约 71MB；代价是不含 embedding 运行时，`demo` target 用不了，只能评 TraceRAG 这种外部服务。想让「新建评测」真正可用，换回上游完整 `Dockerfile`，并把 `backend/routers/runs.py` 里的 `READONLY_DEMO` 关掉。

## 这套评测的十层能力

| 层 | 能力 |
| --- | --- |
| 规则 | 8 类确定性检查（非空 / 长度 / 关键词 / 禁用词 / JSON / 正则 / 安全 / 引用）+ 4 种期望行为断言 |
| 语义 | bge-small-zh 相似度、批量编码、阈值可校准（当前 0.84，F1 0.862） |
| Judge | 0-5 分 rubric、忠实度原子论断核查、4 类偏差控制 |
| 检索 | Context Precision / Recall / Faithfulness / Answer Relevance + 4 象限归因 |
| 执行 | asyncio 并发、指数退避重试、MD5 缓存、断点续跑 |
| 分析 | 按类别分组、badcase 聚类、版本 diff（3 个点噪声阈值） |
| 门禁 | 6 条质量规则 + 安全一票否决 + 基线对比，PR / 每日 / 发布三级触发 |
| 灰度 | 逐用例 Prompt 差异、按 user_id 稳定分流、5 项指标自动回滚 |
| 成本 | Token 成本、P50/P95/P99 延迟、性价比矩阵与降本建议 |
| 呈现 | 结论优先的自包含 HTML 报告 |

## 平台页面

| 页面 | 能力 |
| --- | --- |
| 质量概览 | 最近总分/等级、通过率、Badcase 数；能力雷达、版本趋势、分类通过率、版本对比四张图 |
| 数据集 | 列表、用例分页预览、新建数据集、JSON 上传（重复 ID 自动跳过） |
| 发起评测 | 数据集 / Prompt 版本 / 模型选择，后台执行 + 进度条 + 取消 |
| 任务列表 | 状态、进度、总分、耗时，未完成任务自动刷新 |
| 结果详情 | 指标卡片、与上次评测对比、Badcase 展开对照标准答案、JSON/HTML 报告导出 |
| 线上监控 | 24h 抽样均分/差评率、问题分布、30 天趋势、业务线明细、badcase 回流进度 |
| 参数对比（本仓库新增） | `frontend/pages/sweep.html`：chunk_size × top_k 多组合批量建 run，结果并排看 |

## 常用命令

| 目的 | 命令 |
| --- | --- |
| 启动平台 | `python -m uvicorn backend.main:app --port 8000` |
| 跑冒烟评测 | `python scripts\run_eval.py --dataset golden --limit 20` |
| 门禁检查 | `python scripts\quality_gate.py reports\gate-result.json baselines\latest.json` |
| Prompt 版本对比 | `python scripts\prompt_diff.py baseline.json current.json` |
| badcase 回流 | `python scripts\reflow_badcases.py --days 7 --min-count 3` |
| 成本报告 | `python scripts\cost_report.py --dataset golden --limit 20` |
| 全量测试 | `python -m pytest tests -q` |

## 四个专题

### 质量门禁：能不能进

Prompt / 应用 / 评测集变更时自动跑评测，不达标阻断合并：

```powershell
# 跑 20 条冒烟集并生成门禁报告
python scripts\run_eval.py --dataset golden --limit 20 --output reports\gate-result.json

# 门禁检查（第二个参数是基线，可选），失败会输出具体差距并返回 exit 1
python scripts\quality_gate.py reports\gate-result.json baselines\latest.json `
  --comment reports\gate-comment.md

# 用历史报告复核阈值是否合理
python scripts\derive_thresholds.py --write baselines\thresholds.json
```

CI 配置原本在 `.github/workflows/`：`ai-quality-gate.yml`（PR 阻断）、`daily-regression.yml`（每日告警）、`release-gate.yml`（发布阻断）。本仓库把它们移到 `docs/ci/*.example` 作参考，默认不启用（推送带 workflow 文件需要额外的 token 权限）。设计说明见 [docs/day22-quality-gate.md](docs/day22-quality-gate.md)。

### Prompt 回归与灰度：具体改好了哪些

门禁回答「能不能进」，差异分析回答「改好了什么、改坏了什么」：

```powershell
# 逐用例对比两个版本（输入可以是 run_eval 报告或平台结果 JSON）
python scripts\prompt_diff.py baselines\latest.json reports\candidate.json `
  --label-baseline v1.2.0 --label-current v1.3.0 `
  --json reports\prompt-diff.json --markdown reports\prompt-diff.md
```

- `analysis/prompt_diff.py`：improved / degraded / unchanged + 分类归因 + 均值掩盖提示
- `app/ab_router.py`：按 user_id 的 MD5 分桶稳定灰度（默认 5%）
- `app/gray_guard.py`：在线分数、负反馈率、拒答率、P95 延迟、Token 成本 5 项指标，越线返回回滚建议

完整流程见 [docs/day23-prompt-regression.md](docs/day23-prompt-regression.md)。

### 线上监控与 badcase 回流：线上到底行不行

真实流量按 2% 抽样评测，用户差评自动归入 5 类问题，待标注用例人工补标准答案后才进入回归：

```powershell
# 收集近 7 天差评，同类问题至少出现 3 次才回流
python scripts\reflow_badcases.py --days 7 --min-count 3

# 人工确认：补 ground_truth 后转 verified=true
python scripts\reflow_badcases.py --verify fresh_ab12cd34 --ground-truth "标准答案"

# 查看回流进度
python scripts\reflow_badcases.py --stats
```

看板入口 `/pages/monitor.html`；接口 `POST /api/feedback`、`POST /api/monitor/samples`、`GET /api/monitor/overview`。设计说明见 [docs/day24-online-monitoring.md](docs/day24-online-monitoring.md)。

### 成本与性能：答得对，还要答得起

质量分之外同时看 Token 成本和长尾延迟：

```powershell
# 跑 20 条真实链路，采集 Token / 延迟 / 成本，生成 4 方案性价比矩阵
python scripts\cost_report.py --dataset golden --limit 20 --model gpt-4o-mini

# 或直接分析已有方案 JSON（不跑评测）
python scripts\cost_report.py --matrix-input schemes.json
```

产物 `reports/cost_perf_v1.json`：P50/P90/P95/P99、单次/千次成本、月度估算、性价比矩阵和 3 条降本建议。设计说明见 [docs/day25-cost-performance.md](docs/day25-cost-performance.md)。

## 架构与数据链路

```mermaid
flowchart LR
    U[用户] --> FE["前端页面<br/>HTML + ES Module + ECharts"]
    FE -->|REST / JSON| API["API 层<br/>FastAPI + Pydantic"]
    API --> TASK["任务层<br/>asyncio 后台任务"]
    TASK --> ENG["评测引擎<br/>规则 · 语义 · Judge · RAG"]
    ENG --> APP["被测应用<br/>bge + Chroma / TraceRAG"]
    ENG --> STORE[("存储<br/>PostgreSQL · Chroma · reports/")]
```

数据链路：数据集 → 用例 → 评测任务 → 用例结果 → 指标快照 → 聚合报告。

19 个 REST 端点的契约见 [docs/day15-architecture.md](docs/day15-architecture.md)，关键决策（为什么不用 Celery）、8 张表的 ER、执行状态机见 [docs/architecture.md](docs/architecture.md)，建表语句在 [sql/schema.sql](sql/schema.sql) 与 [sql/feedback.sql](sql/feedback.sql)。

一道题在系统里是这样走完的：

```
题库(tracerag_golden.json)
  → 建 run：target=tracerag、指定索引版本与 top_k
  → 适配器 POST /api/chat/knowledge_base_chat（SSE 流式）
  → 逐 token 拼成完整 answer，从 docs 里剥出引用片段当 contexts
  → 四路打分：规则命中 / 语义相似度 / 检索命中 / 拒答行为
  → 落 SQLite，出报告，可导出 JSON / HTML
```

关键在第三步。TraceRAG 的回答是流式的，最后一条消息才带引用；适配器要处理「流到一半断了」「召回为空只回了句未找到相关文档」这些真实情况，否则评测跑出来的全是空答案。每条用例都用一个独立的 `conversation_id`，防止上一题的历史把下一题带偏。

## 目录

```
adapters/       TraceRAG 适配层（本仓库新增）
app/            被测 RAG 应用（retrieve / generate / ask）+ 灰度路由
evaluation/     四层评测器 + 成本采集
engine/         执行引擎（并发/重试/缓存/断点）
analysis/       分组统计 / badcase 聚类 / 版本对比 / Prompt diff / 延迟成本
backend/        平台后端（19 个接口 + 异步任务 + 只读守卫）
monitor/        线上抽样 / 反馈归类 / badcase 回流
frontend/       平台前端（概览 / 数据集 / 发起评测 / 任务 / 结果 / 参数对比 / 监控）
eval_datasets/  黄金集 55 · 对抗集 25 · 边界集 17 · 校准集 50 · Judge 集 20 · 回流集 · tracerag_golden 50
metrics/        评分器（规则 / 语义 / 检索 / 安全 / 权重）
scripts/        建集、导入、跑批、门禁、回流、成本、分析与报告
templates/      HTML 报告模板
data/           示例 SQLite 库（含五组参数实验记录）
sql/            数据库 Schema
docs/           架构、手册、指标词典、方法论与每日设计记录
tests/          pytest 用例
```

## 我在这个 fork 上做的事

- **新增 `adapters/tracerag_client.py`**：把 TraceRAG 的 SSE 问答封成平台约定的 `qa_func` 契约，解析 `出处 [1] [file](url)` 这种引用格式；拿不到相似度分数，检索指标退化成正文匹配。
- **重做缓存键 `build_cache_tag`**：上游只哈希「问题 + Prompt 版本」，不同 top_k 会命中同一份缓存，四组参数跑出来一模一样。现在把 target、知识库版本、top_k、chunk_size、索引版本一起进标签。
- **新增参数对比页 `frontend/pages/sweep.html`**：一次建多组 run，结果并排看。
- **加只读开关 `READONLY_DEMO`**：展示站模式下新建 / 重跑统一返回 403，历史结果照常浏览。
- **新增 `Dockerfile.lite`**：只装 fastapi / uvicorn / sqlalchemy / pydantic / jinja2 / python-multipart，镜像 279MB、容器常驻约 71MB。
- **附示例库 `data/eval_platform.db`**：四个数据集（tracerag_golden 50 / golden_set 55 / adversarial_set 25 / edge_set 17）+ 五组实验 run，克隆下来直接有东西看。
- **CI 配置移到 `docs/ci/*.example`**：只作参考，默认不启用。

### 三个踩过的坑

**缓存键少了一个维度，整轮实验白跑。** 它让「参数对比」这个功能本身失效，而且界面上看不出来 —— 四组分数一模一样时人才会怀疑。教训是：凡是进缓存的键，必须把所有影响输出的入参列一遍。

**上游的依赖在 4G 机器上装不下。** chromadb + sentence-transformers + PostgreSQL，光 torch 就是几百 MB。换成精简镜像后，代价是 `demo` target 用不了。

**前端 API 路径是写死的绝对 `/api/...`。** 想挂到已有站点的子路径下会和 TraceRAG 的 `/api` 打架，最后单独开了 8100 端口，前端一行没改。

## 文档

总览（建议按顺序读）：

- [架构设计](docs/architecture.md)：分层、数据流、关键决策、ER、扩展性
- [使用手册](docs/user-guide.md)：面向产品/运营的建集、评测、看结果
- [指标词典](docs/metric-dictionary.md)：每个指标的定义、公式、阈值
- [评测方法论](docs/evaluation-methodology.md)：指标体系、评测集、门禁、线上闭环
- [TraceRAG 评测说明](docs/TRACERAG_EVAL.md)：本仓库的适配与实验记录
- [第 4 周复盘](docs/week4-review.md)：验收自评、简历亮点、面试话术

每日实现记录：架构与契约 `day15`、后端 `day16`/`day17`、前端 `day18`/`day19`、联调部署 `day20-21`、质量门禁 `day22`、Prompt 回归与灰度 `day23`、线上监控 `day24`、成本 `day25`、评测体系 `day6`/`day11`、执行引擎 `day12`、分析与报告 `day13`/`day14`。周总结在 `reports/week2_summary.html`、`week3_summary.html`、`week4_summary.html`。

## 常见问题

| 现象 | 原因与处理 |
| --- | --- |
| `docker compose up` 后 api 反复重启 | 通常是数据库未就绪或依赖未装全；看 `docker compose logs api`，确认 db 健康检查通过 |
| 页面能开但接口 404/跨域 | 生产走 Nginx 同源代理，不跨域；本地直连 8000 端口，跨域已在后端允许 `localhost:5173` |
| 上传用例返回 413 | Nginx `client_max_body_size` 已调到 10m；更大文件请拆分或改该值 |
| 报告/结果接口 504 | Nginx `proxy_read_timeout` 已设 300s；数据集特别大时继续调大 |
| 长任务进度卡在 running | 服务重启会把残留任务置 failed，重跑即可；不要复用请求级 Session 跑后台任务 |
| 没有 `LLM_API_KEY` | Judge 与生成自动走规则/mock 降级，平台功能不受影响；填 key 后质量指标更准 |
| embedding 下载慢或失败 | 设置 `HF_ENDPOINT=https://hf-mirror.com`（compose 已默认），并确保 `model-cache` 卷可写 |
| 80 端口被占用 | 改 `docker-compose.yml` 中 web 的 `ports: "8080:80"`，访问 `http://localhost:8080` |
| 新建评测返回 403 | 只读模式开着（`READONLY_DEMO`），关掉并换完整依赖镜像 |

## 边界与限制

- 98.8 是子集实验口径，**不能当线上 SLA**。
- `Dockerfile.lite` 不含 embedding 运行时，`demo` target 不可用。
- 只读模式默认开启，部署出来是展示站，不是可写的多租户平台。
- SQLite 单机存储，没做并发写入设计；多人同时建 run 会排队。
- 没有账号体系，靠「后端只读」兜底，不靠前端藏按钮。

上游仓库：<https://github.com/caixinshu/ai-eval-platform>
