"""WSL 下的工作台回归。固定样例的权限、回执与容器测试另由原套件覆盖。"""

import io
import json
import tarfile
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

if __package__:
    from . import evaluate as node
    from .test_evaluate import example_runtime, request
else:
    import evaluate as node
    from test_evaluate import example_runtime, request

catalog = node.catalog
audit = node.editor_audit
tests = node.editor_assertions
checks = node.editor_checks
C, F, B = "HT-C001", "HT-F001", "HT-B001"
SOURCE = """#include "LearnerTest.h"
void learnerTests() {
    begin(2);    // 两路交错，负数位置和 64 位时间戳
    push(Frame{-3, 48, 5000000001LL, true});
    push({0, 10, 4000, 0});
    expectIds(0, {10});
    push({0, 8, 4010, 1});
    expectIds(-3, {48});
    begin(8);
    expectIds(-3, {});
}
"""


def hand(task=C, kind="run", *, source=SOURCE):
    data = request(task, "cross" if task == B else "reference", kind)
    data["files"]["src/FrameCache.cpp"] += "\n// 个人练习\n"
    if task == B:
        data["files"][tests.TEST] = source
    data["editor"] = True
    data["content_hash"] = catalog.validate_editor(task, data["files"], data["evidence"])
    return data


def public_run(*, example=None, marker=True, compile_error=False):
    rt = example_runtime()
    marker_bytes = b"a" * 32 + b"\n" if marker else b""
    observations = iter(
        [
            b"C1 PASS\nC2 PASS\nC3 PASS\nC4 PASS\n",
            (example or catalog.public_example(C)["expected"].encode()) + b"\n",
        ]
    )
    compile_example = rt.compile.side_effect
    run_example = rt.run.side_effect

    def build(*args, **kwargs):
        result = compile_example(*args, **kwargs)
        if compile_error:
            result.status, result.exit_code = "nonzero", 1
            result.stderr = b"./src/FrameCache.cpp:3:4: error: PRIVATE was not declared"
        return result

    def run(*args, **kwargs):
        result = run_example(*args, **kwargs)
        result.stdout = next(observations) + marker_bytes
        return result

    rt.compile.side_effect = build
    rt.run.side_effect = run
    with (
        patch.object(node, "_elf", return_value=True),
        patch.object(checks.secrets, "token_hex", return_value="a" * 32),
    ):
        return node.evaluate(hand(), rt, editor=True)


