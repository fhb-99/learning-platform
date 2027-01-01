"""受控评测队列。仅可信后端进程调用，领取事务结束后才允许启动评测。"""

import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.coding import access, catalog, reports
from app.coding.models import (
    CodingAssignment,
    CodingJudgeJob,
    CodingLearningEvent,
    CodingProject,
    CodingSnapshot,
    CodingTask,
    CodingTaskVersion,
)
from app.models import User
from app.practice import local_day

LEASE_SECONDS = 30
MAX_RUNNING = 2


def lock_queue(db: Session):
    # M2 只有固定教学项目。先锁同一项目行，再读队列和配额，避免多进程
    # 各按旧的 REPEATABLE READ 视图同时放行。锁只覆盖短事务，不跨编译或运行。
    db.scalar(select(CodingProject.id).order_by(CodingProject.id).limit(1).with_for_update())


def _time(now):
    return (now or datetime.now(timezone.utc).replace(tzinfo=None)).replace(microsecond=0)


def record(db, kind, snapshot, now, *, submission_id=None, job_id=None):
    db.add(
        CodingLearningEvent(
            assignment_id=snapshot.assignment_id,
            user_id=snapshot.user_id,
            task_version_id=snapshot.task_version_id,
            kind=kind,
            source="worker" if job_id else "api",
            occurred_at=now,
            local_date=local_day(now, db.get(User, snapshot.user_id)),
            snapshot_id=snapshot.id,
            submission_id=submission_id,
            job_id=job_id,
        )
    )


def enqueue(db, snapshot, submission_id, batch_no, now):
    db.add(
        CodingJudgeJob(
            snapshot_id=snapshot.id,
            kind=snapshot.kind,
            submission_id=submission_id,
            batch_no=batch_no,
            status="queued",
            queued_at=now,
        )
    )


def _interrupt(job, now, reason):
    job.status = "interrupted"
    job.finished_at = now
    job.failure_reason = reason
    job.lease_token = job.lease_expires_at = None


def _expire(db, now):
    expired = db.scalars(
        select(CodingJudgeJob)
        .where(CodingJudgeJob.status == "running", CodingJudgeJob.lease_expires_at <= now)
        .with_for_update()
    ).all()
    for job in expired:
        _interrupt(job, now, "lease_expired")
    # 必须先释放同快照的唯一执行位，自动补评最多一次，避免失联无限重试。
    db.flush()
    for job in expired:
        if job.batch_no == 1:
            enqueue(db, db.get(CodingSnapshot, job.snapshot_id), job.submission_id, 2, now)
    return [job.id for job in expired]


def expire_leases(engine: Engine, *, now=None) -> list[int]:
    """维护时也能处理过期租约，只更新状态和补排，不领取或启动任何作业。"""
    with Session(engine) as db, db.begin():
        lock_queue(db)
        return _expire(db, _time(now))


def expired_predecessors(engine: Engine, job_id: int | None = None) -> list[int]:
    """列出失联或节点中断的旧批次，供节点按专属作业标识逐个确认回收。"""
    with Session(engine) as db:
        query = select(CodingJudgeJob.id).where(
            CodingJudgeJob.status == "interrupted",
            CodingJudgeJob.failure_reason.in_(("lease_expired", "worker_interrupted")),
        )
        if job_id is not None:
            job = db.get(CodingJudgeJob, job_id)
            if not job:
                return []
            query = query.where(
                CodingJudgeJob.snapshot_id == job.snapshot_id,
                CodingJudgeJob.batch_no < job.batch_no,
            )
        return list(db.scalars(query.order_by(CodingJudgeJob.id)))


def _material(db, snapshot, now):
    assignment = db.get(CodingAssignment, snapshot.assignment_id, with_for_update=True)
    version = db.get(CodingTaskVersion, snapshot.task_version_id, with_for_update=True)
    task = db.get(CodingTask, version.task_id).code
    if (
        assignment.status == "stopped"
        or task not in catalog.TASKS
        or version.published_at > now
        or not catalog.matches_version(task, version)
    ):
        return None
    # 摘要固定受理入口。停用许可后，即使手写内容恰好与核准样例相同也不能降级执行。
    try:
        if access.editor_enabled(db, snapshot.user_id):
            digest = catalog.validate_editor(task, snapshot.files, snapshot.evidence)
            if digest == snapshot.content_hash:
                return assignment, task, True
        if catalog.validate(task, snapshot.files, snapshot.evidence) == snapshot.content_hash:
            return assignment, task, False
    except ValueError:
        return None
    return None


