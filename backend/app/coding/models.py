"""项目实战训练的版本、受理、执行和学习事实。时间列保存无时区 UTC。"""

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    inspect,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models import Track, User

# 任务编号、幂等键、枚举均逐字符比较，避免大小写或尾空格被默认排序规则折叠。
_TABLE = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_0900_bin"}


class CodingProject(Base):
    __tablename__ = "coding_projects"
    __table_args__ = (UniqueConstraint("code", name="uq_coding_project_code"), _TABLE)

    id: Mapped[int] = mapped_column(primary_key=True)
    track_id: Mapped[int] = mapped_column(ForeignKey(Track.id))
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    scenario: Mapped[str] = mapped_column(Text)


class CodingTask(Base):
    __tablename__ = "coding_tasks"
    __table_args__ = (
        UniqueConstraint("code", name="uq_coding_task_code"),
        CheckConstraint("mode IN ('implementation', 'feature', 'bugfix')", name="ck_coding_mode"),
        CheckConstraint("difficulty > 0 AND sort_order >= 0", name="ck_coding_task_order"),
        CheckConstraint(
            "JSON_TYPE(topics) = 'ARRAY' AND JSON_TYPE(prerequisites) = 'ARRAY'",
            name="ck_coding_task_lists",
        ),
        Index("ix_coding_project_order", "project_id", "sort_order", "code"),
        _TABLE,
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("coding_projects.id"))
    code: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(128))
    mode: Mapped[str] = mapped_column(String(20))
    difficulty: Mapped[int]
    sort_order: Mapped[int]
    topics: Mapped[list] = mapped_column(JSON)
    prerequisites: Mapped[list] = mapped_column(JSON)


class CodingTaskVersion(Base):
    __tablename__ = "coding_task_versions"
    __table_args__ = (
        UniqueConstraint("task_id", "version", name="uq_coding_task_version"),
        UniqueConstraint("task_id", "revision", name="uq_coding_task_revision"),
        UniqueConstraint("task_id", "id", name="uq_coding_version_scope"),
        CheckConstraint("version > 0 AND revision > 0", name="ck_coding_version_number"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(project_ref)) > 0 AND CHAR_LENGTH(TRIM(judge_ref)) > 0 "
            "AND CHAR_LENGTH(TRIM(trial_report_ref)) > 0",
            name="ck_coding_version_refs",
        ),
        CheckConstraint(
            "JSON_TYPE(editable_paths) = 'ARRAY' AND JSON_TYPE(requirements) = 'ARRAY' "
            "AND JSON_TYPE(environment) = 'OBJECT' AND JSON_TYPE(resource_limits) = 'OBJECT' "
            "AND JSON_TYPE(feedback_policy) = 'OBJECT' "
            "AND JSON_LENGTH(editable_paths) > 0 AND JSON_LENGTH(requirements) > 0 "
            "AND JSON_LENGTH(environment) > 0 AND JSON_LENGTH(resource_limits) > 0",
            name="ck_coding_version_manifest",
        ),
        CheckConstraint(
            "(disabled_at IS NULL AND disabled_reason IS NULL) OR "
            "(disabled_at IS NOT NULL AND disabled_reason IS NOT NULL "
            "AND CHAR_LENGTH(TRIM(disabled_reason)) > 0)",
            name="ck_coding_disable_reason",
        ),
        CheckConstraint(
            "(stopped_at IS NULL OR stopped_at >= published_at) "
            "AND (disabled_at IS NULL OR disabled_at >= published_at)",
            name="ck_coding_version_dates",
        ),
        _TABLE,
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("coding_tasks.id"))
    version: Mapped[int]
    revision: Mapped[int]
    statement: Mapped[str] = mapped_column(Text)
    project_ref: Mapped[str] = mapped_column(String(255))
    judge_ref: Mapped[str] = mapped_column(String(255))
    editable_paths: Mapped[list] = mapped_column(JSON)
    environment: Mapped[dict] = mapped_column(JSON)
    resource_limits: Mapped[dict] = mapped_column(JSON)
    requirements: Mapped[list] = mapped_column(JSON)
    feedback_policy: Mapped[dict] = mapped_column(JSON)
    reviewed_by: Mapped[int] = mapped_column(ForeignKey(User.id))
    trial_report_ref: Mapped[str] = mapped_column(String(255))
    published_at: Mapped[datetime] = mapped_column(DateTime)
    # 停发不影响已领版本。强制停用须另留原因，历史记录继续引用原版本。
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime)
    disabled_reason: Mapped[str | None] = mapped_column(String(512))


