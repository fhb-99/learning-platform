"""真实事务、租约和结算。这里控制节点返回值，编译由独立的隔离联调验证。"""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, update
from sqlalchemy.orm import Session
from test_coding_m2 import ROOT, C, login, payload, together, totals, values
from test_coding_m2 import coding as coding

from app.coding import jobs
from app.coding.models import (
    CodingAssignment,
    CodingJudgeJob,
    CodingLearningEvent,
    CodingSnapshot,
    CodingTaskVersion,
    CodingTestResult,
)

pytestmark = pytest.mark.integration


def report(claim, verdict="passed"):
    """用规格规定的清单构造对照，避免与被测服务共用清单生成器。"""
    raw = {
        k: claim[k] for k in ("job_id", "snapshot_id", "batch_no", "task", "kind", "content_hash")
    }
    codes = {"HT-C001": "C1 C2 C3 C4", "HT-F001": "F1 F2 F3 F4 F5", "HT-B001": "B1 B2 B3 B4 B5"}
    checks = codes[claim["task"]].split()
    if claim["task"] == "HT-B001" and claim["kind"] == "run":
        checks = ["B2", "B3", "B4"]
    outcomes = ["passed"] * len(checks)
    if verdict == "compile_error":
        outcomes = ["not_run"] * len(checks)
    elif verdict != "passed":
        outcomes[-1] = "failed"
    return {
        **raw,
        "verdict": verdict,
        "checks": [
            {"code": k, "outcome": v, "ms": 2} for k, v in zip(checks, outcomes, strict=True)
        ],
    }


def settle(engine, token, now, verdict="passed", data=None):
    return jobs.settle(
        engine,
        token["job_id"],
        token["lease_token"],
        report(token, verdict) if data is None else data,
        now=now,
    )


def test_public_success_does_not_settle_or_complete(coding, practice_env):
    engine, _, _ = practice_env
    before = coding.submit(run=True)
    token = jobs.claim(engine, now=coding.now)
    assert token["kind"] == "run"
    assert settle(engine, token, coding.now)
    output = coding.get(f"{ROOT}/runs/{before['run_id']}")
    assert output["verdict"] == "passed" and output["is_effective"] is False
    assert output["submission_id"] is None and output["snapshot_id"] == before["snapshot_id"]
    assert coding.get(coding.path() + "/submissions") == {"items": []}
    state = coding.get(coding.path())
    assert state["first_status"] == "none" and state["effective_attempts"] == 0
    assert state["completed_at"] is None and state["status"] == "active"
    assert state["latest_run_id"] == before["run_id"] and state["latest_submission_id"] is None
    assert totals(engine) == (1, 0, 1, 4, 5)
    events = values(engine, CodingLearningEvent)
    assert [e.kind for e in events[-2:]] == ["run_requested", "run_finished"]


def test_late_failure_preserves_newer_success_and_first_order(coding, practice_env):
    engine, _, _ = practice_env
    first = coding.submit()
    older = jobs.claim(engine, now=coding.now)
    saved = coding.save(C, "reference")
    second = coding.submit()
    newer = jobs.claim(engine, now=coding.now)
    assert older["files"] != newer["files"] == saved["files"]
    assert first["sequence_no"] == 1 and second["sequence_no"] == 2
    assert settle(engine, newer, coding.now)
    initial = coding.get(coding.path())
    assert initial["first_status"] == "pending" and initial["first_verdict"] is None
    assert initial["latest_submission_id"] == second["submission_id"]
    assert initial["completed_at"] and initial["status"] == "completed"
    coding.clock["now"] += timedelta(seconds=2)
    assert settle(engine, older, coding.now, "failed")
    assert not settle(engine, older, coding.now)
    state = coding.get(coding.path())
    assert state["first_status"] == "settled" and state["first_verdict"] == "failed"
    assert state["effective_attempts"] == 2
    assert state["completed_at"] == initial["completed_at"] and state["status"] == "completed"
    history = coding.get(coding.path() + "/submissions")["items"]
    assert [row["verdict"] for row in history] == ["failed", "passed"]
    assert [row["snapshot_id"] for row in history] == [first["snapshot_id"], second["snapshot_id"]]
    assert [r["draft_revision"] for r in history] == [1, 2]
    completed = [e for e in values(engine, CodingLearningEvent) if e.kind == "completed"]
    assert len(completed) == 1 and completed[0].submission_id == second["submission_id"]
    assert (
        coding.client.post(coding.path() + "/submissions", json=payload(saved)).status_code == 409
    )
    assert (
        coding.client.post(f"{ROOT}/submissions/{first['submission_id']}/retry").status_code == 409
    )


