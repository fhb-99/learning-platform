"""受控账号、会话与只读文件边界。没有绑定时不允许手写快照进入执行队列。"""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_coding_m2 import ROOT, B, C, F, login, payload, totals, values
from test_coding_m2_queue import report, settle
from test_coding_workspace import (
    CPP,
    HEADER,
    LEARNER,
    OTHER,
    OWNER,
    Workspace,
    changed,
    restore_data,
    save_data,
)
from test_coding_workspace import editor as editor
from test_practice import PASSWORD, register

from app.coding import jobs
from app.coding.bootstrap import bootstrap_editor
from app.coding.models import CodingJudgeJob, CodingSnapshot
from app.main import create_app
from app.models import User

pytestmark = pytest.mark.integration


def test_header_csrf_expired_session_and_reused_account(editor, practice_env):
    engine, _, _ = practice_env
    with pytest.raises(ValueError):
        bootstrap_editor(engine, OWNER, PASSWORD, now=editor.now)
    editor.start()
    path = editor.path() + "/draft"
    draft = editor.draft()
    body = save_data(draft, changed(draft, "不能越权写入"))
    assert editor.client.put(path, json=body, headers={"X-CSRF-Token": ""}).status_code == 403
    assert (
        editor.client.post(
            ROOT + "/assignments", json={"task": B}, headers={"X-CSRF-Token": ""}
        ).status_code
        == 403
    )
    with TestClient(editor.client.app) as second:
        assert second.get(path, headers={"X-Coding-User": OWNER}).status_code == 401
        login(second, OWNER)
        for headers in ({}, {"X-Coding-User": OTHER}, [("X-Coding-User", OWNER)] * 2):
            assert second.get(path, headers=headers).status_code == 403
            assert second.put(path, json=body, headers=headers).status_code == 403
    assert editor.draft() == draft
    editor.clock["now"] += timedelta(days=8)
    assert editor.client.get(path).status_code == 401
    assert editor.client.put(path, json=body).status_code == 401
    assert totals(engine) == (0, 0, 0, 0, 1)


def test_other_account_cannot_read_restore_or_acquire_handwritten_work(editor, practice_env):
    engine, _, _ = practice_env
    editor.start(F)
    marker = "PRIVATE_WORKSPACE_TEST"
    personal = editor.store(F, changed(editor.draft(F), marker))
    accepted = editor.submit(F)
    submission = f"{ROOT}/submissions/{accepted['submission_id']}"
    task = editor.path(F)
    with TestClient(editor.client.app) as client:
        register(client, OTHER)
        client.headers["X-Coding-User"] = OTHER
        with pytest.raises(ValueError):
            bootstrap_editor(engine, OTHER, PASSWORD, now=editor.now)
        other = Workspace(client, {}, editor.clock)
        assert other.get(ROOT + "/tasks")["editor"] is False
        other.start(F)
        my_draft = other.draft(F)
        assert marker not in str(my_draft)
        assert (
            client.put(
                other.path(F) + "/draft", json=save_data(my_draft, personal["files"])
            ).status_code
            == 422
        )
        before = totals(engine)
        for is_admin in (False, True):
            with Session(engine) as db, db.begin():
                db.scalar(select(User).where(User.username == OTHER)).is_admin = is_admin
            for path in (
                task,
                task + "/package",
                task + "/draft",
                task + "/draft?revision=2",
                task + "/submissions",
                submission,
                submission + "/snapshot",
            ):
                response = client.get(path)
                assert response.status_code == 404
                assert marker not in response.text and "content_hash" not in response.text
                assert response.headers["Cache-Control"] == "no-store"
            assert client.get(task, headers={"X-Coding-User": OWNER}).status_code == 403
            assert client.get(ROOT + "/tasks").json()["editor"] is False
            blocked = client.post(
                other.path(F) + "/draft/restore",
                json=restore_data(my_draft, "submission", submission_id=accepted["submission_id"]),
            )
            assert blocked.status_code in (404, 409)
            assert (
                client.post(
                    task + "/draft/restore", json=restore_data(personal, "starter")
                ).status_code
                == 404
            )
            assert (
                client.put(task + "/draft", json=save_data(personal, personal["files"])).status_code
                == 404
            )
            assert client.post(task + "/runs", json=payload(personal)).status_code == 404
        assert other.draft(F) == my_draft and editor.draft(F) == personal
        assert totals(engine) == before