class CodingAssignment(Base):
    __tablename__ = "coding_assignments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["task_id", "task_version_id"],
            ["coding_task_versions.task_id", "coding_task_versions.id"],
            name="fk_coding_assignment_version",
        ),
        UniqueConstraint("user_id", "task_id", "round_no", name="uq_coding_round"),
        UniqueConstraint("user_id", "task_id", "active_slot", name="uq_coding_active_round"),
        UniqueConstraint("id", "user_id", "task_version_id", name="uq_coding_assignment_scope"),
        CheckConstraint("round_no > 0", name="ck_coding_round_no"),
        CheckConstraint(
            "source IN ('assigned', 'self', 'repeat', 'review') AND CHAR_LENGTH(TRIM(reason)) > 0",
            name="ck_coding_assignment_source",
        ),
        CheckConstraint(
            "(status IN ('active','stopped') AND completed_at IS NULL) OR "
            "(status = 'completed' AND completed_at IS NOT NULL AND completed_at >= started_at)",
            name="ck_coding_round_status",
        ),
        _TABLE,
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey(User.id))
    task_id: Mapped[int]
    task_version_id: Mapped[int]
    round_no: Mapped[int]
    source: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    # MySQL 唯一索引允许多行 NULL，只有进行中的轮次占用同一位置。
    active_slot: Mapped[int | None] = mapped_column(
        Integer, Computed("CASE WHEN status = 'active' THEN 1 END", persisted=True)
    )


class CodingSnapshot(Base):
    """同一账号的试跑和正式提交共用幂等空间。试跑按快照编号查询。"""

    __tablename__ = "coding_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assignment_id", "user_id", "task_version_id"],
            [
                "coding_assignments.id",
                "coding_assignments.user_id",
                "coding_assignments.task_version_id",
            ],
            name="fk_coding_snapshot_assignment",
        ),
        UniqueConstraint("user_id", "idempotency_key", name="uq_coding_request"),
        UniqueConstraint("id", "kind", name="uq_coding_snapshot_kind"),
        UniqueConstraint("assignment_id", "id", "kind", name="uq_coding_snapshot_scope"),
        CheckConstraint("kind IN ('run','submission')", name="ck_coding_snapshot_kind"),
        CheckConstraint(
            "evidence IS NULL OR JSON_TYPE(evidence) = 'OBJECT'", name="ck_coding_snapshot_evidence"
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(idempotency_key)) > 0 AND CHAR_LENGTH(content_hash) = 64 "
            "AND UNHEX(content_hash) IS NOT NULL "
            "AND JSON_TYPE(files) = 'OBJECT' AND JSON_LENGTH(files) > 0 "
            "AND (draft_revision IS NULL OR draft_revision > 0)",
            name="ck_coding_snapshot_input",
        ),
        Index("ix_coding_user_date", "user_id", "local_date", "id"),
        _TABLE,
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int]
    user_id: Mapped[int]
    task_version_id: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    content_hash: Mapped[str] = mapped_column(String(64))
    files: Mapped[dict] = mapped_column(JSON)
    # B1 复现和 B5 说明随文件一起受理。受理服务对完整内容计算摘要。
    evidence: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    # 受理时由服务比对当前轮最新修订及内容，避免恢复来源与草稿产生循环外键。
    draft_revision: Mapped[int | None]
    accepted_at: Mapped[datetime] = mapped_column(DateTime)
    local_date: Mapped[date] = mapped_column(Date)


