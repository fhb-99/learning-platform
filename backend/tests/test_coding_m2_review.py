"""独立手算两种复习节奏。首答、缺席和期末边界使用同一份合成记录。"""

import json
import subprocess
import sys
import tempfile
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path

import pytest

from experiments.review_compare import simulate


def fixture(days, sequences, absent=()):
    def day(offset):
        return (date(2028, 2, 27) + timedelta(days=offset)).isoformat()

    return {
        "start": day(0),
        "end": day(days - 1),
        "study_days": [day(i) for i in range(days) if i not in absent],
        "questions": [
            {"code": code, "first_day": day(first), "answers": [item == "+" for item in answers]}
            for code, first, answers in sequences
        ],
    }


@pytest.mark.parametrize(
    ("rule", "answers", "days", "intervals", "factors"),
    [
        ("current", "++++++++", 30, [1, 3, 7, 14, 14], [None] * 5),
        ("sm2", "++++++++", 24, [1, 6, 15, 38], [2.50] * 4),
        ("sm2", "-++++++++", 17, [1, 1, 6, 14], [2.18] * 4),
        (
            "sm2",
            "-----++++",
            16,
            [1] * 6 + [6, 8],
            [2.18, 1.86, 1.54, 1.30, 1.30, 1.30, 1.30, 1.30],
        ),
    ],
)
def test_replay_intervals_and_easiness(rule, answers, days, intervals, factors):
    spec = fixture(days, [("a", 0, answers)])
    original = deepcopy(spec)
    result = simulate(spec, rule)
    assert spec == original
    trace = result["events"]
    assert [row["interval"] for row in trace] == intervals
    assert [row["ef"] for row in trace] == factors
    assert trace[0]["due"] is None and trace[0]["is_review"] is False
    for previous, current in zip(trace, trace[1:]):
        assert current["is_review"] is True
        assert previous["next_due"] == current["due"] == current["day"]
    assert result["summary"]["reviews"] == len(trace) - 1
    assert result["summary"]["peak_reviews"] == 1
    assert result["summary"]["late_reviews"] == result["summary"]["overdue_questions"] == 0
    assert result["exhausted"] == []


@pytest.mark.parametrize("rule", ["current", "sm2"])
def test_calendar_replays_once_per_question_and_day(rule):
    # 两题次日到期，一起缺席两天。a 在补做时答错，随后又遇到缺席。
    spec = fixture(8, [("a", 0, "+-++++"), ("b", 0, "+++++"), ("c", 3, "++++")], (1, 2, 5))
    replay = simulate(spec, rule)
    trace = replay["events"]
    assert len({(e["code"], e["day"]) for e in trace}) == len(trace)
    question = [e for e in trace if e["code"] == "a"]
    assert [e["day"] for e in question] == ["2028-02-27", "2028-03-01", "2028-03-02", "2028-03-04"]
    assert [e["streak"] for e in question] == [1, 0, 1, 2]
    assert question[1]["due"] == "2028-02-28"
    assert question[1]["next_due"] == "2028-03-02"
    stats = replay["summary"]
    assert stats["late_reviews"] == 3 and stats["peak_reviews"] == 2
    assert stats["reviews"] == (7 if rule == "current" else 5)


@pytest.mark.parametrize("rule", ["current", "sm2"])
def test_inclusive_cutoff_and_exhaustion(rule):
    exact = simulate(fixture(3, [("a", 0, "++++"), ("b", 1, "++++")], (2,)), rule)
    assert exact["summary"]["overdue_questions"] == 0
    missed = simulate(fixture(4, [("a", 0, "-++++"), ("b", 0, "++++")], (1, 2, 3)), rule)
    assert missed["summary"]["overdue_questions"] == 2
    assert missed["summary"]["reviews"] == missed["summary"]["peak_reviews"] == 0
    short = simulate(fixture(4, [("a", 0, "+"), ("b", 0, "--")]), rule)
    assert sorted(short["exhausted"]) == ["a", "b"]
    assert short["summary"]["reviews"] == 1 and short["summary"]["overdue_questions"] == 2
    final = simulate(fixture(2, [("a", 0, "++")]), rule)
    assert final["summary"]["reviews"] == 1 and final["events"][-1]["day"] == "2028-02-28"


def test_invalid_replay_inputs_are_not_normalized_into_results():
    for mutation in (
        lambda spec: spec["study_days"].append(spec["start"]),
        lambda spec: spec["questions"].append(deepcopy(spec["questions"][0])),
        lambda spec: spec["questions"][0].update(answers=[1, 0]),
        lambda spec: spec["questions"][0].update(code="\ud800"),
        lambda spec: spec["questions"][0].update(first_day="2028-02-26"),
        lambda spec: spec.update(end="2028-02-01"),
    ):
        malformed = fixture(2, [("a", 0, "++")])
        mutation(malformed)
        with pytest.raises(ValueError):
            simulate(malformed, "sm2")


def test_replay_cli_invalid_utf8_does_not_leave_partial_files():
    backend = Path(__file__).resolve().parents[1]
    work = backend.parent / "build" / "verification" / "coding" / "m2" / "qa"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as directory:
        source = Path(directory) / "calendar.json"
        destination = Path(directory) / "result.json"
        command = [
            sys.executable,
            "-B",
            "-m",
            "experiments.review_compare",
            "--input",
            str(source),
            "--output",
            str(destination),
        ]
        # JSON 转义的孤立代理码位能被解码为字符串，但不应允许写入 UTF-8 结果。
        for code in ("\ud800", "\udfff"):
            source.write_bytes(json.dumps(fixture(3, [(code, 0, "++")])).encode("ascii"))
            result = subprocess.run(command, cwd=backend, capture_output=True, timeout=30)
            assert result.returncode != 0 and not destination.exists()
        source.write_bytes(b'{"code":"\xff"}')
        result = subprocess.run(command, cwd=backend, capture_output=True, timeout=30)
        assert result.returncode != 0 and not destination.exists()
        source.write_text(json.dumps(fixture(3, [("示例", 0, "++")])), encoding="utf8")
        result = subprocess.run(command, cwd=backend, capture_output=True, timeout=30)
        assert result.returncode == 0
        raw = destination.read_bytes()
        assert json.loads(raw)["results"]["sm2"]["events"][0]["code"] == "示例"
        result = subprocess.run(command, cwd=backend, capture_output=True, timeout=30)
        assert result.returncode != 0 and destination.read_bytes() == raw
