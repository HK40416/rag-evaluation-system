# 架构设计文档

> 读者：技术人员。本文说明系统怎么分层、数据怎么流、关键决策为什么这么做、以后怎么扩展。
> 每日实现细节见 `docs/day15-architecture.md` ～ `docs/day25-cost-performance.md`。

## 1. 系统定位与边界

AI 问答评测平台面向 RAG 问答类应用，解决三件事：

1. **离线质量**：数据集管理、自动评测、指标聚合、badcase 分析、报告导出
2. **变更防退化**：Prompt 版本对比、CI 质量门禁、灰度分流与回滚
3. **线上未知问题**：抽样评测、用户反馈、badcase 回流、线上看板

不在范围内：模型训练、知识库内容生产、通用 APM、在线推理网关。

被测应用本身（`app/`）是平台的一个内置样例，平台通过 `ask_func` 注入的方式执行评测，不依赖被测应用的内部实现。

## 2. 整体架构

```mermaid
flowchart TB
    subgraph Client["接入层"]
        Browser["浏览器<br/>HTML + ES Module + ECharts"]
        CI["GitHub Actions<br/>PR / 每日 / 发布"]
        Gateway["线上网关 / BFF"]
    end

    subgraph API["API 层（FastAPI + Pydantic）"]
        Routers["Routers<br/>datasets · prompts · runs · dashboard · monitor"]
        Static["StaticFiles<br/>frontend/"]
    end

    subgraph Service["业务层"]
        EvalService["评测任务服务<br/>进度 / 取消 / 超时 / 恢复"]
        ReportService["报告与对比<br/>指标快照 / HTML"]
        DashboardService["看板聚合<br/>雷达 / 趋势 / 分类"]
        MonitorService["线上聚合<br/>抽样 / 反馈 / 回流"]
    end

    subgraph Engine["执行与评测层"]
        Runner["EvalRunner<br/>并发 · 重试 · 缓存 · 断点"]
        Evaluators["评测器<br/>规则 · 语义 · Judge · RAG 分段"]
        App["被测应用<br/>retrieve / generate / ask"]
    end

    subgraph Storage["存储与基础设施"]
        DB[("SQLite / PostgreSQL<br/>8 张表")]
        Chroma[("Chroma<br/>知识库向量")]
        Files["reports/ · eval_datasets/"]
    end

    Browser --> Static
    Browser --> Routers
    CI -->|scripts/run_eval.py| Runner
    Gateway -->|POST /api/feedback<br/>POST /api/monitor/samples| Routers

    Routers --> EvalService
    Routers --> ReportService
    Routers --> DashboardService
    Routers --> MonitorService

    EvalService --> Runner
    Runner --> Evaluators
    Evaluators --> App
    App --> Chroma

    EvalService --> DB
    DashboardService --> DB
    MonitorService --> DB
    ReportService --> Files
    EvalService --> Files
```

### 分层职责

| 层 | 职责 | 不做什么 |
|----|------|----------|
| 接入层 | 浏览器页面、CI 脚本、网关写入反馈 | 不直接算指标 |
| API 层 | 参数校验、路由、错误体、静态托管 | 不写业务计算 |
| 业务层 | 任务生命周期、聚合、报告、回流 | 不关心具体评测算法 |
| 执行层 | 并发调度、评测器编排、调用被测应用 | 不写数据库事务 |
| 存储层 | 关系数据、向量库、报告文件 | 不做业务判断 |

## 3. 关键数据流

### 3.1 发起一次评测

```mermaid
sequenceDiagram
    participant U as 用户
    participant F as 前端
    participant A as API
    participant D as 数据库
    participant T as 后台任务
    participant E as 评测引擎
    participant P as 被测应用

    U->>F: 选择数据集 / Prompt / 模型
    F->>A: POST /api/runs
    A->>D: 写入 eval_runs(status=pending)
    A-->>F: 201 run_id
    A->>T: BackgroundTasks.add_task(execute_eval)
    T->>D: status=running
    loop 每条用例（按 EVAL_CONCURRENCY 并发）
        T->>E: 调用评测器
        E->>P: ask(question)
        P-->>E: answer + contexts + 耗时
        E-->>T: 指标
        T->>D: 每 5 条提交结果 + progress
    end
    T->>D: status=done + total_score
    F->>A: 每 2 秒轮询 /status
    F->>A: /results 查看明细
```

关键点：

