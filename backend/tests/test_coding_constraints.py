"""只验证持久层可强制的实战关系，不模拟尚未接入的提交、调度和结算服务。"""

from datetime import date, datetime, timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import JSON, LargeBinary, Text, insert, inspect, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from test_coding_migration import CODING_TABLES, assert_guarded

from app.coding.models import (
    CodingAssignment,
    CodingCorrection,
    CodingDraft,
    CodingJudgeJob,
    CodingLearningEvent,
    CodingProject,
    CodingSnapshot,
    CodingSubmission,
    CodingTask,
    CodingTaskVersion,
    CodingTestResult,
)
from app.database import Base
from app.models import User

pytestmark = pytest.mark.integration

NOW = datetime(2027, 1, 3, 16, 1)  # 受理时 UTC 与新加坡本地日期不同
LOCAL_DAY = date(2027, 1, 4)
FILES = {"src/FrameCache.cpp": "// 自编练习"}
EVIDENCE = {
    "B1": {"expected": [101, 102, 103], "actual": [103]},
    "B5": {"cause": "共享队列容量", "fix": "分通道管理队列"},
}
DUPLICATE, BAD_PARENT, CHECK = 1062, 1452, 3819


def reject(db, statement, errno):
    # 单独回滚每个反例，检查确切 MySQL 错误，避免把连接故障当作约束生效。
    with pytest.raises((IntegrityError, OperationalError)) as failure:
        with db.begin_nested():
            db.execute(statement)
    assert failure.value.orig.args[0] == errno


def assert_read_only(session, row, **changes):
    original = {field: getattr(row, field) for field in changes}
    for field, value in changes.items():
        setattr(row, field, value)
        with pytest.raises(ValueError, match="不可覆盖或删除"):
            session.flush()
        session.rollback()
    session.delete(row)
    with pytest.raises(ValueError, match="不可覆盖或删除"):
        session.flush()
    session.rollback()
    session.refresh(row)
    assert {field: getattr(row, field) for field in changes} == original


def version(number, task=1):
    return dict(
        task_id=task,
        version=number,
        revision=number,
        statement="按通道保留历史帧",
        project_ref=f"frame-{number}",
        judge_ref=f"checks-{number}",
        editable_paths=list(FILES),
        environment={"standard": "C++17"},
        resource_limits={"seconds": 5},
        requirements=["B1", "B2", "B5"],
        feedback_policy={"hidden": "category"},
        published_at=NOW,
        reviewed_by=2,
        trial_report_ref=f"trial-{number}",
    )


def snapshot(number, kind="submission", user=1):
    return dict(
        id=number,
        assignment_id=user,
        task_version_id=user,
        user_id=user,
        kind=kind,
        idempotency_key=str(UUID(int=number)),
        content_hash="a" * 64,
        files=FILES,
        accepted_at=NOW,
        local_date=LOCAL_DAY,
    )


@pytest.fixture
def training(practice_env):
    engine, app, _ = practice_env
    with engine.begin() as db:
        for uid in (1, 2):
            db.execute(
                insert(User).values(
                    id=uid,
                    username=f"coding_{uid}",
                    password_hash="synthetic",
                    is_admin=uid == 2,
                )
            )
        db.execute(
            insert(CodingProject).values(
                id=1,
                track_id=1,
                code="frame",
                name="帧缓存",
                scenario="设备采集",
            )
        )
        for tid, code, mode in ((1, "HT-B001", "bugfix"), (2, "HT-F001", "feature")):
            db.execute(
                insert(CodingTask).values(
                    id=tid,
                    project_id=1,
                    code=code,
                    title="多路缓存",
                    mode=mode,
                    difficulty=2,
                    sort_order=tid,
                    topics=["队列"],
                    prerequisites=[],
                )
            )
        for uid in (1, 2):
            db.execute(insert(CodingTaskVersion).values(id=uid, **version(uid)))
            db.execute(
                insert(CodingAssignment).values(
                    id=uid,
                    user_id=uid,
                    task_id=1,
                    task_version_id=uid,
                    round_no=1,
                    status="active",
                    source="assigned",
                    reason="按顺序练习",
                    started_at=NOW,
                )
            )
        # 一个试跑、两次内容相同但请求不同的正式提交。另一账号可复用同一个键。
        db.execute(
            insert(CodingSnapshot),
            [
                snapshot(10, "run"),
                snapshot(11),
                snapshot(12),
                {**snapshot(21, user=2), "idempotency_key": snapshot(11)["idempotency_key"]},
            ],
        )
        for number, owner, sequence in ((11, 1, 1), (12, 1, 2), (21, 2, 1)):
            db.execute(
                insert(CodingSubmission).values(
                    id=number,
                    assignment_id=owner,
                    snapshot_id=number,
                    sequence_no=sequence,
                )
            )
    return engine, app