class CodingSubmission(Base):
    __tablename__ = "coding_submissions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assignment_id", "snapshot_id", "kind"],
            ["coding_snapshots.assignment_id", "coding_snapshots.id", "coding_snapshots.kind"],
            name="fk_coding_submission_snapshot",
        ),
        UniqueConstraint("assignment_id", "sequence_no", name="uq_coding_sequence"),
        UniqueConstraint("snapshot_id", name="uq_coding_one_submission"),
        UniqueConstraint("snapshot_id", "id", name="uq_coding_submission_scope"),
        UniqueConstraint("assignment_id", "snapshot_id", name="uq_coding_submission_restore"),
        CheckConstraint("kind = 'submission' AND sequence_no > 0", name="ck_coding_submission"),
        _TABLE,
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int]
    snapshot_id: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16), default="submission", server_default="submission")
    sequence_no: Mapped[int]


class CodingDraft(Base):
    """只追加修订，轮内最大修订号就是当前草稿。恢复不会修改原提交。"""

    __tablename__ = "coding_drafts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assignment_id", "source_snapshot_id"],
            ["coding_submissions.assignment_id", "coding_submissions.snapshot_id"],
            name="fk_coding_restore_submission",
        ),
        CheckConstraint("revision > 0 AND JSON_TYPE(files) = 'OBJECT'", name="ck_coding_draft"),
        CheckConstraint(
            "evidence IS NULL OR JSON_TYPE(evidence) = 'OBJECT'", name="ck_coding_draft_evidence"
        ),
        _TABLE,
    )

    assignment_id: Mapped[int] = mapped_column(
        ForeignKey("coding_assignments.id"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(primary_key=True)
    files: Mapped[dict] = mapped_column(JSON)
    evidence: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    saved_at: Mapped[datetime] = mapped_column(DateTime)
    source_snapshot_id: Mapped[int | None]


class CodingJudgeJob(Base):
    """同一快照可多次执行，失联批次保留，重新领取使用新的批次号。"""

    __tablename__ = "coding_judge_jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["snapshot_id", "kind"],
            ["coding_snapshots.id", "coding_snapshots.kind"],
            name="fk_coding_job_snapshot",
        ),
        ForeignKeyConstraint(
            ["snapshot_id", "submission_id"],
            ["coding_submissions.snapshot_id", "coding_submissions.id"],
            name="fk_coding_job_submission",
        ),
        UniqueConstraint("snapshot_id", "batch_no", name="uq_coding_job_batch"),
        UniqueConstraint("snapshot_id", "id", name="uq_coding_job_scope"),
        UniqueConstraint("snapshot_id", "current_slot", name="uq_coding_current_job"),
        UniqueConstraint("snapshot_id", "effective_slot", name="uq_coding_effective_job"),
        UniqueConstraint("lease_token", name="uq_coding_lease_token"),
        CheckConstraint(
            "batch_no > 0 AND ((kind = 'run' AND submission_id IS NULL) OR "
            "(kind = 'submission' AND submission_id IS NOT NULL))",
            name="ck_coding_job_kind",
        ),
        CheckConstraint(
            "(lease_token IS NULL AND lease_expires_at IS NULL) OR "
            "(lease_token IS NOT NULL AND CHAR_LENGTH(TRIM(lease_token)) > 0 AND "
            "lease_expires_at IS NOT NULL AND started_at IS NOT NULL "
            "AND lease_expires_at > started_at)",
            name="ck_coding_lease",
        ),
        CheckConstraint(
            "(started_at IS NULL OR started_at >= queued_at) AND "
            "(finished_at IS NULL OR finished_at >= COALESCE(started_at,queued_at))",
            name="ck_coding_job_times",
        ),
        CheckConstraint(
            "(status = 'queued' AND started_at IS NULL AND finished_at IS NULL "
            "AND verdict IS NULL AND failure_reason IS NULL) OR "
            "(status = 'running' AND started_at IS NOT NULL AND lease_token IS NOT NULL "
            "AND finished_at IS NULL AND verdict IS NULL AND failure_reason IS NULL) OR "
            "(status = 'finished' AND started_at IS NOT NULL AND finished_at IS NOT NULL "
            "AND verdict IS NOT NULL AND verdict IN "
            "('passed','failed','compile_error','runtime_error','resource_limit')) OR "
            "(status = 'interrupted' AND finished_at IS NOT NULL AND verdict IS NULL "
            "AND failure_reason IS NOT NULL AND CHAR_LENGTH(TRIM(failure_reason)) > 0)",
            name="ck_coding_job_status",
        ),
        CheckConstraint(
            "is_effective = 0 OR (is_effective = 1 AND kind='submission' AND status='finished')",
            name="ck_coding_effective",
        ),
        Index("ix_coding_queue", "status", "queued_at", "id"),
        Index("ix_coding_lease_expiry", "status", "lease_expires_at"),
        _TABLE,
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    submission_id: Mapped[int | None]
    batch_no: Mapped[int]
    status: Mapped[str] = mapped_column(String(16))
    queued_at: Mapped[datetime] = mapped_column(DateTime)
    lease_token: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    verdict: Mapped[str | None] = mapped_column(String(24))
    failure_reason: Mapped[str | None] = mapped_column(String(512))
    is_effective: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    current_slot: Mapped[int | None] = mapped_column(
        Integer, Computed("CASE WHEN status IN ('queued','running') THEN 1 END", persisted=True)
    )
    effective_slot: Mapped[int | None] = mapped_column(
        Integer, Computed("CASE WHEN is_effective = 1 THEN 1 END", persisted=True)
    )


class CodingTestResult(Base):
    __tablename__ = "coding_test_results"
    __table_args__ = (
        UniqueConstraint(
            "job_id", "requirement_code", "check_code", "stage", name="uq_coding_result"
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(requirement_code)) > 0 AND CHAR_LENGTH(TRIM(check_code)) > 0 "
            "AND CHAR_LENGTH(TRIM(stage)) > 0 AND JSON_TYPE(resource_usage) = 'OBJECT'",
            name="ck_coding_result_check",
        ),
        CheckConstraint(
            "(outcome IN ('passed','failed','error') AND not_run_reason IS NULL) OR "
            "(outcome = 'not_run' AND not_run_reason IS NOT NULL "
            "AND CHAR_LENGTH(TRIM(not_run_reason)) > 0)",
            name="ck_coding_outcome",
        ),
        _TABLE,
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("coding_judge_jobs.id"))
    requirement_code: Mapped[str] = mapped_column(String(32))
    check_code: Mapped[str] = mapped_column(String(64))
    stage: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(16))
    resource_usage: Mapped[dict] = mapped_column(JSON)
    diagnostic: Mapped[str | None] = mapped_column(Text)
    not_run_reason: Mapped[str | None] = mapped_column(String(512))