def test_expiry_heartbeat_recovery_and_stale_callback(coding, practice_env):
    engine, _, _ = practice_env
    first = coding.submit()
    original = jobs.claim(engine, now=coding.now)
    old = original["job_id"], original["lease_token"]
    assert not jobs.heartbeat(engine, old[0], "synthetic-invalid", now=coding.now)
    coding.clock["now"] += timedelta(seconds=20)
    assert jobs.heartbeat(engine, *old, now=coding.now)
    coding.clock["now"] += timedelta(seconds=11)
    assert jobs.claim(engine, now=coding.now) is None
    coding.clock["now"] += timedelta(seconds=20)
    assert not jobs.heartbeat(engine, *old, now=coding.now)
    assert not settle(engine, original, coding.now)
    renewed = jobs.claim(engine, now=coding.now)
    assert renewed["batch_no"] == 2 and renewed["job_id"] != original["job_id"]
    assert renewed["snapshot_id"] == first["snapshot_id"] == original["snapshot_id"]
    assert renewed["lease_token"] != original["lease_token"]
    assert not jobs.interrupt(engine, *old, now=coding.now)
    assert not settle(engine, original, coding.now)
    coding.clock["now"] += timedelta(seconds=31)
    assert jobs.claim(engine, now=coding.now) is None
    assert not settle(engine, renewed, coding.now)
    assert coding.get(coding.path())["effective_attempts"] == 0
    assert [j.status for j in values(engine, CodingJudgeJob)] == ["interrupted", "interrupted"]
    path = f"{ROOT}/submissions/{first['submission_id']}"
    assert coding.get(path)["status"] == "interrupted"
    coding.save(C, "reference")
    retry = coding.client.post(path + "/retry", json={"files": {"invalid": "test"}})
    assert retry.status_code == 422
    response = coding.client.post(path + "/retry")
    assert response.status_code == 202 and response.json()["batch_no"] == 3
    final = jobs.claim(engine, now=coding.now)
    assert final["files"] == original["files"] != coding.draft()["files"]
    assert final["content_hash"] == original["content_hash"] and final["batch_no"] == 3
    assert settle(engine, final, coding.now, "failed")
    assert not settle(engine, original, coding.now)
    assert coding.get(path)["verdict"] == "failed"
    assert [j.is_effective for j in values(engine, CodingJudgeJob)] == [False, False, True]
    assert totals(engine)[:4] == (1, 1, 3, 4)
    assert coding.get(coding.path())["effective_attempts"] == 1


def test_automatic_recovery_is_free_but_manual_retries_consume_account_quota(coding, practice_env):
    engine, _, _ = practice_env
    accepted = coding.submit()
    first = jobs.claim(engine, now=coding.now)
    coding.clock["now"] += timedelta(seconds=30)
    assert jobs.expire_leases(engine, now=coding.now) == [first["job_id"]]
    recovered = jobs.claim(engine, now=coding.now)
    assert recovered["batch_no"] == 2
    assert jobs.interrupt(engine, recovered["job_id"], recovered["lease_token"], now=coding.now)
    retry = coding.client.post(f"{ROOT}/submissions/{accepted['submission_id']}/retry")
    assert retry.status_code == 202 and retry.json()["batch_no"] == 3
    # 1 次主动提交 + 1 次手工重评，仍可主动提交 8 次。
    for _ in range(8):
        coding.submit(run=True)
    exhausted = coding.client.post(coding.path() + "/runs", json=payload(coding.draft()))
    assert exhausted.status_code == 429
    assert totals(engine)[:4] == (9, 1, 11, 0)


