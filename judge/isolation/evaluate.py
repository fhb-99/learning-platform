"""独立评测入口。默认只收核准样例，本机编辑器另需调度端明确授权。"""

import argparse
import hashlib
import json
import os
import re
import select
import sys
import uuid
from dataclasses import asdict
from pathlib import Path

if __package__:
    from . import m2_audit as rules
    from . import materials, trial
    from .runtime import Runtime, _elf
else:
    import m2_audit as rules
    import materials
    import trial
    from runtime import Runtime, _elf

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.coding import catalog  # noqa: E402

if __package__:
    from . import editor_assertions, editor_audit, editor_checks
else:
    import editor_assertions
    import editor_audit
    import editor_checks

need = rules.need
PUBLIC_TEST = "tests/public_tests.cpp"
LEGACY_TEST = "tests/legacy_example.cpp"
MAX_INPUT = 256 * 1024


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _validate(request, *, editor=False):
    fields = set(rules.IDENTITY) | {"files", "evidence"}
    if editor:
        fields.add("editor")
    need(type(request) is dict and request.keys() == fields)
    need(not editor or (editor is True and request["editor"] is True))
    task, kind = request["task"], request["kind"]
    for key in ("job_id", "batch_no", "snapshot_id"):
        need(type(request[key]) is int and request[key] > 0)
    validate = catalog.validate_editor if editor else catalog.validate
    digest = validate(task, request["files"], request["evidence"])
    need(digest == request["content_hash"])
    need(catalog.checks(task, kind) == rules._requirements(task, kind))
    need(set(request["files"]) == set(materials.EDITABLE[task]))
    raw = {name: value.encode("utf-8") for name, value in request["files"].items()}
    return materials.validate_changes(task, raw)