class WorkspaceChecks(unittest.TestCase):
    def test_editor_requires_distinct_digest_and_explicit_mode_and_flag(self):
        rt = Mock(image=catalog.IMAGE)
        sample = request()
        invalid = [
            (hand(), False),
            (sample, True),
            ({**sample, "editor": True}, True),
            ({**hand(), "editor": 1}, True),
            ({**hand(), "host_path": "not-allowed"}, True),
        ]
        for item, editor in invalid:
            with self.assertRaises(ValueError):
                node.evaluate(item, rt, editor=editor)
        self.assertEqual(rt.mock_calls, [])

    def test_public_results_are_numeric_finite_and_only_for_the_published_case(self):
        report = public_run()
        self.assertEqual(report["verdict"], "passed")
        data = report["audit"]
        self.assertEqual(data["public_rows"], audit.public_case(C)[1])
        self.assertNotIn("private", json.dumps(report))
        self.assertEqual([r["name"] for r in data["receipts"]], ["public", "example"] * 2)
        altered = deepcopy(report)
        altered["audit"]["public_rows"][0]["calls"] = True
        altered["audit"]["binding"] = node.rules.binding(altered)
        with self.assertRaises(ValueError):
            audit.verify_editor(hand(), altered)
        for task, count in ((C, 1), (F, 2), (B, 3)):
            lines, expected = audit.public_case(task)
            self.assertEqual(len(expected), count)
            self.assertTrue(lines.endswith(b"\n"))
            self.assertNotIn(("run", "example"), audit.plan(task, "submission"))

    def test_untrusted_text_cannot_claim_completion_or_enter_report(self):
        bad = public_run(marker=False)
        self.assertEqual(bad["verdict"], "runtime_error")
        self.assertIsNone(bad["audit"]["public_rows"])
        wrong = public_run(example=b'{"cache":[],"recorder":[],"calls":1}')
        self.assertEqual(wrong["verdict"], "failed")
        self.assertEqual(wrong["checks"][-1]["outcome"], "failed")
        malformed = public_run(example=b'{"cache":[],"recorder":[],"calls":1,"PRIVATE":1}')
        self.assertEqual(malformed["verdict"], "runtime_error")
        self.assertNotIn("PRIVATE", json.dumps(malformed))

    def test_worker_rejects_incomplete_duplicate_and_stale_receipts(self):
        original = public_run()
        for damage in (
            lambda rows: rows.pop(),
            lambda rows: rows[1].update(job=rows[0]["job"]),
            lambda rows: rows[0].update(cleanup=False),
            lambda rows: rows[-1].update(observations=0),
            lambda rows: rows[-1].update(failed=["C4"]),
            lambda rows: rows.reverse(),
        ):
            altered = deepcopy(original)
            damage(altered["audit"]["receipts"])
            altered["audit"]["binding"] = node.rules.binding(altered)
            with self.assertRaises(ValueError):
                audit.verify_editor(hand(), altered)
        with self.assertRaises(ValueError):
            audit.verify_editor({**hand(), "batch_no": 2}, original)

    def test_compiler_diagnostics_use_only_editable_coordinates_and_known_messages(self):
        report = public_run(compile_error=True)
        self.assertEqual(report["verdict"], "compile_error")
        self.assertEqual(report["audit"]["compiler_message"], catalog.COMPILER_MESSAGES[1])
        self.assertEqual(
            report["audit"]["compile_location"],
            {"file": "src/FrameCache.cpp", "line": 3, "column": 4},
        )
        self.assertNotIn("PRIVATE", json.dumps(report))
        diagnostics = (
            (b"/private/file.cpp:1:2: error: expected primary-expression", 0),
            (b"include/FrameCache.h:99:1: error: cannot convert", 2),
            (b"message: undefined reference to internal_function", 4),
        )
        for raw, index in diagnostics:
            loc, message = checks.compiler_error(raw, {"include/FrameCache.h": b"first\n"})
            self.assertIsNone(loc)
            self.assertEqual(message, catalog.COMPILER_MESSAGES[index])

    def test_no_raw_reference_code_in_learner_object_build_or_link(self):
        data = node._materials(B)
        changes = node._validate(hand(B), editor=True)
        learner, _ = node._build("learner", B, data, changes, None)
        reference, units = checks.reference_driver(data)
        self.assertEqual(set(learner), {tests.TEST, "tests/LearnerTest.h", "include/Frame.h"})
        self.assertEqual(units, ["driver.cpp"])
        self.assertNotIn(tests.TEST, reference)
        self.assertNotIn("learner.o", reference)
        self.assertEqual(reference["src/FrameCache.cpp"], data["ht_f001/reference/FrameCache.cpp"])
        stages = audit.plan(B, "submission")
        self.assertLess(stages.index(("object", "learner")), stages.index(("compile", "b4_faulty")))
        self.assertEqual(stages.count(("object", "learner")), 1)
        self.assertNotIn(("object", "reference_driver"), audit.plan(B, "run"))

    def test_reference_link_accepts_only_two_objects_and_never_accepts_a_path(self):
        rt = node.Runtime(catalog.IMAGE, "unit")
        header = b"\x7fELF\x02\x01\x01".ljust(16, b"\0") + b"\x01\x00\x3e\x00"
        learner = header.ljust(64, b"L")
        driver = header.ljust(64, b"D")
        with patch.object(rt, "_execute") as execute:
            for bad in ("driver.o", b"invalid"):
                with self.assertRaises(ValueError):
                    rt.link_learner(learner, bad)
            execute.assert_not_called()
            rt.link_learner(learner, driver)
            stage, _, limits, packet, args = execute.call_args.args
            self.assertEqual((stage, limits), ("compile", node.trial.BUDGETS["compile"]))
            self.assertEqual(args, ["./learner.o", "./driver.o"])
            with tarfile.open(fileobj=io.BytesIO(packet)) as files:
                self.assertEqual(files.getnames(), ["learner.o", "driver.o"])
                self.assertEqual(files.extractfile("learner.o").read(), learner)
                self.assertEqual(files.extractfile("driver.o").read(), driver)

    def test_b1_command_normalization_and_b5_completeness_are_independent(self):
        sample = hand(B, "submission")["evidence"]
        replay = node.trial.cases(node._materials(B), B)["replay"]
        rows = node.trial.control_rows("faulty", *replay)
        record = sample["reproduction"]
        record["input"] = "\n " + record["input"].strip().replace(" ", " \t ")
        normalized = checks.normalize_evidence(sample, replay)
        self.assertTrue(node._b1(replay, rows, normalized))
        sample["explanation"]["cause"] = "我的实际分析"
        self.assertEqual(audit.explanation(sample), "pending")
        sample["explanation"]["limitations"] = " "
        self.assertEqual(audit.explanation(sample), "incomplete")
        record["input"] = record["input"].replace("103", "104")
        self.assertFalse(node._b1(replay, rows, checks.normalize_evidence(sample, replay)))

    def test_literal_parser_rejects_other_code_and_reports_exact_line(self):
        for invalid in (
            'std::cout << "PASS";',
            "#define begin(...)",
            "return;",
            "begin(0);",
            "begin(129);",
            "begin(2); push({1,2147483648,0,0});",
            "expectIds(1, {});",
            "begin(1);" * 65,
            "// comment \\\n begin(2);",
        ):
            with self.assertRaises(tests.InvalidTest):
                tests.parse_test(SOURCE.replace("begin(2);", invalid))
        with self.assertRaises(tests.InvalidTest):
            tests.parse_test(SOURCE.replace("\n", " ", 1))
        rt = Mock(image=catalog.IMAGE)
        bad = hand(B, source=SOURCE.replace("begin(2);", "return;"))
        report = node.evaluate(bad, rt, editor=True)
        self.assertEqual(rt.mock_calls, [])
        self.assertEqual(report["verdict"], "compile_error")
        self.assertEqual(report["audit"]["compile_location"]["line"], 3)
        self.assertEqual(report["audit"]["compiler_message"], catalog.COMPILER_MESSAGES[6])

    def test_assertions_require_full_replay_matching_failures_and_real_completion(self):
        test = tests.parse_test(SOURCE)
        self.assertEqual(tests.replay(test, "reference"), [[10], [48], []])
        self.assertEqual(tests.replay(test, "faulty"), [[10], [], []])
        for version in ("faulty", "reference", "current"):
            record = deepcopy(test)
            rows = iter(tests.replay(test, version))
            for event in record["events"]:
                if event["op"] == "expect":
                    event["actual"] = next(rows)
            meta = {"b4": [], "learner_object_sha256": "a" * 64}
            args = test, "b4_" + version, json.dumps(record).encode()
            exit_code = int(version == "faulty")
            self.assertEqual(checks.observe_test(*args, exit_code, meta), (3, []))
            self.assertEqual(meta["b4"][0]["failed_assertions"], [2] if exit_code else [])
            with self.assertRaises(ValueError):
                checks.observe_test(*args, 1 - exit_code, meta)
            record["events"][2]["frame"][1] += 1
            with self.assertRaises(ValueError):
                checks.observe_test(test, args[1], json.dumps(record).encode(), exit_code, meta)
        empty = tests.parse_test('#include "LearnerTest.h"\nvoid learnerTests(){}')
        row = json.dumps(empty).encode()
        self.assertEqual(checks.observe_test(empty, "b4_current", row, 2, meta), (0, ["B4"]))


if __name__ == "__main__":
    unittest.main()
