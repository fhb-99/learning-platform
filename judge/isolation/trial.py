"""M1 受控隔离验证。可信侧持有完整清单和期望，只发送当前样例需要的字节。"""

import argparse
import hashlib
import json
import re
import uuid
from dataclasses import asdict

if __package__:
    from . import materials
    from .admission import Admission
    from .runtime import COMPILE_LIMITS, RUN_LIMITS, Runtime
else:
    import materials
    from admission import Admission
    from runtime import COMPILE_LIMITS, RUN_LIMITS, Runtime

GATE = Admission()
BUDGETS = {"compile": COMPILE_LIMITS, "object": COMPILE_LIMITS, "run": RUN_LIMITS}
RUN_COUNTS = {
    "HT-C001": {"C1": 5, "C2": 3, "C3": 5, "C4": 1},
    "HT-F001": {"F1": 5, "F2": 9, "F2_one": 6, "F3": 10, "F4": 13, "F5": 17},
    "HT-B001": {"replay": 3, "reordered": 8, "capacity_one": 6, "regression": 15},
}
CASES = {task: tuple(counts) for task, counts in RUN_COUNTS.items()}
PAIRINGS = ("faulty", "reference", "fixed")
# 这是对受控样例的预期，不能由程序上传或自行声明。
PROFILES = {
    "HT-C001": {"reference": (), "starter": CASES["HT-C001"], "drop_delivery": CASES["HT-C001"]},
    "HT-F001": {"reference": (), "shared_capacity": ("F2", "F2_one", "F5")},
    "HT-B001": {"faulty": ("replay", "reordered", "capacity_one"), "fixed": ()},
}
LIMITS = {"timeout", "output_limit", "memory_limit", "cpu_limit"}
PROBE = b"""#include <cstdio>
int main() { if (std::getchar() == 'p') std::puts("PASS"); return 0; }
"""


class TrialError(Exception):
    """只传固定错误类别，原始日志、输出和系统路径不进入结果。"""


