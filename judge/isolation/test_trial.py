"""WSL 本地回归。仅当 LP_M1_IMAGE 指定核验过的本地镜像时执行真实受控试评。"""

import json
import os
import tempfile
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

if __package__:
    from . import materials, trial
    from .admission import Admission
    from .runtime import COMPILE_LIMITS, RUN_LIMITS, Result, Runtime
else:
    import materials
    import trial
    from admission import Admission
    from runtime import COMPILE_LIMITS, RUN_LIMITS, Result, Runtime

IMAGE = os.environ.get("LP_M1_IMAGE")
FAKE_IMAGE = "sha256:" + "1" * 64
TEMP = materials.JUDGE.parent / "build/verification/coding/trial-dev"


class MaterialChecks(unittest.TestCase):
    def test_declared_edits_only(self):
        body = b"int n;"
        for task, names in materials.EDITABLE.items():
            edits = dict.fromkeys(names, body)
            self.assertEqual(materials.validate_changes(task, edits), edits)
            bad = (
                "src/main.cpp", "CMakeLists.txt", "/src/FrameCache.cpp", r"src\FrameCache.cpp",
                "../src/FrameCache.cpp", "src/./FrameCache.cpp", "src/framecache.cpp",
                "src/VideoRecorder.cpp", "tests/LearnerTest.h",
            )
            for name in (*bad, *set(materials.EDITABLE["HT-B001"]).difference(names)):
                with self.subTest(task=task, name=name), self.assertRaises(ValueError):
                    materials.validate_changes(task, {name: body})

    def test_bytes_and_limits(self):
        check = materials.validate_changes
        for content in (None, "text", b"", b"\x00", b"\xff", b"\t", b"x" * 16385):
            with self.assertRaises(ValueError):
                check("HT-C001", {materials.IMPLEMENTATION: content})
        edits = dict.fromkeys(materials.EDITABLE["HT-F001"], b"x" * 16384)
        self.assertEqual(check("HT-F001", edits), edits)
        with self.assertRaises(ValueError):
            check("HT-B001", {**edits, materials.LEARNER_TEST: b"x"})
        for task, changes in [("unknown", edits), ("HT-F001", {}), ("HT-C001", edits)]:
            with self.assertRaises(ValueError):
                check(task, changes)

    def test_drift_and_links_in_local_copy(self):
        TEMP.mkdir(parents=True, exist_ok=True)
        data = materials.snapshot()
        manifest = "isolation/approved.json"
        data[manifest] = (materials.JUDGE / manifest).read_bytes()
        with tempfile.TemporaryDirectory(dir=TEMP) as folder:
            root = Path(folder)
            for name, raw in data.items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
            materials.snapshot(root)
            for name in (manifest, "fixtures/frame_storage/src/main.cpp"):
                with self.subTest(name=name):
                    path = root / name
                    path.write_bytes(data[name] + b"\n")
                    with self.assertRaises(ValueError):
                        materials.snapshot(root)
                    path.write_bytes(data[name])
                    link = root / "duplicate"
                    link.hardlink_to(path)
                    with self.assertRaises(ValueError):
                        materials.snapshot(root)
                    link.unlink()
                    path.rename(link)
                    path.symlink_to(link)
                    with self.assertRaises(ValueError):
                        materials.snapshot(root)
                    path.unlink()
                    link.rename(path)
            directory = root / "fixtures"
            moved = root / "copy"
            directory.rename(moved)
            directory.symlink_to(moved, target_is_directory=True)
            with self.assertRaises(ValueError):
                materials.snapshot(root)

    def test_materials_can_only_reach_their_own_stage(self):
        data = materials.snapshot()
        for task, versions in trial.PROFILES.items():
            for version in versions:
                files, units = materials.program(data, task, version)
                self.assertEqual(units, [
                    "src/main.cpp", "src/FrameCache.cpp", "src/VideoRecorder.cpp",
                ])
                self.assertEqual(set(files), {
                    *units, "include/VideoRecorder.h", "include/Frame.h", "include/FrameCache.h",
                })
        for test in ("single", "cross"):
            files, units = materials.learner_object(data, test)
            self.assertEqual(units, [materials.LEARNER_TEST])
            self.assertEqual(set(files), {*units, "include/Frame.h", "tests/LearnerTest.h"})
        for version in trial.PAIRINGS:
            files, units = materials.link_learner(data, version, b"object")
            self.assertEqual(units, ["tests/learner_driver.cpp", "src/FrameCache.cpp", "learner.o"])
            self.assertEqual(set(files), {
                *units, "include/Frame.h", materials.HEADER, "tests/LearnerTest.h",
            })
            self.assertEqual(files["learner.o"], b"object")


