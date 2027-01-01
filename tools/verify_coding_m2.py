"""在已启动的本机 M2 测试服务上复验三份全新分派。会提交 9 次、试跑 1 次。"""

import argparse
import getpass
import json
import os
import re
import sys
import time
import warnings
from pathlib import Path
from uuid import uuid4

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import httpx  # noqa: E402

from app.coding import catalog  # noqa: E402

# 正式按要求编号顺序核对。B 的公开试跑只含 B2、B3、B4。
OUTCOMES = {"P": "passed", "F": "failed", "-": "not_run"}
CASES = {
    "HT-C001": [
        ("starter", "submission", "failed", "FFFF"),
        ("compile_error", "submission", "compile_error", "----"),
        ("runtime_error", "submission", "runtime_error", "F---"),
        ("resource_limit", "submission", "resource_limit", "F---"),
        ("reference", "submission", "passed", "PPPP"),
    ],
    "HT-F001": [
        ("shared_capacity", "submission", "failed", "PFPPF"),
        ("reference", "submission", "passed", "PPPPP"),
    ],
    "HT-B001": [
        ("single", "run", "passed", "PPP"),
        ("single", "submission", "failed", "PPPFP"),
        ("cross", "submission", "passed", "PPPPP"),
    ],
}


class VerificationError(Exception):
    """只向调用者返回本地定义的步骤名称。"""


def require(condition):
    if not condition:
        raise VerificationError


def expect(row, **fields):
    for name, value in fields.items():
        require(type(row[name]) is type(value) and row[name] == value)


def identifier(number):
    require(type(number) is int and 0 < number < 2**31)
    return number


def request(client, method, path, body=None, status=200):
    reply = client.request(method, path, json=body)
    require(reply.status_code == status)
    if status != 204:
        data = reply.json()
        require(type(data) is dict)
        return data


def check_state(client, task, assignment, version, revision, history, run_id):
    path = f"coding/assignments/{assignment}"
    state = request(client, "GET", path)
    complete = bool(history and history[-1]["verdict"] == "passed")
    expect(
        state,
        assignment_id=assignment,
        task=task,
        version=1,
        round_no=1,
        task_version_id=version,
        draft_revision=revision,
        effective_attempts=len(history),
        status="completed" if complete else "active",
        latest_run_id=run_id,
        first_status="settled" if history else "none",
        first_verdict=history[0]["verdict"] if history else None,
        latest_submission_id=history[-1]["submission_id"] if history else None,
    )
    require(bool(state["completed_at"]) == complete)
    expect(request(client, "GET", path + "/submissions"), items=history)


def check_draft(draft, assignment, version, revision, task, sample):
    expect(
        draft,
        assignment_id=assignment,
        task_version_id=version,
        revision=revision,
        content_hash=catalog.validate(task, **sample),
        **sample,
    )


def evaluate(client, path, identity, revision, sample, sequence, verdict, marks):
    kind = identity["kind"]
    task = identity["task"]
    submission = kind == "submission"
    payload = dict(
        task_version_id=identity["task_version_id"],
        draft_revision=revision,
        idempotency_key=uuid4().hex,
        **sample,
    )
    accepted = request(client, "POST", f"{path}/{kind}s", payload, 202)
    snapshot = identifier(accepted["snapshot_id"])
    identifier_to_read = identifier(accepted[kind + "_id"])
    expected = dict(
        **identity,
        version=1,
        batch_no=1,
        snapshot_id=snapshot,
        submission_id=identifier_to_read if submission else None,
        run_id=None if submission else snapshot,
        sequence_no=sequence,
        draft_revision=revision,
        content_hash=catalog.validate(task, **sample),
    )
    expect(accepted, **expected, status="queued", verdict=None, is_effective=False, checks=[])
    report_path = f"coding/{kind}s/{identifier_to_read}"
    deadline = time.monotonic() + 540
    while time.monotonic() < deadline:
        report = request(client, "GET", report_path)
        expect(
            report,
            **expected,
            accepted_at=accepted["accepted_at"],
            local_date=accepted["local_date"],
        )
        if report["status"] == "finished":
            break
        require(report["status"] in ("queued", "running"))
        expect(report, verdict=None, is_effective=False, checks=[])
        time.sleep(1)
    else:
        raise VerificationError
    expect(report, verdict=verdict, is_effective=submission)
    codes = (
        ("B2", "B3", "B4")
        if not submission
        else tuple(f"{task[3]}{n + 1}" for n in range(len(marks)))
    )
    for row, code, mark in zip(report["checks"], codes, marks, strict=True):
        require(set(row) == {"code", "outcome", "ms", "diagnostic"})
        expect(row, code=code, outcome=OUTCOMES[mark])
        require(type(row["ms"]) is int and row["ms"] >= 0)
        if code == "B5":
            require("待人工复核" in row["diagnostic"])
    if verdict == "compile_error":
        location = report["location"]
        require(location["file"] in sample["files"])
        identifier(location["line"])
        identifier(location["column"])
    return report


