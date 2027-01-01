"""HT-C001 教学内容试评。只运行本地可信样例，不提供隔离执行功能。"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# v1.0 的必检时刻，以 (累计写入次数, 累计清空次数) 记录。
# 独立于用例清单，防止删去一次 read 和它的预期时自检仍然通过。
READ_AFTER = {
    "C1": [(1, 0), (2, 0), (3, 0), (4, 0), (6, 0)],
    "C2": [(0, 0), (2, 0), (2, 0)],
    "C3": [(2, 1), (2, 2), (3, 2), (5, 2), (6, 2)],
    "C4": [(2, 0)],
}
REQUIRED = tuple(READ_AFTER)
# 这是对试评工具的预期，不是给被测程序的分数。错误实现必须命中指定检查。
EXPECTED_FAILURES = {
    "starter": REQUIRED,
    "reference": (),
    "early_evict": ("C1", "C3", "C4"),
    "sort_ids": ("C1",),
    "lose_key": ("C1", "C2"),
    "ignore_clear": ("C3",),
    "capacity_one": ("C4",),
    "drop_delivery": REQUIRED,
}


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("JSON 中有重复字段")
    return fields


def load_checks():
    raw = json.loads((HERE / "checks.json").read_text("utf-8"), object_pairs_hook=unique_fields)
    if set(raw) != set(REQUIRED):
        raise ValueError("必过清单必须完整覆盖 C1 至 C4")
    checks = {}
    for key in REQUIRED:
        case = raw[key]
        frames = case["frames"]
        commands = [str(case["capacity"])]
        reads = []
        writes = clears = 0
        for step in case["steps"]:
            if step == "read":
                reads.append((writes, clears))
                commands.append(step)
            elif step == "clear":
                clears += 1
                commands.append(step)
            else:
                writes += 1
                commands.append("push " + " ".join(map(str, frames[step])))
        # 用清单中人工标注的帧下标展开预期，避免复用被测缓存的淘汰逻辑。
        expected = []
        for call, indices in enumerate(case["expected"], start=1):
            batch = [frames[i] for i in indices]
            expected.append({"cache": batch, "recorder": batch, "calls": call})
        if reads != READ_AFTER[key] or len(expected) != len(reads):
            raise ValueError(f"{key} 观察点缺失、时机错误或数量不符")
        checks[key] = {
            "name": case["name"],
            "input": "\n".join(commands) + "\n",
            "expected": expected,
        }
    return checks


def parse_observations(output, count):
    lines = output.splitlines()
    if len(lines) != count or not lines:
        raise ValueError(f"预期 {count} 条消费记录，实际 {len(lines)} 条")
    rows = []
    for line in lines:
        row = json.loads(line, object_pairs_hook=unique_fields)
        if not isinstance(row, dict) or row.keys() != {"cache", "recorder", "calls"}:
            raise ValueError("缺少缓存、录像端或调用次数，或存在未知字段")
        if type(row["calls"]) is not int:
            raise ValueError("调用次数类型错误")
        for side in ("cache", "recorder"):
            if not isinstance(row[side], list):
                raise ValueError("缺少帧列表")
            for frame in row[side]:
                if (
                    not isinstance(frame, list)
                    or len(frame) != 4
                    or any(type(x) is not int for x in frame)
                ):
                    raise ValueError("预期每帧都有四个整数字段")
        rows.append(row)
    return rows


def observe(executable, check):
    process = subprocess.run(
        [executable], input=check["input"], capture_output=True, text=True, timeout=5, check=True
    )
    return parse_observations(process.stdout, len(check["expected"]))


def evaluate(executable, variant, checks):
    results = {}
    for key, check in checks.items():
        expected = check["expected"]
        actual = observe(executable, check)
        if actual != observe(executable, check):
            raise ValueError(f"{variant} {key} 两次执行结果不一致")
        differences = [
            f"read {i} {side}"
            for i, (want, got) in enumerate(zip(expected, actual, strict=True), 1)
            for side in want
            if got[side] != want[side]
        ]
        if variant == "drop_delivery" and any(
            a["cache"] != b["cache"] or a["calls"] != b["calls"]
            for a, b in zip(actual, expected, strict=True)
        ):
            raise ValueError("漏收对照的缓存或调用次数异常，无法归因到录像端")
        results[key] = {
            **check,
            "actual": actual,
            "passed": not differences,
            "differences": differences,
        }

    failed = [key for key, result in results.items() if not result["passed"]]
    complete = tuple(results) == REQUIRED
    return {
        "checks": results,
        "failed": failed,
        "expected_failed": list(EXPECTED_FAILURES[variant]),
        "passed": complete and not failed,
        "matches_expectation": complete and tuple(failed) == EXPECTED_FAILURES[variant],
    }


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


def check_public(executable, variant):
    process = subprocess.run([executable], capture_output=True, text=True, timeout=5)
    expected = "PASS" if variant == "reference" else "FAIL"
    lines = process.stdout.splitlines()
    if process.returncode != int(expected == "FAIL") or lines != [
        f"{k} {expected}" for k in REQUIRED
    ]:
        raise ValueError(f"公开用例执行不符合预期 {variant}: {lines!r}")
    return lines


def is_trial_report(path):
    # 若第一次在检查清单阶段中止，目录还没有 CMake 缓存，仍应能修好后重跑。
    try:
        previous = json.loads(path.read_text("utf-8"), object_pairs_hook=unique_fields)
    except (OSError, ValueError):
        return False
    return (
        isinstance(previous, dict)
        and previous.get("task") == "HT-C001"
        and previous.get("version") == "1.0"
        and previous.get("platform", sys.platform) == sys.platform
        and isinstance(previous.get("ok"), bool)
        and isinstance(previous.get("variants"), dict)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build" / "ht-c001")
    directory = parser.parse_args().build_dir.resolve()
    if not any(ROOT / name in directory.parents for name in ("build", "out")):
        parser.error("请将输出放在当前工作树 build/ 或 out/ 的独立子目录")
    directory.mkdir(parents=True, exist_ok=True)
    report_path = directory / "report.json"
    cache_path = directory / "CMakeCache.txt"
    if cache_path.exists():
        own_source = f"CMAKE_HOME_DIRECTORY:INTERNAL={HERE.as_posix()}"
        if not cache_path.is_file() or own_source not in cache_path.read_text("utf-8").splitlines():
            parser.error("此目录有其他工程或平台的 CMake 缓存，请另选独立子目录")
    if report_path.is_symlink() or (report_path.exists() and not is_trial_report(report_path)):
        parser.error("此目录已有其他报告，请另选独立子目录")
    report_path.unlink(missing_ok=True)
    report = {
        "task": "HT-C001",
        "version": "1.0",
        "platform": sys.platform,
        "ok": False,
        "repeats": 2,
        "variants": {},
    }
    suffix = ".exe" if os.name == "nt" else ""
    try:
        checks = load_checks()
        build(directory)
        report["toolchain"] = (directory / "toolchain.txt").read_text("utf-8")
        print(f"\nHT-C001 v1.0   {report['toolchain']}")
        report["public"] = {
            name: check_public(directory / "bin" / f"public_{name}{suffix}", name)
            for name in ("starter", "reference")
        }
        print("Variant          C1    C2    C3    C4    Expected")
        for name in EXPECTED_FAILURES:
            executable = directory / "bin" / f"ht_c001_{name}{suffix}"
            result = evaluate(executable, name, checks)
            report["variants"][name] = result
            cells = ["FAIL" if key in result["failed"] else "PASS" for key in REQUIRED]
            verdict = "OK" if result["matches_expectation"] else "MISMATCH"
            print(f"{name:16} {'  '.join(cells)}  {verdict}")
        variants = report["variants"]
        report["ok"] = bool(variants) and all(v["matches_expectation"] for v in variants.values())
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
