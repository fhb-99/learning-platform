"""预置分派的 API 契约。真实 MySQL 和登录会话，评测回执由测试逐项构造。"""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_practice import PASSWORD, register

from app.coding import catalog
from app.coding.bootstrap import bootstrap
from app.coding.models import (
    CodingAssignment,
    CodingDraft,
    CodingJudgeJob,
    CodingLearningEvent,
    CodingSnapshot,
    CodingSubmission,
    CodingTestResult,
)
from app.main import create_app
from app.models import User

pytestmark = pytest.mark.integration
ROOT = "/api/v1/coding"
C, F, B = "HT-C001", "HT-F001", "HT-B001"
USER = "qa_coding_m2"


def values(engine, model):
    with Session(engine) as session:
        return session.scalars(select(model).order_by(model.id)).all()


def totals(engine):
    tables = (
        CodingSnapshot,
        CodingSubmission,
        CodingJudgeJob,
        CodingTestResult,
        CodingLearningEvent,
    )
    with Session(engine) as session:
        return tuple(session.scalar(select(func.count()).select_from(model)) for model in tables)


def login(client, name=USER):
    reply = client.post(
        "/api/v1/auth/login",
        json={"username": name, "password": PASSWORD},
        headers={"X-Requested-With": "learning-platform"},
    )
    assert reply.status_code == 200
    client.headers["X-CSRF-Token"] = reply.json()["csrf_token"]


def together(*calls):
    start = Barrier(len(calls))

    def invoke(call):
        start.wait(timeout=10)
        return call()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(invoke, calls))


def payload(draft, key=None):
    return {
        "task_version_id": draft["task_version_id"],
        "draft_revision": draft["revision"],
        "files": draft["files"],
        "evidence": draft["evidence"],
        "idempotency_key": key or uuid4().hex,
    }


def edit(draft, task, profile):
    return {
        "task_version_id": draft["task_version_id"],
        "base_revision": draft["revision"],
        **catalog.profile(task, profile),
    }


@dataclass
class Trial:
    client: TestClient
    ids: dict
    clock: dict

    @property
    def now(self):
        return self.clock["now"]

    def path(self, task=C):
        return f"{ROOT}/assignments/{self.ids[task]}"

    def get(self, path):
        reply = self.client.get(path)
        assert reply.status_code == 200
        assert reply.headers["Cache-Control"] == "no-store"
        return reply.json()

    def draft(self, task=C):
        return self.get(self.path(task) + "/draft")

    def save(self, task, profile):
        current = self.draft(task)
        reply = self.client.put(self.path(task) + "/draft", json=edit(current, task, profile))
        assert reply.status_code == 200
        saved = reply.json()
        assert saved["revision"] == current["revision"] + 1
        assert saved == self.draft(task)
        return saved

    def submit(self, task=C, *, run=False, data=None):
        kind = "/runs" if run else "/submissions"
        request = data if data is not None else payload(self.draft(task))
        response = self.client.post(self.path(task) + kind, json=request)
        assert response.status_code == 202
        assert response.headers["Cache-Control"] == "no-store"
        return response.json()


@pytest.fixture
def coding(practice_env, monkeypatch):
    engine, _, clock = practice_env
    monkeypatch.setenv("LP_CODING_ENABLED", "1")
    app = create_app(engine)
    app.state.clock = lambda: clock["now"]
    ids = bootstrap(engine, USER, PASSWORD, now=clock["now"])
    assert set(ids) == {C, F, B} and len(set(ids.values())) == 3
    with TestClient(app) as client:
        login(client)
        yield Trial(client, ids, clock)


def test_disabled_routes_and_session_boundaries(coding, practice_env, monkeypatch):
    engine, _, _ = practice_env
    path = coding.path()
    monkeypatch.delenv("LP_CODING_ENABLED")
    with TestClient(create_app(engine)) as off:
        assert off.get(path).status_code == 404
    monkeypatch.setenv("LP_CODING_ENABLED", "1")
    draft = coding.draft()
    request = payload(draft)
    run = coding.submit(run=True)
    accepted = coding.submit()
    query = f"{ROOT}/submissions/{accepted['submission_id']}"
    retry = query + "/retry"
    before = totals(engine)
    writes = [
        ("PUT", path + "/draft", edit(draft, C, "reference")),
        ("POST", path + "/runs", request),
        ("POST", path + "/submissions", request),
        ("POST", retry, {}),
    ]
    for method, url, body in writes:
        denied = coding.client.request(method, url, json=body, headers={"X-CSRF-Token": ""})
        assert denied.status_code == 403
    with TestClient(coding.client.app) as other:
        assert other.get(path).status_code == 401
        assert other.post(path + "/runs", json=request).status_code == 401
        register(other, "qa_other_coding")
        for admin in (False, True):
            with Session(engine) as session, session.begin():
                account = session.scalar(select(User).where(User.username == "qa_other_coding"))
                account.is_admin = admin
            for url in (
                path,
                path + "/draft",
                path + "/submissions",
                query,
                f"{ROOT}/runs/{run['run_id']}",
            ):
                denied = other.get(url)
                assert denied.status_code == 404
                assert denied.headers["Cache-Control"] == "no-store"
                assert "files" not in denied.text and "content_hash" not in denied.text
            for method, url, body in writes:
                assert other.request(method, url, json=body).status_code == 404
    assert totals(engine) == before and coding.draft() == draft
    coding.clock["now"] += timedelta(days=8)
    assert coding.client.get(query).status_code == 401