class VerdictChecks(unittest.TestCase):
    def test_missing_or_duplicate_cases(self):
        for found in ([], ["C1"], ["C1", "C1"], ["C2", "C1"], ["C1", "C2", "C3"]):
            with self.assertRaises(trial.TrialError):
                trial.require_complete(["C1", "C2"], found)
        with self.assertRaises(trial.TrialError):
            trial.require_complete([], [])

    def test_no_credit_for_bad_records(self):
        expected = [{"calls": 1, "cache": [], "recorder": []}]
        valid = json.dumps(expected[0]).encode()
        for raw in (
            b"PASS\n", b"", b"{}", valid + b"\n" + valid, valid + b" " * 65536,
            b'{"calls":0,"calls":1,"cache":[],"recorder":[]}',
            b'{"calls":true,"cache":[],"recorder":[]}',
            b'{"calls":1,"cache":[[1,2,3,4]],"recorder":[]}',
        ):
            with self.subTest(size=len(raw)), self.assertRaises(trial.TrialError):
                trial.compare_rows(raw, expected)
        self.assertEqual(trial.compare_rows(valid, expected), (expected, []))

    def test_receipt_binds_image_limits_job_and_cleanup(self):
        job = uuid.uuid4().hex
        good = Result("run", job, FAKE_IMAGE, RUN_LIMITS, "ok", 0, b"{}", cleanup=True)
        self.assertEqual(trial.verify_receipt(good, job, "run", image=FAKE_IMAGE), b"{}")
        for change in (
            {"job": uuid.uuid4().hex}, {"stage": "object"}, {"image": "sha256:" + "2" * 64},
            {"limits": COMPILE_LIMITS}, {"cleanup": False}, {"status": "timeout"},
            {"exit_code": False}, {"exit_code": 1}, {"status": "nonzero"},
            {"status": "nonzero", "exit_code": 1},
        ):
            with self.subTest(change=change), self.assertRaises(trial.TrialError):
                trial.verify_receipt(replace(good, **change), job, "run", image=FAKE_IMAGE)
        for field in ("image", "stage", "job", "limits"):
            missing = replace(good)
            delattr(missing, field)
            with self.assertRaises(trial.TrialError):
                trial.verify_receipt(missing, job, "run", image=FAKE_IMAGE)

    def test_stale_receipt_and_private_diagnostics(self):
        runtime = Mock(image=FAKE_IMAGE)
        runtime.compile.return_value = Result(
            "compile", uuid.uuid4().hex, FAKE_IMAGE, COMPILE_LIMITS, "ok", 0,
            b"private-binary", b"/private/path", cleanup=True,
        )
        result = trial.run_trial(runtime, Admission(), "private-subject")
        self.assertEqual(result["status"], "stale_or_wrong_job")
        self.assertFalse(result["ok"])
        self.assertEqual(result["public"], [])
        self.assertNotIn("private", json.dumps(result))
        runtime.run.assert_not_called()

    def test_mixed_channel_replay_and_target_assertion(self):
        replay = trial.cases(materials.snapshot(), "HT-B001")["replay"]
        faulty = trial.control_rows("faulty", *replay)
        self.assertEqual([frame[1] for frame in faulty[1]["recorder"]], [103])
        hit = trial.assertion_record("cross", True, replay)
        self.assertEqual(hit["events"][-1], {
            "op": "expect", "index": 2, "location": 1,
            "expected": [101, 102, 103], "actual": [103],
        })
        self.assertNotEqual(hit, trial.assertion_record("cross", False, replay))
        self.assertEqual(hit["assertions"], 2)


