"""教学版本契约。固定样例与本机编辑器使用独立摘要，执行端复核整份输入。"""

import hashlib
import json
import stat
from pathlib import Path

JUDGE = Path(__file__).resolve().parents[3] / "judge"
IMAGE = "sha256:bea004d2823baf7ac5efdb7d867bd1a593015d127690dd82e2665fee6b31dde6"
_MANIFEST = "b5d7282c4b21ae29c4502d69b6dce8888e77ff1431f1c91cfaa0659c32e30837"
_TRIAL = "a0973904ab671a0ec6bb1df4ddbc25f0287f74362c31d2595c6a0420aa56030a"
FIXTURES = {
    "HT-C001": "fixtures/frame_storage",
    "HT-F001": "fixtures/frame_storage_multi",
    "HT-B001": "fixtures/frame_storage_bug",
}
TASKS = tuple(FIXTURES)
COURSE = "HT-FRAME-M2"
_COMMON = (
    "README.md",
    "CMakeLists.txt",
    "include/Frame.h",
    "include/FrameCache.h",
    "include/VideoRecorder.h",
    "src/FrameCache.cpp",
    "src/VideoRecorder.cpp",
    "src/main.cpp",
    "tests/public_tests.cpp",
)
_MULTI = _COMMON + ("tests/legacy_example.cpp",)
_PUBLIC = {
    "HT-C001": _COMMON,
    "HT-F001": _MULTI,
    "HT-B001": _MULTI
    + (
        "replay.txt",
        "tests/check_learner.cmake",
        "tests/LearnerTest.h",
        "tests/learner_driver.cpp",
        "tests/learner_tests.cpp",
    ),
}
_PACKAGE_HASH = {
    "HT-C001": "ed8133b8413358738b20e9e4240e073a6932dc13e68065f485a870e3786c1a41",
    "HT-F001": "b3c61b0a61ff242f07e84b94e7fffc3c8f9effe1cedfc9206deae55c6532a8ad",
    "HT-B001": "e0338eceda5a242e56c0ffbe53b9ba94391f4f8d593bc9810ed0e93de8b5ffcc",
}
COMPILER_MESSAGES = (
    "缺少分号、括号或其他必要符号",
    "标识符未声明，请检查名称和作用域",
    "类型不匹配，请检查参数与返回值",
    "未找到头文件，请核对引用",
    "定义缺失或重复，请核对函数签名",
    "接口或成员与题目要求不一致",
    "补测仅支持 begin、push 和 expectIds 的字面量调用",
    "编译未通过，请核对当前文件与接口",
)
EDITABLE = {
    "HT-C001": ("src/FrameCache.cpp",),
    "HT-F001": ("include/FrameCache.h", "src/FrameCache.cpp"),
    "HT-B001": ("include/FrameCache.h", "src/FrameCache.cpp", "tests/learner_tests.cpp"),
}
_FORMAL = {
    "HT-C001": ("C1", "C2", "C3", "C4"),
    "HT-F001": ("F1", "F2", "F3", "F4", "F5"),
    "HT-B001": ("B1", "B2", "B3", "B4", "B5"),
}
# 下列值来自已审核的完整文件和结构化说明，不能根据网络输入扩充或更新。
_APPROVED = {
    "HT-C001": {
        "starter": "1f294622ed970da97317d70e4d34aa18be2a7ab13afa2429f944930349584308",
        "reference": "69c70e6da58a7b6ae94a7e7673c9c32d95e849b9216d4f56ce04664ca2843449",
        "compile_error": "2269aa9268c06ddc6ba9a12c1417df69f263763557f7e9905d9333ae2d5e9ee8",
        "runtime_error": "f26f3ec960d62ed4047a069d886ae6e82b8b83b5740ece9ccfee3a54cf47f6b5",
        "resource_limit": "61cb5f55d67016ad6d29932d981dd2ddda45d1a03db61e65c38f03057543a602",
    },
    "HT-F001": {
        "starter": "fdb344e1e8597cd596def05bf4e3e6f43f6392315d8f989559c49e319a6b9e80",
        "shared_capacity": "5b901bfb654c29cadc18d93e3c0dba14a2040eef9b52c130f1772d78da210db5",
        "reference": "bd6ddbbf2e0acac199a571d6eaf1d2ee5b0a8b8912ea2276d73cf99e751c5b83",
    },
    "HT-B001": {
        "starter": "a3e3d16253187e9df242e0c4703973a26c0455cdf2d9e2e62f5504128b4d74e5",
        "single": "eb5efee861a0148aa5a43d374d74d68a1009da93ba609c3b7bfc80a24cc45e25",
        "cross": "097a0735ece1429eedc0df713934c1012add2ca771e180a01f1a9c95e1d6d08e",
    },
}
_STATEMENTS = {
    "HT-C001": "a6493483d2ec5e96dd1e38303dcc3e2593d90ef4a4291dd8b567f4deba48c3dd",
    "HT-F001": "70b64ff39339f76d6a61f84f3a3ba15d386a334fc5feb2a00799ec56a39245bc",
    "HT-B001": "1b381fd15730df9381d542bf439279e3ae01c43dab24dbf49937e07e9939ae69",
}


