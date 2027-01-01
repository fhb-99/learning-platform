"""只读合成作答序列，比较两种复习规则的日程与负担。"""

import argparse
import hashlib
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from app.practice import RULE_VERSION, review_schedule

VERSIONS = {"current": RULE_VERSION, "sm2": "sm2-binary-v1"}
BUILD = Path(__file__).resolve().parents[2] / "build"
DAY = timedelta(days=1)


@dataclass
class Card:
    code: str
    first: date
    answers: list[bool]
    due: date | None = None
    used: int = 0
    streak: int = 0
    interval: int = 0
    factor: int = 250  # 以百分之一为单位，避免浮点误差导致向上取整多一天。

    def answer(self, day, rule):
        correct = self.answers[self.used]
        old_due = self.due
        quality = None
        if rule == "current":
            self.streak, self.interval, _ = review_schedule(correct, self.streak)
        else:
            quality = 4 if correct else 2
            self.streak = self.streak + 1 if correct else 0
            if self.streak < 2:
                self.interval = 1
            elif self.streak == 2:
                self.interval = 6
            else:
                self.interval = (self.interval * self.factor + 99) // 100
            # SM-2 的两档近似，错误重置连续答对次数，不重置难度。
            penalty = 5 - quality
            self.factor = max(130, self.factor + 10 - penalty * (8 + 2 * penalty))
        self.used += 1
        self.due = day + timedelta(days=self.interval)
        return {
            "code": self.code,
            "day": day.isoformat(),
            "attempt": self.used,
            "due": old_due.isoformat() if old_due else None,
            "is_review": old_due is not None,
            "late_days": (day - old_due).days if old_due else 0,
            "correct": correct,
            "quality": quality,
            "ef": self.factor / 100 if rule == "sm2" else None,
            "streak": self.streak,
            "interval": self.interval,
            "next_due": self.due.isoformat(),
        }


def _date(value):
    if type(value) is not str or date.fromisoformat(value).isoformat() != value:
        raise ValueError("日期必须是 YYYY-MM-DD")
    return date.fromisoformat(value)


def _inputs(spec):
    if type(spec) is not dict or spec.keys() != {"start", "end", "study_days", "questions"}:
        raise ValueError("实验输入字段不完整或存在未知字段")
    start, end = _date(spec["start"]), _date(spec["end"])
    if start > end or type(spec["study_days"]) is not list:
        raise ValueError("观察期或学习日历无效")
    calendar = {_date(value) for value in spec["study_days"]}
    if len(calendar) != len(spec["study_days"]) or any(not start <= d <= end for d in calendar):
        raise ValueError("学习日重复或不在观察期内")
    if type(spec["questions"]) is not list or not spec["questions"]:
        raise ValueError("需要至少一道客观题")
    cards = {}
    for q in spec["questions"]:
        if type(q) is not dict or q.keys() != {"code", "first_day", "answers"}:
            raise ValueError("客观题字段无效")
        code, first, answers = q["code"], _date(q["first_day"]), q["answers"]
        if type(code) is not str or not code.strip() or code.strip() != code or code in cards:
            raise ValueError("题号无效或重复")
        try:
            code.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("题号必须是有效 UTF-8 字符") from None
        if not start <= first <= end:
            raise ValueError("首学日不在观察期内")
        if type(answers) is not list or any(type(a) is not bool for a in answers):
            raise ValueError("作答序列只能含 true 和 false")
        cards[code] = Card(code, first, answers)
    return start, end, calendar, [cards[key] for key in sorted(cards)]


def simulate(spec, rule):
    if rule not in VERSIONS:
        raise ValueError("未知复习规则")
    start, end, calendar, cards = _inputs(spec)
    events, daily, exhausted = [], [], set()
    for offset in range((end - start).days + 1):
        day = start + offset * DAY
        reviews = late = new = due = 0
        for card in cards:
            if (card.due or card.first) > day:
                continue
            due += int(card.due is not None)
            if card.used == len(card.answers):
                exhausted.add(card.code)
                continue
            if day not in calendar:
                continue
            event = card.answer(day, rule)
            events.append(event)
            reviews += int(event["is_review"])
            late += int(event["late_days"] > 0)
            new += int(not event["is_review"])
        daily.append(
            {
                "day": day.isoformat(),
                "study": day in calendar,
                "due_reviews": due,
                "first_answers": new,
                "reviews": reviews,
                "late_reviews": late,
            }
        )
    overdue = [c.code for c in cards if c.due is not None and c.due < end]
    return {
        "rule": rule,
        "rule_version": VERSIONS[rule],
        "events": events,
        "daily": daily,
        "summary": {
            "reviews": sum(row["reviews"] for row in daily),
            "peak_reviews": max(row["reviews"] for row in daily),
            "overdue_questions": len(overdue),
            "late_reviews": sum(row["late_reviews"] for row in daily),
        },
        "overdue_codes": overdue,
        "exhausted": sorted(exhausted),
        "remaining": [
            {
                "code": c.code,
                "attempts": c.used,
                "next_due": c.due.isoformat() if c.due else None,
                "first_day": c.first.isoformat(),
            }
            for c in cards
        ],
    }


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("输入中存在重复字段")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    path = args.output.resolve()
    if not path.is_relative_to(BUILD) or path.suffix != ".json":
        parser.error("结果文件须为本工作树 build 下的 JSON 文件")
    try:
        raw = args.input.read_bytes()
        spec = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        runs = {k: simulate(spec, k) for k in VERSIONS}
        result = {
            "input_sha256": hashlib.sha256(raw).hexdigest(),
            "start": spec["start"],
            "end": spec["end"],
            "results": runs,
        }
        rendered = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        content = rendered.encode("utf-8")
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open("xb") as stream:
            stream.write(content)
    except (ValueError, OverflowError, RecursionError, OSError) as exc:
        parser.error(f"读取、模拟或保存失败，请检查输入与输出位置。{exc}")
    for key, data in result["results"].items():
        print(key, data["rule_version"], data["summary"], "exhausted", data["exhausted"])


if __name__ == "__main__":
    main()