def test_interrupted_first_can_be_rejudged_after_later_completion(coding, practice_env):
    engine, _, _ = practice_env
    first = coding.submit()
    paused = jobs.claim(engine, now=coding.now)
    assert jobs.interrupt(engine, paused["job_id"], paused["lease_token"], now=coding.now)
    coding.save(C, "reference")
    second = coding.submit()
    assert settle(engine, jobs.claim(engine, now=coding.now), coding.now)
    completed = coding.get(coding.path())
    assert completed["status"] == "completed" and completed["first_status"] == "pending"
    path = f"{ROOT}/submissions/{first['submission_id']}/retry"
    with TestClient(coding.client.app) as second_client:
        login(second_client)
        replies = together(lambda: coding.client.post(path), lambda: second_client.post(path))
    assert sorted(r.status_code for r in replies) == [202, 409]
    token = jobs.claim(engine, now=coding.now)
    assert token["snapshot_id"] == first["snapshot_id"] and token["batch_no"] == 2
    assert settle(engine, token, coding.now, "failed")
    state = coding.get(coding.path())
    assert state["first_verdict"] == "failed" and state["effective_attempts"] == 2
    assert state["latest_submission_id"] == second["submission_id"]
    assert state["completed_at"] == completed["completed_at"]
    assert sum(e.kind == "completed" for e in values(engine, CodingLearningEvent)) == 1


def test_invalid_reports_stay_ungraded_and_private(coding, practice_env):
    engine, _, _ = practice_env
    marker = "QA_UNPUBLISHED_DIAGNOSTIC"
    for mutation in (
        lambda r: r.update(checks=[]),
        lambda r: r["checks"].pop(),
        lambda r: r["checks"].append(r["checks"][0]),
        lambda r: r["checks"][0].update(outcome="not_run"),
        lambda r: r["checks"][1].update(code="C1"),
        lambda r: r["checks"][0].update(ms=True),
        lambda r: r.update(snapshot_id=r["snapshot_id"] + 1),
        lambda r: r.update(content_hash="0" * 64),
        lambda r: r.update(batch_no=r["batch_no"] + 1),
        lambda r: r.update(log=marker),
        lambda r: r.update(verdict="failed"),
        lambda r: r.update(verdict="compile_error"),
        lambda r: r.update(verdict="runtime_error"),
    ):
        accepted = coding.submit()
        claim = jobs.claim(engine, now=coding.now)
        broken = report(claim)
        mutation(broken)
        assert settle(engine, claim, coding.now, data=broken)
        state = coding.get(f"{ROOT}/submissions/{accepted['submission_id']}")
        assert state["status"] == "interrupted" and state["verdict"] is None
        assert state["checks"] == [] and not state["is_effective"]
        assert marker not in str(state) and claim["lease_token"] not in str(state)
        coding.clock["now"] += timedelta(seconds=61)
    assert not values(engine, CodingTestResult)
    assert not any(j.is_effective for j in values(engine, CodingJudgeJob))
    assert coding.get(coding.path())["effective_attempts"] == 0
    assert coding.get(coding.path())["completed_at"] is None


def test_parallel_claims_and_duplicate_settlement(coding, practice_env):
    engine, _, _ = practice_env
    accepted = [coding.submit() for _ in range(3)]
    claimed = together(*(lambda: jobs.claim(engine, now=coding.now) for _ in range(3)))
    tokens = [item for item in claimed if item is not None]
    assert len(tokens) == 2
    assert {t["snapshot_id"] for t in tokens} == {a["snapshot_id"] for a in accepted[:2]}
    assert sorted(together(*(lambda: settle(engine, tokens[0], coding.now) for _ in range(2)))) == [
        False,
        True,
    ]
    third = jobs.claim(engine, now=coding.now)
    assert third["snapshot_id"] == accepted[2]["snapshot_id"]
    assert settle(engine, tokens[1], coding.now) and settle(engine, third, coding.now)
    events = values(engine, CodingLearningEvent)
    assert sum(e.kind == "completed" for e in events) == 1
    assert sum(e.kind == "settled" for e in events) == 3
    assert totals(engine)[:4] == (3, 3, 3, 12)


