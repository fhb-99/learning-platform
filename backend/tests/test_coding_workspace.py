"""工作台专库集成测试。材料经过本人输入，评测回执单独合成，真实编译另走浏览器。"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_coding_m2 import ROOT, B, C, F, Trial, login, together, totals, values
from test_coding_m2_queue import settle
from test_practice import PASSWORD

from app.coding import jobs
from app.coding.bootstrap import bootstrap_editor, editor_binding
from app.coding.models import CodingAssignment, CodingDraft, CodingLearningEvent, CodingTaskVersion
from app.main import create_app

pytestmark = pytest.mark.integration
OWNER = "qa_workspace"
OTHER = "qa_new_account"
CPP = "src/FrameCache.cpp"
HEADER = "include/FrameCache.h"
LEARNER = "tests/learner_tests.cpp"
ALLOWED = {C: {CPP}, F: {CPP, HEADER}, B: {CPP, HEADER, LEARNER}}


def save_data(draft, files, evidence=None):
    return dict(
        task_version_id=draft["task_version_id"],
        base_revision=draft["revision"],
        files=files,
        evidence=evidence,
    )


def restore_data(draft, source, **fields):
    return dict(
        task_version_id=draft["task_version_id"],
        base_revision=draft["revision"],
        source=source,
        **fields,
    )


def changed(draft, marker):
    return {path: content + f"\n// {marker} {path}\n" for path, content in draft["files"].items()}


class Workspace(Trial):
    def start(self, task=None, repeat=False):
        body = {"task": task} if task else {}
        if repeat:
            body["repeat"] = True
        response = self.client.post(ROOT + "/assignments", json=body)
        assert response.status_code == 200
        item = response.json()
        if task:
            assert item["task"] == task
        self.ids[item["task"]] = item["assignment_id"]
        assert item == self.get(self.path(item["task"]))
        return item

    def store(self, task, files, evidence=None):
        current = self.draft(task)
        reply = self.client.put(
            self.path(task) + "/draft", json=save_data(current, files, evidence)
        )
        assert reply.status_code == 200
        result = reply.json()
        assert result["revision"] == current["revision"] + 1
        assert result["files"] == files and result["evidence"] == evidence
        assert result == self.draft(task)
        return result

    def restore(self, task, source, **fields):
        old = self.draft(task)
        result = self.client.post(
            self.path(task) + "/draft/restore", json=restore_data(old, source, **fields)
        )
        assert result.status_code == 200
        assert result.json() == self.draft(task)
        assert result.json()["revision"] == old["revision"] + 1
        return result.json()


@pytest.fixture
def editor(practice_env, monkeypatch):
    engine, _, clock = practice_env
    monkeypatch.setenv("LP_CODING_ENABLED", "1")
    bootstrap_editor(engine, OWNER, PASSWORD, now=clock["now"])
    monkeypatch.setenv("LP_CODING_EDITOR_USER", OWNER)
    monkeypatch.setenv("LP_CODING_EDITOR_BINDING", editor_binding(engine, OWNER))
    app = create_app(engine)
    app.state.clock = lambda: clock["now"]
    with TestClient(app) as client:
        login(client, OWNER)
        client.headers["X-Coding-User"] = OWNER
        yield Workspace(client, {}, clock)


def test_previews_do_not_claim_and_expose_only_public_material(editor, practice_env):
    engine, _, _ = practice_env
    listing = editor.get(ROOT + "/tasks")
    assert listing["editor"] is True and listing["next_task"] == C
    assert {t["task"] for t in listing["tasks"]} == set(ALLOWED)
    for task, mode in ((C, "implementation"), (F, "feature"), (B, "bugfix")):
        detail = editor.get(f"{ROOT}/tasks/{task}")
        assert detail["mode"] == mode and detail["status"] == "available"
        assert detail["assignment_id"] is None and detail["rounds"] == []
        assert detail["version"] == 1 and detail["difficulty"] > 0 and detail["minutes"] > 0
        assert detail["statement"] and detail["example"]["input"] and detail["example"]["expected"]
        assert [r["code"] for r in detail["requirements"]] == [
            task[3] + str(n) for n in range(1, 5 if task == C else 6)
        ]
        assert set(detail["editable_paths"]) == ALLOWED[task]
        paths = set(detail["files"])
        assert paths.issuperset(
            ALLOWED[task]
            | {
                "include/Frame.h",
                "include/VideoRecorder.h",
                "src/main.cpp",
                "src/VideoRecorder.cpp",
            }
        )
        assert all(not p.startswith(("/", "reference/")) and ".." not in p for p in paths)
        assert not paths & {"checks.json", "example.json", "run.py"}
        assert not set(detail) & {"judge_ref", "project_ref", "trial_report_ref", "reviewed_by"}
    assert totals(engine) == (0, 0, 0, 0, 0) and not values(engine, CodingAssignment)
    with Session(engine) as db:
        assert not db.scalar(select(func.count()).select_from(CodingDraft))


def test_concurrent_claim_creates_one_round_and_selection_keeps_work(editor, practice_env):
    engine, _, _ = practice_env
    with TestClient(editor.client.app) as second:
        login(second, OWNER)
        second.headers["X-Coding-User"] = OWNER
        results = together(
            lambda: editor.client.post(ROOT + "/assignments", json={}),
            lambda: second.post(ROOT + "/assignments", json={"task": C}),
        )
    assert [r.status_code for r in results] == [200, 200]
    assert results[0].json() == results[1].json()
    original = editor.start()
    assert original["task"] == C and original["round_no"] == 1 and original["reason"]
    assert len(values(engine, CodingAssignment)) == 1
    work = editor.store(C, changed(editor.draft(), "单路改动"))
    assert editor.start()["assignment_id"] == original["assignment_id"]
    for task in (F, B):
        selected = editor.start(task)
        package = editor.get(editor.path(task) + "/package")
        assert package["assignment_id"] == selected["assignment_id"]
        assert package["task_version_id"] == selected["task_version_id"]
        draft = editor.draft(task)
        assert draft["files"] == {p: package["files"][p] for p in ALLOWED[task]}
        assert draft["revision"] == 1 and "单路改动" not in str(package)
    assert editor.start(C)["assignment_id"] == original["assignment_id"]
    assert editor.draft(C) == work
    assert [e.kind for e in values(engine, CodingLearningEvent)] == ["assigned"] * 3
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(CodingDraft)) == 4


def test_multifile_restore_appends_revisions_and_keeps_old_submission(editor, practice_env):
    engine, _, _ = practice_env
    editor.start(F)
    original = editor.draft(F)
    path = editor.path(F)
    unavailable = editor.client.post(
        path + "/draft/restore", json=restore_data(original, "previous")
    )
    assert unavailable.status_code == 409
    sent = editor.store(F, changed(original, "第一次"))
    accepted = editor.submit(F)
    task = jobs.claim(engine, now=editor.now)
    assert task["files"] == sent["files"] and task["editor"] is True
    assert settle(engine, task, editor.now, "failed")
    endpoint = f"{ROOT}/submissions/{accepted['submission_id']}"
    snapshot = editor.get(endpoint + "/snapshot")
    assert snapshot["files"] == sent["files"] and snapshot["draft_revision"] == sent["revision"]
    assert snapshot["content_hash"] == accepted["content_hash"]
    before = editor.get(path + "/submissions")
    current = editor.store(F, changed(original, "第二次"))
    restored = editor.restore(F, "submission", submission_id=accepted["submission_id"])
    assert restored["files"] == sent["files"] and restored["content_hash"] == sent["content_hash"]
    undo = editor.restore(F, "previous")
    assert undo["files"] == current["files"]
    reset = editor.restore(F, "starter")
    assert reset["files"] == original["files"]
    previous = editor.restore(F, "previous")
    assert previous["files"] == current["files"]
    for item in (original, sent, current, restored, undo, reset, previous):
        assert editor.get(path + "/draft?revision=" + str(item["revision"])) == item
    assert editor.get(endpoint + "/snapshot") == snapshot
    assert editor.get(path + "/submissions") == before
    assert editor.draft(F) == previous
    assert (
        editor.client.put(path + "/draft", json=save_data(current, current["files"])).status_code
        == 409
    )
    stale = editor.client.post(path + "/draft/restore", json=restore_data(current, "starter"))
    assert stale.status_code == 409 and editor.draft(F) == previous
    with Session(engine) as db:
        saved = db.get(CodingDraft, (editor.ids[F], restored["revision"]))
        assert saved.source_snapshot_id == accepted["snapshot_id"]
    assert totals(engine)[:3] == (1, 1, 1)


def test_repeat_from_starter_and_block_cross_round_restore(editor, practice_env):
    engine, _, _ = practice_env
    first = editor.start()
    starter = editor.draft(C)
    sent = editor.store(C, changed(starter, "第一轮"))
    accepted = editor.submit(C)
    assert settle(engine, jobs.claim(engine, now=editor.now), editor.now)
    completed = editor.start(C)
    assert (
        completed["assignment_id"] == first["assignment_id"] and completed["status"] == "completed"
    )
    for task in (F, B):
        assert editor.start()["task"] == task
        editor.submit(task)
        assert settle(engine, jobs.claim(engine, now=editor.now), editor.now)
    listing = editor.get(ROOT + "/tasks")
    assert listing["next_task"] is None and listing["empty_reason"]
    assert editor.client.post(ROOT + "/assignments", json={}).status_code == 409
    second = editor.start(C, repeat=True)
    assert second["round_no"] == 2 and second["assignment_id"] != first["assignment_id"]
    assert second["effective_attempts"] == 0 and second["latest_submission_id"] is None
    assert editor.get(ROOT + "/tasks/" + C)["can_repeat"] is False
    current = editor.draft(C)
    assert current["revision"] == 1 and current["files"] == starter["files"]
    data = restore_data(current, "submission", submission_id=accepted["submission_id"])
    denied = editor.client.post(editor.path() + "/draft/restore", json=data)
    assert denied.status_code in (404, 409) and editor.draft() == current
    old = f"{ROOT}/assignments/{first['assignment_id']}"
    assert editor.get(old + "/draft") == sent and editor.get(old) == completed
    assert [x["round_no"] for x in editor.get(ROOT + "/tasks/" + C)["rounds"]] == [2, 1]


def test_stopped_version_keeps_completed_work_without_offering_a_new_round(editor, practice_env):
    engine, _, _ = practice_env
    editor.start(C)
    assert editor.get(ROOT + "/tasks/" + C)["can_repeat"] is False
    sent = editor.store(C, changed(editor.draft(), "停发前完成"))
    accepted = editor.submit()
    assert settle(engine, jobs.claim(engine, now=editor.now), editor.now)
    completed = editor.get(editor.path())
    assert completed["status"] == "completed" and completed["effective_attempts"] == 1
    assert editor.get(ROOT + "/tasks/" + C)["can_repeat"] is True
    history = editor.get(editor.path() + "/submissions")
    endpoint = f"{ROOT}/submissions/{accepted['submission_id']}/snapshot"
    snapshot = editor.get(endpoint)
    before = totals(engine)
    # 同时停发另外两题，确认默认推荐也不会为未领取的版本创建新分派。
    with Session(engine) as db, db.begin():
        for version in db.scalars(select(CodingTaskVersion)):
            version.stopped_at = editor.now
    listing = editor.get(ROOT + "/tasks")
    assert listing["next_task"] is None
    assert "查看" in listing["empty_reason"] and "重新练习" not in listing["empty_reason"]
    assert [item["task"] for item in listing["tasks"]] == [C]
    assert listing["tasks"][0]["can_repeat"] is False
    assert editor.get(ROOT + "/tasks/" + C)["can_repeat"] is False
    for request in ({}, {"task": C, "repeat": True}, {"task": F}):
        blocked = editor.client.post(ROOT + "/assignments", json=request)
        assert blocked.status_code in (404, 409)
    assert editor.start(C) == completed
    assert editor.get(editor.path() + "/package")["files"][CPP]
    assert editor.get(editor.path() + "/submissions") == history
    assert editor.get(endpoint) == snapshot and editor.draft() == sent
    assert len(values(engine, CodingAssignment)) == 1 and totals(engine) == before
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(CodingDraft)) == sent["revision"]


def test_simultaneous_restore_and_save_keep_loser_out_of_history(editor, practice_env):
    engine, _, _ = practice_env
    editor.start(F)
    initial = editor.draft(F)
    current = editor.store(F, changed(initial, "上一轮编辑"))
    path = editor.path(F) + "/draft"
    with TestClient(editor.client.app) as client:
        login(client, OWNER)
        client.headers["X-Coding-User"] = OWNER
        reply = together(
            lambda: client.post(path + "/restore", json=restore_data(current, "starter")),
            lambda: editor.client.put(
                path, json=save_data(current, changed(current, "第二份编辑"))
            ),
        )
    assert sorted(r.status_code for r in reply) == [200, 409]
    assert editor.draft(F) == next(r.json() for r in reply if r.status_code == 200)
    assert editor.get(path + "?revision=2") == current
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(CodingDraft)) == 3
