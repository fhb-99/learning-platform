"""核对可信节点回执。学习端只使用公开要求和服务端生成的诊断。"""

from app.coding import catalog
from app.coding.models import CodingTestResult

# 诊断不能直接透传编译输出、隐藏输入、节点异常或原始报告。
_RULES = {
    "C1": "核对写入顺序和满容量后的淘汰顺序",
    "C2": "核对空查询、重复读取和各字段",
    "C3": "核对重复清空及再次写入后的容量",
    "C4": "核对容量为一时缓存及录像端的实收帧",
    "F1": "核对不同通道的数据是否相互独立",
    "F2": "核对各通道是否独立限长",
    "F3": "核对指定通道清空及未知位置的行为",
    "F4": "核对旧调用方及无参接口对通道一的兼容性",
    "F5": "核对录像端的实收通道、帧顺序和字段",
    "B1": "补齐复现顺序、观察位置与实际结果",
    "B2": "核对修复后不同顺序和容量下的历史帧",
    "B3": "检查原有单路、清空和未知通道行为",
    "B4": "补测须在原故障版发现目标错误，并在正确实现上通过",
    "B5": "补齐根因、影响、修改、验证依据和未覆盖环境",
}
_VERDICTS = {
    "passed": "本次检查全部通过",
    "failed": "存在未通过的要求，请按检查项复核",
    "compile_error": "编译失败，后续检查未执行",
    "runtime_error": "程序运行异常，后续检查停止",
    "resource_limit": "程序超过资源上限，后续检查停止",
}
_STATES = {
    "queued": "已受理，正在排队",
    "running": "评测中",
    "interrupted": "评测异常，本批次不计入正式尝试",
}


def identity(job, snapshot, task):
    return {
        "job_id": job.id,
        "snapshot_id": snapshot.id,
        "batch_no": job.batch_no,
        "task": task,
        "kind": snapshot.kind,
        "content_hash": snapshot.content_hash,
    }


def valid(report, job, snapshot, task, *, editor=False) -> bool:
    if type(report) is not dict:
        return False
    expected = identity(job, snapshot, task)
    # JSON 的 true、1.0 在 Python 中可与 1 相等，不能当作同一编号。
    for key, value in expected.items():
        if type(report.get(key)) is not type(value) or report[key] != value:
            return False
    verdict = report.get("verdict")
    if type(verdict) is not str or verdict not in _VERDICTS:
        return False
    keys = expected.keys() | {"verdict", "checks"}
    if "public_rows" in report:
        rows = report["public_rows"]
        if (
            not editor
            or snapshot.kind != "run"
            or verdict not in ("passed", "failed")
            or not catalog.valid_public_rows(task, rows)
        ):
            return False
        if (
            verdict == "passed"
            and catalog.format_public_rows(rows) != catalog.public_example(task)["expected"]
        ):
            return False
        keys.add("public_rows")
    if "compiler_message" in report:
        if (
            verdict != "compile_error"
            or report["compiler_message"] not in catalog.COMPILER_MESSAGES
        ):
            return False
        keys.add("compiler_message")
    if "location" in report:
        location = report["location"]
        if verdict != "compile_error" or not valid_location(location, snapshot.files):
            return False
        if location["line"] > snapshot.files[location["file"]].count("\n") + 2:
            return False
        keys.add("location")
    checks = report.get("checks")
    codes = catalog.checks(task, snapshot.kind)
    if set(report) != keys or type(checks) is not list or not codes or len(checks) != len(codes):
        return False

    outcomes = []
    for item, code in zip(checks, codes, strict=True):
        if type(item) is not dict or set(item) != {"code", "outcome", "ms"}:
            return False
        if item["code"] != code or type(item["ms"]) is not int or not 0 <= item["ms"] < 2**31:
            return False
        if item["outcome"] not in ("passed", "failed", "not_run"):
            return False
        outcomes.append(item["outcome"])

    if verdict == "passed":
        return all(value == "passed" for value in outcomes)
    if verdict == "compile_error":
        return all(value == "not_run" for value in outcomes)
    if verdict == "failed":
        return "failed" in outcomes and "not_run" not in outcomes
    # 运行故障或超限必须有明确失败位置，其后只能是未执行项。
    while outcomes and outcomes[-1] == "not_run":
        outcomes.pop()
    return bool(outcomes) and outcomes[-1] == "failed" and "not_run" not in outcomes


