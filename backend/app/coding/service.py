"""实战受理、本人历史与分派进度。调用方负责提交短事务。"""

from collections import defaultdict
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased, defer

from app.coding import access, catalog, jobs, reports
from app.coding.models import (
    CodingAssignment,
    CodingCorrection,
    CodingDraft,
    CodingJudgeJob,
    CodingSnapshot,
    CodingSubmission,
    CodingTask,
    CodingTaskVersion,
    CodingTestResult,
)
from app.practice import local_day

MAX_PENDING = 32
JOBS_PER_MINUTE = 10
SAVES_PER_MINUTE = 30


def _assignment(db, user_id, assignment_id, *, lock=False):
    query = (
        select(CodingAssignment, CodingTask.code, CodingTaskVersion)
        .join(CodingTask, CodingTask.id == CodingAssignment.task_id)
        .join(CodingTaskVersion, CodingTaskVersion.id == CodingAssignment.task_version_id)
        .where(CodingAssignment.id == assignment_id, CodingAssignment.user_id == user_id)
    )
    row = db.execute(query.with_for_update() if lock else query).one_or_none()
    if not row:
        raise HTTPException(404, "找不到该实战分派")
    return row


def _writable(assignment, task, version, version_id, now, *, retry=False):
    if version.id != version_id:
        raise HTTPException(409, "任务版本不匹配，请刷新分派")
    if assignment.status == "stopped" or (assignment.status == "completed" and not retry):
        raise HTTPException(409, "本轮已结束")
    if (
        assignment.started_at > now
        or version.published_at > now
        or not catalog.matches_version(task, version)
    ):
        raise HTTPException(409, "该任务版本当前不可用，历史记录仍可查看")


def _digest(task, data, *, editor, draft=False):
    try:
        if editor:
            return catalog.validate_editor(task, data.files, data.evidence, draft=draft)
        return catalog.validate(task, data.files, data.evidence)
    except ValueError as exc:
        if editor:
            raise HTTPException(422, str(exc)) from None
        raise HTTPException(422, "请按本轮允许范围提供完整的受控教学文件和说明") from None


def _current_draft(db, assignment_id):
    draft = db.scalar(
        select(CodingDraft)
        .where(CodingDraft.assignment_id == assignment_id)
        .order_by(CodingDraft.revision.desc())
        .limit(1)
    )
    if not draft:
        raise HTTPException(409, "初始草稿尚未就绪")
    return draft


