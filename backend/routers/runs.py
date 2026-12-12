"""评测任务接口"""
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models.dataset import Dataset, TestCase
from backend.models.run import EvalResult, EvalRun
from backend.routers._common import api_error, paginate
from backend.schemas.run import (CompareOut, CompareRequest, ResultOut, RunCreate,
                                 RunCreated, RunOut, RunStatus, SweepCreated,
                                 SweepRequest)
from backend.services import report_service
from backend.services.eval_service import execute_eval

router = APIRouter(prefix="/api/runs", tags=["runs"])

# 展示站模式：只读。历史评测结果照常浏览，新建 / 重跑一律拒绝。
# 关闭它即可恢复完整评测能力（需要完整依赖镜像与足够内存）。
READONLY_DEMO = True


def _guard_readonly():
    if READONLY_DEMO:
        api_error(403, "READONLY_DEMO",
                  "演示环境仅展示历史评测结果，已禁用新建评测与重跑。")


def _run_payload(payload, run_id: str, total: int):
    """把 target / target_config 落到响应里，前端据此区分不同参数组"""
    cfg = payload.target_config
    if hasattr(cfg, "model_dump"):
        cfg = cfg.model_dump(exclude_none=True)
    return RunCreated(run_id=run_id, status="pending", total_cases=total,
                      target=getattr(payload, "target", "demo"),
                      target_config=cfg or {})


@router.post("", status_code=201, response_model=RunCreated)
def create_run(payload: RunCreate, background_tasks: BackgroundTasks,
               db: Session = Depends(get_db)):
    _guard_readonly()
    dataset = db.get(Dataset, payload.dataset_id)
    if dataset is None:
        api_error(404, "NOT_FOUND", "数据集不存在: %s" % payload.dataset_id)

    running = db.query(EvalRun).filter(
        EvalRun.dataset_id == payload.dataset_id,
        EvalRun.prompt_version == payload.prompt_version,
        EvalRun.status.in_(["pending", "running"]),
    ).first()
    if running:
        api_error(409, "RUNNING_CONFLICT",
                  "同一数据集 + Prompt 已有运行中任务: %s" % running.id)

    cfg = payload.target_config
    if hasattr(cfg, "model_dump"):
        cfg = cfg.model_dump(exclude_none=True)

    total = db.query(TestCase).filter_by(dataset_id=payload.dataset_id).count()
    run_id = "run_" + uuid.uuid4().hex[:12]
    run = EvalRun(id=run_id, dataset_id=payload.dataset_id,
                  prompt_version=payload.prompt_version, model_name=payload.model,
                  judge_model=payload.judge_model, total_cases=total,
                  status="pending", progress=0,
                  target=payload.target, target_config=cfg)
    db.add(run)
    db.commit()

    # 立即返回，评测在后台跑（execute_eval 自己按 run.target 选择被测对象）
    background_tasks.add_task(execute_eval, run.id,
                              use_semantic=payload.use_semantic)
    return _run_payload(payload, run.id, total)


@router.post("/sweep", status_code=201, response_model=SweepCreated)
def create_sweep(payload: SweepRequest, background_tasks: BackgroundTasks,
                 db: Session = Depends(get_db)):
    """参数对比：按多组参数各建一个 run，全部异步跑

    每组参数的缓存标签不同（见 eval_service.build_cache_tag），
    因此 top_k=3 与 top_k=5 不会互相命中对方缓存。
    """
    _guard_readonly()
    dataset = db.get(Dataset, payload.dataset_id)
    if dataset is None:
        api_error(404, "NOT_FOUND", "数据集不存在: %s" % payload.dataset_id)
    if not payload.combos:
        api_error(400, "INVALID_PARAM", "combos 不能为空")

    total = db.query(TestCase).filter_by(dataset_id=payload.dataset_id).count()
    created = []
    for combo in payload.combos:
        cfg = combo.model_dump(exclude_none=True)
        run_id = "run_" + uuid.uuid4().hex[:12]
        db.add(EvalRun(id=run_id, dataset_id=payload.dataset_id,
                       prompt_version=payload.prompt_version,
                       total_cases=total, status="pending", progress=0,
                       target=payload.target, target_config=cfg))
        db.commit()
        background_tasks.add_task(execute_eval, run_id,
                                  use_semantic=payload.use_semantic)
        created.append({"run_id": run_id, "status": "pending",
                        "target": payload.target, "target_config": cfg,
                        "label": _combo_label(cfg)})
    return SweepCreated(runs=created)