def test_draft_conflict_permissions_and_evidence(coding, practice_env):
    engine, _, _ = practice_env
    before = totals(engine)
    for task, count in ((C, 1), (F, 2), (B, 3)):
        start = coding.draft(task)
        assert start["revision"] == 1 and len(start["files"]) == count
        assert start["files"] == catalog.profile(task, "starter")["files"]
    old = coding.draft(F)
    current = coding.save(F, "shared_capacity")
    endpoint = coding.path(F)
    assert coding.client.put(endpoint + "/draft", json=edit(old, F, "reference")).status_code == 409
    assert coding.client.post(endpoint + "/runs", json=payload(old)).status_code == 409
    conflict = {**payload(current), **catalog.profile(F, "reference")}
    assert coding.client.post(endpoint + "/submissions", json=conflict).status_code == 409
    version = {**payload(current), "task_version_id": coding.draft(C)["task_version_id"]}
    assert coding.client.post(endpoint + "/runs", json=version).status_code == 409
    assert coding.draft(F) == current
    explanation = coding.save(B, "single")
    assert explanation["evidence"] == catalog.profile(B, "single")["evidence"]
    # 附加材料必须和当前修订绑定。缺失或篡改说明不能按另一份已审核文件集受理。
    for wrong in (None, {"private": "synthetic-only"}):
        modified = {**payload(explanation), "evidence": wrong}
        denied = coding.client.post(coding.path(B) + "/submissions", json=modified)
        assert denied.status_code in (409, 422)
    assert coding.draft(B) == explanation
    with Session(engine) as session:
        revisions = session.scalars(
            select(CodingDraft)
            .where(CodingDraft.assignment_id == coding.ids[F])
            .order_by(CodingDraft.revision)
        ).all()
        assert [v.files for v in revisions] == [old["files"], current["files"]]
    assert totals(engine) == before


def test_reject_unapproved_files_before_writing(coding, practice_env):
    engine, _, _ = practice_env
    draft = coding.draft()
    data = payload(draft)
    before = totals(engine)
    uid = coding.ids[C]
    path = "src/FrameCache.cpp"
    for files in (
        {},
        {"src/main.cpp": "x"},
        {"../" + path: "x"},
        {"/" + path: "x"},
        {"src\\FrameCache.cpp": "x"},
        {path: "x" * 16385},
        {path: "\0"},
        {path: "int main() {}"},
        {**draft["files"], "CMakeLists.txt": "test"},
    ):
        body = {**data, "files": files}
        for action in ("/runs", "/submissions"):
            assert coding.client.post(coding.path() + action, json=body).status_code == 422
        request = {**edit(draft, C, "reference"), "files": files}
        assert coding.client.put(coding.path() + "/draft", json=request).status_code == 422
    for invalid in (
        {"assignment_id": uid},
        {"verdict": "passed"},
        {"idempotency_key": ""},
        {"draft_revision": True},
        {"task_version_id": False},
        {"idempotency_key": "a" * 65},
    ):
        response = coding.client.post(coding.path() + "/runs", json={**data, **invalid})
        assert response.status_code == 422
    assert totals(engine) == before and coding.draft() == draft


def test_cross_day_request_binding_and_public_run(coding, practice_env):
    engine, _, _ = practice_env
    coding.clock["now"] = datetime(2026, 10, 27, 15, 59, 58)
    data = payload(coding.draft(), "before-midnight")
    original = coding.submit(data=data)
    assert original["local_date"] == "2026-10-27" and original["sequence_no"] == 1
    now = coding.now
    coding.clock["now"] += timedelta(seconds=5)
    saved = coding.save(C, "reference")
    replay = coding.submit(data=data)
    assert replay == original
    for action in ("/runs", "/submissions"):
        reply = coding.client.post(coding.path() + action, json=payload(saved, "before-midnight"))
        assert reply.status_code == 409
    run_data = payload(saved)
    public = coding.submit(run=True, data=run_data)
    assert public == coding.submit(run=True, data=run_data)
    assert public["local_date"] == "2026-10-28" and public["submission_id"] is None
    assert public["sequence_no"] is None and public["kind"] == "run"
    assert public["snapshot_id"] != original["snapshot_id"]
    assert coding.client.post(coding.path() + "/submissions", json=run_data).status_code == 409
    assert totals(engine) == (2, 1, 2, 0, 5)
    assert values(engine, CodingSnapshot)[0].accepted_at == now
    assert coding.get(coding.path() + "/submissions")["items"] == [original]