def test_username_without_machine_binding_does_not_authorize_code(
    editor, practice_env, monkeypatch
):
    engine, _, _ = practice_env
    editor.start()
    draft = editor.draft()
    body = save_data(draft, changed(draft, "禁止单独按用户名授权"))
    for value in ("", "0" * 64):
        monkeypatch.setenv("LP_CODING_EDITOR_BINDING", value)
        app = create_app(engine)
        app.state.clock = lambda: editor.now
        with TestClient(app) as client:
            login(client, OWNER)
            client.headers["X-Coding-User"] = OWNER
            assert client.get(ROOT + "/tasks").json()["editor"] is False
            assert client.put(editor.path() + "/draft", json=body).status_code == 422
            # 相同起点可以在两种模式读取，摘要包含执行许可，改稿不能落库。
            visible = client.get(editor.path() + "/draft").json()
            assert visible["files"] == draft["files"] and visible["revision"] == draft["revision"]
            assert visible["content_hash"] != draft["content_hash"]


def test_lost_permission_interrupts_handwritten_jobs_even_if_the_source_is_a_starter(
    editor, practice_env, monkeypatch
):
    engine, _, _ = practice_env
    editor.start()
    editor.submit(run=True)
    editing = jobs.claim(engine, now=editor.now)
    assert editing["editor"] is True
    editor.submit()
    monkeypatch.delenv("LP_CODING_EDITOR_BINDING")
    assert not jobs.is_editor_job(engine, editing["job_id"])
    assert settle(engine, editing, editor.now)
    assert jobs.claim(engine, now=editor.now) is None
    assert [job.status for job in values(engine, CodingJudgeJob)] == ["interrupted", "interrupted"]
    assert totals(engine)[:4] == (2, 1, 2, 0)
    assert editor.get(editor.path())["effective_attempts"] == 0


def test_only_declared_files_are_mutable_and_limits_use_encoded_size(editor, practice_env):
    engine, _, _ = practice_env
    editor.start(B)
    current = editor.draft(B)
    legal = current["files"]
    path = editor.path(B)
    before = totals(engine)
    for files in (
        {**legal, "src/main.cpp": "// 不能覆盖"},
        {**legal, "CMakeLists.txt": "// 不能覆盖"},
        {**legal, "../Frame.h": "// 不能新增"},
        {CPP: "", HEADER: ""},
        {**legal, CPP: "文本\0"},
        {**legal, LEARNER: "π" * 8192 + "a"},
        {CPP: "π" * 8192, HEADER: "a" * 16384, LEARNER: "b"},
    ):
        request = save_data(current, files)
        assert editor.client.put(path + "/draft", json=request).status_code == 422
        for action in ("/runs", "/submissions"):
            bad = {**payload(current), "files": files}
            assert editor.client.post(path + action, json=bad).status_code == 422
    assert editor.draft(B) == current and totals(engine) == before
    exact = editor.store(B, {CPP: "π" * 8192, HEADER: "a" * 16384, LEARNER: ""})
    assert exact["revision"] == 2
    empty = editor.store(B, {p: "" for p in legal})
    for action in ("/runs", "/submissions"):
        assert editor.client.post(path + action, json=payload(empty)).status_code == 422
    assert empty["revision"] == 3 and totals(engine) == before