- **短事务**：每 5 条提交一次，避免长事务锁表
- **单条失败隔离**：一条用例异常只标记该条失败，不中断整个任务
- **协作式取消**：`cancel_requested=true`，每个 worker 执行前检查
- **超时**：`EVAL_TIMEOUT_SECONDS=1800`
- **重启恢复**：启动时 `recover_stale_runs()` 把残留 running 置为 failed

### 3.2 评测引擎内部

```mermaid
flowchart LR
    Cases["用例"] --> Runner["EvalRunner<br/>asyncio + 线程池"]
    Runner --> Rule["规则评测<br/>8 类检查 + 断言"]
    Runner --> Sem["语义评测<br/>bge-small-zh 余弦"]
    Runner --> Judge["LLM-as-Judge<br/>rubric / 原子论断"]
    Runner --> RAG["RAG 分段<br/>CP / CR / 忠实度 / 相关性"]
    Rule --> Score["综合评分<br/>权重加权 0-100"]
    Sem --> Score
    Judge --> Score
    RAG --> Score
    Score --> Result["eval_results + metric_snapshots"]
```

- 语义编码在线程池里跑，避免阻塞事件循环
- 重试用指数退避；缓存用 MD5 key，但**版本对比时关闭缓存**，否则旧回答会污染对比
- 结果同时写 JSONB 指标与按指标展开的快照，看板不用解析大 JSON

## 4. 关键设计决策

### 4.1 为什么用 BackgroundTasks 而不是 Celery

| 方案 | 适用场景 | 本项目选择理由 |
|------|----------|----------------|
| FastAPI BackgroundTasks | 单机、分钟级任务、无跨进程需求 | 零额外组件，部署简单，和 API 同进程便于取消/进度 |
| Celery / RQ | 多机、长任务、需要重试队列 | 需要 Redis/RabbitMQ、worker 进程，运维成本高 |
| 独立任务服务 | 大规模、多租户 | 本项目规模不需要 |

取舍：单进程意味着不能多实例水平扩展；服务重启会中断任务，因此用 `recover_stale_runs` 兜底。任务量上来后再迁移到 Celery/ARQ，接口契约不变。

### 4.2 为什么同时支持 SQLite 与 PostgreSQL

- 本地开发零配置，`pytest` 用临时 SQLite，跑得快
- 生产用 PostgreSQL，支持 JSONB、并发写入、索引
- 通过 `DATABASE_URL` 切换；注意 SQLite 不支持 `ALTER TABLE` 全特性，因此有 `_migrate_sqlite()` 手动补列

### 4.3 为什么前端用原生 HTML + ES Module

- 页面数量少（6 个），没有复杂状态管理
- 不需要 Node 构建链，后端同源托管即可交付
- 代价：没有组件化，重复布局逻辑放在 `assets/layout.js` / `api.js`
- ECharts 本地托管，离线可用；Windows 下必须注册 `.js` MIME，否则 ES Module 静默不执行

### 4.4 为什么门禁放在脚本和 CI，而不是平台接口

- CI 环境不应依赖平台服务、数据库和登录态
- `scripts/run_eval.py` 直接跑引擎，输出稳定 JSON；`quality_gate.py` 只读 JSON
- GitHub Actions 里失败即阻断，PR 评论由 `gate-comment.md` 生成
- 平台仍然展示历史结果，两边职责不重叠

### 4.5 为什么指标用 JSONB + 快照表

- 指标会持续增加，宽表每次都要改 schema
- JSONB 存原始指标，快照表按指标展开供雷达/趋势直接查询
- 冗余换来可视化查询简单，代价是写入放大；任务量不大时可接受

### 4.6 为什么线上监控用 Python 聚合

- 当前流量规模下，一次查询 30 天数据量可控
- 避免 SQLite / PostgreSQL 日期函数差异
- 大流量时应改为数据库聚合 + 小时/日预计算表，接口契约不变

### 4.7 为什么回流用例默认 verified=false

- 线上差评的正确答案往往不明确，直接进回归集会污染门禁
- 人工补 `ground_truth` 后才置 `verified=true`
- `run_eval.py` 自动跳过未验证用例，保证「发现问题」和「判定质量」分离

## 5. 数据模型

