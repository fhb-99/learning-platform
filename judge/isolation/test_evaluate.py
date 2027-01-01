"""轻量回归只用已核准样例和合成回执，不启动 Docker。真实容器验收单独执行。"""

import json
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

if __package__:
    from . import evaluate as node
    from . import m2_audit as rules
    from .runtime import COMPILE_LIMITS, RUN_LIMITS, Result
else:
    import evaluate as node
    import m2_audit as rules
    from runtime import COMPILE_LIMITS, RUN_LIMITS, Result


def request(task="HT-C001", name="reference", kind="run"):
    sample = node.catalog.profile(task, name)
    return dict(
        job_id=1,
        snapshot_id=2,
        batch_no=1,
        task=task,
        kind=kind,
        content_hash=node.catalog.validate(task, **sample),
        **sample,
    )


def example_runtime():
    runtime = Mock(image=rules.IMAGE)

    def compile_example(files, units, *, job):
        return Result(
            "compile",
            job,
            rules.IMAGE,
            COMPILE_LIMITS,
            "ok",
            0,
            b"example-binary",
            b"private-compile-log",
            cleanup=True,
        )

    def run_example(program, stdin, *, job):
        return Result(
            "run",
            job,
            rules.IMAGE,
            RUN_LIMITS,
            "ok",
            0,
            b"C1 PASS\nC2 PASS\nC3 PASS\nC4 PASS\n",
            b"private-raw-log",
            cleanup=True,
        )

    runtime.compile.side_effect = compile_example
    runtime.run.side_effect = run_example
    return runtime