def _materials(task):
    data = materials.snapshot()
    need(materials.MANIFEST_SHA256 == rules.MANIFEST)
    # M1 原清单不含课堂测试与旧调用方。仍按目录描述符读取和逐份校验，禁止链接。
    extra = {PUBLIC_TEST: rules.PUBLIC_HASHES[task]}
    if task in rules.LEGACY:
        extra[LEGACY_TEST] = rules.PUBLIC_HASHES["legacy"]
    base = os.open(materials.JUDGE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name, expected in extra.items():
            key = materials.FIXTURES[task] + name
            data[key] = materials._read(base, key)
            need(sha(data[key]) == expected)
    finally:
        os.close(base)
    return data


def _build(name, task, data, changes, obj):
    base = materials.FIXTURES[task]
    cache = {
        "include/Frame.h": data[base + "include/Frame.h"],
        materials.HEADER: changes.get(materials.HEADER, data[base + materials.HEADER]),
        materials.IMPLEMENTATION: changes[materials.IMPLEMENTATION],
    }
    if name == "original":
        return materials.program(data, task, "faulty")
    if name == "learner":
        # 生成学员目标文件时，容器内仅有这三个文件，不可见参考实现和测试驱动。
        return {
            materials.LEARNER_TEST: changes[materials.LEARNER_TEST],
            "include/Frame.h": cache["include/Frame.h"],
            "tests/LearnerTest.h": data[base + "tests/LearnerTest.h"],
        }, [materials.LEARNER_TEST]
    if name.startswith("b4_"):
        version = name.removeprefix("b4_")
        if version in ("faulty", "reference"):
            return materials.link_learner(data, version, obj)
        need(version == "current")
        cache["learner.o"] = obj
        cache["tests/LearnerTest.h"] = data[base + "tests/LearnerTest.h"]
        cache["tests/learner_driver.cpp"] = data[base + "tests/learner_driver.cpp"]
        return cache, ["tests/learner_driver.cpp", materials.IMPLEMENTATION, "learner.o"]
    entry = {"public": PUBLIC_TEST, "legacy": LEGACY_TEST, "business": "src/main.cpp"}[name]
    cache[entry] = data[base + entry]
    units = [entry, materials.IMPLEMENTATION]
    if name == "business" or (name == "public" and task != "HT-B001"):
        for key in ("include/VideoRecorder.h", "src/VideoRecorder.cpp"):
            cache[key] = data[base + key]
        units.append("src/VideoRecorder.cpp")
    return cache, units


def _location(stderr, changes):
    # 仅保留获批编辑文件的坐标，不转发编译命令、源码行、路径及消息正文。
    match = re.search(
        rb"^(?:\./)?(src/FrameCache\.cpp):([0-9]{1,5}):([0-9]{1,5}): (?:fatal )?error:",
        stderr,
        re.MULTILINE,
    )
    need(match)
    name = match[1].decode("ascii")
    line, column = int(match[2]), int(match[3])
    need(0 < line <= changes[name].count(b"\n") + 2 and 0 < column <= 65536)
    return {"file": name, "line": line, "column": column}


def _stage(rt, audit, stage, name, inputs, *, link=False):
    job = uuid.uuid4().hex
    execute = rt.link_learner if link else getattr(rt, stage)
    result = execute(*inputs, job=job)
    need(result.job == job and result.stage == stage and result.image == rt.image)
    need(result.cleanup is True and result.limits == trial.BUDGETS[stage])
    need(type(result.stdout) is bytes and type(result.stderr) is bytes)
    need(len(result.stdout) + len(result.stderr) <= result.limits.output_bytes)
    row = {
        "job": job,
        "stage": stage,
        "name": name,
        "status": result.status,
        "exit_code": result.exit_code,
        "cleanup": result.cleanup,
        "elapsed_ms": result.elapsed_ms,
        "preparation_ms": result.preparation_ms,
        "execution_ms": result.execution_ms,
        "observations": 0,
        "failed": [],
    }
    rules._verify_receipt(row, (stage, name), {item["job"] for item in audit["receipts"]})
    audit["receipts"].append(row)
    return row, result


def _public(task, name, output):
    # 只承认固定只读测试的整份有序结果，退出码与实际失败集合还要独立核对。
    selected, count = rules._checked(task, name)
    labels = ("LEGACY",) if name == "legacy" else selected
    failed = []
    for line, code, label in zip(output.splitlines(), selected, labels, strict=True):
        if line == f"{label} FAIL".encode("ascii"):
            failed.append(code)
        else:
            need(line == f"{label} PASS".encode("ascii"))
    return count, failed


def _b1(replay, observed, evidence):
    stdin, expected = replay
    # 先确认受信故障版在原序列第二次读取才出错。平台未复现时不能归罪学习者。
    need(observed == trial.control_rows("faulty", stdin, expected))
    need(
        [i for i, pair in enumerate(zip(observed, expected, strict=True)) if pair[0] != pair[1]]
        == [1]
    )
    record = {
        "input": stdin.decode("ascii"),
        "first_difference": {
            "read": 2,
            "location": observed[1]["location"],
            "expected": [frame[1] for frame in expected[1]["cache"]],
            "actual": [frame[1] for frame in observed[1]["cache"]],
        },
    }
    return trial._same(record, evidence.get("reproduction"))


def _b4(name, source, output, replay, observed):
    # 不以“有一次退出码非零”替代补测。先核验每次写入、断言、实收值与完成标记。
    count = rules.LEARNERS[source]
    version = name.removeprefix("b4_")
    (record,) = trial.parse_output(output, 1)
    if count:
        target = trial.assertion_record("cross" if count == 2 else "single", False, replay)
        actual = observed.get(version, replay[1])
        for event in target["events"]:
            if event["op"] == "expect":
                batch = actual[event["index"] - 1]["cache"]
                event["actual"] = [frame[1] for frame in batch]
    else:
        target = {"completed": True, "assertions": 0, "events": []}
    need(trial._same(record, target))
    failed = [
        event["index"]
        for event in record["events"]
        if event["op"] == "expect" and event["actual"] != event["expected"]
    ]
    hit = failed == [2] if version == "faulty" else not failed
    meta = {"version": version, "assertions": record["assertions"], "failed_assertions": failed}
    return meta, ([] if record["assertions"] and hit else ["B4"])


def _b5(evidence):
    fields = evidence.get("explanation")
    required = ("cause", "scope", "changes", "evidence", "limitations")
    complete = type(fields) is dict and all(
        type(fields.get(key)) is str and fields[key].strip() for key in required
    )
    return "pending" if complete else "incomplete"


def _observe(row, output, task, cases, observed, audit, evidence):
    name = row["name"]
    if name in ("public", "legacy"):
        count, failed = _public(task, name, output)
    elif name.startswith("b4_"):
        meta, failed = _b4(name, audit["learner_source_sha256"], output, cases["replay"], observed)
        count = meta["assertions"]
        audit["b4"].append(meta)
    else:
        case = cases["replay" if name == "original" else name]
        rows, differences = trial.compare_rows(output, case[1])
        count = len(rows)
        if name == "original":
            observed["faulty"] = rows
            failed = [] if _b1(case, rows, evidence) else ["B1"]
        else:
            if name == "replay":
                observed["current"] = rows
            failed = [rules.PRIVATE[task][name][0]] if differences else []
    row.update(observations=count, failed=failed)


def _editor_run(row, result, marker, task, cases, audit, evidence, test):
    name = row["name"]
    output = result.stdout
    if marker:
        need(output.endswith(marker))
        output = output.removesuffix(marker)
    if name.startswith("b4_"):
        count, failed = editor_checks.observe_test(test, name, output, result.exit_code, audit)
    elif name in ("public", "legacy"):
        count, failed = _public(task, name, output)
        need(result.exit_code == int(bool(failed)))
    else:
        need(result.exit_code == 0)
        if name != "example":
            # 手写补测使用实际断言，不依赖 M2 固定样例的观察结果。
            _observe(row, output, task, cases, {}, audit, evidence)
            return
        rows, differences = trial.compare_rows(output, cases[name][1])
        need(catalog.valid_public_rows(task, rows))
        audit["public_rows"] = rows
        count = len(rows)
        failed = [editor_audit.EXAMPLE[task]] if differences else []
    row.update(observations=count, failed=failed)


def evaluate(request, rt, *, check_parent=lambda: None, editor=False):
    """仅在审核材料、真实阶段和回执完整一致时生成可结算的报告。"""
    changes = _validate(request, editor=editor)
    need(rt.image == catalog.IMAGE == rules.IMAGE)
    task, kind = request["task"], request["kind"]
    evidence = request["evidence"] or {}
    data = _materials(task)
    cases = trial.cases(data, task) if kind == "submission" or task == "HT-B001" else {}
    source = sha(changes[materials.LEARNER_TEST]) if task == "HT-B001" else None
    audit = {
        "image": rt.image,
        "manifest": materials.MANIFEST_SHA256,
        "public_manifest": rules.PUBLIC_MANIFEST,
        "limits": {key: asdict(value) for key, value in trial.BUDGETS.items()},
        "learner_source_sha256": source,
        "learner_object_sha256": None,
        "receipts": [],
        "b4": [],
        "compile_location": None,
        "b5": _b5(evidence) if task == "HT-B001" and kind == "submission" else None,
    }
    report = {key: request[key] for key in rules.IDENTITY}
    report["audit"] = audit
    obj = driver = test = None
    binaries, observed, markers = {}, {}, {}
    stages = rules.plan(task, kind)
    if editor:
        report["editor"] = True
        audit.update(
            reference_object_sha256=None, compiler_message=None, terminal=None, public_rows=None
        )
        stages = editor_audit.plan(task, kind)
        if kind == "run":
            cases["example"] = editor_audit.public_case(task)
        if task == "HT-B001":
            evidence = editor_checks.normalize_evidence(evidence, cases["replay"])
            try:
                test = editor_assertions.parse_test(request["files"][materials.LEARNER_TEST])
            except editor_assertions.InvalidTest as error:
                audit["terminal"] = "invalid_test"
                audit["compiler_message"] = catalog.COMPILER_MESSAGES[6]
                audit["compile_location"] = error.location
                stages = []
    for stage, name in stages:
        link = editor and stage == "compile" and name == "b4_reference"
        if stage == "run":
            case = cases.get("replay" if name == "original" else name)
            binary = name if name in binaries else "business"
            inputs = binaries[binary], case[0] if case else b""
        elif name == "reference_driver":
            inputs = editor_checks.reference_driver(data)
        elif link:
            inputs = obj, driver
        else:
            inputs = _build("business" if name == "example" else name, task, data, changes, obj)
            if editor and stage == "compile" and name not in editor_audit.TRUSTED:
                markers[name] = editor_checks.guard_entry(inputs[0], inputs[1][0])
        check_parent()
        row, result = _stage(rt, audit, stage, name, inputs, link=link)
        if result.status in rules.LIMIT_EXITS:
            if editor:
                audit["terminal"] = "resource_limit"
            break
        if stage == "run":
            if editor:
                try:
                    _editor_run(
                        row, result, markers.get(binary), task, cases, audit, evidence, test
                    )
                except (ValueError, trial.TrialError, RecursionError):
                    # 可信对照失效属于节点异常，不能计作学习者的失败。
                    need(name not in editor_audit.TRUSTED)
                    audit["terminal"] = "runtime_error"
                    break
            elif result.exit_code == 23:
                break
            else:
                _observe(row, result.stdout, task, cases, observed, audit, evidence)
        elif result.status == "nonzero":
            if editor:
                audit["terminal"] = "compile_error"
                audit["compile_location"], audit["compiler_message"] = editor_checks.compiler_error(
                    result.stderr, changes
                )
            else:
                audit["compile_location"] = _location(result.stderr, changes)
            break
        else:
            need(_elf(result.stdout, relocatable=stage == "object"))
            if name == "reference_driver":
                driver = result.stdout
                audit["reference_object_sha256"] = sha(driver)
            elif stage == "object":
                obj = result.stdout
                audit["learner_object_sha256"] = sha(obj)
            else:
                binaries[name] = result.stdout
    audit["binding"] = rules.binding(report)
    if editor:
        report["verdict"], report["checks"] = editor_audit.summarize(request, report)
        editor_audit.verify_editor(request, report)
    else:
        report["verdict"], report["checks"] = rules.summarize(report)
        rules.verify_audit(report)
    check_parent()
    return report


def _parent_alive():
    # 业务节点在整轮期间保持管道开启。父进程退出或追加另一份请求均停止派发。
    need(not select.select([sys.stdin.fileno()], [], [], 0)[0])


def _request(watch):
    if watch:
        # 不用缓冲 readline，避免预读第二条请求后 select 看不到多余字节。
        raw = bytearray()
        while not raw.endswith(b"\n"):
            block = os.read(sys.stdin.fileno(), min(32768, MAX_INPUT + 1 - len(raw)))
            need(block and b"\n" not in block[:-1])
            raw.extend(block)
    else:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    need(0 < len(raw) <= MAX_INPUT)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=trial._unique)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid_arguments")


def main():
    parser = _Parser(add_help=False, allow_abbrev=False)
    parser.add_argument("--image", required=True)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--editor", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--recover", action="store_true")
    mode.add_argument("--watch-parent", action="store_true")
    try:
        args = parser.parse_args()
        need(not (args.editor and args.recover))
        need(args.image == catalog.IMAGE == rules.IMAGE)
        need(re.fullmatch(r"m2(?:worker|judge)-[0-9a-f]{20}", args.owner))
        rt = Runtime(args.image, args.owner)
        if args.recover:
            # 仅限调度者已确认终止的独占 owner，绝不按时间猜测或跨节点清理。
            found = rt.discover()
            for item in found:
                need(rt.recover(item["job"]))
            report = {"ok": True, "recovered": len(found)}
        else:
            request = _request(args.watch_parent)
            need(not rt.discover())
            check = _parent_alive if args.watch_parent else lambda: None
            report = evaluate(request, rt, check_parent=check, editor=args.editor)
        need(not rt.discover())
        if args.watch_parent:
            _parent_alive()
    except Exception:
        print('{"error":"evaluation_interrupted"}')
        return 2
    print(rules.canonical(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
