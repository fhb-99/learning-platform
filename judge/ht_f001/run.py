"""仅供本地可信的 HT-F001 教学代码试评，不执行外部提交。"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TASK = "HT-F001"
VERSION = "1.0"
# 对复核后的 v1.0 清单按 JSON 内容固定版本，避免同时删掉观察步骤和期望后仍通过。
CHECKS_SHA256 = "9272917fc5bbbe3f38485869b8a6c50a5c2e89011a6171a0793b86f1bb1b713d"
REQUIRED = ("F1", "F2", "F3", "F4", "F5")
EXPECTED_FAILURES = {
    "starter": REQUIRED,
    "reference": (),
    "wrong_route": ("F1", "F5"),
    "shared_capacity": ("F2", "F5"),
    "clear_all": ("F3", "F4", "F5"),
    "legacy_read": ("F4",),
    "legacy_clear": ("F4", "F5"),
    "drop_delivery": ("F5",),
    "wrong_delivery": ("F5",),
}
CACHE_FIELDS = ("location", "cache", "calls")
ALL_FIELDS = (*CACHE_FIELDS, "recorder_location", "recorder")


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("JSON 中有重复字段")
    return fields


def load_checks():
    raw = json.loads((HERE / "checks.json").read_text("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(raw, dict) or set(raw) != {*REQUIRED, "F2_one"}:
        raise ValueError("必过清单必须覆盖 F1 至 F5 和 F2 的容量 1 边界")
    digest = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
    if digest != CHECKS_SHA256:
        raise ValueError(f"检查清单与 v{VERSION} 不符，请复核输入、必查步骤和期望")
    checks = {}
    for key, case in raw.items():
        frames = case["frames"]
        commands = [str(case["capacity"])]
        locations = []
        for step in case["steps"]:
            if isinstance(step, int):
                commands.append("push " + " ".join(map(str, frames[step])))
            else:
                commands.append(step)
                action, *args = step.split()
                if action == "read":
                    locations.append(int(args[0]) if args else 1)

        # 手工标注每次应返回的原始帧下标，不用待测缓存计算期望。
        expected = []
        for channel, indices in zip(locations, case["expected"], strict=True):
            batch = [frames[i] for i in indices]
            expected.append(
                {
                    "location": channel,
                    "cache": batch,
                    "recorder_location": channel,
                    "recorder": batch,
                    "calls": len(expected) + 1,
                }
            )
        checks[key] = {
            "name": case["name"],
            "input": "\n".join(commands) + "\n",
            "expected": expected,
        }
    return checks


def parse_observations(output, count):
    lines = output.splitlines()
    if len(lines) != count or not lines:
        raise ValueError(f"预期 {count} 条读取记录，实际 {len(lines)} 条")
    rows = []
    for line in lines:
        row = json.loads(line, object_pairs_hook=unique_fields)
        if not isinstance(row, dict) or row.keys() != set(ALL_FIELDS):
            raise ValueError("读取记录字段缺失或多余")
        if any(type(row[key]) is not int for key in ("location", "recorder_location", "calls")):
            raise ValueError("通道与调用次数必须是整数")
        for field in ("cache", "recorder"):
            if not isinstance(row[field], list):
                raise TypeError("缓存和录像端数据应为列表")
            for frame in row[field]:
                if (
                    not isinstance(frame, list)
                    or len(frame) != 4
                    or any(type(x) is not int for x in frame)
                    or frame[3] not in (0, 1)
                ):
                    raise ValueError("每帧需含四个整数且关键帧标记为 0 或 1")
        rows.append(row)
    return rows


def run_twice(executable, stdin="", returncode=0):
    previous = None
    for _ in range(2):
        process = subprocess.run(
            [executable], input=stdin, capture_output=True, text=True, timeout=5, check=False
        )
        if process.returncode != returncode:
            raise ValueError(
                f"{executable.name} 退出码应为 {returncode}，实际 {process.returncode}。"
                f"{process.stderr.strip()}"
            )
        if previous is not None and previous != process.stdout:
            raise ValueError(f"{executable.name} 两次运行结果不一致")
        previous = process.stdout
    return previous


def check_status(executable, labels, passes):
    lines = run_twice(executable, returncode=int(not passes)).splitlines()
    status = "PASS" if passes else "FAIL"
    if lines != [f"{label} {status}" for label in labels]:
        raise ValueError(f"{executable.name} 报告不符合预期 {lines!r}")
    return lines


def check_case(executable, variant, key, case):
    expected = case["expected"]
    actual = parse_observations(run_twice(executable, case["input"]), len(expected))
    # F1 至 F4 判缓存行为。F5 判完整流程。对照版额外确认故障只发生在指定环节。
    fields = ALL_FIELDS if key == "F5" else CACHE_FIELDS
    differences = []
    for i, (want, got) in enumerate(zip(expected, actual, strict=True), 1):
        differences.extend(f"read {i} {field}" for field in fields if want[field] != got[field])
        delivered = got["cache"][1:] if variant == "drop_delivery" else got["cache"]
        channel = 1 if variant == "wrong_delivery" else got["location"]
        if got["recorder"] != delivered or got["recorder_location"] != channel:
            raise ValueError(f"{variant} {key} read {i} 录像端与受控传递行为不符")
        if variant in ("drop_delivery", "wrong_delivery") and any(
            want[field] != got[field] for field in CACHE_FIELDS
        ):
            raise ValueError(f"{variant} {key} read {i} 不能将差异归因到录像端")
    return {
        **case,
        "actual": actual,
        "fields": fields,
        "differences": differences,
        "passed": not differences,
    }


def evaluate(directory, variant, checks):
    suffix = ".exe" if os.name == "nt" else ""
    executable = directory / f"ht_f001_{variant}{suffix}"
    legacy = check_status(
        directory / f"legacy_{variant}{suffix}", ["LEGACY"], variant != "legacy_read"
    )
    results = {key: check_case(executable, variant, key, checks[key]) for key in REQUIRED}
    edge = check_case(executable, variant, "F2_one", checks["F2_one"])
    results["F2"]["capacity_one"] = edge
    if not edge["passed"]:
        results["F2"]["differences"].append("capacity_one")
        results["F2"]["passed"] = False
    if legacy != ["LEGACY PASS"]:
        results["F4"]["differences"].append("legacy")
        results["F4"]["passed"] = False
    failed = [key for key, result in results.items() if not result["passed"]]
    return {
        "legacy": legacy[0],
        "checks": results,
        "failed": failed,
        "expected_failed": list(EXPECTED_FAILURES[variant]),
        "passed": not failed,
        "matches_expectation": tuple(failed) == EXPECTED_FAILURES[variant],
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
        "--build-dir", type=Path, default=ROOT / "build" / f"ht-f001-{sys.platform}"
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
    }
    try:
        checks = load_checks()
        report["checks_sha256"] = CHECKS_SHA256
        build(directory)
        report["toolchain"] = (directory / "toolchain.txt").read_text("utf-8").strip()
        if not report["toolchain"]:
            raise ValueError("缺少工具链信息")
        print(f"\n{TASK} v{VERSION}   {report['toolchain']}")
        bin_dir = directory / "bin"
        suffix = ".exe" if os.name == "nt" else ""
        report["public"] = {
            name: check_status(bin_dir / f"public_{name}{suffix}", REQUIRED, name == "reference")
            for name in ("starter", "reference")
        }
        print("Variant           F1    F2    F3    F4    F5    Legacy   Expected")
        variants = report["variants"]
        for name in EXPECTED_FAILURES:
            result = evaluate(bin_dir, name, checks)
            variants[name] = result
            cells = ["FAIL" if key in result["failed"] else "PASS" for key in REQUIRED]
            verdict = "OK" if result["matches_expectation"] else "MISMATCH"
            print(f"{name:17} {'  '.join(cells)}  {result['legacy'].split()[1]}     {verdict}")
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
