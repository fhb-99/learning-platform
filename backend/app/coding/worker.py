"""可信队列消费者。业务 API 不导入本模块，执行端只取得一个受控快照。"""

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.coding import catalog, jobs
from app.coding.models import CodingJudgeJob
from app.config import Settings
from app.database import create_db_engine

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_AUDIT = ROOT / "build/verification/coding/m2/worker"
HEARTBEAT = 6
DEADLINE = 480
MAX_REPLY = 128 * 1024
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from judge.isolation.editor_audit import verify_editor  # noqa: E402
from judge.isolation.m2_audit import IDENTITY, verify_audit  # noqa: E402


class NodeFailure(Exception):
    """只传播固定类别。异常中的路径、凭据和子进程输出不得发给学员。"""


def _unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise NodeFailure("duplicate_key")
    return value


def _decode(raw):
    if not raw or len(raw) > MAX_REPLY:
        raise NodeFailure("invalid_size")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if type(data) is not dict:
        raise NodeFailure("invalid_reply")
    return data


def _namespace(engine):
    if (
        os.environ.get("LP_CODING_ENABLED") != "1"
        or engine.url.get_backend_name() != "mysql"
        or not (engine.url.database or "").endswith("_test")
    ):
        raise NodeFailure("disabled")
    with engine.connect() as conn:
        name, server = conn.execute(text("SELECT DATABASE(), @@server_uuid")).one()
        if name != engine.url.database or conn.scalars(
            text("SELECT version_num FROM alembic_version")
        ).all() != ["0005_coding_training"]:
            raise NodeFailure("invalid_database")
    return f"{server}/{name}"


def _owner(namespace, job_id):
    # 不同实例的相同自增 ID 不能互相回收。进程消失后可从数据库重新推导。
    return "m2worker-" + hashlib.sha256(f"{namespace}/{job_id}".encode()).hexdigest()[:20]


def _launch(owner, mode):
    # 无 shell、无可配置执行命令、无凭据继承。目录与脚本均来自本工作树。
    env = {}
    args = []
    if sys.platform == "win32":
        env = {
            key: os.environ[key]
            for key in ("SystemRoot", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "TEMP", "TMP")
            if key in os.environ
        }
        wsl = Path(os.environ["SystemRoot"]) / "System32" / "wsl.exe"
        args = [str(wsl), "--distribution", "Ubuntu-24.04", "--cd", str(ROOT), "--exec"]
    args.extend(
        [
            "/usr/bin/env",
            "-i",
            "PATH=/usr/bin:/bin",
            "HOME=/proc/self",
            "LC_ALL=C.UTF-8",
            "/usr/bin/python3",
            "-E",
            "-s",
            "-B",
            "judge/isolation/evaluate.py",
            "--image",
            catalog.IMAGE,
            "--owner",
            owner,
            mode,
        ]
    )
    return dict(args=args, env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def _recover(owner):
    proc = subprocess.run(
        **_launch(owner, "--recover"), stdin=subprocess.DEVNULL, timeout=18, check=True
    )
    reply = _decode(proc.stdout)
    if (
        set(reply) != {"ok", "recovered"}
        or reply["ok"] is not True
        or type(reply["recovered"]) is not int
        or reply["recovered"] < 0
    ):
        raise NodeFailure("unconfirmed_cleanup")
    return reply["recovered"]


def recover(engine: Engine):
    """只按后端已经标记失联或中断的作业标识回收，不清理其他节点的容器。"""
    namespace = _namespace(engine)
    jobs.expire_leases(engine)
    ids = jobs.expired_predecessors(engine)
    return {"checked": len(ids), "recovered": sum(_recover(_owner(namespace, i)) for i in ids)}


def _transfer(process, payload):
    # 传完后保持管道，WSL 每阶段用管道判断业务进程是否仍在。
    process.stdin.write(payload)
    process.stdin.flush()
    return process.stdout.read(MAX_REPLY + 1)


def _execute(engine, request, token, owner):
    expires = time.monotonic() + DEADLINE
    launch = _launch(owner, "--watch-parent")
    fields = set(IDENTITY) | {"files", "evidence"}
    if "editor" in request:
        # 授权只能由可信队列消费者确认，单靠输入里的布尔量不能打开工作台模式。
        if request["editor"] is not True or not jobs.is_editor_job(engine, request["job_id"]):
            raise NodeFailure("editor_disabled")
        launch["args"].append("--editor")
        fields.add("editor")
    if request.keys() != fields:
        raise NodeFailure("invalid_claim")
    payload = json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
    with subprocess.Popen(**launch, stdin=subprocess.PIPE) as proc:
        with ThreadPoolExecutor(max_workers=1) as pool:
            transfer = pool.submit(_transfer, proc, payload)
            try:
                while True:
                    remaining = expires - time.monotonic()
                    if remaining <= 0:
                        raise NodeFailure("node_timeout")
                    try:
                        output = transfer.result(timeout=min(HEARTBEAT, remaining))
                        break
                    except TimeoutError:
                        if not jobs.heartbeat(engine, request["job_id"], token):
                            raise NodeFailure("lost_lease")
                if len(output) > MAX_REPLY or proc.wait(timeout=5) != 0:
                    raise NodeFailure("node_failed")
            finally:
                # 即使数据库暂时失联，也先通知执行端停止继续分派。
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                if proc.poll() is None:
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=8)
    return _decode(output)


