"""仅对可信的 HT-B001 本地样例做双轮试评，不提供代码隔离。"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# 两道题共用同一业务输入、严格的双次执行和录像端记录协议。
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIXTURE = HERE.parent / "fixtures/frame_storage_bug"
previous_setting = sys.dont_write_bytecode
sys.path.insert(0, str(HERE.parent))
try:
    sys.dont_write_bytecode = True
    from ht_f001.run import (
        ALL_FIELDS,
        CACHE_FIELDS,
        parse_observations,
        run_twice,
        unique_fields,
    )
finally:
    sys.path.pop(0)
    sys.dont_write_bytecode = previous_setting

TASK = "HT-B001"
VERSION = "1.0"
CHECKS_SHA256 = "893800abacb5bcc6eaf6953512d5a8d83cc1725fc4333b545db2bb88a5e99d54"
SUFFIX = ".exe" if os.name == "nt" else ""
PAIRINGS = ("faulty", "reference", "fixed")
# 固定到实际应失败的场景，防止只修公开序列也能被当成正确版本。
SCENARIOS = ("replay", "reordered", "capacity_one", "regression")
FAILURES = {
    "faulty": SCENARIOS[:3],
    "reference": (),
    "fixed": (),
    "sample_only": ("reordered", "capacity_one"),
    "broken_clear": ("regression",),
    "drop_delivery": SCENARIOS[:3],
}
TEST_API = {
    "single.cpp": HERE / "tests/single.cpp",
    "cross.cpp": HERE / "tests/cross.cpp",
    "empty.cpp": FIXTURE / "tests/learner_tests.cpp",
    "LearnerTest.h": FIXTURE / "tests/LearnerTest.h",
    "Frame.h": FIXTURE / "include/Frame.h",
}


def canonical(value):
    # 比较 JSON 内容并区分 true、1、1.0，避免用 Python 的宽松相等接受错误类型。
    return json.dumps(value, sort_keys=True)


def read_json(path):
    return json.loads(path.read_text("utf-8"), object_pairs_hook=unique_fields)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_hashes():
    previous = HERE.parent / "ht_f001"
    paths = [
        previous / "reference/FrameCache.cpp",
        previous / "reference/FrameCache.h",
        previous / "variants/VideoRecorder.cpp",
        previous / "run.py",
        HERE / "run.py",
        HERE / "checks.json",
        HERE / "example.json",
        FIXTURE / "replay.txt",
        FIXTURE / "tests/check_learner.cmake",
    ]
    for base in (HERE, FIXTURE):
        paths.append(base / "CMakeLists.txt")
        paths.extend(p for p in base.glob("*/*") if p.suffix in (".h", ".cpp", ".cmake"))
    return {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(set(paths))}


def load_checks():
    raw = read_json(HERE / "checks.json")
    if hashlib.sha256(canonical(raw).encode()).hexdigest() != CHECKS_SHA256:
        raise ValueError("试评清单已改变，请复核输入、读取时机和预期")
    checks = {}
    for key in SCENARIOS:
        case = raw[key]
        commands = [str(case["capacity"])]
        frames = case["frames"]
        expected = []
        for step in case["steps"]:
            if isinstance(step, int):
                commands.append("push " + " ".join(map(str, frames[step])))
                continue
            commands.append(step)
            operation, *args = step.split()
            if operation == "read":
                position = int(args[0]) if args else 1
                batch = [frames[i] for i in case["expected"][len(expected)]]
                expected.append(
                    {
                        "location": position,
                        "cache": batch,
                        "recorder_location": position,
                        "recorder": batch,
                        "calls": len(expected) + 1,
                    }
                )
        checks[key] = {
            "name": case["name"],
            "input": "\n".join(commands) + "\n",
            "expected": expected,
        }
    if checks["replay"]["input"] != (FIXTURE / "replay.txt").read_text("utf-8"):
        raise ValueError("起始工程和试评的原始复现步骤不一致")
    return checks


def check_case(executable, version, key, case):
    expected = case["expected"]
    actual = parse_observations(run_twice(executable, case["input"]), len(expected))
    fields = CACHE_FIELDS if key == "regression" else ALL_FIELDS
    differences = []
    for i, (want, got) in enumerate(zip(expected, actual, strict=True), 1):
        differences.extend(f"read {i} {name}" for name in fields if want[name] != got[name])
        # 漏收反例仅替换录像端，必须证明只有消费端少了每批首帧。
        missed = version == "drop_delivery"
        delivered = got["cache"][1:] if missed else got["cache"]
        if got["recorder"] != delivered or got["recorder_location"] != got["location"]:
            raise ValueError(f"{version} {key} read {i} 录像端与受控行为不符")
        if missed and any(want[name] != got[name] for name in CACHE_FIELDS):
            raise ValueError(f"{version} {key} read {i} 缓存或调用次数也有异常")
    return {
        **case,
        "fields": fields,
        "actual": actual,
        "differences": differences,
        "passed": not differences,
    }


def evaluate(bin_dir, version, checks):
    legacy = run_twice(bin_dir / f"legacy_{version}{SUFFIX}").splitlines()
    public = run_twice(
        bin_dir / f"public_{version}{SUFFIX}",
        returncode=int(version in ("faulty", "broken_clear")),
    ).splitlines()
    if legacy != ["LEGACY PASS"] or public != [
        "B2 FAIL" if version == "faulty" else "B2 PASS",
        "B3 FAIL" if version == "broken_clear" else "B3 PASS",
    ]:
        raise ValueError(f"{version} 旧调用或公开测试不符 {legacy!r} {public!r}")

    executable = bin_dir / f"ht_b001_{version}{SUFFIX}"
    cases = {key: check_case(executable, version, key, checks[key]) for key in SCENARIOS}
    failures = tuple(key for key, value in cases.items() if not value["passed"])
    b2 = cases["replay"]
    b2["replay_passed"] = b2["passed"]
    b2["alternatives"] = {k: cases[k] for k in ("reordered", "capacity_one")}
    b2["passed"] = b2["passed"] and all(v["passed"] for v in b2["alternatives"].values())
    results = {"B2": b2, "B3": cases["regression"]}
    return {
        "legacy": legacy[0],
        "public": public,
        "checks": results,
        "failed": [k for k, v in results.items() if not v["passed"]],
        "failed_scenarios": failures,
        "expected_failed_scenarios": FAILURES[version],
        "passed": not failures,
        "matches_expectation": failures == FAILURES[version],
    }


def ids(row):
    return [frame[1] for frame in row["cache"]]


def reproduce(replay, example):
    expected, actual = replay["expected"], replay["actual"]
    if replay["differences"] != ["read 2 cache", "read 2 recorder"] or actual[1]["cache"] != [
        expected[1]["cache"][2]
    ]:
        raise ValueError("故障版未在第二次读取时准确复现跨通道丢帧")
    observation = {
        "input": replay["input"],
        "first_difference": {
            "read": 2,
            "location": actual[1]["location"],
            "expected": ids(expected[1]),
            "actual": ids(actual[1]),
        },
    }
    return {**observation, "passed": canonical(example) == canonical(observation)}


def check_explanation(fields):
    if not isinstance(fields, dict):
        raise TypeError("B5 说明必须按五个栏目填写")
    required = ("cause", "scope", "changes", "evidence", "limitations")
    missing = [k for k in required if not isinstance(fields.get(k), str) or not fields[k].strip()]
    return {
        "fields": fields,
        "missing": missing,
        "complete": not missing,
        "manual_review": "pending",
    }


def expected_events(replay, count):
    # 补测只能给出操作和期望。实际断言值须与独立业务入口同一次读取结果相符。
    capacity, *operations = replay["input"].splitlines()
    events = [{"op": "begin", "capacity": int(capacity)}]
    i = 0
    for command in operations:
        op, *args = command.split()
        if op == "push":
            events.append({"op": "push", "frame": list(map(int, args))})
        else:
            events.append(
                {
                    "op": "expect",
                    "index": i + 1,
                    "location": int(args[0]),
                    "expected": ids(replay["expected"][i]),
                    "actual": ids(replay["actual"][i]),
                }
            )
            i += 1
            if i == count:
                break
    return events


def run_learner(executable, expected):
    assertions = [e for e in expected if e["op"] == "expect"]
    failed = [e["index"] for e in assertions if e["actual"] != e["expected"]]
    rc = int(bool(failed)) if assertions else 2
    lines = run_twice(executable, returncode=rc).splitlines()
    if len(lines) != 1:
        raise ValueError(f"{executable.name} 需要完整且唯一的测试记录")
    record = json.loads(lines[0], object_pairs_hook=unique_fields)
    target = {"completed": True, "assertions": len(assertions), "events": expected}
    if canonical(record) != canonical(target):
        raise ValueError(f"{executable.name} 的执行步骤、断言或实际结果与独立重放不符")
    return {**record, "returncode": rc, "failed_assertions": failed, "passed": rc == 0}


def evaluate_round(directory, test, report):
    variants = report["variants"]
    runs = {}
    count = 1 if test == "single" else 2
    source_hash = digest(directory / "test_api" / f"{test}.cpp")
    for version in PAIRINGS:
        replay = variants[version]["checks"]["B2"]
        executable = directory / "bin" / f"b4_{test}_{version}{SUFFIX}"
        record = run_learner(executable, expected_events(replay, count))
        runs[version] = {**record, "source_sha256": source_hash}
    fixed = variants["fixed"]["checks"]
    # 第一次只查单路。第二次应只因第二条跨通道断言在故障版失败。
    checks = {
        "B1": report["reproduction"]["passed"],
        "B2": fixed["B2"]["passed"],
        "B3": fixed["B3"]["passed"],
        "B4": runs["faulty"]["failed_assertions"] == [2]
        and runs["reference"]["passed"]
        and runs["fixed"]["passed"],
        "B5": report["explanation"]["complete"],
    }
    return {
        "test": test,
        "source_sha256": source_hash,
        "checks": checks,
        "runs": runs,
        "automatic_passed": all(checks.values()),
    }


def verify_sources(directory, snapshot):
    if snapshot != source_hashes():
        raise ValueError("试评期间教学源码或清单发生变化，请重新试评")
    for name, original in TEST_API.items():
        if digest(directory / "test_api" / name) != digest(original):
            raise ValueError(f"构建目录内 {name} 与本次测试源码不一致")


def run_trial(directory, report):
    report["sources"] = source_hashes()
    checks = load_checks()
    sample = read_json(HERE / "example.json")
    if not isinstance(sample, dict):
        raise TypeError("缺少 B1 或 B5 示例")
    build(directory)
    verify_sources(directory, report["sources"])
    report["toolchain"] = (directory / "toolchain.txt").read_text("utf-8").strip()
    if not report["toolchain"]:
        raise ValueError("缺少工具链信息")
    print(f"\n{TASK} v{VERSION}   {report['toolchain']}")
    print("Variant          B2    B3    Legacy   Expected")
    variants = report["variants"]
    bin_dir = directory / "bin"
    for name in FAILURES:
        result = evaluate(bin_dir, name, checks)
        variants[name] = result
        cells = ["FAIL" if k in result["failed"] else "PASS" for k in ("B2", "B3")]
        verdict = "OK" if result["matches_expectation"] else "MISMATCH"
        print(f"{name:16} {'  '.join(cells)}  PASS     {verdict}")

    replay = variants["faulty"]["checks"]["B2"]
    report["reproduction"] = reproduce(replay, sample.get("reproduction"))
    report["explanation"] = check_explanation(sample.get("explanation", {}))
    report["empty_test"] = run_learner(bin_dir / f"b4_empty_faulty{SUFFIX}", [])
    print("Round            B1    B2    B3    B4    B5 fields   Manual review")
    for test in ("single", "cross"):
        result = evaluate_round(directory, test, report)
        report["rounds"].append(result)
        cells = ["PASS" if value else "FAIL" for value in result["checks"].values()]
        print(f"{test:16} {'  '.join(cells)}        PENDING")
    single, cross = report["rounds"]
    verify_sources(directory, report["sources"])
    report["ok"] = (
        all(v["matches_expectation"] for v in variants.values())
        and not single["checks"]["B4"]
        and cross["automatic_passed"]
        and single["source_sha256"] != cross["source_sha256"]
    )


def build(directory):
    tmp = directory / "tmp"
    tmp.mkdir(exist_ok=True)
    env = {**os.environ, "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp)}
    options = []
    if os.name == "nt" and shutil.which("mingw32-make"):
        options = ["-G", "MinGW Makefiles"]
    elif shutil.which("ninja"):
        options = ["-G", "Ninja"]
    subprocess.run(
        ["cmake", "-S", HERE, "-B", directory, "-DCMAKE_BUILD_TYPE=Release", *options],
        check=True,
        env=env,
    )
    subprocess.run(
        ["cmake", "--build", directory, "--config", "Release", "--clean-first", "--parallel", "4"],
        check=True,
        env=env,
    )


def is_trial_report(path):
    # 清单检查失败时目录中可能还没有 CMake 缓存，仍须支持修正后原地复跑。
    try:
        saved = json.loads(path.read_text("utf-8"), object_pairs_hook=unique_fields)
    except (OSError, ValueError):
        return False
    return (
        isinstance(saved, dict)
        and saved.get("task") == TASK
        and saved.get("version") == VERSION
        and saved.get("platform") == sys.platform
        and isinstance(saved.get("ok"), bool)
        and isinstance(saved.get("variants"), dict)
    )


def output_directory():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build-dir", type=Path, default=ROOT / "build" / f"ht-b001-{sys.platform}"
    )
    directory = parser.parse_args().build_dir.resolve()
    if not any(ROOT / name in directory.parents for name in ("build", "out")):
        parser.error("请将输出放在当前工作树 build/ 或 out/ 的独立子目录")
    directory.mkdir(parents=True, exist_ok=True)
    cache = directory / "CMakeCache.txt"
    source = f"CMAKE_HOME_DIRECTORY:INTERNAL={HERE.as_posix()}"
    if cache.is_symlink() or (
        cache.exists()
        and (not cache.is_file() or source not in cache.read_text("utf-8").splitlines())
    ):
        parser.error("目录内存在其他工程或平台的 CMake 缓存")
    path = directory / "report.json"
    if path.is_symlink() or (path.exists() and not is_trial_report(path)):
        parser.error("目录内有其他报告，请另选独立子目录")
    return directory


def main():
    directory = output_directory()
    report_path = directory / "report.json"
    report_path.unlink(missing_ok=True)
    report = {
        "task": TASK,
        "version": VERSION,
        "platform": sys.platform,
        "ok": False,
        "repeats": 2,
        "variants": {},
        "rounds": [],
    }
    try:
        run_trial(directory, report)
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
    ) as error:
        report["error"] = str(error)
        print(f"Trial error: {error}", file=sys.stderr)
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print("Trial:", "PASS" if report["ok"] else "FAIL")
    print("Report:", report_path)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
