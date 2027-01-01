"""本机工作台的独立回执核验。Windows 调度进程不依赖 Linux 运行时。"""

import hashlib
import json
import re

from app.coding import catalog

if __package__:
    from . import editor_assertions as tests
    from . import m2_audit as rules
else:
    import editor_assertions as tests
    import m2_audit as rules

need = rules.need
TRUSTED = {"original", "reference_driver", "b4_faulty", "b4_reference"}
EXAMPLE = {"HT-C001": "C4", "HT-F001": "F5", "HT-B001": "B2"}
_FIELDS = rules._AUDIT | {"reference_object_sha256", "compiler_message", "terminal", "public_rows"}


def plan(task, kind):
    stages = rules.plan(task, kind)
    if kind == "run":
        stages.insert(stages.index(("run", "public")), ("compile", "example"))
        stages.append(("run", "example"))
    if task == "HT-B001" and kind == "submission":
        # 可信参考驱动独立编译，不与学习者代码或目标文件共享编译目录。
        stages.insert(stages.index(("compile", "b4_reference")), ("object", "reference_driver"))
        stages.remove(("run", "original"))
        stages.insert(stages.index(("run", "public")), ("run", "original"))
    return stages


def public_case(task):
    example = catalog.public_example(task)
    expected = [json.loads(line) for line in example["expected"].splitlines()]
    need(catalog.valid_public_rows(task, expected))
    return (example["input"].strip() + "\n").encode("ascii"), expected


def explanation(evidence):
    fields = (evidence or {}).get("explanation", {})
    keys = ("cause", "scope", "changes", "evidence", "limitations")
    return "pending" if all(fields.get(k, "").strip() for k in keys) else "incomplete"


def _verify_source(request, audit):
    source = request["files"].get(tests.TEST)
    expected = hashlib.sha256(source.encode()).hexdigest() if source is not None else None
    need(audit["learner_source_sha256"] == expected)
    rows = audit["receipts"]
    for name, field in (
        ("learner", "learner_object_sha256"),
        ("reference_driver", "reference_object_sha256"),
    ):
        built = any(r["name"] == name and r["status"] == "ok" for r in rows)
        need(re.fullmatch("[a-f0-9]{64}", audit[field]) if built else audit[field] is None)
    try:
        test = tests.parse_test(source) if source is not None else None
    except tests.InvalidTest as error:
        need(not rows and audit["terminal"] == "invalid_test")
        need(rules.canonical(audit["compile_location"]) == rules.canonical(error.location))
        need(audit["compiler_message"] == catalog.COMPILER_MESSAGES[6])
        return None
    need(rows and audit["terminal"] != "invalid_test")
    return test


def _terminal(request, audit):
    reason = audit["terminal"]
    message, loc = audit["compiler_message"], audit["compile_location"]
    if reason == "invalid_test":
        return "compile_error"
    if reason != "compile_error":
        need(loc is None and message is None)
    if reason is None:
        return None
    last = audit["receipts"][-1]
    need(last["name"] not in TRUSTED and not last["observations"] and not last["failed"])
    if reason == "compile_error":
        need(last["stage"] != "run" and last["exit_code"] == 1)
        need(message in catalog.COMPILER_MESSAGES and message != catalog.COMPILER_MESSAGES[6])
        if loc is not None:
            need(type(loc) is dict and loc.keys() == {"file", "line", "column"})
            need(loc["file"] in request["files"])
            limit = request["files"][loc["file"]].count("\n") + 2
            need(type(loc["line"]) is int and 1 <= loc["line"] <= limit)
            need(type(loc["column"]) is int and 1 <= loc["column"] <= 65536)
    elif reason == "resource_limit":
        need(last["status"] in rules.LIMIT_EXITS)
    else:
        # 提前退出即使为 0，缺少终止标记或完整的测试输出也不能给出通过。
        need(reason == "runtime_error" and last["stage"] == "run")
        need(last["status"] in ("ok", "nonzero"))
    return reason


def _assertions(audit, row, entry, test):
    version = row["name"].removeprefix("b4_")
    count = test["assertions"]
    need(type(entry) is dict)
    failures = entry["failed_assertions"]
    need(type(failures) is list and all(type(i) is int and 1 <= i <= count for i in failures))
    need(failures == sorted(set(failures)))
    if version != "current":
        need(failures == tests.differences(test, tests.replay(test, version)))
    expected = {
        "version": version,
        "assertions": count,
        "failed_assertions": failures,
        "learner_object_sha256": audit["learner_object_sha256"],
    }
    need(rules.canonical(entry) == rules.canonical(expected))
    need(row["observations"] == count)
    need(row["exit_code"] == (int(bool(failures)) if count else 2))
    passed = count and (bool(failures) if version == "faulty" else not failures)
    need(row["failed"] == ([] if passed else ["B4"]))


