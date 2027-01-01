# HT-B001　历史帧丢失的离线试评

本目录供制题者复跑固定的 C++17 教学样例。只执行可信本地代码，不具备提交隔离能力。两个演示轮次共用一份修复实现，分别构建单路测试和补充跨通道断言的测试。它们不计入平台作答或打卡。

## 复跑

在本工作树根目录使用 Python 3.10 及以上、CMake 3.20 及以上以及 C++17 编译器。Windows 使用 MinGW 与 mingw32-make。

```powershell
python -B judge/ht_b001/run.py --build-dir build/ht-b001-win
python -B judge/ht_b001/test_run.py -v
```

Linux 可使用 GCC 与 Ninja。

```sh
python3 -B judge/ht_b001/run.py --build-dir build/ht-b001-linux
python3 -B judge/ht_b001/test_run.py -v
```

第一行构建并执行试评，第二行检查 Python 判据。两个平台各用独立的 `build/` 或 `out/` 子目录。重跑会替换该目录内本任务的 `report.json`，留档请另选目录。报告使用 UTF-8。程序不匹配、编译失败、未发现执行记录、超时、两次运行不一致或必要字段缺失时，试评返回非零状态。

## 先看两轮差异

`Trial: PASS` 表示试评器正确区分了预设的成功和失败情况。查看 `report.json` 中的 `rounds`，按顺序对照 [单路测试](tests/single.cpp) 和 [追加跨通道断言后的测试](tests/cross.cpp)。

| 测试 | 故障版 | 参考版 | 示范修复版 | B4 补测 |
| --- | --- | --- | --- | --- |
| single | 通过 | 通过 | 通过 | 未通过。测试只查第一路刚写满时的结果 |
| cross | 第 2 条断言失败 | 通过 | 通过 | 通过。故障版在另一通道写入后只剩 103 |

每轮的 `checks` 列出 B1 至 B5，`automatic_passed` 汇总可自动判定的部分。B5 只检查填写完整性，`explanation.manual_review` 始终待人工核对。文字是否能解释故障现象和修改依据，需结合对应实现和运行证据判断。

### 为什么这条断言有效

- **B1 复现。** 使用练习包的 [原始输入](../fixtures/frame_storage_bug/replay.txt) 和 [示范说明](example.json)。容量为 3，通道 1 已写入 101、102、103。通道 −2 接着写入 201、202。第二次读取通道 1 是第一个差异点，期望三帧，实际只剩 103。第三次读取通道 −2 仍是 201、202。报告保留 `reproduction.input` 与 `first_difference`。
- **B2 修复。** [检查清单](checks.json) 还覆盖容量 2 的三路变序输入，以及容量 1 的交替覆盖。核对请求位置、缓存快照、录像端收到的位置、完整帧和调用次数。报告 `variants → 版本名 → checks → B2` 中的 `replay_passed` 只表示原序列结果，`passed` 同时要求 `alternatives` 两个场景通过。
- **B3 回归。** 独立编译旧调用方，检查单路限长、无参查询与清空、未知位置、按路清空。每个场景新开进程，场景内保持连续状态。
- **B4 补测。** 只读驱动记录容量、每次写入和每条断言的编号、通道、期望与实际。核对操作及期望与独立判据一致，再对照同版业务入口真实的读取结果。每轮 `runs` 记录三版的事件、断言数、退出码和失败编号。仅当故障版命中第二条目标断言且参考、修复两版完整通过，才判为有效。空模板以退出码 2 和零断言作为拒绝对照，写入 `empty_test`。驱动未正常完成、仅有非零退出码或无关断言失败均不能证明捕获原故障。
- **B5 说明。** 单独保存根因、影响范围、修改、验证依据和未覆盖环境。空白、缺项及非文本均不合格。

## 故障对照和材料边界

| 版本 | 改动 | 应当未通过的要求 |
| --- | --- | --- |
| faulty | 起始工程，共享一个总容量 | B2 |
| reference | 复用上一题的独立缓存 | 无 |
| fixed | [示范修复](fixed/FrameCache.cpp)按位置维护链表 | 无 |
| sample_only | 只在容量为 3 时正确 | B2。公开输入通过，变序和容量 1 暴露缺陷 |
| broken_clear | 指定位置却清空所有记录 | B3 |
| drop_delivery | 使用修复版缓存，录像端漏收每批首帧 | B2。缓存结果正确，消费端序列不全 |

`bin/ht_b001_<版本名>` 可直接接收报告内各项的 `input`。旧例、公开测试和补测程序分别以 `legacy_`、`public_`、`b4_` 开头，Windows 加 `.exe`。每个实际程序对相同输入运行两次。六个业务版本各跑四组输入。两份补测分别按故障、参考、修复三套配对的头文件与实现重建。构建前后和试评结束时核对 `sources`，并逐份核对编译目录的测试源及公开头文件。每份补测的 `source_sha256` 应在三版之间一致，两轮之间不同。

只将 [独立练习包](../fixtures/frame_storage_bug/README.md) 复制给学习者。允许修改 `include/FrameCache.h`、`src/FrameCache.cpp`、`tests/learner_tests.cpp`。练习包可单独构建。制题试评则复用 [HT-F001 的运行和解析函数](../ht_f001/run.py)、[参考缓存](../ht_f001/reference/) 与 [漏收反例](../ht_f001/variants/VideoRecorder.cpp)。清单中各整数下标从 0 开始，`expected` 按读取顺序人工标注。修改正式判据时需复核版本和清单摘要。此处判据只覆盖所列受控教学样例，不替代任意学习者提交的在线评测或安全隔离。