class CodingLearningEvent(Base):
    """只记录学习事件与必要引用。轮次、项目和任务由分派追溯，事件不复制代码。"""

    __tablename__ = "coding_learning_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assignment_id", "user_id", "task_version_id"],
            [
                "coding_assignments.id",
                "coding_assignments.user_id",
                "coding_assignments.task_version_id",
            ],
            name="fk_coding_event_assignment",
        ),
        ForeignKeyConstraint(
            ["assignment_id", "snapshot_id", "snapshot_kind"],
            ["coding_snapshots.assignment_id", "coding_snapshots.id", "coding_snapshots.kind"],
            name="fk_coding_event_snapshot",
        ),
        ForeignKeyConstraint(
            ["snapshot_id", "submission_id"],
            ["coding_submissions.snapshot_id", "coding_submissions.id"],
            name="fk_coding_event_submission",
        ),
        ForeignKeyConstraint(
            ["snapshot_id", "job_id"],
            ["coding_judge_jobs.snapshot_id", "coding_judge_jobs.id"],
            name="fk_coding_event_job",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(source)) > 0 AND "
            "(snapshot_id IS NOT NULL OR (submission_id IS NULL AND job_id IS NULL))",
            name="ck_coding_event_scope",
        ),
        CheckConstraint(
            "(kind = 'assigned' AND snapshot_id IS NULL) OR "
            "(kind = 'run_requested' AND snapshot_id IS NOT NULL AND submission_id IS NULL) OR "
            "(kind = 'run_finished' AND job_id IS NOT NULL AND submission_id IS NULL) OR "
            "(kind = 'submission_accepted' AND submission_id IS NOT NULL) OR "
            "(kind IN ('settled','completed','corrected') AND submission_id IS NOT NULL "
            "AND job_id IS NOT NULL) OR kind IN ('help','reviewed')",
            name="ck_coding_event_kind",
        ),
        UniqueConstraint("kind", "event_slot", name="uq_coding_event"),
        Index("ix_coding_event_history", "user_id", "local_date", "id"),
        _TABLE,
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int]
    user_id: Mapped[int]
    task_version_id: Mapped[int]
    kind: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(32))
    occurred_at: Mapped[datetime] = mapped_column(DateTime)
    local_date: Mapped[date] = mapped_column(Date)
    snapshot_id: Mapped[int | None]
    submission_id: Mapped[int | None]
    job_id: Mapped[int | None]
    snapshot_kind: Mapped[str | None] = mapped_column(
        String(16),
        Computed(
            "CASE WHEN snapshot_id IS NULL THEN NULL WHEN submission_id IS NULL "
            "THEN 'run' ELSE 'submission' END",
            persisted=True,
        ),
    )
    # 每次受理、结算和完成各只写一条。帮助和复盘可重复发生。
    event_slot: Mapped[int | None] = mapped_column(
        Integer,
        Computed(
            "CASE WHEN kind IN ('assigned','completed') THEN assignment_id "
            "WHEN kind IN ('run_requested','submission_accepted') THEN snapshot_id "
            "WHEN kind IN ('run_finished','settled') THEN job_id END",
            persisted=True,
        ),
    )


