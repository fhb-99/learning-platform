"""项目实战训练的任务版本、领取、快照、执行、结果与纠错。"""

import sqlalchemy as sa
from alembic import op

revision = "0005_coding_training"
down_revision = "0004_question_publishing"
branch_labels = None
depends_on = None

# 独立保留发布时的结构，避免后续应用模型改动影响历史迁移。
TABLES = (
    "coding_projects",
    "coding_tasks",
    "coding_task_versions",
    "coding_assignments",
    "coding_snapshots",
    "coding_submissions",
    "coding_drafts",
    "coding_judge_jobs",
    "coding_corrections",
    "coding_learning_events",
    "coding_test_results",
)


def upgrade():
    op.create_table(
        "coding_projects",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("scenario", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["track_id"],
            ["tracks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_coding_project_code"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "coding_tasks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=128), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("difficulty", sa.Integer(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("topics", sa.JSON(), nullable=False),
        sa.Column("prerequisites", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "JSON_TYPE(topics) = 'ARRAY' AND JSON_TYPE(prerequisites) = 'ARRAY'",
            name="ck_coding_task_lists",
        ),
        sa.CheckConstraint(
            "mode IN ('implementation', 'feature', 'bugfix')", name="ck_coding_mode"
        ),
        sa.CheckConstraint("difficulty > 0 AND sort_order >= 0", name="ck_coding_task_order"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["coding_projects.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_coding_task_code"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_coding_project_order",
        "coding_tasks",
        ["project_id", "sort_order", "code"],
        unique=False,
    )
    op.create_table(
        "coding_task_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("project_ref", sa.String(length=255), nullable=False),
        sa.Column("judge_ref", sa.String(length=255), nullable=False),
        sa.Column("editable_paths", sa.JSON(), nullable=False),
        sa.Column("environment", sa.JSON(), nullable=False),
        sa.Column("resource_limits", sa.JSON(), nullable=False),
        sa.Column("requirements", sa.JSON(), nullable=False),
        sa.Column("feedback_policy", sa.JSON(), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), nullable=False),
        sa.Column("trial_report_ref", sa.String(length=255), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.Column("stopped_at", sa.DateTime(), nullable=True),
        sa.Column("disabled_at", sa.DateTime(), nullable=True),
        sa.Column("disabled_reason", sa.String(length=512), nullable=True),
        sa.CheckConstraint(
            "JSON_TYPE(editable_paths) = 'ARRAY' AND JSON_TYPE(requirements) = 'ARRAY' "
            "AND JSON_TYPE(environment) = 'OBJECT' AND JSON_TYPE(resource_limits) = 'OBJECT' "
            "AND JSON_TYPE(feedback_policy) = 'OBJECT' AND JSON_LENGTH(editable_paths) > 0 "
            "AND JSON_LENGTH(requirements) > 0 AND JSON_LENGTH(environment) > 0 "
            "AND JSON_LENGTH(resource_limits) > 0",
            name="ck_coding_version_manifest",
        ),
        sa.CheckConstraint(
            "(disabled_at IS NULL AND disabled_reason IS NULL) OR (disabled_at IS NOT NULL "
            "AND disabled_reason IS NOT NULL AND CHAR_LENGTH(TRIM(disabled_reason)) > 0)",
            name="ck_coding_disable_reason",
        ),
        sa.CheckConstraint(
            "(stopped_at IS NULL OR stopped_at >= published_at) "
            "AND (disabled_at IS NULL OR disabled_at >= published_at)",
            name="ck_coding_version_dates",
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(project_ref)) > 0 AND CHAR_LENGTH(TRIM(judge_ref)) > 0 "
            "AND CHAR_LENGTH(TRIM(trial_report_ref)) > 0",
            name="ck_coding_version_refs",
        ),
        sa.CheckConstraint("version > 0 AND revision > 0", name="ck_coding_version_number"),
        sa.ForeignKeyConstraint(
            ["reviewed_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["coding_tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "id", name="uq_coding_version_scope"),
        sa.UniqueConstraint("task_id", "revision", name="uq_coding_task_revision"),
        sa.UniqueConstraint("task_id", "version", name="uq_coding_task_version"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "coding_assignments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("task_version_id", sa.Integer(), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=512), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column(
            "active_slot",
            sa.Integer(),
            sa.Computed("CASE WHEN status = 'active' THEN 1 END", persisted=True),
            nullable=True,
        ),
        sa.CheckConstraint(
            "(status IN ('active','stopped') AND completed_at IS NULL) OR (status = 'completed' "
            "AND completed_at IS NOT NULL AND completed_at >= started_at)",
            name="ck_coding_round_status",
        ),
        sa.CheckConstraint(
            "source IN ('assigned', 'self', 'repeat', 'review') AND CHAR_LENGTH(TRIM(reason)) > 0",
            name="ck_coding_assignment_source",
        ),
        sa.CheckConstraint("round_no > 0", name="ck_coding_round_no"),
        sa.ForeignKeyConstraint(
            ["task_id", "task_version_id"],
            ["coding_task_versions.task_id", "coding_task_versions.id"],
            name="fk_coding_assignment_version",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "user_id", "task_version_id", name="uq_coding_assignment_scope"),
        sa.UniqueConstraint("user_id", "task_id", "active_slot", name="uq_coding_active_round"),
        sa.UniqueConstraint("user_id", "task_id", "round_no", name="uq_coding_round"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "coding_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("assignment_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("task_version_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("draft_revision", sa.Integer(), nullable=True),
        sa.Column("accepted_at", sa.DateTime(), nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(idempotency_key)) > 0 AND CHAR_LENGTH(content_hash) = 64 "
            "AND UNHEX(content_hash) IS NOT NULL "
            "AND JSON_TYPE(files) = 'OBJECT' AND JSON_LENGTH(files) > 0 "
            "AND (draft_revision IS NULL OR draft_revision > 0)",
            name="ck_coding_snapshot_input",
        ),
        sa.CheckConstraint(
            "evidence IS NULL OR JSON_TYPE(evidence) = 'OBJECT'", name="ck_coding_snapshot_evidence"
        ),
        sa.CheckConstraint("kind IN ('run','submission')", name="ck_coding_snapshot_kind"),
        sa.ForeignKeyConstraint(
            ["assignment_id", "user_id", "task_version_id"],
            [
                "coding_assignments.id",
                "coding_assignments.user_id",
                "coding_assignments.task_version_id",
            ],
            name="fk_coding_snapshot_assignment",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assignment_id", "id", "kind", name="uq_coding_snapshot_scope"),
        sa.UniqueConstraint("id", "kind", name="uq_coding_snapshot_kind"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_coding_request"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_coding_user_date", "coding_snapshots", ["user_id", "local_date", "id"], unique=False
    )
    op.create_table(
        "coding_submissions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("assignment_id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), server_default="submission", nullable=False),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.CheckConstraint("kind = 'submission' AND sequence_no > 0", name="ck_coding_submission"),
        sa.ForeignKeyConstraint(
            ["assignment_id", "snapshot_id", "kind"],
            ["coding_snapshots.assignment_id", "coding_snapshots.id", "coding_snapshots.kind"],
            name="fk_coding_submission_snapshot",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assignment_id", "sequence_no", name="uq_coding_sequence"),
        sa.UniqueConstraint("assignment_id", "snapshot_id", name="uq_coding_submission_restore"),
        sa.UniqueConstraint("snapshot_id", "id", name="uq_coding_submission_scope"),
        sa.UniqueConstraint("snapshot_id", name="uq_coding_one_submission"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "coding_drafts",
        sa.Column("assignment_id", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("saved_at", sa.DateTime(), nullable=False),
        sa.Column("source_snapshot_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "evidence IS NULL OR JSON_TYPE(evidence) = 'OBJECT'", name="ck_coding_draft_evidence"
        ),
        sa.CheckConstraint("revision > 0 AND JSON_TYPE(files) = 'OBJECT'", name="ck_coding_draft"),
        sa.ForeignKeyConstraint(
            ["assignment_id", "source_snapshot_id"],
            ["coding_submissions.assignment_id", "coding_submissions.snapshot_id"],
            name="fk_coding_restore_submission",
        ),
        sa.ForeignKeyConstraint(
            ["assignment_id"],
            ["coding_assignments.id"],
        ),
        sa.PrimaryKeyConstraint("assignment_id", "revision"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "coding_judge_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("submission_id", sa.Integer(), nullable=True),
        sa.Column("batch_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("queued_at", sa.DateTime(), nullable=False),
        sa.Column("lease_token", sa.String(length=64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("verdict", sa.String(length=24), nullable=True),
        sa.Column("failure_reason", sa.String(length=512), nullable=True),
        sa.Column("is_effective", sa.Boolean(), server_default="0", nullable=False),
        sa.Column(
            "current_slot",
            sa.Integer(),
            sa.Computed("CASE WHEN status IN ('queued','running') THEN 1 END", persisted=True),
            nullable=True,
        ),
        sa.Column(
            "effective_slot",
            sa.Integer(),
            sa.Computed("CASE WHEN is_effective = 1 THEN 1 END", persisted=True),
            nullable=True,
        ),
        sa.CheckConstraint(
            "(status = 'queued' AND started_at IS NULL AND finished_at IS NULL "
            "AND verdict IS NULL AND failure_reason IS NULL) OR (status = 'running' "
            "AND started_at IS NOT NULL AND lease_token IS NOT NULL AND finished_at IS NULL "
            "AND verdict IS NULL AND failure_reason IS NULL) OR (status = 'finished' "
            "AND started_at IS NOT NULL AND finished_at IS NOT NULL AND verdict IS NOT NULL "
            "AND verdict IN "
            "('passed','failed','compile_error','runtime_error','resource_limit')) "
            "OR (status = 'interrupted' AND finished_at IS NOT NULL AND verdict IS NULL "
            "AND failure_reason IS NOT NULL AND CHAR_LENGTH(TRIM(failure_reason)) > 0)",
            name="ck_coding_job_status",
        ),
        sa.CheckConstraint(
            "batch_no > 0 AND ((kind = 'run' AND submission_id IS NULL) OR (kind = 'submission' "
            "AND submission_id IS NOT NULL))",
            name="ck_coding_job_kind",
        ),
        sa.CheckConstraint(
            "is_effective = 0 OR (is_effective = 1 AND kind='submission' AND status='finished')",
            name="ck_coding_effective",
        ),
        sa.CheckConstraint(
            "(lease_token IS NULL AND lease_expires_at IS NULL) OR (lease_token IS NOT NULL "
            "AND CHAR_LENGTH(TRIM(lease_token)) > 0 AND lease_expires_at IS NOT NULL "
            "AND started_at IS NOT NULL AND lease_expires_at > started_at)",
            name="ck_coding_lease",
        ),
        sa.CheckConstraint(
            "(started_at IS NULL OR started_at >= queued_at) AND (finished_at IS NULL "
            "OR finished_at >= COALESCE(started_at,queued_at))",
            name="ck_coding_job_times",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id", "kind"],
            ["coding_snapshots.id", "coding_snapshots.kind"],
            name="fk_coding_job_snapshot",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id", "submission_id"],
            ["coding_submissions.snapshot_id", "coding_submissions.id"],
            name="fk_coding_job_submission",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("lease_token", name="uq_coding_lease_token"),
        sa.UniqueConstraint("snapshot_id", "batch_no", name="uq_coding_job_batch"),
        sa.UniqueConstraint("snapshot_id", "current_slot", name="uq_coding_current_job"),
        sa.UniqueConstraint("snapshot_id", "effective_slot", name="uq_coding_effective_job"),
        sa.UniqueConstraint("snapshot_id", "id", name="uq_coding_job_scope"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_coding_lease_expiry", "coding_judge_jobs", ["status", "lease_expires_at"], unique=False
    )
    op.create_index(
        "ix_coding_queue", "coding_judge_jobs", ["status", "queued_at", "id"], unique=False
    )
    op.create_table(
        "coding_corrections",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("submission_id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("old_job_id", sa.Integer(), nullable=False),
        sa.Column("new_job_id", sa.Integer(), nullable=True),
        sa.Column("corrected_by", sa.Integer(), nullable=False),
        sa.Column("corrected_at", sa.DateTime(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_ref", sa.String(length=255), nullable=False),
        sa.Column("analysis_suspended", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(reason)) > 0 AND CHAR_LENGTH(TRIM(evidence_ref)) > 0 "
            "AND analysis_suspended IN (0,1) AND ((new_job_id IS NULL "
            "AND analysis_suspended = 1) OR (new_job_id IS NOT NULL "
            "AND new_job_id <> old_job_id))",
            name="ck_coding_correction",
        ),
        sa.ForeignKeyConstraint(
            ["corrected_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id", "new_job_id"],
            ["coding_judge_jobs.snapshot_id", "coding_judge_jobs.id"],
            name="fk_coding_correction_new",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id", "old_job_id"],
            ["coding_judge_jobs.snapshot_id", "coding_judge_jobs.id"],
            name="fk_coding_correction_old",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id", "submission_id"],
            ["coding_submissions.snapshot_id", "coding_submissions.id"],
            name="fk_coding_correction_submission",
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "coding_learning_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("assignment_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("task_version_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=True),
        sa.Column("submission_id", sa.Integer(), nullable=True),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column(
            "snapshot_kind",
            sa.String(length=16),
            sa.Computed(
                "CASE WHEN snapshot_id IS NULL THEN NULL "
                "WHEN submission_id IS NULL THEN 'run' ELSE 'submission' END",
                persisted=True,
            ),
            nullable=True,
        ),
        sa.Column(
            "event_slot",
            sa.Integer(),
            sa.Computed(
                "CASE WHEN kind IN ('assigned','completed') THEN assignment_id "
                "WHEN kind IN ('run_requested','submission_accepted') THEN snapshot_id "
                "WHEN kind IN ('run_finished','settled') THEN job_id END",
                persisted=True,
            ),
            nullable=True,
        ),
        sa.CheckConstraint(
            "(kind = 'assigned' AND snapshot_id IS NULL) OR (kind = 'run_requested' "
            "AND snapshot_id IS NOT NULL AND submission_id IS NULL) OR (kind = 'run_finished' "
            "AND job_id IS NOT NULL AND submission_id IS NULL) OR (kind = 'submission_accepted' "
            "AND submission_id IS NOT NULL) OR (kind IN ('settled','completed','corrected') "
            "AND submission_id IS NOT NULL AND job_id IS NOT NULL) OR kind IN ('help','reviewed')",
            name="ck_coding_event_kind",
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(source)) > 0 AND (snapshot_id IS NOT NULL "
            "OR (submission_id IS NULL AND job_id IS NULL))",
            name="ck_coding_event_scope",
        ),
        sa.ForeignKeyConstraint(
            ["assignment_id", "snapshot_id", "snapshot_kind"],
            ["coding_snapshots.assignment_id", "coding_snapshots.id", "coding_snapshots.kind"],
            name="fk_coding_event_snapshot",
        ),
        sa.ForeignKeyConstraint(
            ["assignment_id", "user_id", "task_version_id"],
            [
                "coding_assignments.id",
                "coding_assignments.user_id",
                "coding_assignments.task_version_id",
            ],
            name="fk_coding_event_assignment",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id", "job_id"],
            ["coding_judge_jobs.snapshot_id", "coding_judge_jobs.id"],
            name="fk_coding_event_job",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id", "submission_id"],
            ["coding_submissions.snapshot_id", "coding_submissions.id"],
            name="fk_coding_event_submission",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "event_slot", name="uq_coding_event"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_coding_event_history",
        "coding_learning_events",
        ["user_id", "local_date", "id"],
        unique=False,
    )
    op.create_table(
        "coding_test_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("requirement_code", sa.String(length=32), nullable=False),
        sa.Column("check_code", sa.String(length=64), nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("resource_usage", sa.JSON(), nullable=False),
        sa.Column("diagnostic", sa.Text(), nullable=True),
        sa.Column("not_run_reason", sa.String(length=512), nullable=True),
        sa.CheckConstraint(
            "(outcome IN ('passed','failed','error') AND not_run_reason IS NULL) "
            "OR (outcome = 'not_run' AND not_run_reason IS NOT NULL "
            "AND CHAR_LENGTH(TRIM(not_run_reason)) > 0)",
            name="ck_coding_outcome",
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(requirement_code)) > 0 AND CHAR_LENGTH(TRIM(check_code)) > 0 "
            "AND CHAR_LENGTH(TRIM(stage)) > 0 AND JSON_TYPE(resource_usage) = 'OBJECT'",
            name="ck_coding_result_check",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["coding_judge_jobs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "job_id", "requirement_code", "check_code", "stage", name="uq_coding_result"
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
        mysql_engine="InnoDB",
    )


def downgrade():
    # MySQL 的 DDL 会隐式提交。必须在第一条 DROP 之前检查所有新增表。
    if op.get_context().as_sql:
        raise RuntimeError("离线模式无法检查项目实战训练数据，拒绝降级")
    connection = op.get_bind()
    populated = [
        name
        for name in TABLES
        if connection.execute(sa.text(f"SELECT 1 FROM {name} LIMIT 1")).scalar()
    ]
    if populated:
        raise RuntimeError("已有项目实战训练数据，拒绝降级：" + ", ".join(populated))
    for name in reversed(TABLES):
        op.drop_table(name)
