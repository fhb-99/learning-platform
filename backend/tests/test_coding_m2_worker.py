"""在真实队列边界替换节点执行，复核回执、落盘失败和回收流程。"""

import json
import tempfile
from datetime import timedelta
from importlib import import_module
from pathlib import Path
from uuid import uuid4

import pytest
from test_coding_m2 import ROOT, C, totals, values
from test_coding_m2 import coding as coding

from app.coding import catalog, jobs, worker
from app.coding.models import CodingJudgeJob

pytestmark = pytest.mark.integration
# 由 worker 注册仓库根目录。直接从 backend 运行时不会预先加入 judge。
m2_audit = import_module("judge.isolation.m2_audit")


@pytest.fixture
def isolated_node(monkeypatch, coding):
    work = Path(__file__).resolve().parents[2] / "build" / "verification" / "coding" / "m2" / "qa"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as folder:
        recovered = []
        monkeypatch.setattr(jobs, "_time", lambda now: now or coding.now)
        monkeypatch.setattr(worker, "_recover", lambda owner: recovered.append(owner) or 0)
        yield Path(folder), recovered


def _receipt(phase, name, count):
    return {
        "stage": phase,
        "name": name,
        "job": uuid4().hex,
        "status": "ok",
        "exit_code": 0,
        "cleanup": True,
        "elapsed_ms": 3,
        "preparation_ms": 1,
        "execution_ms": 2,
        "observations": count,
        "failed": [],
    }


def _reference_reply(engine, request, token, owner):
    # 只模拟传输层的 C 题回执，使用产品校验器逐项复核。
    assert request["task"] == C and token and owner
    assert set(request) == set(m2_audit.IDENTITY) | {"files", "evidence"}
    assert token not in str(request)
    formal = request["kind"] == "submission"
    rows = [_receipt("compile", "public", 0)]
    if formal:
        rows.append(_receipt("compile", "business", 0))
    rows.append(_receipt("run", "public", 4))
    if formal:
        for name, count in zip(("C1", "C2", "C3", "C4"), (5, 3, 5, 1), strict=True):
            rows.append(_receipt("run", name, count))
    response = {
        **{k: request[k] for k in m2_audit.IDENTITY},
        "verdict": "passed",
        "checks": [
            {"code": code, "outcome": "passed", "ms": 4 if formal else 2}
            for code in ("C1", "C2", "C3", "C4")
        ],
        "audit": {
            "receipts": rows,
            "image": catalog.IMAGE,
            "manifest": m2_audit.MANIFEST,
            "public_manifest": m2_audit.PUBLIC_MANIFEST,
            "limits": m2_audit.BUDGETS,
            "b4": [],
            "b5": None,
            "compile_location": None,
            "learner_source_sha256": None,
            "learner_object_sha256": None,
        },
    }
    response["audit"]["binding"] = m2_audit.binding(response)
    return response


def test_worker_rejects_unsafe_directory_and_never_overwrites_audit(
    coding, practice_env, isolated_node, monkeypatch
):
    engine, _, _ = practice_env
    folder, recovered = isolated_node
    coding.save(C, "reference")
    accepted = coding.submit(run=True)
    (job,) = values(engine, CodingJudgeJob)
    owner = worker._owner(worker._namespace(engine), job.id)
    original = folder / f"{owner}.json"
    original.write_bytes(b"previous audit")
    monkeypatch.setattr(worker, "_execute", _reference_reply)
    with monkeypatch.context() as scoped:
        # 改用独立的虚拟项目根，确保反例全程不碰实际交付目录。
        scoped.setattr(worker, "ROOT", folder)
        for path in (folder, folder / "build" / "../outside"):
            with pytest.raises(worker.NodeFailure):
                worker.run_one(engine, audit_dir=path)
    assert values(engine, CodingJudgeJob)[0].status == "queued"
    result = worker.run_one(engine, audit_dir=folder)
    assert result["status"] == "finished" and not recovered
    assert result["owner"] == owner and original.read_bytes() == b"previous audit"
    assert Path(result["audit_file"]).name == result["audit_file"] != original.name
    path = folder / result["audit_file"]
    receipt = json.loads(path.read_text(encoding="utf8"))
    assert receipt["snapshot_id"] == accepted["snapshot_id"]
    assert "files" not in str(receipt) and "lease_token" not in str(receipt)
    assert coding.get(f"{ROOT}/runs/{accepted['run_id']}")["verdict"] == "passed"
    assert worker.run_one(engine, audit_dir=folder) is None