def test_versions_active_round_and_draft_revisions(training):
    engine, _ = training
    with engine.begin() as db:
        publish = insert(CodingTaskVersion)
        reject(db, publish.values({**version(3), "version": 1}), DUPLICATE)
        reject(db, publish.values({**version(3), "revision": 2}), DUPLICATE)
        for invalid in (
            {"disabled_at": NOW},
            {"trial_report_ref": " "},
            {"requirements": {}},
            {"requirements": []},
            {"environment": {}},
            {"resource_limits": {}},
            {"stopped_at": NOW - timedelta(seconds=1)},
            {"disabled_at": NOW - timedelta(seconds=1), "disabled_reason": "撤销授权"},
        ):
            reject(db, publish.values({**version(3), **invalid}), CHECK)
        assignment = insert(CodingAssignment).values(
            user_id=1,
            task_id=1,
            task_version_id=2,
            round_no=2,
            status="active",
            source="repeat",
            reason="主动重练",
            started_at=NOW,
        )
        reject(db, assignment.values(task_id=2), BAD_PARENT)
        reject(db, assignment, DUPLICATE)
        reject(db, assignment.values(status="completed"), CHECK)
        db.execute(
            update(CodingAssignment)
            .where(CodingAssignment.id == 1)
            .values(
                status="completed",
                completed_at=NOW,
            )
        )
        reject(db, assignment.values(round_no=1), DUPLICATE)
        db.execute(assignment)
        original = select(CodingAssignment.task_version_id).where(CodingAssignment.user_id == 1)
        assert db.scalars(original.order_by(CodingAssignment.round_no)).all() == [1, 2]

        draft = insert(CodingDraft).values(assignment_id=1, saved_at=NOW, files=FILES)
        reject(db, draft.values(revision=1, evidence=[]), CHECK)
        db.execute(draft.values(revision=1, evidence=EVIDENCE))
        assert db.scalar(select(CodingDraft.evidence)) == EVIDENCE
        reject(db, draft.values(revision=1), DUPLICATE)
        reject(db, draft.values(revision=2, source_snapshot_id=21), BAD_PARENT)
        reject(db, draft.values(revision=2, source_snapshot_id=10), BAD_PARENT)
        db.execute(draft.values(revision=2, source_snapshot_id=11))
        history = select(CodingDraft.revision, CodingDraft.source_snapshot_id)
        assert db.execute(history.order_by(CodingDraft.revision)).all() == [(1, None), (2, 11)]
    with Session(engine) as session:
        published = session.get(CodingTaskVersion, 1)
        assert_read_only(session, published, statement="就地修改已发布内容")
        assert_read_only(session, session.get(CodingDraft, (1, 1)), evidence={"B1": "改写"})
        published.stopped_at = NOW
        session.flush()
        session.refresh(published)
        assert published.stopped_at == NOW
        assert published.statement == version(1)["statement"]


