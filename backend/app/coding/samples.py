"""仅由受控预置工具与回归测试读取教学样例。对外接口绝不接受样例名或本机路径。"""

import hashlib
import json
from pathlib import Path

from app.coding.catalog import EDITABLE, FIXTURES, JUDGE
from app.coding.catalog import read_material as _read

_EVIDENCE = "edb34c978a286ac7e9686348a87273706f75fceaec8df615a3bb89ff280fa3a8"


def load_sample(task: str, name: str) -> dict:
    """从固定样例组成完整编辑区；读取后还须核对批准时的整份摘要。"""
    package = JUDGE / FIXTURES[task]
    files = {key: _read(package / key) for key in EDITABLE[task]}
    evidence = None
    cpp = "src/FrameCache.cpp"
    if name == "starter":
        pass
    elif task == "HT-C001":
        if name == "reference":
            files[cpp] = _read(JUDGE / "ht_c001/reference/FrameCache.cpp")
        elif name == "compile_error":
            files[cpp] += '\nstatic_assert(false, "M2 compile check");\n'
        elif name in ("runtime_error", "resource_limit"):
            # 仅在固定隔离用例中验证异常退出及输出上限，不引入无限循环。
            source, action = (
                ("cstdlib", "std::exit(23);")
                if name == "runtime_error"
                else (
                    "cstdio",
                    'for (int i=0; i<8192; ++i) std::fputs("limit-check\\n", stdout);',
                )
            )
            files[cpp] = f"#include <{source}>\n" + files[cpp].replace(
                "capacity_(capacity) {}", "capacity_(capacity) {" + action + "}"
            )
        else:
            raise ValueError("未核准的练习样例")
    elif task == "HT-F001" and name in ("reference", "shared_capacity"):
        for key in files:
            path = (
                JUDGE / "ht_f001/reference" / Path(key).name
                if name == "reference"
                else JUDGE / FIXTURES["HT-B001"] / key
            )
            files[key] = _read(path)
    elif task == "HT-B001" and name in ("single", "cross"):
        for key in ("include/FrameCache.h", cpp):
            files[key] = _read(JUDGE / "ht_b001/fixed" / Path(key).name)
        files["tests/learner_tests.cpp"] = _read(JUDGE / f"ht_b001/tests/{name}.cpp")
        raw = _read(JUDGE / "ht_b001/example.json")
        if hashlib.sha256(raw.encode()).hexdigest() != _EVIDENCE:
            raise ValueError("核准的说明样例已改变")
        evidence = json.loads(raw)
    else:
        raise ValueError("未核准的练习样例")
    return {"files": files, "evidence": evidence}
