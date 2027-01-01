"""M2 受控报告复核。仅使用标准库，让 Windows 调度进程与 WSL 节点分别验收。"""

import hashlib
import json
import re

IDENTITY = ("job_id", "snapshot_id", "batch_no", "content_hash", "task", "kind")
MANIFEST = "b5d7282c4b21ae29c4502d69b6dce8888e77ff1431f1c91cfaa0659c32e30837"
PUBLIC_HASHES = {
    "HT-C001": "4b553634cc57cb8007504ecc33653762c202f585b3cba37dd06f49bb663b13a3",
    "HT-F001": "dee1c11aa50ba493361712ae788d3672339da4f362602070973b2ab9fc0c3d34",
    "HT-B001": "9c241b7f37bb174be0c1661d9aa60dfd916b5cf267362e14cb9be48ddc11fd9e",
    "legacy": "5f87d06bb6f6aa768190758841e5a96ab73790d2675f0f5399773af2993ba814",
}
# 仅允许空模板、单路和跨路三份审核过的学习测试。
LEARNERS = {
    "254291720c229e9adb843230dcea84924fce309815700c3f808a20467ae8065f": 0,
    "c96b16ccd0f41c9060a4a35a03a7e6b681f4a0517ca23ee70abc2888c1b2555d": 1,
    "db0257f165f8556874921f9a5889cdb9aa60fe943f7ef67392f295476bbdf020": 2,
}
PUBLIC = {
    "HT-C001": ("C1", "C2", "C3", "C4"),
    "HT-F001": ("F1", "F2", "F3", "F4", "F5"),
    "HT-B001": ("B2", "B3"),
}
LEGACY = {"HT-F001": "F4", "HT-B001": "B3"}
PRIVATE = {
    "HT-C001": {"C1": ("C1", 5), "C2": ("C2", 3), "C3": ("C3", 5), "C4": ("C4", 1)},
    "HT-F001": {
        "F1": ("F1", 5),
        "F2": ("F2", 9),
        "F2_one": ("F2", 6),
        "F3": ("F3", 10),
        "F4": ("F4", 13),
        "F5": ("F5", 17),
    },
    "HT-B001": {
        "replay": ("B2", 3),
        "reordered": ("B2", 8),
        "capacity_one": ("B2", 6),
        "regression": ("B3", 15),
    },
}
COMPILE = dict(
    wall_s=20, cpu_s=12, cpus=1.0, memory_mb=512, pids=32, tmp_mb=64, output_bytes=1048576
)
RUN = dict(wall_s=5, cpu_s=2, cpus=1.0, memory_mb=128, pids=16, tmp_mb=16, output_bytes=65536)
BUDGETS = {"compile": COMPILE, "object": COMPILE, "run": RUN}
LIMIT_EXITS = {"timeout": None, "output_limit": None, "cpu_limit": 152, "memory_limit": 137}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


PUBLIC_MANIFEST = digest([PUBLIC_HASHES, LEARNERS])


def need(condition):
    if not condition:
        raise ValueError("invalid_evaluation")


def binding(report):
    # 关联同一批次的输入身份与整条收据链，防止误用上一批的阶段记录。
    identity = {key: report[key] for key in IDENTITY}
    evidence = {k: v for k, v in report["audit"].items() if k != "binding"}
    return digest([identity, evidence])


def plan(task, kind):
    """分别列出编译、执行的完整有序清单，未列入的作业无权贡献结论。"""
    formal = kind == "submission"
    builds = [("compile", "public")]
    runs = ["public"]
    if task in LEGACY:
        builds.append(("compile", "legacy"))
        runs.append("legacy")
    if formal:
        builds.append(("compile", "business"))
        if task == "HT-B001":
            builds.append(("compile", "original"))
            runs.append("original")
        runs.extend(PRIVATE[task])
    if task == "HT-B001":
        builds.append(("object", "learner"))
        for version in ("faulty", "reference", "current") if formal else ("current",):
            builds.append(("compile", "b4_" + version))
            runs.append("b4_" + version)
    return builds + [("run", name) for name in runs]


def _requirements(task, kind):
    if task == "HT-B001":
        return ("B1", "B2", "B3", "B4", "B5") if kind == "submission" else ("B2", "B3", "B4")
    return PUBLIC[task]


def _checked(task, name):
    if name == "public":
        return PUBLIC[task], len(PUBLIC[task])
    if name == "legacy":
        return (LEGACY[task],), 1
    if name == "original":
        return ("B1",), 3
    code, count = PRIVATE[task][name]
    return (code,), count


def _b4(name, total):
    version = name.removeprefix("b4_")
    target_hit = version == "faulty" and total == 2
    failed = [2] if target_hit else []
    expected = {"version": version, "assertions": total, "failed_assertions": failed}
    passed = total > 0 and (version != "faulty" or target_hit)
    return expected, (2 if not total else int(target_hit)), ([] if passed else ["B4"])


IMAGE = "sha256:bea004d2823baf7ac5efdb7d867bd1a593015d127690dd82e2665fee6b31dde6"
_AUDIT = {
    "image",
    "manifest",
    "public_manifest",
    "limits",
    "binding",
    "receipts",
    "b4",
    "b5",
    "learner_source_sha256",
    "learner_object_sha256",
    "compile_location",
}
_RECEIPT = {
    "name",
    "stage",
    "job",
    "status",
    "exit_code",
    "cleanup",
    "elapsed_ms",
    "execution_ms",
    "preparation_ms",
    "observations",
    "failed",
}


