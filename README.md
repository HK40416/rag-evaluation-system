# AI 问答评测平台

面向 LLM 应用（RAG 问答）的质量评测与门禁平台：覆盖数据集管理、自动评测、版本对比、CI 门禁、灰度回滚、线上监控与成本分析，把「答得好不好」拆成可量化、可回归、可进化的指标。

| 模块 | 改动 |
|------|------|
| `adapters/tracerag_client.py` | 新增 TraceRAG 适配器：对接其 `/api/chat/knowledge_base_chat` SSE 接口，解析流式回答与引用片段 |
| `backend/services/eval_service.py` | `build_qa_func` 增加 target 分支；缓存标签纳入知识库版本 / top_k / chunk_size / 索引版本 |
| 缓存键 | 修复原实现只哈希「问题 + Prompt 版本」导致不同 top_k 互相命中缓存、参数对比失真的缺陷 |
| `frontend/pages/sweep.html` 等 | 参数对比实验页：chunk_size × top_k 多组合批量建 run，结果横向对比 |
| `backend/routers/runs.py` | 新增只读模式开关，展示站下新建 / 重跑统一返回 403 |
| `Dockerfile.lite` | 精简镜像：仅装 fastapi / uvicorn / sqlalchemy / pydantic / jinja2 / python-multipart，镜像 279MB，容器常驻约 68MB |
| `data/eval_platform.db` | 示例数据：50 条 golden set（40 检索 + 10 拒答）与五组参数实验结果 |

> 上游 README 提到的 `.github/workflows/*.yml` 已移至 `docs/ci/*.example` 作为参考，本仓库未启用 CI（避免推送需要额外 workflow 权限）。

### 精简部署（4G 内存可用）

```bash
docker build -f Dockerfile.lite -t ai-eval:lite .
docker run -d --name ai-eval --restart unless-stopped \
  -p 8100:8000 \
  -v $PWD/data:/app/data \
  --memory 512m \
  ai-eval:lite
```

访问 `http://<host>:8100/`。前端 API 路径是绝对 `/api/...`，因此必须独立端口，不能挂在已有站点的子路径下。

> 上游镜像自带 chromadb + sentence-transformers + PostgreSQL，依赖较重；本仓库的精简镜像不含 embedding 运行时，`demo` target 不可用，只保留 `tracerag` 与只读展示能力。如需完整评测能力，请使用上游 `Dockerfile`。

---

非技术同学先看 [使用手册](docs/user-guide.md)；技术人员从 [架构设计](docs/architecture.md) 和 [指标词典](docs/metric-dictionary.md) 开始。

## 核心能力

| 层 | 能力 |
|----|------|
| 规则 | 8 类确定性检查（非空/长度/关键词/禁用词/JSON/正则/安全/引用）+ 4 种期望行为断言 |
| 语义 | bge-small-zh 相似度、批量编码、阈值可校准（当前 0.84，F1 0.862） |
| Judge | 0-5 分 rubric、忠实度原子论断核查、4 类偏差控制 |
| 检索 | Context Precision / Recall / Faithfulness / Answer Relevance + 4 象限归因 |
| 执行 | asyncio 并发、指数退避重试、MD5 缓存、断点续跑 |
| 分析 | 按类别分组、badcase 聚类、版本 diff（3 个点噪声阈值） |
| 门禁 | 6 条质量规则 + 安全一票否决 + 基线对比，PR / 每日 / 发布三级触发 |
| 灰度 | 逐用例 Prompt 差异、按 user_id 稳定分流、5 项指标自动回滚 |
| 成本 | Token 成本、P50/P95/P99 延迟、性价比矩阵与降本建议 |
| 呈现 | 结论优先的自包含 HTML 报告 |

## 快速开始

### 方式一：Docker 一键启动（推荐）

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

# 3. 测试
python -m pytest tests -q

