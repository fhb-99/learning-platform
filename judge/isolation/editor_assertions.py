"""B4 补测的公开 C++ 子集及独立重放。业务端与执行端都能按快照复核。"""

import re

TEST = "tests/learner_tests.cpp"
# 最多 64 个操作，避免正常的公开驱动产生超过 64 KiB 的事件记录。
MAX_OPERATIONS = 64
_SKIP = re.compile(r"(?:[ \t\r\n]+|//[^\r\n]*|/\*.*?\*/)*", re.DOTALL)
_TOKEN = re.compile(
    r'#[ \t]*include[ \t]*"LearnerTest\.h"|[a-zA-Z_]\w*|(?:0|[1-9][0-9]*)(?:LL|ll)?|[{},();+-]',
    re.ASCII,
)


class InvalidTest(ValueError):
    def __init__(self, text, offset):
        super().__init__("invalid_learner_test")
        self.location = {
            "file": TEST,
            "line": text.count("\n", 0, offset) + 1,
            "column": offset - text.rfind("\n", 0, offset),
        }


class _Reader:
    def __init__(self, source):
        self.text = source
        self.pos = 0
        # 不接受预处理续行。否则 C++ 可能把下一条合法操作吞入行注释。
        splice = re.search(r"\\[ \t]*[\r\n]", source)
        if splice:
            raise InvalidTest(source, splice.start())

    def take(self, *allowed):
        start = _SKIP.match(self.text, self.pos).end()
        token = _TOKEN.match(self.text, start)
        if not token or (allowed and token[0] not in allowed):
            raise InvalidTest(self.text, start)
        self.pos = token.end()
        return token[0]

    def accept(self, literal):
        start = _SKIP.match(self.text, self.pos).end()
        token = _TOKEN.match(self.text, start)
        if not token or token[0] != literal:
            return False
        self.pos = token.end()
        return True

    def number(self, *, minimum=-(2**31), maximum=2**31 - 1):
        sign = -1 if self.accept("-") else 1
        if sign == 1:
            self.accept("+")
        start = _SKIP.match(self.text, self.pos).end()
        token = self.take().rstrip("Ll")
        if not token.isdigit() or len(token) > 19:
            raise InvalidTest(self.text, start)
        value = sign * int(token)
        if not minimum <= value <= maximum:
            raise InvalidTest(self.text, start)
        return value

    def frame(self):
        self.accept("Frame")
        self.take("{")
        channel = self.number()
        self.take(",")
        frame_id = self.number()
        self.take(",")
        timestamp = self.number(minimum=-(2**63), maximum=2**63 - 1)
        self.take(",")
        key = self.take("0", "1", "true", "false")
        self.take("}")
        return [channel, frame_id, timestamp, int(key in ("1", "true"))]

    def ids(self):
        self.take("{")
        values = []
        while not self.accept("}"):
            if len(values) >= 128:
                raise InvalidTest(self.text, self.pos)
            if values:
                self.take(",")
            values.append(self.number())
        return values


def parse_test(source):
    """校验后仍直接编译提交的原字节。不能执行额外语句、宏或伪造测试输出。"""
    reader = _Reader(source)
    if not reader.take().startswith("#"):
        raise InvalidTest(source, 0)
    body = _SKIP.match(source, reader.pos).end()
    gap = re.sub(r"/\*.*?\*/", "", source[reader.pos : body], flags=re.DOTALL)
    if "\n" not in gap and "\r" not in gap:
        # 与 #include 写在同一行的函数声明会被预处理器忽略，不能等到链接时才发现。
        raise InvalidTest(source, body)
    for token in ("void", "learnerTests", "(", ")", "{"):
        reader.take(token)
    events = []
    count = 0
    while not reader.accept("}"):
        if len(events) == MAX_OPERATIONS:
            raise InvalidTest(source, _SKIP.match(source, reader.pos).end())
        op = reader.take("begin", "push", "expectIds") if events else reader.take("begin")
        reader.take("(")
        if op == "begin":
            event = {"op": op, "capacity": reader.number(minimum=1, maximum=128)}
        elif op == "push":
            event = {"op": op, "frame": reader.frame()}
        else:
            channel = reader.number()
            reader.take(",")
            count += 1
            event = {
                "op": "expect",
                "index": count,
                "location": channel,
                "expected": reader.ids(),
            }
        reader.take(")")
        reader.take(";")
        events.append(event)
    end = _SKIP.match(source, reader.pos).end()
    if end != len(source):
        raise InvalidTest(source, end)
    return {"completed": True, "assertions": count, "events": events}


def replay(test, version):
    """独立按路或按共享容量重放。不使用学习者给出的期望来预测真实结果。"""
    history = []
    capacity = 0
    observations = []
    for event in test["events"]:
        if event["op"] == "begin":
            capacity = event["capacity"]
            history.clear()
        elif event["op"] == "push":
            history.append(event["frame"])
        else:
            candidates = history[-capacity:] if version == "faulty" else history
            ids = [frame[1] for frame in candidates if frame[0] == event["location"]]
            observations.append(ids[-capacity:])
    return observations


def differences(test, actual):
    assertions = [event for event in test["events"] if event["op"] == "expect"]
    return [
        event["index"]
        for event, ids in zip(assertions, actual, strict=True)
        if event["expected"] != ids
    ]