def _verify_receipt(row, expected, seen):
    need(type(row) is dict and row.keys() == _RECEIPT)
    need((row["stage"], row["name"]) == expected and row["cleanup"] is True)
    need(re.fullmatch("[0-9a-f]{32}", row["job"]) and row["job"] not in seen)
    seen.add(row["job"])
    for key in ("elapsed_ms", "execution_ms", "preparation_ms", "observations"):
        need(type(row[key]) is int and row[key] >= 0)
    need(row["execution_ms"] + row["preparation_ms"] <= row["elapsed_ms"])
    need(type(row["failed"]) is list)
    code = row["exit_code"]
    need(code is None or type(code) is int)
    if row["status"] in LIMIT_EXITS:
        need(code == LIMIT_EXITS[row["status"]])
    else:
        need(code is not None and row["status"] == ("ok" if code == 0 else "nonzero"))


def _terminal(task, last, location):
    # 当前白名单中，只有 C 的三份合成程序会导致提前终止。
    if last["stage"] == "compile" and last["status"] == "nonzero":
        need(task == "HT-C001" and last["name"] == "public" and last["exit_code"] == 1)
        need(type(location) is dict and location.keys() == {"file", "line", "column"})
        need(location["file"] == "src/FrameCache.cpp")
        for key in ("line", "column"):
            need(type(location[key]) is int and 0 < location[key] <= 65536)
        return "compile_error"
    need(location is None)
    if last["status"] in LIMIT_EXITS or last["exit_code"] == 23:
        need(task == "HT-C001" and last["stage"] == "run" and last["name"] == "public")
        return "runtime_error" if last["exit_code"] == 23 else "resource_limit"
    return None


def summarize(report):
    """用本阶段收据重建要求级结果。既不信任进程自己的 PASS，也不信任汇总布尔值。"""
    task, kind, audit = report["task"], report["kind"], report["audit"]
    need(task in PUBLIC and kind in ("run", "submission"))
    for key in ("job_id", "batch_no", "snapshot_id"):
        need(type(report[key]) is int and report[key] > 0)
    need(re.fullmatch("[0-9a-f]{64}", report["content_hash"]))
    need(type(audit) is dict and audit.keys() == _AUDIT and audit["binding"] == binding(report))
    need(audit["image"] == IMAGE and audit["manifest"] == MANIFEST)
    need(audit["public_manifest"] == PUBLIC_MANIFEST)
    need(canonical(audit["limits"]) == canonical(BUDGETS))
    source, obj = audit["learner_source_sha256"], audit["learner_object_sha256"]
    if task == "HT-B001":
        need(source in LEARNERS and re.fullmatch("[0-9a-f]{64}", obj))
    else:
        need(source is None and obj is None)

    rows = audit["receipts"]
    stages = plan(task, kind)
    need(type(rows) is list and 0 < len(rows) <= len(stages))
    seen = set()
    for row, expected in zip(rows, stages):
        _verify_receipt(row, expected, seen)
    reason = _terminal(task, rows[-1], audit["compile_location"])
    need(reason or len(rows) == len(stages))
    codes = _requirements(task, kind)
    timings = dict.fromkeys(codes, 0)
    failed = set()
    b4 = []
    for row in rows:
        name = row["name"]
        if reason and row is rows[-1]:
            need(row["observations"] == 0 and row["failed"] == [])
            if reason != "compile_error":
                failed.add(codes[0])
                timings[codes[0]] = row["execution_ms"]
            continue
        if row["stage"] != "run":
            need(row["exit_code"] == 0 and row["observations"] == 0 and row["failed"] == [])
            continue
        if name.startswith("b4_"):
            count = LEARNERS[source]
            meta, exit_code, failures = _b4(name, count)
            need(row["failed"] == failures)
            b4.append(meta)
            selected = ("B4",)
        else:
            selected, count = _checked(task, name)
            need(row["failed"] == [key for key in selected if key in row["failed"]])
            exit_code = int(bool(row["failed"])) if name in ("public", "legacy") else 0
        need(row["exit_code"] == exit_code and row["observations"] == count)
        failed.update(row["failed"])
        for key in selected:
            timings[key] += row["execution_ms"]
    need(canonical(audit["b4"]) == canonical(b4))
    if "B5" in codes:
        need(audit["b5"] in ("pending", "incomplete"))
        if audit["b5"] == "incomplete":
            failed.add("B5")
    else:
        need(audit["b5"] is None)
    checks = []
    for code in codes:
        outcome = "failed" if code in failed else ("not_run" if reason else "passed")
        checks.append({"code": code, "outcome": outcome, "ms": timings[code]})
    return reason or ("failed" if failed else "passed"), checks


def verify_audit(report):
    """跨进程复核，异常只返回固定类别，不能把原报告、系统路径或诊断带回。"""
    try:
        need(
            type(report) is dict and report.keys() == set(IDENTITY) | {"checks", "audit", "verdict"}
        )
        verdict, checks = summarize(report)
        need(report["verdict"] == verdict and canonical(report["checks"]) == canonical(checks))
    except (LookupError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("invalid_evaluation") from None
    return True
