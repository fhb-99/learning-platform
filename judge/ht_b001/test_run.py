"""HT-B001 规则回归。真实三版编译及补测由 run.py 执行。"""

import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import run


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.example = run.read_json(run.HERE / "example.json")
        self.replay = run.load_checks()["replay"]
        rows = deepcopy(self.replay["expected"])
        rows[1]["cache"] = rows[1]["recorder"] = [rows[1]["cache"][2]]
        self.replay["actual"] = rows
        self.replay["differences"] = ["read 2 cache", "read 2 recorder"]
        self.target = run.expected_events(self.replay, 2)
        self.record = {"completed": True, "assertions": 2, "events": self.target}

    def test_missing_scenario_or_paired_read(self):
        raw = run.read_json(run.HERE / "checks.json")
        for key in raw:
            incomplete = deepcopy(raw)
            case = incomplete[key]
            first = next(i for i, step in enumerate(case["steps"]) if str(step).startswith("read"))
            del case["steps"][first]
            del case["expected"][0]
            for change in [incomplete, {k: v for k, v in raw.items() if k != key}]:
                with (
                    self.subTest(key=key),
                    patch.object(run, "read_json", return_value=change),
                    self.assertRaises(ValueError),
                ):
                    run.load_checks()

    def test_reproduction_matches_first_wrong_read(self):
        example = self.example["reproduction"]
        self.assertTrue(run.reproduce(self.replay, example)["passed"])
        example["first_difference"]["read"] = 1
        self.assertFalse(run.reproduce(self.replay, example)["passed"])
        self.replay["actual"][1]["cache"] = []
        with self.assertRaises(ValueError):
            run.reproduce(self.replay, example)

    def test_empty_template_is_not_a_detection(self):
        empty = {"completed": True, "assertions": 0, "events": []}
        with patch.object(run, "run_twice", return_value=json.dumps(empty)):
            self.assertFalse(run.run_learner(Path("empty"), [])["passed"])
            with self.assertRaises(ValueError):
                run.run_learner(Path("cross"), self.target)

    def test_target_is_second_check(self):
        with patch.object(run, "run_twice", return_value=json.dumps(self.record)):
            case = run.run_learner(Path("cross"), self.target)
        self.assertEqual(case["failed_assertions"], [2])
        self.assertEqual(case["returncode"], 1)
        self.assertEqual(
            case["events"][-1],
            {
                "op": "expect",
                "location": 1,
                "index": 2,
                "expected": [101, 102, 103],
                "actual": [103],
            },
        )

    def reject_record(self, output):
        with patch.object(run, "run_twice", return_value=output), self.assertRaises(ValueError):
            run.run_learner(Path("cross"), self.target)

    def test_missing_or_unfinished_record(self):
        line = json.dumps(self.record)
        for output in (
            "",
            "PASS",
            line + "\n" + line,
            line.replace('"completed": true', '"completed": false, "completed": true'),
            json.dumps({**self.record, "completed": 1}),
            json.dumps({**self.record, "completed": False}),
            json.dumps({**self.record, "assertions": 1}),
            json.dumps({**self.record, "events": self.target[:-1]}),
        ):
            with self.subTest(output=output):
                self.reject_record(output)

    def test_unrelated_failure_and_divergent_input_rejected(self):
        for i, key, value in [
            (0, "capacity", 2),
            (4, "actual", [101]),
            (5, "frame", [4, 201, 2000, 1]),
            (-1, "location", -2),
            (-1, "expected", [42]),
            (-1, "actual", [102, 103]),
            (-1, "index", 2.0),
        ]:
            record = deepcopy(self.record)
            record["events"][i][key] = value
            self.reject_record(json.dumps(record))

    def test_early_exit_or_false_success_rejected(self):
        for rc, output in [
            (0, ""),
            (1, ""),
            (2, json.dumps(self.record)),
            (0, json.dumps(self.record)),
        ]:
            result = subprocess.CompletedProcess([], rc, output, "")
            with (
                patch.object(subprocess, "run", return_value=result),
                self.assertRaises(ValueError),
            ):
                run.run_learner(Path("cross"), self.target)

    def test_missing_program_and_timeout_rejected(self):
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("cross", 5)):
            with patch.object(subprocess, "run", side_effect=error), self.assertRaises(type(error)):
                run.run_learner(Path("cross"), self.target)

    def test_drift_between_runs_rejected(self):
        first = subprocess.CompletedProcess([], 1, json.dumps(self.record), "")
        second = subprocess.CompletedProcess([], 1, "PASS", "")
        with (
            patch.object(subprocess, "run", side_effect=[first, second]),
            self.assertRaises(ValueError),
        ):
            run.run_learner(Path("cross"), self.target)

    def test_compile_error_prevents_execution(self):
        error = subprocess.CalledProcessError(1, "cmake")
        with (
            patch.object(run, "build", side_effect=error),
            patch.object(run, "run_learner") as execute,
            self.assertRaises(subprocess.CalledProcessError),
        ):
            run.run_trial(Path("unused"), {})
        execute.assert_not_called()

    def test_different_test_source_rejected(self):
        with self.assertRaises(ValueError):
            run.verify_sources(Path("unused"), {})

    def test_changed_compiled_copy_rejected(self):
        snapshot = run.source_hashes()
        self.assertIn("judge/fixtures/frame_storage_bug/tests/check_learner.cmake", snapshot)
        digest = run.digest

        def copied_hash(path):
            if path.parent.name != "test_api":
                return digest(path)
            if path.name == "cross.cpp":
                return digest(run.TEST_API["single.cpp"])
            return digest(run.TEST_API[path.name])

        with (
            patch.object(run, "digest", side_effect=copied_hash),
            self.assertRaisesRegex(ValueError, r"cross\.cpp"),
        ):
            run.verify_sources(Path("mock"), snapshot)

    def test_explanation_is_not_automatically_reviewed(self):
        fields = self.example["explanation"]
        status = run.check_explanation(fields)
        self.assertEqual(status["manual_review"], "pending")
        self.assertTrue(status["complete"])
        for key in ("cause", "scope", "changes", "evidence", "limitations"):
            missing = run.check_explanation({k: v for k, v in fields.items() if k != key})
            self.assertEqual(missing["missing"], [key])
            for invalid in ("  ", None, True):
                failed = run.check_explanation({**fields, key: invalid})
                self.assertFalse(failed["complete"])
                self.assertIn(key, failed["missing"])

    def test_only_own_failure_report_is_reusable(self):
        failed = {
            "task": run.TASK,
            "version": run.VERSION,
            "platform": sys.platform,
            "ok": False,
            "variants": {},
        }
        with patch.object(Path, "read_text", return_value=json.dumps(failed)):
            self.assertTrue(run.is_trial_report(Path("report.json")))
        for change in [{"task": "HT-F001"}, {"version": "0.9"}, {"platform": "other"}]:
            with patch.object(Path, "read_text", return_value=json.dumps(failed | change)):
                self.assertFalse(run.is_trial_report(Path("report.json")))


if __name__ == "__main__":
    unittest.main()
