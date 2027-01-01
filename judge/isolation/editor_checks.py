"""本机工作台的运行阶段检查。不把编译器、执行端原文和隐藏数据送回业务端。"""

import re
import secrets

from app.coding import catalog

if __package__:
    from . import editor_assertions as tests
    from . import materials, trial
    from .m2_audit import need
else:
    import editor_assertions as tests
    import materials
    import trial
    from m2_audit import need


def reference_driver(data):
    # 仅传固定摘要校验过的参考实现和公开驱动。单独编译一个包含二者的翻译单元。
    files = materials._cache(data, "HT-B001", "reference")
    for key in ("tests/LearnerTest.h", "tests/learner_driver.cpp"):
        files[key] = data[materials.FIXTURES["HT-B001"] + key]
    files["driver.cpp"] = b'#include "src/FrameCache.cpp"\n#include "tests/learner_driver.cpp"\n'
    return files, ["driver.cpp"]


def guard_entry(files, entry):
    # 受信测试全部正常返回后才写出本轮结束标记。提前输出 PASS 并 exit(0) 不算完成。
    marker = secrets.token_hex(16).encode("ascii") + b"\n"
    source = files[entry]
    need(source.count(b"int main()") == 1)
    files[entry] = (
        source.replace(b"int main()", b"int checked_main()")
        + b'\nint main() { int rc = checked_main(); std::cout << "'
        + marker[:-1]
        + b'\\n"; return rc; }\n'
    )
    return marker


def compiler_error(stderr, changes):
    location = None
    # 只识别可编辑文件和实际行列范围。不回显编译器给出的任意名称、源码行及路径。
    match = re.search(
        rb"^(?:\./)?(src/FrameCache\.cpp|include/FrameCache\.h|tests/learner_tests\.cpp)"
        rb":([0-9]{1,5}):([0-9]{1,5}): (?:fatal )?error: ([^\n]*)",
        stderr,
        re.MULTILINE,
    )
    if match:
        path = match[1].decode("ascii")
        line, column = int(match[2]), int(match[3])
        if path in changes and 0 < line <= changes[path].count(b"\n") + 2 and 0 < column <= 65536:
            location = {"file": path, "line": line, "column": column}
    text = match[4] if match else stderr
    categories = (
        (b"expected ", b"missing terminating", b"unterminated"),
        (b"not declared", b"does not name a type", b"undeclared"),
        (b"cannot convert", b"invalid conversion", b"could not convert", b"no match for"),
        (b"No such file or directory",),
        (b"undefined reference", b"multiple definition", b"redefinition"),
        (b"has no member", b"no declaration matches", b"no matching function"),
    )
    for index, patterns in enumerate(categories):
        if any(p in text for p in patterns):
            return location, catalog.COMPILER_MESSAGES[index]
    return location, catalog.COMPILER_MESSAGES[-1]


def normalize_evidence(evidence, replay):
    # 允许手写复现记录有缩进、空行或不同换行。仍逐行比对实际命令和全部字段。
    record = evidence.get("reproduction", {})
    typed = [line.split() for line in record.get("input", "").splitlines() if line.strip()]
    canonical = replay[0].decode("ascii")
    if typed != [line.split() for line in canonical.splitlines()]:
        return evidence
    return {**evidence, "reproduction": {**record, "input": canonical}}


def observe_test(test, name, output, exit_code, audit):
    """逐条还原操作及断言，故障和参考两版另外与独立模型交叉验证。"""
    version = name.removeprefix("b4_")
    (record,) = trial.parse_output(output, 1)
    need(type(record) is dict and type(record.get("events")) is list)
    actual = []
    for event in record["events"]:
        need(type(event) is dict)
        if event.get("op") == "expect":
            ids = event.pop("actual", None)
            need(type(ids) is list and all(type(i) is int and -(2**31) <= i < 2**31 for i in ids))
            actual.append(ids)
    need(trial._same(record, test))
    if version != "current":
        need(actual == tests.replay(test, version))
    failures = tests.differences(test, actual)
    count = record["assertions"]
    need(exit_code == (int(bool(failures)) if count else 2))
    audit["b4"].append(
        {
            "version": version,
            "assertions": count,
            "failed_assertions": failures,
            "learner_object_sha256": audit["learner_object_sha256"],
        }
    )
    passed = count and (bool(failures) if version == "faulty" else not failures)
    return count, ([] if passed else ["B4"])