class AdmissionChecks(unittest.TestCase):
    def test_two_active_and_a_waiter_resumes(self):
        gate = Admission(max_active=2, max_waiting=1, wait_s=3)
        occupied = [Event(), Event()]
        release = Event()
        callback = Mock(return_value="done")

        def hold(i):
            occupied[i].set()
            return release.wait(4)

        with ThreadPoolExecutor(max_workers=3) as pool:
            active = [pool.submit(gate.run, "same", lambda i=i: hold(i)) for i in range(2)]
            try:
                self.assertTrue(all(event.wait(2) for event in occupied))
                waiting = pool.submit(gate.run, "next", callback)
                until = time.monotonic() + 1
                while not gate.snapshot()["waiting"] and time.monotonic() < until:
                    time.sleep(0.002)
                self.assertEqual(gate.snapshot(), {"active": 2, "waiting": 1})
                callback.assert_not_called()
            finally:
                release.set()
            self.assertTrue(all(f.result(timeout=2).value for f in active))
            self.assertEqual(waiting.result(timeout=2).value, "done")
            callback.assert_called_once()
        self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0})

    def test_queue_limit_timeout_and_release(self):
        gate = Admission(max_waiting=1, wait_s=0.3)
        started, release = Event(), Event()
        callback = Mock()

        def hold():
            started.set()
            return release.wait(3)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(gate.run, "first", hold)
            try:
                self.assertTrue(started.wait(2))
                waiting = pool.submit(gate.run, "second", callback)
                until = time.monotonic() + 1
                while not gate.snapshot()["waiting"] and time.monotonic() < until:
                    time.sleep(0.002)
                self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 1})
                refused = gate.run("third", callback)
                self.assertEqual(refused.status, "queue_full")
                late = waiting.result(timeout=2)
                self.assertEqual(late.status, "wait_timeout")
                self.assertGreaterEqual(late.queue_ms, 290)
                self.assertEqual(late.run_ms, 0)
                callback.assert_not_called()
            finally:
                release.set()
            self.assertTrue(first.result(timeout=2).value)
        self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0})

    def test_rolling_limit_and_exception_release(self):
        gate = Admission(per_window=2, window_s=5)
        with patch.object(time, "monotonic", return_value=10) as now:
            self.assertEqual(gate.run("A", lambda: 1 / 0).status, "error")
            now.return_value = 14
            self.assertEqual(gate.run("A", lambda: 7).value, 7)
            self.assertEqual(gate.run("B", lambda: 8).value, 8)
            blocked = Mock(image=FAKE_IMAGE)
            self.assertEqual(trial.run_trial(blocked, gate, "A")["status"], "rate_limited")
            blocked.compile.assert_not_called()
            now.return_value = 15
            self.assertEqual(gate.run("A", lambda: 9).value, 9)
            self.assertEqual(gate.run("A", lambda: 10).status, "rate_limited")
        self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0})


@unittest.skipUnless(IMAGE, "设置 LP_M1_IMAGE 后运行真实隔离试评")
class DockerChecks(unittest.TestCase):
    def test_full_matrix_and_reject_missing_or_mixed_audit(self):
        runtime = Runtime(IMAGE, "trial-test-" + uuid.uuid4().hex[:12])
        result = trial.run_trial(runtime, Admission())
        self.assertTrue(result["ok"], result["status"])
        audit = result["audit"]
        self.assertEqual(len(audit["jobs"]), 56)
        self.assertEqual(len(result["public"]), 9)
        self.assertEqual([row["failed"] for row in result["public"]], [
            [], ["C1", "C2", "C3", "C4"], ["C1", "C2", "C3", "C4"],
            [], ["F2", "F5"], ["B2"], [], ["B4"], [],
        ])
        self.assertEqual(runtime.discover(), [])
        for change in (
            lambda a: a["jobs"].pop(),
            lambda a: a["jobs"][0].pop("execution_ms"),
            lambda a: a["jobs"][0].update(job=a["jobs"][1]["job"]),
            lambda a: a["jobs"][1].update(stage="compile"),
            lambda a: a["profiles"][0]["checks"].pop("C1"),
            lambda a: a["profiles"][0]["checks"]["C2"].update(observed_count=0),
            lambda a: a["b4"][1]["versions"][0].update(failed_assertions=[]),
            lambda a: a["rejected"].pop(),
            lambda a: a["limits"]["run"].update(pids=999),
        ):
            broken = deepcopy(audit)
            change(broken)
            with self.assertRaises(trial.TrialError):
                trial.verify_audit(broken, IMAGE)


if __name__ == "__main__":
    unittest.main()