def test_broken_receipts_never_create_a_result_or_audit(
    coding, practice_env, isolated_node, monkeypatch
):
    engine, _, _ = practice_env
    folder, recovered = isolated_node
    coding.save(C, "reference")
    for alter in (
        lambda r: r.update(job_id=r["job_id"] + 1),
        lambda r: r.update(checks=[]),
        lambda r: r["audit"]["receipts"].pop(),
        lambda r: r["audit"]["receipts"][-1].update(cleanup=False),
        lambda r: r["audit"]["receipts"][-1].update(observations=0),
        lambda r: r["audit"]["receipts"][-1].update(failed=["C4"]),
        lambda r: r["audit"].update(image="sha256:" + "a" * 64),
        lambda r: r["audit"].update(log="private-node-message"),
    ):

        def altered(*args):
            response = _reference_reply(*args)
            alter(response)
            # 更新关联值，证明校验不仅依赖摘要是否一致。
            response["audit"]["binding"] = m2_audit.binding(response)
            return response

        monkeypatch.setattr(worker, "_execute", altered)
        accepted = coding.submit()
        result = worker.run_one(engine, audit_dir=folder)
        assert result["status"] == "interrupted" and result["verdict"] is None
        assert "audit_file" not in result and result["owner"] == recovered[-1]
        view = coding.get(f"{ROOT}/submissions/{accepted['submission_id']}")
        assert (
            not view["is_effective"]
            and view["checks"] == []
            and "private-node-message" not in str(view)
        )
        coding.clock["now"] += timedelta(seconds=61)
    assert list(folder.iterdir()) == []
    assert totals(engine)[:4] == (8, 8, 8, 0)
    assert coding.get(coding.path())["effective_attempts"] == 0


def test_audit_storage_failure_then_original_retry(
    coding, practice_env, isolated_node, monkeypatch
):
    engine, _, _ = practice_env
    folder, recovered = isolated_node
    coding.save(C, "reference")
    original = coding.submit()
    monkeypatch.setattr(worker, "_execute", _reference_reply)

    def unavailable(*args):
        raise OSError("synthetic storage failure")

    with monkeypatch.context() as scoped:
        scoped.setattr(worker, "_write_audit", unavailable)
        refused = worker.run_one(engine, audit_dir=folder)
    assert refused["status"] == "interrupted" and refused["owner"] == recovered[0]
    assert totals(engine)[:4] == (1, 1, 1, 0)
    response = coding.client.post(f"{ROOT}/submissions/{original['submission_id']}/retry")
    assert response.status_code == 202 and response.json()["batch_no"] == 2
    finished = worker.run_one(engine, audit_dir=folder)
    assert finished["status"] == "finished" and finished["verdict"] == "passed"
    assert (
        finished["snapshot_id"] == original["snapshot_id"] and finished["owner"] != refused["owner"]
    )
    assert recovered == [refused["owner"]] * 2 and totals(engine)[:4] == (1, 1, 2, 4)


def test_recover_only_handles_expired_batches(coding, practice_env, isolated_node):
    engine, _, _ = practice_env
    _, recovered = isolated_node
    snapshots = [coding.submit() for _ in range(2)]
    first = jobs.claim(engine)
    coding.clock["now"] += timedelta(seconds=10)
    second = jobs.claim(engine)
    assert worker.recover(engine) == {"checked": 0, "recovered": 0} and recovered == []
    coding.clock["now"] += timedelta(seconds=20)
    assert worker.recover(engine) == {"checked": 1, "recovered": 0}
    assert recovered == [worker._owner(worker._namespace(engine), first["job_id"])]
    jobs_seen = values(engine, CodingJudgeJob)
    assert [job.status for job in jobs_seen] == ["interrupted", "running", "queued"]
    assert jobs_seen[1].id == second["job_id"]
    assert jobs_seen[2].snapshot_id == snapshots[0]["snapshot_id"] and jobs_seen[2].batch_no == 2
    assert not jobs.expire_leases(engine)
