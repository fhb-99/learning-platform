"""隔离试评的固定材料。仅接收本地审核过的教学样例，不从请求读取文件或命令。"""

import hashlib
import json
import os
import stat
from pathlib import Path

JUDGE = Path(__file__).resolve().parents[1]
# 清单和每份材料均按原始字节锁定，包含换行符。换版须先重新核验整组对照。
MANIFEST_SHA256 = "b5d7282c4b21ae29c4502d69b6dce8888e77ff1431f1c91cfaa0659c32e30837"
MAX_FILE_BYTES = 16 * 1024
MAX_TOTAL_BYTES = 32 * 1024
HEADER = "include/FrameCache.h"
IMPLEMENTATION = "src/FrameCache.cpp"
LEARNER_TEST = "tests/learner_tests.cpp"
EDITABLE = {
    "HT-C001": (IMPLEMENTATION,),
    "HT-F001": (HEADER, IMPLEMENTATION),
    "HT-B001": (HEADER, IMPLEMENTATION, LEARNER_TEST),
}
FIXTURES = {
    "HT-C001": "fixtures/frame_storage/",
    "HT-F001": "fixtures/frame_storage_multi/",
    "HT-B001": "fixtures/frame_storage_bug/",
}


def _source(data):
    if type(data) is not bytes or not (0 < len(data) <= MAX_FILE_BYTES) or b"\0" in data:
        raise ValueError("invalid_source")
    if not data.decode("utf-8").strip():
        raise ValueError("empty_source")
    return data


def validate_changes(task, changes):
    """按完整逻辑路径匹配，不做大小写折叠、路径正规化或链接展开。"""
    if type(task) is not str or task not in EDITABLE or type(changes) is not dict or not changes:
        raise ValueError("invalid_submission")
    allowed = EDITABLE[task]
    if len(changes) > len(allowed) or any(type(k) is not str or k not in allowed for k in changes):
        raise ValueError("undeclared_file")
    files = {name: _source(data) for name, data in changes.items()}
    if sum(map(len, files.values())) > MAX_TOTAL_BYTES:
        raise ValueError("submission_too_large")
    return files


def _read(base, name):
    # 逐层以目录文件描述符打开，拒绝目录替换、终端符号链接、硬链接及非普通文件。
    parts = name.split("/")
    if any(p in ("", ".", "..") or "\\" in p for p in parts):
        raise ValueError("invalid_path")
    fd = os.dup(base)
    try:
        for i, part in enumerate(parts):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            if i < len(parts) - 1:
                flags |= os.O_DIRECTORY
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE_BYTES:
            raise ValueError("invalid_material")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            return _source(stream.read(MAX_FILE_BYTES + 1))
    finally:
        os.close(fd)


def snapshot(root=JUDGE):
    """一次性读取并核验字节，编译阶段只使用此内存快照，避免二次按路径取材。"""
    root = Path(root).absolute()
    if root.resolve() != root:
        raise ValueError("linked_root")
    try:
        base = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            manifest = _read(base, "isolation/approved.json")
            if hashlib.sha256(manifest).hexdigest() != MANIFEST_SHA256:
                raise ValueError("changed_manifest")
            approved = json.loads(manifest)
            entries = {}
            for name, expected in approved.items():
                data = _read(base, name)
                if hashlib.sha256(data).hexdigest() != expected:
                    raise ValueError("changed_material")
                entries[name] = data
            return entries
        finally:
            os.close(base)
    except OSError:
        raise ValueError("unavailable_material") from None


def _cache(data, task, version):
    base = FIXTURES[task]
    files = {k: data[base + k] for k in ("include/Frame.h", HEADER, IMPLEMENTATION)}
    if (task, version) in (
        ("HT-C001", "starter"), ("HT-F001", "shared_capacity"), ("HT-B001", "faulty")
    ):
        # F 题的反例直接选用 B 题给定的共享总容量实现。
        if version == "shared_capacity":
            changes = {k: data[FIXTURES["HT-B001"] + k] for k in (HEADER, IMPLEMENTATION)}
        else:
            changes = {IMPLEMENTATION: files[IMPLEMENTATION]}
    elif task == "HT-C001" and version in ("reference", "drop_delivery"):
        changes = {IMPLEMENTATION: data["ht_c001/reference/FrameCache.cpp"]}
    elif (task, version) in (
        ("HT-F001", "reference"), ("HT-B001", "reference"), ("HT-B001", "fixed")
    ):
        source = "ht_b001/fixed/" if version == "fixed" else "ht_f001/reference/"
        changes = {k: data[source + k.split("/")[-1]] for k in (HEADER, IMPLEMENTATION)}
    else:
        raise ValueError("unknown_profile")
    files.update(validate_changes(task, changes))
    return files


def program(data, task, version):
    base = FIXTURES[task]
    files = _cache(data, task, version)
    for name in ("src/main.cpp", "src/VideoRecorder.cpp", "include/VideoRecorder.h"):
        files[name] = data[base + name]
    if version == "drop_delivery":
        # 仅此制题对照替换只读消费者，提交文件白名单不允许这一操作。
        files["src/VideoRecorder.cpp"] = data["ht_c001/variants/drop_delivery.cpp"]
    return files, ["src/main.cpp", IMPLEMENTATION, "src/VideoRecorder.cpp"]


def learner_object(data, test):
    if test not in ("single", "cross"):
        raise ValueError("unknown_test")
    files = validate_changes("HT-B001", {LEARNER_TEST: data[f"ht_b001/tests/{test}.cpp"]})
    for name in ("tests/LearnerTest.h", "include/Frame.h"):
        files[name] = data[FIXTURES["HT-B001"] + name]
    return files, [LEARNER_TEST]


def link_learner(data, version, obj):
    # 测试的源文件在只提供公开接口的独立容器内编译。这里仅接收本轮生成的对象。
    files = _cache(data, "HT-B001", version)
    for name in ("tests/LearnerTest.h", "tests/learner_driver.cpp"):
        files[name] = data[FIXTURES["HT-B001"] + name]
    files["learner.o"] = obj
    return files, ["tests/learner_driver.cpp", IMPLEMENTATION, "learner.o"]