def _combo_label(cfg: dict) -> str:
    """给参数组合生成可读标签，便于在报告里区分"""
    parts = []
    if cfg.get("index_version"):
        parts.append(str(cfg["index_version"]))
    elif cfg.get("chunk_size"):
        parts.append("c%s" % cfg["chunk_size"])
    if cfg.get("top_k"):
        parts.append("k%s" % cfg["top_k"])
    return " / ".join(parts) or "default"


@router.get("")
def list_runs(status: str = None, page: int = 1, page_size: int = 20,
              db: Session = Depends(get_db)):
    query = db.query(EvalRun)
    if status:
        query = query.filter(EvalRun.status == status)
    result = paginate(query.order_by(EvalRun.started_at.desc()), page, page_size)
    result["items"] = [RunOut.model_validate(r) for r in result["items"]]
    return result


@router.get("/{run_id}", response_model=RunOut)
def get_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(EvalRun, run_id)
    if run is None:
        api_error(404, "NOT_FOUND", "任务不存在: %s" % run_id)
    return RunOut.model_validate(run)


@router.post("/{run_id}/cancel")
def cancel_run(run_id: str, db: Session = Depends(get_db)):
    """请求取消：只置标记，执行循环处理下一条时自行中止"""
    run = db.get(EvalRun, run_id)
    if run is None:
        api_error(404, "NOT_FOUND", "任务不存在: %s" % run_id)
    if run.status not in ("pending", "running"):
        api_error(400, "INVALID_PARAM", "任务已结束，无法取消: %s" % run.status)
    run.cancel_requested = True
    db.commit()
    return {"run_id": run_id, "status": run.status, "cancel_requested": True}


@router.get("/{run_id}/status", response_model=RunStatus)
def get_status(run_id: str, db: Session = Depends(get_db)):
    run = db.get(EvalRun, run_id)
    if run is None:
        api_error(404, "NOT_FOUND", "任务不存在: %s" % run_id)
    results = db.query(EvalResult).filter_by(run_id=run_id).all()
    return RunStatus(status=run.status, progress=run.progress or 0,
                     processed=len(results), total=run.total_cases or 0,
                     failed=sum(1 for r in results if r.passed is False))


@router.get("/{run_id}/results")
def list_results(run_id: str, passed: bool = Query(default=None), page: int = 1,
                 page_size: int = 20, db: Session = Depends(get_db)):
    if db.get(EvalRun, run_id) is None:
        api_error(404, "NOT_FOUND", "任务不存在: %s" % run_id)
    query = db.query(EvalResult).filter_by(run_id=run_id)
    if passed is not None:
        query = query.filter(EvalResult.passed == passed)
    result = paginate(query.order_by(EvalResult.case_id), page, page_size)

    # 标准答案存在用例表，按 case_id 批量补齐，便于前端展示 badcase 对照
    case_ids = [r.case_id for r in result["items"]]
    truths = dict(db.query(TestCase.id, TestCase.ground_truth)
                  .filter(TestCase.id.in_(case_ids)).all()) if case_ids else {}
    result["items"] = [
        ResultOut.model_validate(r).model_copy(
            update={"ground_truth": truths.get(r.case_id)})
        for r in result["items"]
    ]
    return result


@router.get("/{run_id}/report")
def get_report(run_id: str, format: str = "json", db: Session = Depends(get_db)):
    run = db.get(EvalRun, run_id)
    if run is None:
        api_error(404, "NOT_FOUND", "任务不存在: %s" % run_id)
    if format == "html":
        return Response(report_service.render_html(db, run), media_type="text/html")
    if format != "json":
        api_error(400, "INVALID_PARAM", "format 仅支持 json / html")
    return report_service.build_report(db, run)


@router.post("/compare", response_model=CompareOut)
def compare_runs_api(payload: CompareRequest, db: Session = Depends(get_db)):
    run_a = db.get(EvalRun, payload.run_id_a)
    run_b = db.get(EvalRun, payload.run_id_b)
    for run_id, run in ((payload.run_id_a, run_a), (payload.run_id_b, run_b)):
        if run is None:
            api_error(404, "NOT_FOUND", "任务不存在: %s" % run_id)
    if run_a.dataset_id != run_b.dataset_id:
        api_error(400, "INVALID_PARAM", "只能对比同一数据集上的两次评测")
    return report_service.compare(db, run_a, run_b)
