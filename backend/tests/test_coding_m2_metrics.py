"""规格书 A19。用原 API 生成普通学习记录，独立复算三轮样本。"""

import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text
from test_coding_m2 import ROOT, B, C, F, values
from test_coding_m2 import coding as coding
from test_coding_m2_queue import settle
from test_exports import RANGE, unpack
from test_reviews import prepare_review, review_payload

from app import exports
from app.coding import jobs
from app.coding.models import CodingLearningEvent
from app.database import Base

pytestmark = pytest.mark.integration


def original_practice(engine, client, directory):
    names = ("daily_assignments", "attempts", "review_plans", "check_ins")
    db_rows = {}
    with engine.connect() as db:
        for name in names:
            table = Base.metadata.tables[name]
            db_rows[name] = db.execute(select(table).order_by(*table.primary_key)).all()
            assert db_rows[name]
    summary = client.get("/api/v1/analytics/me", params=RANGE).json()
    assert summary["metric_version"] == "learning-summary-v1"
    assert summary["summary"]["attempts"] == 2
    summary.pop("snapshot_at_utc")
    result = {}
    for include in (False, True):
        response = client.post("/api/v1/exports", json={**RANGE, "include_answers": include})
        tables, manifest, _ = unpack(response, directory)
        assert manifest["include_answers"] is include
        assert all((row["selected_answer"] is not None) == include for row in tables["attempts"])
        # 导出编号每批都变化。按首次出现重编号，保留表间引用关系和其余所有字段。
        canonical = {}
        for name in sorted(tables):
            for row in tables[name]:
                for key, value in row.items():
                    if key.endswith("_ref") and value is not None:
                        row[key] = canonical.setdefault(value, len(canonical))
        result[include] = tables
    return db_rows, summary, result


def test_three_rounds_and_objective_statistics_unchanged(coding, practice_env, monkeypatch):
    engine, _, clock = practice_env
    client = coding.client
    work = Path(__file__).resolve().parents[2] / "build" / "verification" / "coding" / "m2" / "qa"
    work.mkdir(parents=True, exist_ok=True)
    question, right, _ = prepare_review(client, engine, clock)
    clock["now"] += timedelta(days=1)
    review = review_payload(client, question, right)
    assert client.post(f"/api/v1/reviews/{question}/attempts", json=review).status_code == 200
    with tempfile.TemporaryDirectory(dir=work) as temporary:
        directory = Path(temporary)
        monkeypatch.setattr(exports, "EXPORT_ROOT", directory / "server")
        initial = original_practice(engine, client, directory)
        for _ in range(4):
            coding.submit(run=True)
            assert settle(engine, jobs.claim(engine, now=coding.now), coding.now, "failed")
        coding.save(C, "compile_error")
        coding.submit()
        assert settle(engine, jobs.claim(engine, now=coding.now), coding.now, "compile_error")
        coding.save(C, "reference")
        coding.submit()
        assert settle(engine, jobs.claim(engine, now=coding.now), coding.now)
        coding.save(F, "reference")
        formal = coding.submit(F)
        current = jobs.claim(engine, now=coding.now)
        assert jobs.interrupt(engine, current["job_id"], current["lease_token"], now=coding.now)
        assert coding.get(coding.path(F))["effective_attempts"] == 0
        retry = client.post(f"{ROOT}/submissions/{formal['submission_id']}/retry")
        assert retry.status_code == 202
        assert retry.json()["snapshot_id"] == formal["snapshot_id"]
        assert settle(engine, jobs.claim(engine, now=coding.now), coding.now)
        coding.save(B, "single")
        assert original_practice(engine, client, directory) == initial

    with engine.connect() as db:
        facts = db.execute(
            text("""
            SELECT a.id, s.sequence_no, j.verdict
            FROM coding_assignments a
            LEFT JOIN coding_submissions s ON s.assignment_id = a.id
            LEFT JOIN coding_judge_jobs j ON j.submission_id = s.id
              AND j.snapshot_id = s.snapshot_id AND j.is_effective = 1
            ORDER BY a.id, s.sequence_no
        """)
        ).all()
        assert db.scalar(text("SELECT COUNT(*) FROM coding_snapshots")) == 7
        assert db.scalar(text("SELECT COUNT(*) FROM coding_judge_jobs")) == 8
        assert db.scalar(text("SELECT COUNT(*) FROM coding_submissions")) == 3
    expected = {
        C: [(1, "compile_error"), (2, "passed")],
        F: [(1, "passed")],
        B: [(None, None)],
    }
    for task, group in expected.items():
        assert [(n, v) for actor, n, v in facts if actor == coding.ids[task]] == group
    states = [coding.get(coding.path(task)) for task in (C, F, B)]
    judged = [s for s in states if s["first_status"] == "settled"]
    assert [s["effective_attempts"] for s in states] == [2, 1, 0]
    assert (sum(s["first_verdict"] == "passed" for s in judged), len(judged)) == (1, 2)
    assert (sum(s["status"] == "completed" for s in judged), len(judged)) == (2, 2)
    assert (sum(s["status"] == "completed" for s in states), len(states)) == (2, 3)
    events = [e.kind for e in values(engine, CodingLearningEvent)]
    assert events.count("completed") == 2 and events.count("submission_accepted") == 3
    assert events.count("run_requested") == events.count("run_finished") == 4