# 4. 启动平台（前端静态页由后端托管）
python -m uvicorn backend.main:app --port 8000
# 打开 http://localhost:8000/
```

产物：`reports/baseline_*_v1.json`、`reports/analysis_golden_v1.json`、`reports/report_v1.html`。

> 未配置 `LLM_API_KEY` 时，Judge 与生成自动降级为规则实现，报告会标注「mock 基线」。

## 功能

| 页面 | 能力 |
|------|------|
| 质量概览 | 最近总分/等级、通过率、Badcase 数；能力雷达、版本趋势、分类通过率、版本对比四张图 |
| 数据集 | 列表、用例分页预览、新建数据集、JSON 上传（重复 ID 自动跳过） |
| 发起评测 | 数据集 / Prompt 版本 / 模型选择，后台执行 + 进度条 + 取消 |
| 任务列表 | 状态、进度、总分、耗时，未完成任务自动刷新 |
| 结果详情 | 指标卡片、与上次评测对比、Badcase 展开对照标准答案、JSON/HTML 报告导出 |
| 线上监控 | 24h 抽样均分/差评率、问题分布、30 天趋势、业务线明细、badcase 回流进度 |

## 常用命令

| 目的 | 命令 |
|------|------|
| 启动平台 | `python -m uvicorn backend.main:app --port 8000` |
| 跑冒烟评测 | `python scripts\run_eval.py --dataset golden --limit 20` |
| 门禁检查 | `python scripts\quality_gate.py reports\gate-result.json baselines\latest.json` |
| Prompt 版本对比 | `python scripts\prompt_diff.py baseline.json current.json` |
| badcase 回流 | `python scripts\reflow_badcases.py --days 7 --min-count 3` |
| 成本报告 | `python scripts\cost_report.py --dataset golden --limit 20` |
| 全量测试 | `python -m pytest tests -q` |

## 质量门禁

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

CI 配置见 `.github/workflows/`：`ai-quality-gate.yml`（PR 阻断）、`daily-regression.yml`（每日告警）、`release-gate.yml`（发布阻断）。设计说明见 [docs/day22-quality-gate.md](docs/day22-quality-gate.md)。

## Prompt 回归与灰度

门禁回答「能不能进」，差异分析回答「具体改好了哪些、改坏了哪些」：

```powershell
# 逐用例对比两个版本（输入可以是 run_eval 报告或平台结果 JSON）
python scripts\prompt_diff.py baselines\latest.json reports\candidate.json `
  --label-baseline v1.2.0 --label-current v1.3.0 `
  --json reports\prompt-diff.json --markdown reports\prompt-diff.md
```

- `analysis/prompt_diff.py`：improved / degraded / unchanged + 分类归因 + 均值掩盖提示
- `app/ab_router.py`：按 user_id 的 MD5 分桶稳定灰度（默认 5%）
- `app/gray_guard.py`：在线分数、负反馈率、拒答率、P95 延迟、Token 成本 5 项指标，越线返回回滚建议

完整流程与灰度监控口径见 [docs/day23-prompt-regression.md](docs/day23-prompt-regression.md)。

## 线上监控与 badcase 回流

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

## 成本与性能

质量分之外，同时看 Token 成本和长尾延迟：

```powershell
# 跑 20 条真实链路，采集 Token / 延迟 / 成本，生成 4 方案性价比矩阵
python scripts\cost_report.py --dataset golden --limit 20 --model gpt-4o-mini

# 或直接分析已有方案 JSON（不跑评测）
python scripts\cost_report.py --matrix-input schemes.json
```

产物：`reports/cost_perf_v1.json`。报告包含 P50/P90/P95/P99、单次/千次成本、月度估算、性价比矩阵和 3 条降本建议。设计说明见 [docs/day25-cost-performance.md](docs/day25-cost-performance.md)。

## 架构

```mermaid
flowchart LR
    U[用户] --> FE["前端页面<br/>HTML + ES Module + ECharts"]
    FE -->|REST / JSON| API["API 层<br/>FastAPI + Pydantic"]
    API --> TASK["任务层<br/>asyncio 后台任务"]
    TASK --> ENG["评测引擎<br/>规则 · 语义 · Judge · RAG"]
    ENG --> APP["被测应用<br/>bge + Chroma"]
    ENG --> STORE[("存储<br/>PostgreSQL · Chroma · reports/")]