def _digest(data: object) -> str:
    try:
        raw = json.dumps(
            data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        raise ValueError("实战材料编码无效") from None
    return hashlib.sha256(raw).hexdigest()


def checks(task: str, kind: str) -> tuple[str, ...]:
    if task not in TASKS or kind not in ("run", "submission"):
        raise ValueError("实战任务或操作无效")
    if task == "HT-B001" and kind == "run":
        return ("B2", "B3", "B4")
    return _FORMAL[task]


def _text_size(value, limit):
    if type(value) is not str or any(ord(ch) < 32 and ch not in "\t\r\n" for ch in value):
        raise ValueError("请提供不含控制字符的文本")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        raise ValueError("需要 UTF-8 文本") from None
    if size > limit:
        raise ValueError(f"单项内容超过 {limit} 字节")
    return size


def _validate_files(task, files, evidence, *, draft=False):
    """只匹配完整的逻辑文件集，不解析用户传入的路径。"""
    if (
        task not in TASKS
        or type(files) is not dict
        or files.keys() != set(EDITABLE[task])
        or (evidence is not None and (task != "HT-B001" or type(evidence) is not dict))
    ):
        raise ValueError("实战提交的文件或说明不符合要求")
    total = sum(_text_size(value, 16 * 1024) for value in files.values())
    if total > 32 * 1024:
        raise ValueError("文件合计超过 32 KiB")
    if not draft and any(not value.strip() for value in files.values()):
        raise ValueError("运行或提交前请补齐空白文件")


def validate(task: str, files: dict, evidence: dict | None) -> str:
    _validate_files(task, files, evidence)
    digest = _digest({"task": task, "files": files, "evidence": evidence})
    if digest not in _APPROVED[task].values():
        raise ValueError("本阶段仅支持核准的本地教学材料")
    return digest


def _fields(value, allowed):
    if type(value) is not dict or not value.keys() <= allowed:
        raise ValueError("复现或说明存在未声明的字段")


def _signed(value, bits=32):
    bound = 1 << (bits - 1)
    return type(value) is int and -bound <= value < bound


def _integer(value):
    if not _signed(value):
        raise ValueError("复现记录中的编号须为 32 位整数")


def _evidence(data):
    # 未填写不是平台异常。只做结构和长度校验，B1 与 B5 由独立评测判定。
    _fields(data, {"reproduction", "explanation"})
    replay = data.get("reproduction", {})
    _fields(replay, {"input", "first_difference"})
    _text_size(replay.get("input", ""), 4096)
    difference = replay.get("first_difference", {})
    _fields(difference, {"read", "location", "expected", "actual"})
    for key in ("read", "location"):
        if key in difference:
            _integer(difference[key])
    if difference.get("read", 1) < 1:
        raise ValueError("查询序号从 1 开始")
    for name in ("expected", "actual"):
        ids = difference.get(name, [])
        if type(ids) is not list or len(ids) > 128:
            raise ValueError("复现帧号须为不超过 128 项的列表")
        for number in ids:
            _integer(number)
    explanation = data.get("explanation", {})
    _fields(explanation, {"cause", "scope", "changes", "evidence", "limitations"})
    for value in explanation.values():
        _text_size(value, 2048)


def validate_editor(task: str, files: dict, evidence: dict | None, *, draft=False) -> str:
    """本机指定账号的文件校验。该纯函数不判断账号权限，也不启用执行。"""
    _validate_files(task, files, evidence, draft=draft)
    if evidence is not None:
        _evidence(evidence)
    return _digest({"editor": True, "task": task, "files": files, "evidence": evidence})


# 这里只登记版本一题面给出的公开读操作，不能透传其他检查的标准输出。
_READS = {"HT-C001": (None,), "HT-F001": (1, -2), "HT-B001": (1, 1, -2)}
_COLUMNS = ("location", "cache", "recorder_location", "recorder", "calls")


def _frames(values):
    return (
        type(values) is list
        and len(values) <= 16
        and all(
            type(frame) is list
            and len(frame) == 4
            and _signed(frame[0])
            and _signed(frame[1])
            and _signed(frame[2], 64)
            and type(frame[3]) is int
            and frame[3] in (0, 1)
            for frame in values
        )
    )


def valid_public_rows(task: str, rows) -> bool:
    if type(task) is not str or task not in _READS:
        return False
    reads = _READS[task]
    if type(rows) is not list or len(rows) != len(reads):
        return False
    for index, (row, location) in enumerate(zip(rows, reads, strict=True), 1):
        keys = _COLUMNS if location is not None else ("cache", "recorder", "calls")
        if type(row) is not dict or set(row) != set(keys):
            return False
        if type(row["calls"]) is not int or row["calls"] != index:
            return False
        if location is not None and any(
            type(row[key]) is not int or row[key] != location
            for key in ("location", "recorder_location")
        ):
            return False
        if not _frames(row["cache"]) or not _frames(row["recorder"]):
            return False
    return True


def format_public_rows(rows) -> str:
    # JSON 列读回时可能重排字段，展示时统一按公开入口的顺序编码。
    return "\n".join(
        json.dumps({k: row[k] for k in _COLUMNS if k in row}, separators=(",", ":")) for row in rows
    )


def public_example(task: str) -> dict[str, str]:
    """公开输入与预期可在只携带标准库和清单的评测端复建。"""
    if task not in _READS:
        raise ValueError("未登记的公开样例")
    frames = {
        None: [[1, 2, 1040, 0]],
        1: [[1, 101, 1000, 1], [1, 102, 1040, 0], [1, 103, 1080, 0]],
        -2: [[-2, 201, 2000, 1], [-2, 202, 2040, 0]],
    }
    if task == "HT-C001":
        commands = "1\npush 1 9 1000 1\npush 1 2 1040 0\nread"
    else:
        commands = "3\npush 1 101 1000 1\npush 1 102 1040 0\npush 1 103 1080 0\n"
        if task == "HT-B001":
            commands += "read 1\n"
        commands += "push -2 201 2000 1\npush -2 202 2040 0\nread 1\nread -2"
        if task == "HT-B001":
            commands += "\n"
    expected = []
    for index, location in enumerate(_READS[task], 1):
        row = {"cache": frames[location], "recorder": frames[location], "calls": index}
        if location is not None:
            row.update(location=location, recorder_location=location)
        expected.append(row)
    return {"input": commands, "expected": format_public_rows(expected)}


def profile(task: str, name: str) -> dict:
    if task not in TASKS or name not in _APPROVED[task]:
        raise ValueError("未知教学样例")
    from app.coding.samples import load_sample

    sample = load_sample(task, name)
    if validate(task, **sample) != _APPROVED[task][name]:
        raise ValueError("样例内容已经改变")
    return sample


def read_material(path: Path, *, limit: int = 16384) -> str:
    """白名单内的本机材料也须是有限大小、无链接的普通文件。"""
    if path.resolve() != path.absolute() or path.is_symlink() or not path.is_relative_to(JUDGE):
        raise ValueError("材料路径不可用")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError("材料类型或大小不符")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) != info.st_size:
        raise ValueError("材料大小已改变")
    return data.decode("utf-8")