def _selected(task, name):
    if name == "example":
        return (EXAMPLE[task],)
    return ("B4",) if name.startswith("b4_") else rules._checked(task, name)[0]


def summarize(request, report):
    task, kind, audit = report["task"], report["kind"], report["audit"]
    need(
        type(request) is dict
        and request.keys() == set(rules.IDENTITY) | {"editor", "files", "evidence"}
    )
    need(request["editor"] is True and report["editor"] is True)
    for key in ("job_id", "batch_no", "snapshot_id"):
        need(type(request[key]) is int and request[key] > 0)
    need(
        all(type(request[k]) is type(report[k]) and request[k] == report[k] for k in rules.IDENTITY)
    )
    need(
        catalog.validate_editor(task, request["files"], request["evidence"])
        == report["content_hash"]
    )
    need(
        type(audit) is dict
        and audit.keys() == _FIELDS
        and audit["binding"] == rules.binding(report)
    )
    need(audit["image"] == rules.IMAGE and audit["manifest"] == rules.MANIFEST)
    need(audit["public_manifest"] == rules.PUBLIC_MANIFEST)
    need(rules.canonical(audit["limits"]) == rules.canonical(rules.BUDGETS))
    codes = catalog.checks(task, kind)
    stages = plan(task, kind)
    rows = audit["receipts"]
    need(type(rows) is list and len(rows) <= len(stages))
    seen = set()
    for row, expected in zip(rows, stages):
        rules._verify_receipt(row, expected, seen)
    test = _verify_source(request, audit)
    reason = _terminal(request, audit)
    need(reason or len(rows) == len(stages))
    example = audit["public_rows"]
    if kind != "run" or reason:
        need(example is None)
    else:
        need(catalog.valid_public_rows(task, example))
    need(type(audit["b4"]) is list)
    timings = dict.fromkeys(codes, 0)
    failed = set()
    consumed = 0
    complete = rows[:-1] if reason else rows
    for row in complete:
        name = row["name"]
        if row["stage"] != "run":
            need(row["exit_code"] == 0 and not row["observations"] and not row["failed"])
            continue
        selected = _selected(task, name)
        if name.startswith("b4_"):
            _assertions(audit, row, audit["b4"][consumed], test)
            consumed += 1
        elif name == "example":
            _, expected = public_case(task)
            need(row["observations"] == len(expected) and row["exit_code"] == 0)
            need(row["failed"] == ([] if example == expected else [EXAMPLE[task]]))
        else:
            need(row["observations"] == rules._checked(task, name)[1])
            need(row["failed"] == [key for key in selected if key in row["failed"]])
            expected_exit = int(bool(row["failed"])) if name in ("public", "legacy") else 0
            need(row["exit_code"] == expected_exit)
        failed.update(row["failed"])
        for key in selected:
            timings[key] += row["execution_ms"]
    need(len(audit["b4"]) == consumed)
    need(audit["b5"] == (explanation(request["evidence"]) if "B5" in codes else None))
    if audit["b5"] == "incomplete":
        failed.add("B5")

    # 中途停止时只结算已经收齐的前序要求。其后首项标明中断，其余均未执行。
    stop = len(codes)
    if reason == "compile_error":
        stop = 0
    elif reason:
        pending = {
            key
            for stage, name in stages[len(complete) :]
            if stage == "run"
            for key in _selected(task, name)
        }
        first = next(key for key in codes if key in pending)
        failed.add(first)
        timings[first] += rows[-1]["execution_ms"]
        stop = codes.index(first) + 1
    checks = []
    for index, code in enumerate(codes):
        outcome = "not_run" if index >= stop else ("failed" if code in failed else "passed")
        checks.append(
            {"code": code, "outcome": outcome, "ms": timings[code] if index < stop else 0}
        )
    return reason or ("failed" if failed else "passed"), checks


def verify_editor(request, report):
    try:
        fields = set(rules.IDENTITY) | {"editor", "audit", "verdict", "checks"}
        need(type(report) is dict and report.keys() == fields)
        verdict, checks = summarize(request, report)
        need(report["verdict"] == verdict)
        need(rules.canonical(report["checks"]) == rules.canonical(checks))
    except (LookupError, ValueError, TypeError, RecursionError, OverflowError, StopIteration):
        raise ValueError("invalid_editor_evaluation") from None
    return True