def test_injected_last_write_failure_rolls_back_accept_and_settle(coding, practice_env):
    engine, _, _ = practice_env
    failures = []

    def fail_event(conn, cursor, statement, parameters, context, executemany):
        if (
            statement.lstrip()
            .lower()
            .replace(chr(96), "")
            .startswith("insert into coding_learning_events")
        ):
            failures.append("event")
            raise RuntimeError("synthetic event write failure")

    initial = totals(engine)
    request = payload(coding.draft())
    with TestClient(coding.client.app, raise_server_exceptions=False) as client:
        login(client)
        event.listen(engine, "before_cursor_execute", fail_event)
        try:
            response = client.post(coding.path() + "/submissions", json=request)
        finally:
            event.remove(engine, "before_cursor_execute", fail_event)
        assert response.status_code >= 500 and failures == ["event"]
    assert totals(engine) == initial
    accepted = coding.submit(data=request)
    token = jobs.claim(engine, now=coding.now)
    snapshot = totals(engine)
    event.listen(engine, "before_cursor_execute", fail_event)
    try:
        with pytest.raises(RuntimeError, match="synthetic event write failure"):
            settle(engine, token, coding.now)
    finally:
        event.remove(engine, "before_cursor_execute", fail_event)
    assert totals(engine) == snapshot
    with Session(engine) as session:
        job = session.get(CodingJudgeJob, token["job_id"])
        assert job.status == "running" and not job.is_effective
        assert session.get(CodingAssignment, accepted["assignment_id"]).status == "active"
    assert settle(engine, token, coding.now)
    assert coding.get(coding.path())["status"] == "completed"


def test_queue_bound_allows_known_request_replay(coding, practice_env):
    engine, _, _ = practice_env
    draft = coding.draft()
    first = payload(draft)
    original = coding.submit(data=first)
    for i in range(1, 32):
        if i % 8 == 0:
            coding.clock["now"] += timedelta(seconds=61)
        coding.submit(run=True, data=payload(draft))
    assert jobs.claim(engine, now=coding.now)
    assert coding.client.post(coding.path() + "/runs", json=payload(draft)).status_code == 429
    assert coding.submit(data=first)["snapshot_id"] == original["snapshot_id"]
    assert len(values(engine, CodingJudgeJob)) == 32


def test_changed_snapshot_before_claim_and_during_run_never_grades(coding, practice_env):
    engine, _, _ = practice_env
    first = coding.submit()
    second = coding.submit()

    def simulate_storage_fault(snapshot_id):
        # 故障注入只用于独立测试库。ORM 的不可变保护另有迁移测试覆盖。
        with engine.begin() as connection:
            changed = connection.execute(
                update(CodingSnapshot)
                .where(CodingSnapshot.id == snapshot_id)
                .values(content_hash="f" * 64)
            )
            assert changed.rowcount == 1

    simulate_storage_fault(first["snapshot_id"])
    claimed = jobs.claim(engine, now=coding.now)
    assert claimed["snapshot_id"] == second["snapshot_id"]
    simulate_storage_fault(second["snapshot_id"])
    assert settle(engine, claimed, coding.now)
    assert not jobs.claim(engine, now=coding.now)
    assert not values(engine, CodingTestResult)
    for job in values(engine, CodingJudgeJob):
        assert job.status == "interrupted" and job.failure_reason == "invalid_material"
        assert not job.is_effective
    for accepted in (first, second):
        query = f"{ROOT}/submissions/{accepted['submission_id']}"
        assert coding.get(query)["verdict"] is None
        assert coding.client.post(query + "/retry").status_code == 409
    assert coding.get(coding.path())["completed_at"] is None


def test_withdrawn_version_keeps_history_but_blocks_new_work(coding, practice_env):
    engine, _, _ = practice_env
    draft = coding.draft()
    request = payload(draft)
    first = coding.submit(data=request)
    token = jobs.claim(engine, now=coding.now)
    assert settle(engine, token, coding.now, "failed")
    with Session(engine) as session, session.begin():
        version = session.get(CodingTaskVersion, draft["task_version_id"])
        version.stopped_at = coding.now
    # 停止新分派不影响已有轮次，强制停用才会中断尚未结算的作业。
    coding.submit()
    next_job = jobs.claim(engine, now=coding.now)
    with Session(engine) as session, session.begin():
        version = session.get(CodingTaskVersion, draft["task_version_id"])
        version.disabled_at = coding.now
        version.disabled_reason = "controlled-test"
    assert settle(engine, next_job, coding.now)
    assert coding.client.post(coding.path() + "/runs", json=payload(draft)).status_code == 409
    assert (
        coding.client.post(coding.path() + "/submissions", json=payload(draft)).status_code == 409
    )
    latest = coding.get(coding.path() + "/submissions")["items"]
    assert [(item["status"], item["verdict"]) for item in latest] == [
        ("finished", "failed"),
        ("interrupted", None),
    ]
    assert (
        latest[0]["snapshot_id"] == first["snapshot_id"]
        and coding.submit(data=request) == latest[0]
    )
    assert coding.get(coding.path())["effective_attempts"] == 1
