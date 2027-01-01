"""试评规则回归。与 C++ 真实构建和运行分开执行。"""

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
        self.raw = json.loads((run.HERE / "checks.json").read_text("utf-8"))
        self.checks = run.load_checks()

    def reject_manifest(self, manifest):
        with (
            patch.object(Path, "read_text", return_value=json.dumps(manifest)),
            self.assertRaises(ValueError),
        ):
            run.load_checks()

    def test_all_scenarios_required(self):
        self.reject_manifest({})
        for key in self.raw:
            with self.subTest(key=key):
                self.reject_manifest({k: v for k, v in self.raw.items() if k != key})

    def test_paired_read_and_expectation_removed(self):
        for key in self.raw:
            case = self.raw[key]
            for i, step in enumerate(case["steps"]):
                if not str(step).startswith("read"):
                    continue
                with self.subTest(key=key, i=i):
                    trial = deepcopy(self.raw)
                    values = trial[key]
                    del values["steps"][i]
                    n = sum(str(x).startswith("read") for x in case["steps"][:i])
                    del values["expected"][n]
                    self.reject_manifest(trial)

    def test_explicit_channel_cannot_replace_legacy_call(self):
        for step in ("read", "clear"):
            trial = deepcopy(self.raw)
            commands = trial["F4"]["steps"]
            commands[commands.index(step)] = f"{step} 1"
            self.reject_manifest(trial)

    def test_first_five_steps(self):
        expected = self.checks["F5"]["expected"][:10]
        self.assertEqual([r["location"] for r in expected], [1, -2] * 5)
        self.assertEqual([r["calls"] for r in expected], list(range(1, 11)))
        self.assertEqual(
            [[f[1] for f in r["recorder"]] for r in expected],
            [
                [101, 102, 103],
                [],
                [101, 102, 103],
                [201, 202],
                [102, 103, 104],
                [201, 202],
                [102, 103, 104],
                [],
                [],
                [203],
            ],
        )

    def test_bad_observations(self):
        row = self.checks["F1"]["expected"][0]
        line = json.dumps(row)
        for output in (
            "",
            "PASS",
            "{}",
            line + "\n" + line,
            line.replace('"calls": 1', '"calls": 1, "calls": 1'),
            json.dumps({**row, "calls": True}),
            json.dumps({**row, "extra": 1}),
            json.dumps({**row, "location": -2.0}),
            json.dumps({**row, "recorder": [[1, 2, 3]]}),
            json.dumps({**row, "cache": [[1, 2, 3, 5]]}),
        ):
            with self.subTest(output=output), self.assertRaises(ValueError):
                run.parse_observations(output, 1)

    def test_exit_code_alone_does_not_prove_success(self):
        for labels in [run.REQUIRED, ("LEGACY",)]:
            with patch.object(run, "run_twice", return_value=""), self.assertRaises(ValueError):
                run.check_status(Path("fixture"), labels, True)

    def test_unstable_or_failed_process(self):
        first = subprocess.CompletedProcess([], 0, "LEGACY PASS", "")
        for second in (
            subprocess.CompletedProcess([], 0, "LEGACY FAIL", ""),
            subprocess.CompletedProcess([], 2, "LEGACY PASS", ""),
        ):
            with (
                patch.object(subprocess, "run", side_effect=[first, second]),
                self.assertRaises(ValueError),
            ):
                run.run_twice(Path("fixture"))

    def observe(self, key, rows, variant="reference"):
        output = "\n".join(map(json.dumps, rows))
        with patch.object(run, "run_twice", return_value=output):
            return run.check_case(Path("fixture"), variant, key, self.checks[key])

    def test_legacy_read_after_other_channel_arrives(self):
        rows = deepcopy(self.checks["F4"]["expected"])
        rows[2]["cache"] = rows[2]["recorder"] = []
        result = self.observe("F4", rows)
        self.assertFalse(result["passed"])
        self.assertIn("read 3 cache", result["differences"])

    def test_controlled_consumer_faults(self):
        for variant, field in [
            ("drop_delivery", "recorder"),
            ("wrong_delivery", "recorder_location"),
        ]:
            rows = deepcopy(self.checks["F5"]["expected"])
            for row in rows:
                row[field] = row["cache"][1:] if field == "recorder" else 1
            result = self.observe("F5", rows, variant)
            self.assertFalse(result["passed"])
            self.assertEqual({x.split()[-1] for x in result["differences"]}, {field})
            if variant == "wrong_delivery":
                self.assertIn("read 2 recorder_location", result["differences"])
            rows[0]["calls"] += 1
            with self.assertRaises(ValueError):
                self.observe("F5", rows, variant)

    def test_missing_consumer_fault_rejected(self):
        for variant in ("drop_delivery", "wrong_delivery"):
            with self.assertRaises(ValueError):
                self.observe("F5", self.checks["F5"]["expected"], variant)

    def test_report_ownership_after_failed_trial(self):
        previous = {
            "task": run.TASK,
            "version": run.VERSION,
            "platform": sys.platform,
            "ok": False,
            "variants": {},
        }
        path = Path("report.json")
        with patch.object(Path, "read_text") as read:
            read.return_value = json.dumps(previous)
            self.assertTrue(run.is_trial_report(path))
            for other in [{}, {"task": "HT-C001"}, {"platform": "other"}, {"version": "other"}]:
                read.return_value = json.dumps(previous | other if other else {})
                self.assertFalse(run.is_trial_report(path))


if __name__ == "__main__":
    unittest.main()