```

数据链路：数据集 → 用例 → 评测任务 → 用例结果 → 指标快照 → 聚合报告。

完整架构、关键决策（为什么不用 Celery）、8 张表 ER、执行状态机与扩展方式见 [docs/architecture.md](docs/architecture.md)；接口契约见 [docs/day15-architecture.md](docs/day15-architecture.md)（19 个 REST 端点），建表语句见 [sql/schema.sql](sql/schema.sql)、[sql/feedback.sql](sql/feedback.sql)。

## 目录

```
app/            被测 RAG 应用（retrieve / generate / ask）+ 灰度路由
evaluation/     四层评测器 + 成本采集
engine/         执行引擎（并发/重试/缓存/断点）
analysis/       分组统计 / badcase 聚类 / 版本对比 / Prompt diff / 延迟成本
backend/        平台后端（19 个接口 + 异步任务）
monitor/        线上抽样 / 反馈归类 / badcase 回流
frontend/       平台前端（概览 / 数据集 / 发起评测 / 任务 / 结果 / 线上监控）
eval_datasets/  黄金集 55 · 对抗集 25 · 边界集 17 · 校准集 50 · Judge 集 20 · 回流集
scripts/        基线、评测、门禁、回流、成本、分析与报告
templates/      HTML 报告模板
sql/            数据库 Schema
docs/           架构、手册、指标词典、方法论与每日设计记录
tests/          123 条测试
```

## 文档

### 总览（推荐按顺序读）

- [架构设计](docs/architecture.md)：分层、数据流、关键决策、ER、扩展性
- [使用手册](docs/user-guide.md)：面向产品/运营的建集、评测、看结果
- [指标词典](docs/metric-dictionary.md)：每个指标的定义、公式、阈值
- [评测方法论](docs/evaluation-methodology.md)：指标体系、评测集、门禁、线上闭环
- [第 4 周复盘](docs/week4-review.md)：验收自评、简历亮点、面试话术、三项目叙事

### 每日实现记录

- 架构与契约：`docs/day15-architecture.md`
- 平台后端：`docs/day16-backend-api.md`、`docs/day17-async-tasks.md`
- 平台前端：`docs/day18-frontend.md`、`docs/day19-dashboard.md`
- 联调部署：`docs/day20-21-deploy.md`
- 质量门禁：`docs/day22-quality-gate.md`
- Prompt 回归与灰度：`docs/day23-prompt-regression.md`
- 线上监控与回流：`docs/day24-online-monitoring.md`
- 成本与性能：`docs/day25-cost-performance.md`
- 评测体系：`docs/day6-evaluation-framework.md`、`docs/day11-rag-evaluator.md`
- 执行引擎：`docs/day12-eval-engine.md`
- 分析与报告：`docs/day13-analysis.md`、`docs/day14-html-report.md`
- 周总结：[第 2 周](reports/week2_summary.html)、[第 3 周](reports/week3_summary.html)、[第 4 周](reports/week4_summary.html)

## 常见问题

| 现象 | 原因与处理 |
|------|-----------|
| `docker compose up` 后 api 反复重启 | 通常是数据库未就绪或依赖未装全；看 `docker compose logs api`，确认 db 健康检查通过 |
| 页面能开但接口 404/跨域 | 生产走 Nginx 同源代理，不跨域；本地直连 8000 端口，跨域已在后端允许 `localhost:5173` |
| 上传用例返回 413 | Nginx `client_max_body_size` 已调到 10m；更大文件请拆分或改该值 |
| 报告/结果接口 504 | Nginx `proxy_read_timeout` 已设 300s；数据集特别大时继续调大 |
| 长任务进度卡在 running | 服务重启会把残留任务置 failed，重跑即可；不要复用请求级 Session 跑后台任务 |
| 没有 `LLM_API_KEY` | Judge 与生成自动走规则/mock 降级，平台功能不受影响；填 key 后质量指标更准 |
| embedding 下载慢或失败 | 设置 `HF_ENDPOINT=https://hf-mirror.com`（compose 已默认），并确保 `model-cache` 卷可写 |
| 80 端口被占用 | 改 `docker-compose.yml` 中 web 的 `ports: "8080:80"`，访问 `http://localhost:8080` |