class CodingCorrection(Base):
    __tablename__ = "coding_corrections"
    __table_args__ = (
        ForeignKeyConstraint(
            ["snapshot_id", "submission_id"],
            ["coding_submissions.snapshot_id", "coding_submissions.id"],
            name="fk_coding_correction_submission",
        ),
        ForeignKeyConstraint(
            ["snapshot_id", "old_job_id"],
            ["coding_judge_jobs.snapshot_id", "coding_judge_jobs.id"],
            name="fk_coding_correction_old",
        ),
        ForeignKeyConstraint(
            ["snapshot_id", "new_job_id"],
            ["coding_judge_jobs.snapshot_id", "coding_judge_jobs.id"],
            name="fk_coding_correction_new",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(reason)) > 0 AND CHAR_LENGTH(TRIM(evidence_ref)) > 0 "
            "AND analysis_suspended IN (0,1) AND ((new_job_id IS NULL AND analysis_suspended = 1) "
            "OR (new_job_id IS NOT NULL AND new_job_id <> old_job_id))",
            name="ck_coding_correction",
        ),
        _TABLE,
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int]
    snapshot_id: Mapped[int]
    old_job_id: Mapped[int]
    new_job_id: Mapped[int | None]
    corrected_by: Mapped[int] = mapped_column(ForeignKey(User.id))
    corrected_at: Mapped[datetime] = mapped_column(DateTime)
    reason: Mapped[str] = mapped_column(Text)
    evidence_ref: Mapped[str] = mapped_column(String(255))
    analysis_suspended: Mapped[bool] = mapped_column(Boolean)


# 仅保护 ORM 对象写入。原始 SQL 和批量 DML 不经过 mapper 事件，须由写入服务控制。
@event.listens_for(CodingSnapshot, "before_update")
@event.listens_for(CodingSnapshot, "before_delete")
@event.listens_for(CodingDraft, "before_update")
@event.listens_for(CodingDraft, "before_delete")
@event.listens_for(CodingSubmission, "before_update")
@event.listens_for(CodingSubmission, "before_delete")
@event.listens_for(CodingTaskVersion, "before_delete")
def _reject_history_change(mapper, connection, target):
    raise ValueError("已发布版本、草稿修订、受理快照和正式提交不可覆盖或删除")


@event.listens_for(CodingTaskVersion, "before_update")
def _protect_published_content(mapper, connection, target):
    lifecycle = {"stopped_at", "disabled_at", "disabled_reason"}
    if any(
        attr.key not in lifecycle and attr.history.has_changes() for attr in inspect(target).attrs
    ):
        _reject_history_change(mapper, connection, target)