def _unique(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise TrialError("invalid_output")
    return obj


def parse_output(output, count):
    if type(output) is not bytes or len(output) > 65536:
        raise TrialError("invalid_output")
    lines = output.splitlines()
    if type(count) is not int or count < 1 or len(lines) != count:
        raise TrialError("missing_or_extra_records")
    try:
        return [json.loads(line.decode("utf-8"), object_pairs_hook=_unique) for line in lines]
    except (ValueError, RecursionError):
        raise TrialError("invalid_output") from None


def require_complete(required, received):
    if not required or tuple(required) != tuple(received) or len(set(received)) != len(received):
        raise TrialError("incomplete_cases")


def cases(data, task):
    name = task.lower().replace("-", "_") + "/checks.json"
    raw = json.loads(data[name], object_pairs_hook=_unique)
    require_complete(CASES[task], list(raw))
    prepared = {}
    for key, case in raw.items():
        frames = case["frames"]
        commands = [str(case["capacity"])]
        expected = []
        for step in case["steps"]:
            if type(step) is int:
                commands.append("push " + " ".join(map(str, frames[step])))
                continue
            commands.append(step)
            op, *args = step.split()
            if op == "read":
                batch = [frames[i] for i in case["expected"][len(expected)]]
                row = {"cache": batch, "recorder": batch, "calls": len(expected) + 1}
                if task != "HT-C001":
                    channel = int(args[0]) if args else 1
                    row.update(location=channel, recorder_location=channel)
                expected.append(row)
        if len(expected) != RUN_COUNTS[task][key] or len(expected) != len(case["expected"]):
            raise TrialError("incomplete_cases")
        prepared[key] = (("\n".join(commands) + "\n").encode(), expected)
    return prepared


def _same(a, b):
    # Python 中 True == 1，严格比较 JSON 类型防止把布尔量误作编号和次数。
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def compare_rows(output, expected):
    rows = parse_output(output, len(expected))
    changed = set()
    for want, got in zip(expected, rows, strict=True):
        if not isinstance(got, dict) or got.keys() != want.keys():
            raise TrialError("invalid_output")
        for field in want:
            if field in ("cache", "recorder"):
                if not isinstance(got[field], list) or any(
                    not isinstance(frame, list) or len(frame) != 4
                    or any(type(x) is not int for x in frame) or frame[-1] not in (0, 1)
                    for frame in got[field]
                ):
                    raise TrialError("invalid_output")
            elif type(got[field]) is not int:
                raise TrialError("invalid_output")
            if want[field] != got[field]:
                changed.add(field)
    return rows, sorted(changed)


def control_rows(version, stdin, expected):
    """独立预测每个对照程序的具体行为，避免把任意失败当作命中预定缺陷。"""
    if version in ("reference", "fixed"):
        return expected
    if version == "starter":
        return [dict(row, cache=[], recorder=[]) for row in expected]
    if version == "drop_delivery":
        return [dict(row, recorder=row["cache"][1:]) for row in expected]
    if version not in ("shared_capacity", "faulty"):
        raise TrialError("unknown_profile")
    lines = stdin.decode("ascii").splitlines()
    cap = int(lines[0])
    history, rows = [], []
    for command in lines[1:]:
        op, *args = command.split()
        location = int(args[0]) if args else 1
        if op == "push":
            history = (history + [list(map(int, args))])[-cap:]
        elif op == "clear":
            history = [frame for frame in history if frame[0] != location]
        elif op == "read":
            batch = [frame for frame in history if frame[0] == location]
            rows.append(dict(expected[len(rows)], cache=batch, recorder=batch))
    return rows


def verify_receipt(result, job, stage, expected_exit=0, image=None):
    if getattr(result, "job", None) != job or getattr(result, "stage", None) != stage:
        raise TrialError("stale_or_wrong_job")
    if image is not None and (
        getattr(result, "image", None) != image or getattr(result, "limits", None) != BUDGETS[stage]
    ):
        raise TrialError("invalid_receipt")
    if getattr(result, "cleanup", None) is not True:
        raise TrialError("cleanup_error")
    if getattr(result, "status", None) in LIMITS:
        raise TrialError(result.status)
    if getattr(result, "status", None) not in ("ok", "nonzero"):
        raise TrialError("infra_error")
    if type(getattr(result, "exit_code", None)) is not int:
        raise TrialError("invalid_receipt")
    if result.status != ("ok" if result.exit_code == 0 else "nonzero"):
        raise TrialError("invalid_receipt")
    if result.exit_code != expected_exit:
        raise TrialError("runtime_error" if stage == "run" else "compile_error")
    if type(getattr(result, "stdout", None)) is not bytes or (stage != "run" and not result.stdout):
        raise TrialError("invalid_receipt")
    return result.stdout


def verify_audit(audit, image):
    """完成前按固定清单复核七组业务、两轮补测、两个拒绝对照及每个实际阶段。"""
    def need(condition):
        if not condition:
            raise TrialError("incomplete_audit")

    try:
        need(audit["image"] == image and re.fullmatch(r"sha256:[0-9a-f]{64}", image))
        need(audit["manifest"] == materials.MANIFEST_SHA256)
        need(_same(audit["limits"], {k: asdict(v) for k, v in BUDGETS.items()}))
        need(audit["rejected"] == ["false_pass", "empty"])
        phases = []
        expected_profiles = [(t, v) for t in PROFILES for v in PROFILES[t]]
        for profile, (task, variant) in zip(audit["profiles"], expected_profiles, strict=True):
            need((profile["task"], profile["version"]) == (task, variant))
            need(profile["first_job"] == len(phases))
            phases.append(("compile", 0))
            checks = {}
            for key, count in RUN_COUNTS[task].items():
                phases.append(("run", 0))
                fields = []
                if key in PROFILES[task][variant]:
                    fields = ["recorder"] if variant == "drop_delivery" else ["cache", "recorder"]
                checks[key] = {
                    "expected_count": count, "observed_count": count, "different_fields": fields,
                }
            need(_same(profile["checks"], checks))
        for item, test in zip(audit["b4"], ("single", "cross"), strict=True):
            need(item["test"] == test)
            for field in ("source_sha256", "object_sha256"):
                need(re.fullmatch(r"[0-9a-f]{64}", item[field]))
            phases.append(("object", 0))
            for row, version in zip(item["versions"], PAIRINGS, strict=True):
                detects = test == "cross" and version == "faulty"
                phases.extend([("compile", 0), ("run", int(detects))])
                need(_same(row, {
                    "version": version, "assertions": 1 if test == "single" else 2,
                    "failed_assertions": [2] if detects else [],
                }))
        phases.extend([("compile", 0), ("run", 0), ("run", 0)])
        seen = set()
        for job, (stage, code) in zip(audit["jobs"], phases, strict=True):
            need(re.fullmatch(r"[0-9a-f]{32}", job["job"]) and job["job"] not in seen)
            seen.add(job["job"])
            need(job["stage"] == stage and job["cleanup"] is True)
            need(type(job["exit_code"]) is int and job["exit_code"] == code)
            need(job["status"] == ("ok" if code == 0 else "nonzero"))
            for field in ("elapsed_ms", "execution_ms", "preparation_ms"):
                need(type(job[field]) is int and job[field] >= 0)
            if stage != "run":
                need(job["file_count"] > 0 and job["source_bytes"] > 0)
    except (KeyError, TypeError, ValueError):
        raise TrialError("incomplete_audit") from None


class Session:
    def __init__(self, runtime):
        self.runtime = runtime
        self.jobs = []
        image = getattr(runtime, "image", None)
        valid = type(image) is str and re.fullmatch(r"sha256:[0-9a-f]{64}", image)
        self.image = image if valid else None
        self.audit = {
            "image": self.image, "limits": {k: asdict(v) for k, v in BUDGETS.items()},
            "manifest": materials.MANIFEST_SHA256, "jobs": self.jobs, "profiles": [], "b4": [],
        }
        self.public = []

    def call(self, stage, first, second, expected_exit=0):
        job = uuid.uuid4().hex
        event = {"stage": stage, "job": job, "cleanup": False, "status": "infra_error"}
        self.jobs.append(event)
        if stage != "run":
            event["file_count"] = len(first)
            event["source_bytes"] = sum(map(len, first.values()))
        result = getattr(self.runtime, stage)(first, second, job=job)
        if getattr(result, "job", None) == job and getattr(result, "stage", None) == stage:
            event["cleanup"] = getattr(result, "cleanup", None) is True
            for field in ("elapsed_ms", "execution_ms", "preparation_ms"):
                measurement = getattr(result, field, None)
                if type(measurement) is int:
                    event[field] = measurement
            if type(getattr(result, "exit_code", None)) is int:
                event["exit_code"] = result.exit_code
        try:
            output = verify_receipt(result, job, stage, expected_exit, self.image)
        except TrialError as exc:
            event["status"] = str(exc)
            raise
        event["status"] = result.status
        return output

    def business(self, data, task, version, prepared):
        profile = {"task": task, "version": version, "checks": {}, "first_job": len(self.jobs)}
        self.audit["profiles"].append(profile)
        binary = self.call("compile", *materials.program(data, task, version))
        failures = []
        for key, (stdin, expected) in prepared.items():
            output = self.call("run", binary, stdin)
            rows, diff = compare_rows(output, expected)
            if rows != control_rows(version, stdin, expected):
                raise TrialError("control_mismatch")
            if diff:
                failures.append(key)
            profile["checks"][key] = {
                "expected_count": len(expected), "observed_count": len(rows),
                "different_fields": diff,
            }
        require_complete(CASES[task], list(profile["checks"]))
        if tuple(failures) != PROFILES[task][version]:
            raise TrialError("control_mismatch")
        if task == "HT-B001":
            failed = ["B2"] if failures else []
        else:
            failed = sorted({key.split("_")[0] for key in failures})
        self.public.append({"task": task, "observations_match": not failures, "failed": failed})

    def supplement(self, data, test, replay):
        # 学员测试源码的编译容器不含候选头、实现、驱动和判定材料。
        files, units = materials.learner_object(data, test)
        obj = self.call("object", files, units)
        checked = []
        entry = {
            "test": test,
            "source_sha256": hashlib.sha256(files[materials.LEARNER_TEST]).hexdigest(),
            "object_sha256": hashlib.sha256(obj).hexdigest(),
            "versions": [],
        }
        self.audit["b4"].append(entry)
        for version in PAIRINGS:
            binary = self.call("compile", *materials.link_learner(data, version, obj))
            detects = test == "cross" and version == "faulty"
            output = self.call("run", binary, b"", int(detects))
            record, = parse_output(output, 1)
            target = assertion_record(test, detects, replay)
            if not _same(record, target):
                raise TrialError("invalid_assertions")
            checked.append(version)
            entry["versions"].append({
                "version": version, "assertions": target["assertions"],
                "failed_assertions": [2] if detects else [],
            })
        require_complete(PAIRINGS, checked)
        hit = entry["versions"][0]["failed_assertions"] == [2]
        self.public.append({
            "task": "HT-B001", "observations_match": hit, "failed": [] if hit else ["B4"],
        })

    def invalid_reports(self):
        binary = self.call("compile", {"probe.cpp": PROBE}, ["probe.cpp"])
        rejected = []
        for label, stdin in (("false_pass", b"p"), ("empty", b"e")):
            output = self.call("run", binary, stdin)
            if output != (b"PASS\n" if label == "false_pass" else b""):
                raise TrialError("control_mismatch")
            try:
                parse_output(output, 1)
            except TrialError:
                rejected.append(label)
        require_complete(("false_pass", "empty"), rejected)
        self.audit["rejected"] = rejected

    def execute(self):
        try:
            if self.image is None:
                raise TrialError("invalid_image")
            data = materials.snapshot()
            prepared = {task: cases(data, task) for task in CASES}
            for task, profiles in PROFILES.items():
                for version in profiles:
                    self.business(data, task, version, prepared[task])
            for test in ("single", "cross"):
                self.supplement(data, test, prepared["HT-B001"]["replay"])
            self.invalid_reports()
            verify_audit(self.audit, self.image)
            if len(self.public) != len(self.audit["profiles"]) + len(self.audit["b4"]):
                raise TrialError("incomplete_public")
        except TrialError as exc:
            return str(exc)
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            return "judge_error"
        return "ok"


def assertion_record(test, detects, replay):
    # 用独立规则重建 B4 必需事件，不能把任意异常退出当作命中。
    stdin, expected = replay
    lines = stdin.decode("ascii").splitlines()
    events = [{"op": "begin", "capacity": int(lines[0])}]
    count = 1 if test == "single" else 2
    index = 0
    for command in lines[1:]:
        operation, *args = command.split()
        if operation == "push":
            events.append({"op": "push", "frame": list(map(int, args))})
        elif operation == "read":
            ids = [frame[1] for frame in expected[index]["cache"]]
            index += 1
            events.append({
                "op": "expect", "location": int(args[0]), "index": index,
                "expected": ids, "actual": [103] if detects and index == 2 else ids,
            })
            if index == count:
                break
    return {"completed": True, "assertions": count, "events": events}


def run_trial(rt, gate=None, subject="demo"):
    """同一调度进程复用 gate。只读固定材料，不接受外部源码和构建参数。"""
    session = Session(rt)
    ticket = (GATE if gate is None else gate).run(subject, session.execute)
    status = ticket.value if ticket.status == "ok" else ticket.status
    return {
        "ok": status == "ok",
        "status": status,
        "queue_ms": ticket.queue_ms,
        "run_ms": ticket.run_ms,
        "public": session.public if status == "ok" else [],
        "audit": session.audit,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--owner", required=True)
    args = parser.parse_args()
    result = run_trial(Runtime(image=args.image, owner=args.owner))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