def public_files(task: str) -> dict[str, str]:
    """只读取冻结的公开文件，绝不根据客户端路径或目录扫描结果下发文件。"""
    if task not in TASKS:
        raise ValueError("未知教学任务")
    root = JUDGE / FIXTURES[task]
    files = {path: read_material(root / path) for path in _PUBLIC[task]}
    if _digest(files) != _PACKAGE_HASH[task]:
        raise ValueError("起始工程与审核记录不一致")
    return files


def version_spec(task: str) -> dict:
    if task not in TASKS:
        raise ValueError("未知教学任务")
    path = JUDGE / FIXTURES[task] / "README.md"
    statement = read_material(path, limit=65536).replace("\r\n", "\n")
    if hashlib.sha256(statement.encode()).hexdigest() != _STATEMENTS[task]:
        raise ValueError("已审核题面发生变化")
    return {
        "statement": statement,
        "project_ref": f"{FIXTURES[task]}@{_MANIFEST}",
        "judge_ref": f"m2-v1/{task}@{_digest(_APPROVED[task])}",
        "editable_paths": list(EDITABLE[task]),
        "environment": {"image": IMAGE, "language": "C++17", "gcc": "13.3.0"},
        "resource_limits": {
            "file_bytes": 16384,
            "total_bytes": 32768,
            "compile": {
                "wall_s": 20,
                "cpu_s": 12,
                "cpus": 1,
                "memory_mb": 512,
                "pids": 32,
                "tmp_mb": 64,
                "output_bytes": 1048576,
            },
            "run": {
                "wall_s": 5,
                "cpu_s": 2,
                "cpus": 1,
                "memory_mb": 128,
                "pids": 16,
                "tmp_mb": 16,
                "output_bytes": 65536,
            },
        },
        "requirements": [
            {
                "code": code,
                "public": code in checks(task, "run"),
                "criterion": "complete_only" if code == "B5" else "automatic",
            }
            for code in checks(task, "submission")
        ],
        "feedback_policy": {"protected": "category_only", "b5_content": "manual_review"},
        "trial_report_ref": f"m1-local@{_TRIAL}",
    }


def matches_version(task: str, version) -> bool:
    try:
        spec = version_spec(task)
        return (
            version.version == version.revision == 1
            and version.disabled_at is None
            and _digest({k: getattr(version, k) for k in spec}) == _digest(spec)
        )
    except (AttributeError, ValueError, OSError):
        return False