class EvaluationChecks(unittest.TestCase):
    def test_refuse_bad_or_partial_requests_before_build(self):
        runtime = example_runtime()
        good = request("HT-B001", "cross", "submission")
        for mutate in (
            lambda x: x.update(job_id=True),
            lambda x: x.update(lease_token="private"),
            lambda x: x.update(content_hash="0" * 64),
            lambda x: x["files"].pop("include/FrameCache.h"),
            lambda x: x["files"].update({"src/main.cpp": "not approved"}),
            lambda x: x["files"].update({"src/FrameCache.cpp": "not approved"}),
            lambda x: x["evidence"].pop("reproduction"),
        ):
            bad = deepcopy(good)
            mutate(bad)
            with self.assertRaises(ValueError):
                node.evaluate(bad, runtime)
        runtime.compile.assert_not_called()

    def test_public_only_and_material_drift(self):
        runtime = example_runtime()
        with patch.object(node, "_elf", return_value=True):
            report = node.evaluate(request(), runtime)
        self.assertTrue(rules.verify_audit(report))
        self.assertEqual(report["verdict"], "passed")
        self.assertNotIn("private", json.dumps(report))
        files, units = runtime.compile.call_args.args
        self.assertIn(node.PUBLIC_TEST, units)
        self.assertNotIn("src/main.cpp", files)
        runtime.run.assert_called_once()
        self.assertEqual(runtime.run.call_args.args[1], b"")
        read = node.materials._read

        def changed(base, name):
            data = read(base, name)
            return data + b"\n" if name.endswith(node.LEGACY_TEST) else data

        with patch.object(node.materials, "_read", changed), self.assertRaises(ValueError):
            node._materials("HT-F001")

    def test_b4_isolated_source_and_same_object(self):
        payload = request("HT-B001", "cross", "submission")
        data = node._materials(payload["task"])
        edits = node._validate(payload)
        files, units = node._build("learner", "HT-B001", data, edits, None)
        self.assertEqual(units, ["tests/learner_tests.cpp"])
        self.assertEqual(set(files), {*units, "tests/LearnerTest.h", "include/Frame.h"})
        obj = b"same-learner-object"
        for variant in ("faulty", "reference", "current"):
            files, units = node._build("b4_" + variant, "HT-B001", data, edits, obj)
            self.assertIs(files["learner.o"], obj)
            self.assertNotIn("tests/learner_tests.cpp", files)
            self.assertIn("learner.o", units)
            if variant == "current":
                for key in (node.materials.HEADER, node.materials.IMPLEMENTATION):
                    self.assertEqual(files[key], edits[key])

    def test_b4_requires_completed_replayed_target_and_b5_is_only_presence(self):
        data = node._materials("HT-B001")
        replay = node.trial.cases(data, "HT-B001")["replay"]
        actual = node.trial.control_rows("faulty", *replay)
        digest = node.sha(data["ht_b001/tests/cross.cpp"])
        record = node.trial.assertion_record("cross", True, replay)

        def check(value):
            raw = json.dumps(value).encode()
            return node._b4("b4_faulty", digest, raw, replay, {"faulty": actual})

        meta, failed = check(record)
        self.assertEqual((meta["failed_assertions"], failed), ([2], []))
        for change in (
            lambda r: r.update(completed=False),
            lambda r: r.update(assertions=True),
            lambda r: r["events"].pop(),
            lambda r: r["events"][-1].update(actual=[]),
            lambda r: r["events"][4].update(expected=[0]),
        ):
            broken = deepcopy(record)
            change(broken)
            with self.assertRaises(ValueError):
                check(broken)
        evidence = request("HT-B001", "single")["evidence"]
        self.assertTrue(node._b1(replay, actual, evidence))
        self.assertEqual(node._b5(evidence), "pending")
        evidence["reproduction"]["first_difference"]["read"] = 1
        evidence["explanation"]["scope"] = " "
        self.assertFalse(node._b1(replay, actual, evidence))
        self.assertEqual(node._b5(evidence), "incomplete")

    def test_no_credit_for_exit_zero_without_all_results(self):
        for raw in (b"", b"PASS\n", b"C1 PASS\n", b"C1 PASS\n" * 4):
            with self.assertRaises(ValueError):
                node._public("HT-C001", "public", raw)

    def test_stale_or_unclean_receipts_stop_evaluation(self):
        for changes in (
            {"job": "0" * 32},
            {"cleanup": False},
            {"stage": "run"},
            {"exit_code": True},
            {"status": "infra_error"},
            {"image": "sha256:" + "0" * 64},
            {"limits": RUN_LIMITS},
        ):
            runtime = example_runtime()
            compile_example = runtime.compile.side_effect

            def altered(*args, **kwargs):
                result = compile_example(*args, **kwargs)
                vars(result).update(changes)
                return result

            runtime.compile.side_effect = altered
            with self.assertRaises(ValueError):
                node.evaluate(request(), runtime)
            runtime.run.assert_not_called()

    def test_parent_loss_stops_before_next_stage(self):
        runtime = example_runtime()
        watcher = Mock(side_effect=[None, ValueError("closed")])
        with patch.object(node, "_elf", return_value=True), self.assertRaises(ValueError):
            node.evaluate(request(), runtime, check_parent=watcher)
        runtime.compile.assert_called_once()
        runtime.run.assert_not_called()

    def test_worker_rechecks_receipts_and_rebuilds_verdict(self):
        with patch.object(node, "_elf", return_value=True):
            original = node.evaluate(request(), example_runtime())
        old = deepcopy(original)
        old["batch_no"] += 1
        with self.assertRaises(ValueError):
            rules.verify_audit(old)
        for mutate in (
            lambda a: a["receipts"].pop(),
            lambda a: a["receipts"].reverse(),
            lambda a: a["receipts"][0].update(job=a["receipts"][1]["job"]),
            lambda a: a["receipts"][1].update(observations=3),
            lambda a: a["receipts"][1].update(cleanup=False),
            lambda a: a["receipts"][1].update(failed=["C1"], exit_code=1, status="nonzero"),
            lambda a: a["receipts"][1].pop("preparation_ms"),
            lambda a: a["limits"]["run"].update(cpu_s=100),
            lambda a: a.update(extra="private"),
        ):
            report = deepcopy(original)
            mutate(report["audit"])
            # 即使重新生成摘要，缺项、错序、矛盾结论也必须独立拒绝。
            report["audit"]["binding"] = rules.binding(report)
            with self.assertRaises(ValueError):
                rules.verify_audit(report)


if __name__ == "__main__":
    unittest.main()