def test_parallel_retry_and_draft_update(coding, practice_env):
    engine, _, _ = practice_env
    draft = coding.draft()
    endpoint = coding.path()
    request = payload(draft)
    with TestClient(coding.client.app) as second:
        login(second)
        first, repeated = together(
            *(
                lambda cli=cli: cli.post(endpoint + "/submissions", json=request)
                for cli in (coding.client, second)
            )
        )
        assert first.status_code == repeated.status_code == 202
        assert first.json() == repeated.json()
        saved = together(
            *(
                lambda cli=cli, name=name: cli.put(endpoint + "/draft", json=edit(draft, C, name))
                for cli, name in ((coding.client, "reference"), (second, "compile_error"))
            )
        )
        assert sorted(r.status_code for r in saved) == [200, 409]
    assert totals(engine) == (1, 1, 1, 0, 4)
    assert coding.draft() == next(r.json() for r in saved if r.status_code == 200)
    assert values(engine, CodingSnapshot)[0].files == draft["files"]


def test_account_submission_window_and_replay_when_full(coding, practice_env):
    engine, _, _ = practice_env
    draft = coding.draft()
    data = payload(draft)
    first = coding.submit(data=data)
    for _ in range(9):
        coding.submit(run=True, data=payload(draft))
    response = coding.client.post(coding.path() + "/runs", json=payload(draft))
    assert response.status_code == 429
    assert coding.submit(data=data) == first
    assert totals(engine) == (10, 1, 10, 0, 13)
    coding.clock["now"] += timedelta(seconds=61)
    assert coding.submit(data=payload(draft))["sequence_no"] == 2
    assert len(values(engine, CodingAssignment)) == 3


def test_bootstrap_preserves_saved_work_and_scopes_keys_to_account(
    coding, practice_env, monkeypatch
):
    engine, _, _ = practice_env
    saved = coding.save(C, "reference")
    first = coding.submit(data=payload(saved, "same-key"))
    before = totals(engine)
    assert bootstrap(engine, USER, PASSWORD, now=coding.now) == coding.ids
    with pytest.raises(ValueError):
        bootstrap(engine, USER, PASSWORD + "1", now=coding.now)
    with TestClient(coding.client.app) as other:
        register(other, "qa_existing_user")
        with pytest.raises(ValueError):
            bootstrap(engine, "qa_existing_user", PASSWORD, now=coding.now)
    monkeypatch.delenv("LP_CODING_ENABLED")
    with pytest.raises(ValueError):
        bootstrap(engine, "qa_inactive_coding", PASSWORD, now=coding.now)
    monkeypatch.setenv("LP_CODING_ENABLED", "1")
    assert totals(engine) == before and coding.draft() == saved
    assert len(values(engine, CodingAssignment)) == 3
    ids = bootstrap(engine, "qa_second_learner", PASSWORD, now=coding.now)
    with TestClient(coding.client.app) as other:
        login(other, "qa_second_learner")
        second = Trial(other, ids, coding.clock)
        accepted = second.submit(data=payload(second.draft(), "same-key"))
        assert accepted["snapshot_id"] != first["snapshot_id"]
        assert accepted["assignment_id"] != first["assignment_id"]
        assert first["sequence_no"] == accepted["sequence_no"] == 1
        assert second.get(second.path() + "/submissions")["items"] == [accepted]
        assert other.get(f"{ROOT}/submissions/{first['submission_id']}").status_code == 404
    assert coding.get(coding.path() + "/submissions")["items"] == [first]


def test_save_rate_is_shared_across_assignments(coding, practice_env):
    engine, _, _ = practice_env
    for index in range(30):
        coding.save(C, "reference" if index % 2 == 0 else "starter")
    draft = coding.draft(F)
    save = edit(draft, F, "reference")
    assert coding.client.put(coding.path(F) + "/draft", json=save).status_code == 429
    assert coding.draft(F) == draft
    coding.clock["now"] += timedelta(seconds=60)
    assert coding.save(F, "reference")["revision"] == 2
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(CodingDraft)) == 34


def test_malformed_input_is_not_stored_or_echoed(coding, practice_env):
    engine, _, _ = practice_env
    initial = totals(engine)
    marker = b"TEST_PRIVATE_SUBMISSION"
    valid = json.dumps(payload(coding.draft())).encode()
    malformed = [
        b"null",
        b"[]",
        b'{"a":0.1}',
        b'{"a":NaN}',
        b'{"a":"\xff"}',
        b'{"draft_revision":0,' + valid[1:],
        valid.replace(b'"files": {', b'"files": {"src/FrameCache.cpp":"x",'),
        b'{"files":{"src/FrameCache.cpp":"' + marker + b'"}}',
    ]
    headers = {"Content-Type": "application/json"}
    for body in malformed:
        reply = coding.client.post(coding.path() + "/runs", content=body, headers=headers)
        assert reply.status_code == 422 and marker not in reply.content
    reply = coding.client.post(
        coding.path() + "/runs", content=b" " * (128 * 1024) + b"{}", headers=headers
    )
    assert reply.status_code == 413
    assert totals(engine) == initial