def _verify(request, report):
    if any(
        type(report.get(k)) is not type(request[k]) or report[k] != request[k] for k in IDENTITY
    ):
        raise NodeFailure("identity_mismatch")
    editor = request.get("editor") is True
    verified = verify_editor(request, report) if editor else verify_audit(report)
    if verified is not True:
        raise NodeFailure("invalid_receipts")
    audit = report["audit"]
    if not editor and request["task"] == "HT-B001":
        source = request["files"]["tests/learner_tests.cpp"].encode("utf8")
        if audit["learner_source_sha256"] != hashlib.sha256(source).hexdigest():
            raise NodeFailure("learner_test_mismatch")
        if request["kind"] == "submission":
            expected = "pending" if request["evidence"] else "incomplete"
            if audit["b5"] != expected:
                raise NodeFailure("evidence_mismatch")
    payload = {k: v for k, v in report.items() if k not in ("audit", "editor")}
    if audit["compile_location"] is not None:
        payload["location"] = audit["compile_location"]
    if editor and audit["compiler_message"] is not None:
        payload["compiler_message"] = audit["compiler_message"]
    if editor and audit["public_rows"] is not None:
        payload["public_rows"] = audit["public_rows"]
    return payload


def _audit_directory(path):
    path = Path(path).absolute()
    if path.resolve() != path or not path.is_relative_to(ROOT / "build"):
        raise NodeFailure("invalid_audit_path")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_audit(directory, owner, report):
    # 已检查字段白名单以及清理回执。持久化失败时不结算通过。
    path = directory / f"{owner}.json"
    if path.is_file():
        # 同一测试库清空重建后可能从 1 重新编号，旧回执不能被覆盖。
        path = directory / f"{owner}-{secrets.token_hex(8)}.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")
    return path.name


def run_one(engine: Engine, *, audit_dir=DEFAULT_AUDIT):
    directory = _audit_directory(audit_dir)
    namespace = _namespace(engine)
    claim = jobs.claim(engine)
    if claim is None:
        return None
    token = claim.pop("lease_token")
    job_id = claim["job_id"]
    owner = _owner(namespace, job_id)
    response = {k: claim[k] for k in ("job_id", "snapshot_id", "batch_no", "task", "kind")}
    response["owner"] = owner
    try:
        for previous in jobs.expired_predecessors(engine, job_id):
            _recover(_owner(namespace, previous))
            if not jobs.heartbeat(engine, job_id, token):
                raise NodeFailure("lost_lease")
        editor = claim.get("editor") is True
        validate = catalog.validate_editor if editor else catalog.validate
        if validate(claim["task"], claim["files"], claim["evidence"]) != claim["content_hash"]:
            raise NodeFailure("modified_snapshot")
        report = _execute(engine, claim, token, owner)
        decision = _verify(claim, report)
        if editor and not jobs.is_editor_job(engine, job_id):
            raise NodeFailure("editor_disabled")
        response["audit_file"] = _write_audit(directory, owner, report)
        consumed = jobs.settle(engine, job_id, token, decision)
    except (
        NodeFailure,
        ValueError,
        LookupError,
        OSError,
        SQLAlchemyError,
        subprocess.SubprocessError,
        RecursionError,
    ):
        # 容器状态无法确认时禁止给出成绩；以后重评前仍会复核该批次的残留。
        try:
            _recover(owner)
        except (NodeFailure, ValueError, OSError, subprocess.SubprocessError):
            response["cleanup_pending"] = True
        consumed = jobs.interrupt(engine, job_id, token)
    if not consumed:
        return {**response, "status": "stale", "verdict": None}
    with Session(engine) as db:
        job = db.get(CodingJudgeJob, job_id)
        return {**response, "status": job.status, "verdict": job.verdict}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--once", action="store_true", help="最多处理一项")
    modes.add_argument("--recover", action="store_true", help="复核已中断作业的独占容器")
    parser.add_argument("--audit-dir", type=Path, default=DEFAULT_AUDIT)
    options = parser.parse_args()
    try:
        engine = create_db_engine(Settings().database_url.get_secret_value())
        try:
            if options.recover:
                print(json.dumps(recover(engine)))
                return 0
            while True:
                result = run_one(engine, audit_dir=options.audit_dir)
                if result is not None or options.once:
                    print(json.dumps(result or {"status": "idle"}), flush=True)
                if options.once:
                    return 0 if not result or result["status"] == "finished" else 2
                if result is None:
                    time.sleep(1)
        finally:
            engine.dispose()
    except KeyboardInterrupt:
        return 130
    except (NodeFailure, ValueError, OSError, SQLAlchemyError, subprocess.SubprocessError):
        print("受控节点不可用，请核对测试库、开关、迁移和运行环境。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