def assignment_summary(db, user_id, assignment_id):
    assignment, task, version = _assignment(db, user_id, assignment_id)
    # 首次表现取受理序第一条。较早的提交中断或暂停分析时，不能用下一条代替。
    suspended = (
        select(CodingCorrection.analysis_suspended)
        .where(CodingCorrection.submission_id == CodingSubmission.id)
        .order_by(CodingCorrection.corrected_at.desc(), CodingCorrection.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    history = db.execute(
        select(CodingSubmission.id, CodingJudgeJob.verdict, suspended.label("suspended"))
        .outerjoin(
            CodingJudgeJob,
            (CodingJudgeJob.submission_id == CodingSubmission.id)
            & CodingJudgeJob.is_effective.is_(True),
        )
        .where(CodingSubmission.assignment_id == assignment_id)
        .order_by(CodingSubmission.sequence_no)
    ).all()
    first = history[0].verdict if history and not history[0].suspended else None
    return {
        "assignment_id": assignment.id,
        "task": task,
        "task_version_id": version.id,
        "version": version.version,
        "round_no": assignment.round_no,
        "reason": assignment.reason,
        "source": assignment.source,
        "status": assignment.status,
        "completed_at": assignment.completed_at,
        "draft_revision": db.scalar(
            select(func.max(CodingDraft.revision)).where(CodingDraft.assignment_id == assignment_id)
        ),
        "latest_submission_id": history[-1].id if history else None,
        "latest_run_id": db.scalar(
            select(func.max(CodingSnapshot.id)).where(
                CodingSnapshot.assignment_id == assignment_id, CodingSnapshot.kind == "run"
            )
        ),
        "first_status": "settled" if first else ("pending" if history else "none"),
        "first_verdict": first,
        "effective_attempts": sum(bool(row.verdict and not row.suspended) for row in history),
    }


def _draft_view(db, assignment, task, draft):
    editor = access.editor_enabled(db, assignment.user_id)
    return {
        "assignment_id": assignment.id,
        "task_version_id": assignment.task_version_id,
        "revision": draft.revision,
        "files": draft.files,
        "evidence": draft.evidence,
        "content_hash": _digest(task, draft, editor=editor, draft=True),
        "saved_at": draft.saved_at,
    }


def draft_view(db, user_id, assignment_id, revision=None):
    assignment, task, _ = _assignment(db, user_id, assignment_id)
    if revision is None:
        draft = _current_draft(db, assignment_id)
    else:
        draft = db.get(CodingDraft, (assignment_id, revision))
        if not draft:
            raise HTTPException(404, "找不到该草稿修订")
    return _draft_view(db, assignment, task, draft)


def _snapshot(db, user_id, submission_id):
    snapshot = db.scalar(
        select(CodingSnapshot)
        .join(CodingSubmission, CodingSubmission.snapshot_id == CodingSnapshot.id)
        .where(CodingSubmission.id == submission_id, CodingSnapshot.user_id == user_id)
    )
    if not snapshot:
        raise HTTPException(404, "找不到该提交")
    return snapshot


def snapshot_view(db, user_id, submission_id):
    snapshot = _snapshot(db, user_id, submission_id)
    return {
        "submission_id": submission_id,
        "assignment_id": snapshot.assignment_id,
        "task_version_id": snapshot.task_version_id,
        "draft_revision": snapshot.draft_revision,
        "accepted_at": snapshot.accepted_at,
        "content_hash": snapshot.content_hash,
        "files": snapshot.files,
        "evidence": snapshot.evidence,
    }


def _restore(db, assignment, task, data):
    if (data.source == "submission") != (data.submission_id is not None):
        raise HTTPException(422, "只有恢复历史提交需要提供原提交编号")
    if data.source == "submission":
        original = _snapshot(db, assignment.user_id, data.submission_id)
        if original.assignment_id != assignment.id:
            raise HTTPException(404, "本轮找不到该提交")
        return original.files, original.evidence, original.id
    if data.source == "starter":
        try:
            return catalog.profile(task, "starter")["files"], None, None
        except (ValueError, OSError):
            raise HTTPException(409, "本轮起始文件当前不可用") from None
    previous = db.get(CodingDraft, (assignment.id, data.base_revision - 1))
    if not previous:
        raise HTTPException(409, "没有可恢复的上一版草稿")
    return previous.files, previous.evidence, None


def save(db, user_id, assignment_id, data, now, *, restore=False):
    jobs.lock_queue(db)
    assignment, task, version = _assignment(db, user_id, assignment_id, lock=True)
    _writable(assignment, task, version, data.task_version_id, now)
    draft = _current_draft(db, assignment_id)
    if data.base_revision != draft.revision:
        raise HTTPException(409, "草稿已有新修订，请保留本地修改并重新读取")
    count = db.scalar(
        select(func.count())
        .select_from(CodingDraft)
        .join(CodingAssignment)
        .where(
            CodingAssignment.user_id == user_id,
            CodingDraft.revision > 1,
            CodingDraft.saved_at > now - timedelta(minutes=1),
        )
    )
    if count >= SAVES_PER_MINUTE:
        raise HTTPException(429, "保存频率过高，请稍后重试")
    # 保存、重置和恢复共用同一修订检查。恢复只追加一条新草稿，不覆盖旧内容。
    files, evidence, source = (
        _restore(db, assignment, task, data) if restore else (data.files, data.evidence, None)
    )
    new = CodingDraft(
        assignment_id=assignment_id,
        revision=draft.revision + 1,
        files=files,
        evidence=evidence,
        source_snapshot_id=source,
        saved_at=now,
    )
    response = _draft_view(db, assignment, task, new)
    db.add(new)
    return response


def _quota(db, user_id, now):
    # 失联首批与补排在同一事务完成。只有该快照的第二批属于自动恢复，
    # 不占用账号主动请求的频率额度，仍占全局队列和并行配额。
    first = aliased(CodingJudgeJob)
    automatic = (
        select(first.id)
        .where(
            first.snapshot_id == CodingJudgeJob.snapshot_id,
            first.batch_no == 1,
            first.failure_reason == "lease_expired",
            CodingJudgeJob.batch_no == 2,
        )
        .exists()
    )
    count = db.scalar(
        select(func.count())
        .select_from(CodingJudgeJob)
        .join(CodingSnapshot, CodingSnapshot.id == CodingJudgeJob.snapshot_id)
        .where(
            CodingSnapshot.user_id == user_id,
            CodingJudgeJob.queued_at > now - timedelta(minutes=1),
            ~automatic,
        )
    )
    if count >= JOBS_PER_MINUTE:
        raise HTTPException(429, "作业提交过于频繁，请稍后重试")
    pending = db.scalar(
        select(func.count())
        .select_from(CodingJudgeJob)
        .where(CodingJudgeJob.status.in_(("queued", "running")))
    )
    if pending >= MAX_PENDING:
        raise HTTPException(429, "评测队列已满，请稍后重试")


def accept(db: Session, user, assignment_id, kind, data, now):
    jobs.lock_queue(db)
    assignment, task, version = _assignment(db, user.id, assignment_id, lock=True)
    editor = access.editor_enabled(db, user.id)
    existing = db.scalar(
        select(CodingSnapshot).where(
            CodingSnapshot.user_id == user.id,
            CodingSnapshot.idempotency_key == data.idempotency_key,
        )
    )
    # 重放先找旧事实。跨日、后续保存、额度用尽或本轮完成都不改变原受理日。
    if existing:
        try:
            validator = catalog.validate_editor if editor else catalog.validate
            digest = validator(task, data.files, data.evidence)
            if editor and digest != existing.content_hash:
                digest = catalog.validate(task, data.files, data.evidence)
        except ValueError:
            digest = None
        if (
            existing.assignment_id != assignment_id
            or existing.kind != kind
            or existing.task_version_id != data.task_version_id
            or existing.draft_revision != data.draft_revision
            or existing.files != data.files
            or existing.evidence != data.evidence
            or existing.content_hash != digest
        ):
            raise HTTPException(409, "该请求标识已用于另一份内容")
        return _one_report(db, user.id, CodingSnapshot.id == existing.id)

    _writable(assignment, task, version, data.task_version_id, now)
    digest = _digest(task, data, editor=editor)
    draft = _current_draft(db, assignment_id)
    if draft.revision != data.draft_revision or digest != _digest(
        task, draft, editor=editor, draft=True
    ):
        raise HTTPException(409, "提交内容与当前草稿不一致，请先同步最新修订")
    _quota(db, user.id, now)
    snapshot = CodingSnapshot(
        assignment_id=assignment_id,
        user_id=user.id,
        task_version_id=version.id,
        kind=kind,
        idempotency_key=data.idempotency_key,
        content_hash=digest,
        files=data.files,
        evidence=data.evidence,
        draft_revision=draft.revision,
        accepted_at=now,
        local_date=local_day(now, user),
    )
    db.add(snapshot)
    db.flush()
    submission_id = None
    if kind == "submission":
        last = db.scalar(
            select(func.max(CodingSubmission.sequence_no)).where(
                CodingSubmission.assignment_id == assignment_id
            )
        )
        submission = CodingSubmission(
            assignment_id=assignment_id, snapshot_id=snapshot.id, sequence_no=(last or 0) + 1
        )
        db.add(submission)
        db.flush()
        submission_id = submission.id
    jobs.enqueue(db, snapshot, submission_id, 1, now)
    event = "submission_accepted" if kind == "submission" else "run_requested"
    jobs.record(db, event, snapshot, now, submission_id=submission_id)
    return _one_report(db, user.id, CodingSnapshot.id == snapshot.id)


def retry(db, user_id, submission_id, now):
    jobs.lock_queue(db)
    snapshot = _snapshot(db, user_id, submission_id)
    assignment, task, version = _assignment(db, user_id, snapshot.assignment_id, lock=True)
    _writable(assignment, task, version, snapshot.task_version_id, now, retry=True)
    job = db.scalar(
        select(CodingJudgeJob)
        .where(CodingJudgeJob.snapshot_id == snapshot.id)
        .order_by(CodingJudgeJob.batch_no.desc())
        .limit(1)
    )
    if not job or job.status != "interrupted":
        raise HTTPException(409, "仅评测异常的原提交可以重评")
    editor = access.editor_enabled(db, user_id)
    digest = _digest(task, snapshot, editor=editor)
    if editor and digest != snapshot.content_hash:
        digest = _digest(task, snapshot, editor=False)
    if digest != snapshot.content_hash:
        raise HTTPException(409, "原提交材料已损坏")
    _quota(db, user_id, now)
    jobs.enqueue(db, snapshot, submission_id, job.batch_no + 1, now)
    return _one_report(db, user_id, CodingSnapshot.id == snapshot.id)


def _reports(db, user_id, condition):
    # 每份快照只展示当前批次。分项按批量读取，历史查询不取源码与说明。
    latest = (
        select(func.max(CodingJudgeJob.batch_no))
        .where(CodingJudgeJob.snapshot_id == CodingSnapshot.id)
        .correlate(CodingSnapshot)
        .scalar_subquery()
    )
    rows = db.execute(
        select(
            CodingSnapshot,
            CodingSubmission,
            CodingJudgeJob,
            CodingTask.code,
            CodingTaskVersion.version,
        )
        .select_from(CodingSnapshot)
        .join(CodingJudgeJob, CodingJudgeJob.snapshot_id == CodingSnapshot.id)
        .outerjoin(CodingSubmission, CodingSubmission.snapshot_id == CodingSnapshot.id)
        .join(CodingTaskVersion, CodingTaskVersion.id == CodingSnapshot.task_version_id)
        .join(CodingTask, CodingTask.id == CodingTaskVersion.task_id)
        .where(CodingSnapshot.user_id == user_id, CodingJudgeJob.batch_no == latest, condition)
        .order_by(CodingSubmission.sequence_no)
        .options(
            defer(CodingSnapshot.files),
            defer(CodingSnapshot.evidence),
            defer(CodingJudgeJob.lease_token),
        )
    ).all()
    if not rows:
        return []
    grouped = defaultdict(list)
    for result in db.scalars(
        select(CodingTestResult)
        .where(CodingTestResult.job_id.in_([row.CodingJudgeJob.id for row in rows]))
        .order_by(CodingTestResult.id)
    ):
        grouped[result.job_id].append(result)
    return [reports.public_report(*row, grouped[row.CodingJudgeJob.id]) for row in rows]


def _one_report(db, user_id, condition):
    rows = _reports(db, user_id, condition)
    if not rows:
        raise HTTPException(404, "找不到该评测记录")
    return rows[0]


def run_view(db, user_id, run_id):
    return _one_report(db, user_id, (CodingSnapshot.id == run_id) & (CodingSnapshot.kind == "run"))


def submission_view(db, user_id, submission_id):
    return _one_report(db, user_id, CodingSubmission.id == submission_id)


def history(db, user_id, assignment_id):
    _assignment(db, user_id, assignment_id)
    return {"items": _reports(db, user_id, CodingSubmission.assignment_id == assignment_id)}