def test_snapshot_identity_sequences_and_immutable_orm(training):
    engine, _ = training
    with engine.begin() as db:
        request = insert(CodingSnapshot).values(snapshot(13)).values(evidence=EVIDENCE)
        reject(db, request.values(user_id=2), BAD_PARENT)
        reject(db, request.values(task_version_id=2), BAD_PARENT)
        for invalid in (
            {"kind": "RUN"},
            {"draft_revision": 0},
            {"idempotency_key": " "},
            {"files": []},
            {"files": {}},
            {"evidence": []},
            {"content_hash": "z" * 64},
        ):
            reject(db, request.values(**invalid), CHECK)
        for number, digest in ((10, "a"), (11, "a"), (11, "b")):
            reject(
                db,
                request.values(
                    idempotency_key=snapshot(number)["idempotency_key"],
                    content_hash=digest * 64,
                ),
                DUPLICATE,
            )
        db.execute(request)
        db.execute(request.values(id=14, kind="run", idempotency_key="test-Key"))
        db.execute(request.values(id=15, kind="run", idempotency_key="test-key"))
        submit = insert(CodingSubmission).values(assignment_id=1, sequence_no=3)
        reject(db, submit.values(snapshot_id=10), BAD_PARENT)
        reject(db, submit.values(snapshot_id=11), DUPLICATE)
        reject(db, submit.values(snapshot_id=13, sequence_no=2), DUPLICATE)
        reject(db, submit.values(snapshot_id=13, assignment_id=2), BAD_PARENT)
        reject(db, submit.values(snapshot_id=13, sequence_no=0), CHECK)
        rows = select(CodingSubmission.snapshot_id).order_by(CodingSubmission.id)
        assert db.scalars(rows).all() == [11, 12, 21]
    with Session(engine) as session:
        saved = session.get(CodingSnapshot, 13)
        assert saved.evidence == EVIDENCE
        assert saved.files == FILES
        assert_read_only(session, saved, evidence={"B1": "改写"}, files={"src/a.cpp": "changed"})
        assert_read_only(session, session.get(CodingSubmission, 11), sequence_no=8)


def test_lease_retry_and_one_effective_result(training):
    engine, _ = training
    later = NOW + timedelta(days=1)
    with engine.begin() as db:
        job = insert(CodingJudgeJob).values(
            kind="submission",
            submission_id=11,
            snapshot_id=11,
            batch_no=1,
            status="queued",
            queued_at=NOW,
        )
        reject(db, job.values(submission_id=None), CHECK)
        reject(db, job.values(submission_id=12), BAD_PARENT)
        reject(db, job.values(snapshot_id=10), BAD_PARENT)
        reject(db, job.values(status="running"), CHECK)
        db.execute(job.values(id=1))
        reject(db, job.values(batch_no=2), DUPLICATE)
        first = update(CodingJudgeJob).where(CodingJudgeJob.id == 1)
        running = first.values(status="running", started_at=NOW, lease_token="worker-1")
        reject(db, running.values(lease_expires_at=NOW), CHECK)
        db.execute(running.values(lease_expires_at=NOW + timedelta(seconds=30)))
        reject(
            db,
            job.values(
                snapshot_id=12,
                submission_id=12,
                status="running",
                started_at=NOW,
                lease_token="worker-1",
                lease_expires_at=later,
            ),
            DUPLICATE,
        )
        expired = first.values(
            status="interrupted",
            lease_token=None,
            lease_expires_at=None,
            finished_at=later,
        )
        reject(db, expired, CHECK)
        db.execute(expired.values(failure_reason="lease_timeout"))
        reject(db, job, DUPLICATE)
        retry = job.values(
            status="finished",
            queued_at=later,
            started_at=later,
            finished_at=later,
            batch_no=2,
            verdict="passed",
            is_effective=True,
        )
        db.execute(retry.values(id=2))
        reject(db, retry.values(batch_no=3), DUPLICATE)
        run = retry.values(snapshot_id=10, submission_id=None, kind="run", batch_no=1)
        reject(db, run, CHECK)
        db.execute(run.values(is_effective=False))
        jobs = (
            select(
                CodingJudgeJob.batch_no,
                CodingJudgeJob.status,
                CodingJudgeJob.is_effective,
            )
            .where(CodingJudgeJob.snapshot_id == 11)
            .order_by(CodingJudgeJob.batch_no)
        )
        assert db.execute(jobs).all() == [(1, "interrupted", False), (2, "finished", True)]
        accepted = select(CodingSnapshot.accepted_at, CodingSnapshot.local_date)
        assert db.execute(accepted.where(CodingSnapshot.id == 11)).one() == (NOW, LOCAL_DAY)


