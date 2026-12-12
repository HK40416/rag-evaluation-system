"""评测任务、用例结果、指标快照"""
from datetime import datetime

from sqlalchemy import (JSON, Boolean, Column, ForeignKey, Integer, Numeric,
                        String, Text, TIMESTAMP)
from sqlalchemy.sql import func

from backend.database import Base


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id = Column(String(36), primary_key=True)
    dataset_id = Column(String(36), ForeignKey("datasets.id"))
    prompt_version = Column(String(20), nullable=False)
    model_name = Column(String(100))
    judge_model = Column(String(100))
    # 被测目标：demo = 平台自带 demo RAG（原有行为）；tracerag = 外部 TraceRAG 服务
    target = Column(String(32), default="demo", server_default="demo")
    # 被测目标的运行参数：knowledge_base_name / top_k / chunk_size / index_version
    target_config = Column(JSON)
    status = Column(String(20), default="pending")     # pending/running/done/failed/cancelled
    cancel_requested = Column(Boolean, default=False)  # 前端点取消置 True，执行循环逐条检查
    progress = Column(Integer, default=0)
    total_cases = Column(Integer)
    total_score = Column(Numeric(5, 2))
    error_message = Column(Text)
    # 原先是 server_default=func.now()：SQLite 的 CURRENT_TIMESTAMP 给的是 UTC，
    # 而 finished_at 用本地 datetime.now()，两者相减会多出 8 小时（曾显示"481 分 3 秒"）。
    # 统一改用 Python 本地时间，前后口径一致。
    started_at = Column(TIMESTAMP, default=datetime.now)
    finished_at = Column(TIMESTAMP)


class EvalResult(Base):
    __tablename__ = "eval_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(36), ForeignKey("eval_runs.id", ondelete="CASCADE"),
                    nullable=False)
    case_id = Column(String(50))
    question = Column(Text)
    answer = Column(Text)
    contexts = Column(JSON)
    # 引用来源明细 [{index, file_name, content}]，TraceRAG 适配层才有
    sources = Column(JSON)
    metrics = Column(JSON)
    rule_details = Column(JSON)
    passed = Column(Boolean)
    duration_ms = Column(Integer)
    created_at = Column(TIMESTAMP, server_default=func.now())


class MetricSnapshot(Base):
    __tablename__ = "metric_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(36), ForeignKey("eval_runs.id", ondelete="CASCADE"),
                    nullable=False)
    metric_name = Column(String(50), nullable=False)
    value = Column(Numeric(8, 4), nullable=False)
    created_at = Column(TIMESTAMP, server_default=func.now())
