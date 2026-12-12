"""评测任务契约"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class TargetConfig(BaseModel):
    """被测目标运行参数

    knowledge_base_name / index_version 都指向 TraceRAG 里的知识库名，
    其中 index_version 是给人看的版本标签（如 c250 / c500），
    knowledge_base_name 才是实际传参（如 wiki_c250）。
    """
    knowledge_base_name: Optional[str] = "wiki"
    top_k: int = Field(default=3, ge=1, le=20)
    chunk_size: Optional[int] = None
    index_version: Optional[str] = None
    model_name: Optional[str] = None
    base_url: Optional[str] = None


class RunCreate(BaseModel):
    dataset_id: str
    prompt_version: str
    model: Optional[str] = None
    judge_model: Optional[str] = None
    concurrency: int = Field(default=3, ge=1, le=20)
    # 是否算「答案正确性」语义相似度（要额外加载 embedding 模型）；
    # 只关心检索指标时可关掉，省内存也更快。
    use_semantic: bool = True
    # 被测目标：demo（默认，平台自带 demo RAG）/ tracerag（外部 TraceRAG 服务）
    target: str = Field(default="demo", pattern="^(demo|tracerag)$")
    target_config: Optional[TargetConfig] = None


class SweepRequest(BaseModel):
    """参数对比：一次发起多组参数组合的评测"""
    dataset_id: str
    prompt_version: str = "v1.0.0"
    target: str = Field(default="tracerag", pattern="^(demo|tracerag)$")
    use_semantic: bool = False
    # 每组是一条参数组合，如 [{"knowledge_base_name":"wiki_c250","top_k":3}, ...]
    combos: List[TargetConfig]


class SweepCreated(BaseModel):
    runs: List[Dict[str, Any]]


class RunCreated(BaseModel):
    run_id: str
    status: str
    total_cases: int
    target: Optional[str] = None
    target_config: Optional[Dict[str, Any]] = None


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    dataset_id: Optional[str] = None
    prompt_version: str
    model_name: Optional[str] = None
    target: Optional[str] = None
    target_config: Optional[Dict[str, Any]] = None
    status: str
    progress: int
    total_cases: Optional[int] = None
    total_score: Optional[float] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    error_message: Optional[str] = None


class RunStatus(BaseModel):
    status: str
    progress: int
    processed: int
    total: int
    failed: int


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    case_id: str
    question: Optional[str] = None
    answer: Optional[str] = None
    metrics: Optional[Dict[str, Any]] = None
    passed: Optional[bool] = None
    duration_ms: Optional[int] = None
    ground_truth: Optional[str] = None
    # 引用片段（TraceRAG 目标返回的 [出处 + 正文]），用于核对引用是否真的支撑答案
    sources: Optional[List[Dict[str, Any]]] = None


class CompareRequest(BaseModel):
    run_id_a: str
    run_id_b: str


class CompareOut(BaseModel):
    total: Dict[str, Any]
    metrics: Dict[str, Dict[str, Any]]
    regressions: List[str]
    improvements: List[str]