def verify(port, username, assignments, *, transport=None):
    """仅访问本机 HTTP。测试可注入 MockTransport 并替换 getpass.getpass。"""
    step = "开关、参数或固定材料"
    try:
        require(os.environ.get("LP_CODING_ENABLED") == "1")
        require(type(port) is int and 1 <= port <= 65535)
        require(re.fullmatch("[a-z][a-z0-9_]{2,31}", username))
        require(transport is None or isinstance(transport, httpx.MockTransport))
        targets = dict(zip(CASES, map(identifier, assignments), strict=True))
        require(len(set(targets.values())) == 3)
        samples = {
            task: {
                name: catalog.profile(task, name) for name in {"starter", *(c[0] for c in cases)}
            }
            for task, cases in CASES.items()
        }
        step = "受控账号登录"
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("专用测试账号密码 ")
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1/",
            timeout=10,
            trust_env=False,
            follow_redirects=False,
            transport=transport,
            headers={"X-Requested-With": "learning-platform"},
        ) as client:
            user = request(client, "POST", "auth/login", dict(username=username, password=password))
            del password
            expect(user, username=username, is_admin=False)
            client.headers["X-CSRF-Token"] = user["csrf_token"]
            try:
                # 必须全部只读预检通过，才允许第一笔改稿或受理。
                versions = {}
                for task, assignment in targets.items():
                    step = f"{task} 初始分派"
                    draft = request(client, "GET", f"coding/assignments/{assignment}/draft")
                    version = identifier(draft["task_version_id"])
                    check_draft(draft, assignment, version, 1, task, samples[task]["starter"])
                    check_state(client, task, assignment, version, 1, [], None)
                    versions[task] = version
                require(len(set(versions.values())) == 3)
                results = []
                for task, assignment in targets.items():
                    version = versions[task]
                    path = f"coding/assignments/{assignment}"
                    previous, revision, history, run_id = "starter", 1, [], None
                    for name, kind, verdict, marks in CASES[task]:
                        step = f"{task} {name} {kind}"
                        sample = samples[task][name]
                        if name != previous:
                            body = dict(task_version_id=version, base_revision=revision, **sample)
                            draft = request(client, "PUT", path + "/draft", body)
                            previous, revision = name, revision + 1
                            check_draft(draft, assignment, version, revision, task, sample)
                        identity = dict(
                            task=task, kind=kind, assignment_id=assignment, task_version_id=version
                        )
                        sequence = len(history) + 1 if kind == "submission" else None
                        report = evaluate(
                            client, path, identity, revision, sample, sequence, verdict, marks
                        )
                        if kind == "submission":
                            history.append(report)
                        else:
                            run_id = report["run_id"]
                        check_state(client, task, assignment, version, revision, history, run_id)
                        results.append(
                            dict(
                                task=task,
                                sample=name,
                                kind=kind,
                                verdict=verdict,
                                checks={row["code"]: row["outcome"] for row in report["checks"]},
                            )
                        )
                step = "会话退出"
            finally:
                request(client, "POST", "auth/logout", status=204)
        return {
            "ok": True,
            "steps": results,
            "submissions": 9,
            "runs": 1,
            "completed": 3,
            "B5": "文字待人工复核",
        }
    except Exception:
        raise VerificationError(f"{step}复验失败，已停止。") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--username", required=True)
    parser.add_argument("--assignments", required=True, nargs=3, type=int, metavar=("C", "F", "B"))
    args = parser.parse_args()
    try:
        result = verify(args.port, args.username, args.assignments)
    except VerificationError as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
