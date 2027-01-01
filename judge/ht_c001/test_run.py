"""试评完整性回归，只构造本地清单和进程结果。"""

import json
import subprocess
import unittest
from copy import deepcopy
from unittest.mock import patch

import run


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads((run.HERE / "checks.json").read_text("utf-8"))

    def assert_invalid(self):
        with patch.object(run.Path, "read_text", return_value=json.dumps(self.cases)):
            with self.assertRaises(ValueError):
                run.load_checks()

    def test_required_case_missing(self):
        self.cases.pop("C4")
        self.assert_invalid()

    def test_empty_manifest(self):
        self.cases.clear()
        self.assert_invalid()

    def test_drop_read_and_expectation_together(self):
        # C1 刚写满、C3 第一次清空；配对删去时不能只对比数组长度。
        for number, step, result in [("C1", 5, 2), ("C3", 3, 0)]:
            with self.subTest(number=number):
                original = self.cases[number]
                self.cases[number] = deepcopy(original)
                del self.cases[number]["steps"][step]
                del self.cases[number]["expected"][result]
                self.assert_invalid()
                self.cases[number] = original

    def test_no_observations(self):
        self.cases["C4"]["steps"] = [0, 1]
        self.cases["C4"]["expected"] = []
        self.assert_invalid()

    def test_repeated_clear_missing(self):
        del self.cases["C3"]["steps"][4]
        self.assert_invalid()

    def test_final_overflow_missing(self):
        del self.cases["C3"]["steps"][-2:]
        self.cases["C3"]["expected"].pop()
        self.assert_invalid()

    def test_success_code_does_not_replace_evidence(self):
        check = run.load_checks()["C4"]
        for output in ("", "PASS\n", '{"cache":[],"calls":1}\n'):
            with self.subTest(output=output), patch.object(run.subprocess, "run") as execute:
                execute.return_value = subprocess.CompletedProcess([], 0, output)
                with self.assertRaises(ValueError):
                    run.observe("placeholder", check)

    def test_extra_or_untyped_records(self):
        row = '{"cache":[],"recorder":[],"calls":1}\n'
        for output in (row * 2, row.replace(":1", ":true"), row.replace(":1", ':1,"calls":2')):
            with self.subTest(output=output), self.assertRaises(ValueError):
                run.parse_observations(output, 1)

    def test_retry_only_recognised_trial_reports(self):
        failed = {"task": "HT-C001", "version": "1.0", "ok": False, "variants": {}}
        with patch.object(run.Path, "read_text") as read:
            path = run.Path("report.json")
            read.return_value = json.dumps(failed)
            self.assertTrue(run.is_trial_report(path))
            for other in [
                "unrelated",
                {},
                {**failed, "task": "other"},
                {**failed, "platform": "other"},
            ]:
                read.return_value = json.dumps(other)
                self.assertFalse(run.is_trial_report(path))


if __name__ == "__main__":
    unittest.main()