def test_results_events_and_corrections_survive_refused_downgrade(training):
    engine, app = training
    with engine.begin() as db:
        db.execute(
            insert(CodingDraft).values(
                assignment_id=1,
                revision=1,
                saved_at=NOW,
                files=FILES,
            )
        )
        finished = insert(CodingJudgeJob).values(
            status="finished",
            kind="submission",
            snapshot_id=11,
            submission_id=11,
            queued_at=NOW,
            started_at=NOW,
            finished_at=NOW,
            batch_no=1,
            verdict="failed",
        )
        db.execute(finished.values(id=1))
        db.execute(finished.values(id=2, batch_no=2, verdict="passed", is_effective=True))
        db.execute(finished.values(id=3, snapshot_id=12, submission_id=12))
        db.execute(finished.values(id=4, kind="run", snapshot_id=10, submission_id=None))
        result = insert(CodingTestResult).values(
            requirement_code="B2",
            check_code="capacity",
            stage="run",
            resource_usage={"ms": 3},
        )
        db.execute(result.values(job_id=1, outcome="failed", diagnostic="历史容量不足"))
        reject(db, result.values(job_id=1, outcome="passed"), DUPLICATE)
        skipped = result.values(check_code="delivery", job_id=1, outcome="not_run")
        reject(db, skipped, CHECK)
        db.execute(skipped.values(not_run_reason="前置检查失败"))
        db.execute(result.values(job_id=2, outcome="passed"))
        # 同一重放可用于两个要求，不能因检查名相同覆盖其中一个。
        db.execute(result.values(job_id=2, requirement_code="B3", outcome="passed"))

        correction = insert(CodingCorrection).values(
            submission_id=11,
            snapshot_id=11,
            old_job_id=1,
            corrected_by=2,
            corrected_at=NOW,
            reason="修正评测环境",
            evidence_ref="report-2",
            analysis_suspended=False,
        )
        reject(db, correction, CHECK)
        reject(db, correction.values(new_job_id=1), CHECK)
        reject(db, correction.values(new_job_id=3), BAD_PARENT)
        db.execute(correction.values(new_job_id=2))
        db.execute(
            correction.values(
                submission_id=12,
                snapshot_id=12,
                old_job_id=3,
                analysis_suspended=True,
            )
        )
        event = insert(CodingLearningEvent).values(
            assignment_id=1,
            user_id=1,
            task_version_id=1,
            source="assigned",
            occurred_at=NOW,
            local_date=LOCAL_DAY,
        )
        reject(db, event.values(kind="assigned", user_id=2), BAD_PARENT)
        reject(db, event.values(kind="run_requested", snapshot_id=11), BAD_PARENT)
        reject(db, event.values(kind="settled", snapshot_id=10, job_id=4), CHECK)
        reject(db, event.values(kind="completed"), CHECK)
        formal = event.values(snapshot_id=11, submission_id=11)
        reject(db, formal.values(kind="settled", job_id=3), BAD_PARENT)
        for entry in (
            event.values(kind="assigned"),
            event.values(kind="run_requested", snapshot_id=10),
            event.values(kind="run_finished", snapshot_id=10, job_id=4),
            formal.values(kind="submission_accepted"),
            formal.values(kind="settled", job_id=2),
            formal.values(kind="completed", job_id=2),
        ):
            db.execute(entry)
            reject(db, entry, DUPLICATE)
        db.execute(formal.values(kind="corrected", job_id=2))
        db.execute(event.values(kind="help"))
        db.execute(event.values(kind="help"))
        results = select(CodingTestResult.outcome).order_by(CodingTestResult.id)
        assert db.scalars(results).all() == ["failed", "not_run", "passed", "passed"]
        for name in ("attempts", "check_ins", "review_plans"):
            table = Base.metadata.tables[name]
            assert db.execute(table.select()).first() is None

    columns = inspect(engine).get_columns("coding_learning_events")
    assert not any(isinstance(c["type"], (JSON, LargeBinary, Text)) for c in columns)
    assert not {"files", "code", "source_code", "content", "payload"} & {c["name"] for c in columns}
    assert_guarded(engine, CODING_TABLES)
    with TestClient(app) as client:
        assert client.get("/api/ready").status_code == 200