def valid_location(location, editable):
    if type(location) is not dict or set(location) != {"file", "line", "column"}:
        return False
    path = location["file"]
    return (
        type(path) is str
        and path in editable
        and type(location["line"]) is int
        and 0 < location["line"] <= 16386
        and type(location["column"]) is int
        and 0 < location["column"] <= 65536
    )


def _explain(code, outcome, verdict, kind):
    if outcome == "not_run":
        return "因编译失败未执行" if verdict == "compile_error" else "因前序运行中止未执行"
    if outcome == "passed":
        return "说明已填写，文字内容待人工复核" if code == "B5" else "通过"
    if verdict in ("runtime_error", "resource_limit"):
        return _VERDICTS[verdict]
    if code == "B4" and kind == "run":
        return "检查当前实现下的补测是否实际执行并通过"
    return _RULES[code]


def results(job, report):
    for index, item in enumerate(report["checks"]):
        code, outcome = item["code"], item["outcome"]
        diagnostic = _explain(code, outcome, job.verdict, job.kind)
        usage = {"ms": item["ms"]}
        if index == 0:
            for key in ("location", "compiler_message", "public_rows"):
                if key in report:
                    usage[key] = report[key]
        yield CodingTestResult(
            job_id=job.id,
            requirement_code=code,
            check_code=code,
            stage=job.kind,
            outcome=outcome,
            resource_usage=usage,
            diagnostic=diagnostic,
            not_run_reason=diagnostic if outcome == "not_run" else None,
        )


def public_report(snapshot, submission, job, task, version, rows):
    checks = [
        {
            "code": row.requirement_code,
            "outcome": row.outcome,
            "ms": row.resource_usage.get("ms"),
            "diagnostic": _explain(row.requirement_code, row.outcome, job.verdict, job.kind),
        }
        for row in rows
    ]
    location = None
    compiler_message = None
    public_example = None
    if snapshot.kind == "run" and job.verdict in ("passed", "failed") and rows:
        observations = rows[0].resource_usage.get("public_rows")
        if catalog.valid_public_rows(task, observations):
            public_example = {
                **catalog.public_example(task),
                "actual": catalog.format_public_rows(observations),
            }
    if job.verdict == "compile_error" and rows:
        value = rows[0].resource_usage.get("location")
        if valid_location(value, catalog.EDITABLE.get(task, ())):
            location = value
        message = rows[0].resource_usage.get("compiler_message")
        if message in catalog.COMPILER_MESSAGES:
            compiler_message = message
    end = job.started_at or job.finished_at
    waiting = int((end - job.queued_at).total_seconds()) if end else None
    elapsed = None
    if job.started_at and job.finished_at:
        elapsed = int((job.finished_at - job.started_at).total_seconds())
    return {
        "assignment_id": snapshot.assignment_id,
        "task": task,
        "task_version_id": snapshot.task_version_id,
        "version": version,
        "kind": snapshot.kind,
        "snapshot_id": snapshot.id,
        "submission_id": job.submission_id,
        "run_id": snapshot.id if snapshot.kind == "run" else None,
        "sequence_no": submission.sequence_no if submission else None,
        "draft_revision": snapshot.draft_revision,
        "content_hash": snapshot.content_hash,
        "accepted_at": snapshot.accepted_at,
        "local_date": snapshot.local_date,
        "batch_no": job.batch_no,
        "status": job.status,
        "verdict": job.verdict,
        "is_effective": job.is_effective,
        "queued_at": job.queued_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "queue_seconds": waiting,
        "execution_seconds": elapsed,
        "diagnostic": _VERDICTS[job.verdict] if job.status == "finished" else _STATES[job.status],
        "location": location,
        "compiler_message": compiler_message,
        "public_example": public_example,
        "checks": checks,
    }