```mermaid
erDiagram
    DATASETS ||--o{ TEST_CASES : contains
    DATASETS ||--o{ EVAL_RUNS : evaluated_by
    EVAL_RUNS ||--o{ EVAL_RESULTS : produces
    EVAL_RUNS ||--o{ METRIC_SNAPSHOTS : aggregates
    TEST_CASES ||--o{ EVAL_RESULTS : "case_id (逻辑关联)"

    DATASETS {
        string id PK
        string name
        string type
        int case_count
        string version
    }
    TEST_CASES {
        string id PK
        string dataset_id FK
        text question
        text ground_truth
        string category
        json expected_behavior
        json expected_context
    }
    PROMPT_VERSIONS {
        string id PK
        string name
        string version
        text content
    }
    EVAL_RUNS {
        string id PK
        string dataset_id FK
        string prompt_version
        string status
        bool cancel_requested
        int progress
        decimal total_score
    }
    EVAL_RESULTS {
        bigint id PK
        string run_id FK
        string case_id
        text answer
        json contexts
        json metrics
        bool passed
        int duration_ms
    }
    METRIC_SNAPSHOTS {
        bigint id PK
        string run_id FK
        string metric_key
        decimal value
    }
    USER_FEEDBACK {
        string id PK
        string request_id
        string rating
        string issue_category
        timestamp created_at
    }
    ONLINE_SAMPLES {
        string id PK
        string request_id
        decimal score
        string biz_line
        int latency_ms
        timestamp sampled_at
    }
```

共 8 张表。`eval_runs.prompt_version` 保存版本号而非外键，是为了历史任务即使 Prompt 被删除也能复现。

## 6. 评测执行流程与状态机

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running: 后台任务启动
    running --> done: 全部完成
    running --> failed: 异常 / 超时
    running --> cancelled: cancel_requested
    running --> failed: 服务重启后 recover_stale_runs
    done --> [*]
    failed --> [*]
    cancelled --> [*]
```

规则：

- 进度按已处理用例数 / 总数计算，每 5 条更新一次
- 取消只置标记，不杀线程；worker 在安全点退出
- 超时统一置 failed，保留已完成结果
- 失败任务保留 `error_message`，不吞异常

## 7. 部署拓扑

```mermaid
flowchart LR
    User["用户"] --> Nginx["Nginx :80<br/>静态页 + 反向代理"]
    Nginx --> API["api 容器<br/>uvicorn :8000"]
    API --> PG[("PostgreSQL")]
    API --> Volume[("model-cache / reports")]
    CI["GitHub Actions"] --> Scripts["scripts/run_eval.py"]
    Scripts --> Engine["评测引擎"]
```

- `docker-compose.yml`：`db`（PostgreSQL）、`api`（FastAPI + 引擎）、`web`（Nginx）
- Nginx 同源代理 `/api`，避免跨域；上传限制 10m，长任务读超时 300s
- 首次启动下载 embedding 模型，`model-cache` 卷复用

## 8. 扩展性

### 8.1 新增一个评测指标

1. `metrics/dictionary.py` 注册定义与范围
2. `metrics/weights.py` 调整权重（总和必须为 1）
3. 在 `evaluation/` 实现计算，并接入 `run_eval.py` / `eval_service._evaluate_case`
4. 若需要看板展示，补 `dashboard_service` 与雷达指标
5. 若需要门禁约束，在 `scripts/quality_gate.py` 增加规则并补测试

### 8.2 新增一个模型

- 评测侧：在 `evaluation/cost_tracker.MODEL_PRICE` 补价格；生成侧配置 `LLM_MODEL`
- 平台侧：`model_name` 已是自由字段，无需改表
- 灰度侧：`GRAY_VERSION` + `PromptRouter` 控制流量比例

### 8.3 新增一类评测集

- 数据格式与 `eval_datasets/*.json` 一致
- 用 `scripts/import_dataset.py` 幂等导入
- 门禁只需在 workflow 增加一次 `run_eval.py --dataset ...`

### 8.4 新增线上信号

- 加表字段或新表 → `monitor_service` 聚合 → `monitor.html` 加面板
- 若用于回滚，在 `app/gray_guard.py` 增加规则与测试

## 9. 已知限制

| 限制 | 影响 | 迁移方向 |
|------|------|----------|
| 单进程 BackgroundTasks | 不能多实例水平扩展 | Celery / ARQ + Redis |
| SQLite 手动补列 | 复杂 schema 变更易漏 | Alembic 迁移 |
| 综合分不自动归一化 | 指标集合不同不可直接比总分 | 统一指标集合或按权重归一 |
| mock 生成 | 质量分偏低，Prompt 差异不可见 | 配置 LLM_API_KEY 后重跑 |
| 线上聚合在内存 | 大数据量慢 | 预计算小时/日表 |
| 无鉴权 | 仅内网/演示可用 | 接入 SSO / API Key |