def is_editor_job(engine: Engine, job_id: int) -> bool:
    """节点在启动隔离执行前再次独立核对运行中的任务与当前许可。"""
    with Session(engine) as db:
        job = db.get(CodingJudgeJob, job_id)
        if not job or job.status != "running":
            return False
        snapshot = db.get(CodingSnapshot, job.snapshot_id)
        material = _material(db, snapshot, job.started_at)
        return bool(material and material[2])


def claim(engine: Engine, *, now: datetime | None = None) -> dict | None:
    with Session(engine) as db, db.begin():
        lock_queue(db)
        now = _time(now)
        _expire(db, now)
        running = db.scalar(
            select(func.count())
            .select_from(CodingJudgeJob)
            .where(CodingJudgeJob.status == "running")
        )
        if running >= MAX_RUNNING:
            return None
        queued = db.scalars(
            select(CodingJudgeJob)
            .where(CodingJudgeJob.status == "queued", CodingJudgeJob.queued_at <= now)
            .order_by(CodingJudgeJob.queued_at, CodingJudgeJob.id)
            .with_for_update()
        )
        for job in queued:
            snapshot = db.get(CodingSnapshot, job.snapshot_id)
            material = _material(db, snapshot, now)
            if not material:
                _interrupt(job, now, "invalid_material")
                continue
            _, task, editor = material
            job.status = "running"
            job.started_at = now
            job.lease_token = secrets.token_hex(32)
            job.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
            return {
                **reports.identity(job, snapshot, task),
                **({"editor": True} if editor else {}),
                "lease_token": job.lease_token,
                "files": snapshot.files,
                "evidence": snapshot.evidence,
            }
        return None


def _leased(db, job_id, lease_token, now):
    if type(job_id) is not int or type(lease_token) is not str:
        return None
    job = db.get(CodingJudgeJob, job_id, with_for_update=True)
    if (
        not job
        or job.status != "running"
        or job.lease_token != lease_token
        or not job.started_at <= now < job.lease_expires_at
    ):
        return None
    return job


def heartbeat(engine: Engine, job_id: int, lease_token: str, *, now=None) -> bool:
    with Session(engine) as db, db.begin():
        lock_queue(db)
        now = _time(now)
        job = _leased(db, job_id, lease_token, now)
        if not job:
            return False
        job.lease_expires_at = max(job.lease_expires_at, now + timedelta(seconds=LEASE_SECONDS))
        return True


def interrupt(engine: Engine, job_id: int, lease_token: str, *, now=None) -> bool:
    with Session(engine) as db, db.begin():
        lock_queue(db)
        now = _time(now)
        job = _leased(db, job_id, lease_token, now)
        if not job:
            return False
        _interrupt(job, now, "worker_interrupted")
        return True


def settle(engine: Engine, job_id: int, lease_token: str, report, *, now=None) -> bool:
    """False 表示旧回报，True 表示已消费。损坏的回报只记平台异常。"""
    with Session(engine) as db, db.begin():
        lock_queue(db)
        now = _time(now)
        job = _leased(db, job_id, lease_token, now)
        if not job:
            return False
        snapshot = db.get(CodingSnapshot, job.snapshot_id)
        material = _material(db, snapshot, now)
        if not material:
            _interrupt(job, now, "invalid_material")
            return True
        assignment, task, editor = material
        if not reports.valid(report, job, snapshot, task, editor=editor):
            _interrupt(job, now, "invalid_report")
            return True

        job.status = "finished"
        job.finished_at = now
        job.lease_token = job.lease_expires_at = None
        job.verdict = report["verdict"]
        job.is_effective = job.kind == "submission"
        db.add_all(reports.results(job, report))
        if not job.is_effective:
            record(db, "run_finished", snapshot, now, job_id=job.id)
            return True

        refs = {"submission_id": job.submission_id, "job_id": job.id}
        record(db, "settled", snapshot, now, **refs)
        # 按首次实际通过完成本轮。较早的受理随后结算时只补全历史。
        if job.verdict == "passed" and assignment.status == "active":
            assignment.status = "completed"
            assignment.completed_at = now
            record(db, "completed", snapshot, now, **refs)
        return True
