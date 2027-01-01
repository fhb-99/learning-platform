# HT-F001　多相机帧缓存离线试评

本目录供制题者使用。程序只运行自编、可信的本地 C++17 样例，不提供隔离环境。练习时只复制 [frame_storage_multi](../fixtures/frame_storage_multi/) 到新的练习目录，按其中的 [说明](../fixtures/frame_storage_multi/README.md) 操作。保留起始工程不变。学习者仅修改 `include/FrameCache.h` 和 `src/FrameCache.cpp`，不分发本目录中的答案、反例和检查清单。

## 复跑

需要 Python 3.10 及以上、CMake 3.20 及以上和 C++17 编译器。在工作树根目录任选一组命令。第一行构建并执行全部试评，第二行运行 Python 规则回归。Windows 使用 MinGW 和 mingw32-make。

```powershell
python judge/ht_f001/run.py --build-dir build/ht-f001-win
python -B judge/ht_f001/test_run.py -v
```

Linux 可使用 GCC 和 Ninja。

```sh
python3 judge/ht_f001/run.py --build-dir build/ht-f001-linux
python3 -B judge/ht_f001/test_run.py -v
```

输出目录应是本工作树 `build/` 或 `out/` 下的独立子目录。两个平台分开构建，重跑会更新同一份 `report.json`。若需留存旧结果，请另选目录。构建或运行出错、证据缺失、重复结果不一致、任一版本与预期不符时，程序返回非零状态。

## 怎样读结果

`Trial: PASS` 表示试评中的正确版和每个反例都产生了约定结果。各行的 `FAIL` 是对应实现确实未满足该项要求。只有参考版应在所有要求上通过。

| 版本 | 内容 | 预期未通过的要求 | 独立旧程序 |
| --- | --- | --- | --- |
| starter | 原单路功能可用，新重载为占位 | F1 至 F5 | 通过 |
| reference | 按通道独立缓存 | 无 | 通过 |
| wrong_route | 将负位置帧错投到通道 1 | F1、F5 | 通过 |
| shared_capacity | 让全部通道共用总容量 | F2、F5 | 通过 |
| clear_all | 对任意指定位置清空全部数据 | F3、F4、F5 | 通过 |
| legacy_read | 无参查询误读通道 −2 | F4 | 失败 |
| legacy_clear | 无参清空误删所有通道 | F4、F5 | 通过 |
| drop_delivery | 录像端漏收每个非空批次的首帧 | F5 | 通过 |
| wrong_delivery | 录像端将位置一律记成 1 | F5 | 通过 |

每个版本分别编译配套的头文件与实现，搭配同一业务入口和旧程序。最后两个对照版只更换录像消费者，逐次确认缓存、请求位置与调用次数正确。旧程序只写通道 1，因此它本身发现不了无参清空连带删除其他通道。F4 还会在多路共存时交替使用无参接口和明确指定通道 1 的接口。

[检查清单](checks.json) 里有六组输入。每组使用新进程，组内操作连续。整数步骤引用 `frames` 中从 0 开始的帧下标，`expected` 中的每组下标对应一次读取的完整批次。F2 分别测试容量 2 和 1。F5 的前十次读取对应题面五步，每步依次读取通道 1、−2。帧号和位置与题面一致，部分时间戳、关键帧标记与公开测试不同，须原样保留本次实际输入的字段。后续在同一对象中追加通道 0、重复帧号、大时间戳及未知位置查询。各场景、独立旧程序和两套公开测试均运行两次。

查看 `report.json` 中 `variants → 版本名 → checks → 检查编号`。其中 `input` 可直接送入输出目录的 `bin/ht_f001_<版本名>`，Windows 加 `.exe`。`expected` 与 `actual` 保留每次观测，`fields` 列出该项判据，`differences` 标出从 1 开始的读取序号与差异字段。F2 的容量 1 结果存于 `capacity_one`，F4 合并判定同一版本的 `legacy` 结果。F1 至 F4 检查请求位置、缓存与调用次数，F5 还核对录像端实收位置和完整帧。即使批次为空，实际位置仍须正确。

例如 `shared_capacity` 的 F5 第 3 次读取原应得到 `[101, 102, 103]`，实际仅有 `[103]`。而 `wrong_delivery` 第 2 次读取的两份帧列表都是空，唯一差异是录像端将 −2 记成了 1。

## 维护试评清单

版本 1.0 对复核后的清单内容记录 SHA-256 摘要，以防步骤和配套期望同时被删除。按键名排序后用 Python 的 `json.dumps(data, sort_keys=True).encode()` 生成摘要输入，排版和换行变化不会影响结果。若修改输入或判据，应先独立复核观察点、参考结果和预期失败项，再更新任务版本、摘要及配套回归并重跑。摘要用于发现内容变化，不能代替行为验收。