def test_only_public_runs_can_return_bounded_observations(editor, practice_env):
    engine, _, _ = practice_env
    editor.start()
    editor.store(C, changed(editor.draft(), "核对运行样例"))
    frames = [[1, 2, 1040, 0]]
    row = {"cache": frames, "recorder": frames, "calls": 1}

    def evaluate(observation, *, run=True, verdict="passed"):
        item = editor.submit(run=run)
        job = jobs.claim(engine, now=editor.now)
        data = {**report(job, verdict), "public_rows": [observation]}
        assert settle(engine, job, editor.now, data=data)
        path = f"/runs/{item['run_id']}" if run else f"/submissions/{item['submission_id']}"
        return editor.get(ROOT + path)

    observed = evaluate({**row, "recorder": []}, verdict="failed")
    assert observed["status"] == "finished" and not observed["is_effective"]
    assert observed["public_example"] == {
        "input": "1\npush 1 9 1000 1\npush 1 2 1040 0\nread",
        "expected": '{"cache":[[1,2,1040,0]],"recorder":[[1,2,1040,0]],"calls":1}',
        "actual": '{"cache":[[1,2,1040,0]],"recorder":[],"calls":1}',
    }
    # 通过回执与公开输出矛盾、夹杂自由文本、正式回执带额外输出均不可据此结算。
    for invalid in (
        evaluate({**row, "recorder": []}),
        evaluate({**row, "log": "NODE_ONLY_TEXT"}, verdict="failed"),
        evaluate(row, run=False),
    ):
        assert invalid["status"] == "interrupted" and invalid["verdict"] is None
        assert invalid["public_example"] is None and "NODE_ONLY_TEXT" not in str(invalid)
    assert editor.get(editor.path())["effective_attempts"] == 0


def test_bugfix_evidence_round_trip_and_snapshot_binding(editor, practice_env):
    engine, _, _ = practice_env
    editor.start(B)
    path = editor.path(B)
    draft = editor.draft(B)
    partial = {"explanation": {"cause": "不同通道互相挤占容量"}}
    saved = editor.store(B, changed(draft, "第一条断言"), partial)
    original = editor.submit(B)
    snapshot = editor.get(f"{ROOT}/submissions/{original['submission_id']}/snapshot")
    assert snapshot["evidence"] == partial and snapshot["files"] == saved["files"]
    delta = {
        "reproduction": {
            "first_difference": {
                "read": 2,
                "location": 1,
                "expected": [101, 102, 103],
                "actual": [103],
            }
        }
    }
    next_draft = editor.store(B, saved["files"], {**partial, **delta})
    assert next_draft["content_hash"] != saved["content_hash"]
    stale = {**payload(next_draft), "evidence": partial}
    assert editor.client.post(path + "/submissions", json=stale).status_code == 409
    for fields in (
        {"extra": "x"},
        {"explanation": {"label": "x"}},
        {"reproduction": {"first_difference": {"read": True}}},
    ):
        bad = save_data(next_draft, saved["files"], fields)
        assert editor.client.put(path + "/draft", json=bad).status_code == 422
    assert editor.draft(B) == next_draft
    restored = editor.restore(B, "submission", submission_id=original["submission_id"])
    assert restored["evidence"] == partial and restored["content_hash"] == saved["content_hash"]
    reset = editor.restore(B, "starter")
    assert reset["evidence"] is None
    assert editor.restore(B, "previous")["evidence"] == partial
    assert editor.get(f"{ROOT}/submissions/{original['submission_id']}/snapshot") == snapshot
    assert len(values(engine, CodingSnapshot)) == 1


def test_restore_requires_formal_same_assignment_and_matching_revision(editor, practice_env):
    engine, _, _ = practice_env
    editor.start(F)
    formal = editor.submit(F)
    editor.start(C)
    target = editor.draft()
    run = editor.submit(run=True)
    before = totals(engine)
    for data in (
        restore_data(target, "submission", submission_id=formal["submission_id"]),
        restore_data(target, "submission", submission_id=run["run_id"]),
        restore_data(target, "submission"),
        restore_data(target, "starter", submission_id=formal["submission_id"]),
        restore_data(target, "previous", submission_id=formal["submission_id"]),
        {**restore_data(target, "starter"), "task_version_id": formal["task_version_id"]},
        {**restore_data(target, "starter"), "base_revision": 0},
        {**restore_data(target, "starter"), "user_id": 1},
    ):
        denied = editor.client.post(editor.path() + "/draft/restore", json=data)
        assert denied.status_code in (404, 409, 422)
    assert totals(engine) == before and editor.draft() == target
