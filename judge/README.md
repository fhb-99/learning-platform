# HT-C001　限长帧缓存的离线试评

这是用自编 C++17 工程和合成帧元数据进行的教学试评。只运行本人信任的本地代码，程序没有隔离权限。请勿接收陌生人的代码、开放远程执行或将制题材料发给学习者。

## 制题者复跑

在本工作树根目录执行下列任一命令。需 Python 3.10 及以上、CMake 3.20 及以上和 C++17 编译器。Windows 使用 MinGW 和 mingw32-make，Linux 可用 GCC 和 Ninja。两个平台使用不同的构建目录。

```powershell
python judge/ht_c001/run.py --build-dir build/ht-c001-win
```

```sh
python3 judge/ht_c001/run.py --build-dir build/ht-c001-linux
```

程序重新构建、核对公开测试，再将 8 个版本分别送入 C1 到 C4。每项运行两次，逐次核对缓存内容、录像端收取的帧和调用次数。终端的每个 `PASS` 或 `FAIL` 是该版本的实际表现。末尾 `Trial: PASS` 表示各版本都符合下表预期。构建错误、检查项缺失、输出损坏、结果漂移或任一预期不符时返回非零状态。

| 版本 | 改动 | 预期失败项 |
| --- | --- | --- |
| starter | 学习者工程原始占位文件 | C1、C2、C3、C4 |
| reference | 参考版 | 无 |
| early_evict | 写满时就淘汰 | C1、C3、C4 |
| sort_ids | 误按帧号排序 | C1 |
| lose_key | 清除关键帧标记 | C1、C2 |
| ignore_clear | 清空无效 | C3 |
| capacity_one | 容量为一时保留最早的帧 | C4 |
| drop_delivery | 用参考缓存，仅在录像端漏收每批首帧 | C1、C2、C3、C4 |

`report.json` 位于指定构建目录，重跑会更新同一份试评报告。按 `variants → 版本名 → checks → 检查编号` 查输入、预期、实际和差异。例如 `drop_delivery` 的 C4 要看到缓存里有 2、录像端为空、调用次数为 1。可执行文件位于构建目录的 `bin/` 下，命名为 `ht_c001_<版本>`，Windows 加 `.exe`。[输入协议与样例](fixtures/frame_storage/README.md)可直接用于这些文件。

[检查清单](ht_c001/checks.json)的整数是 `frames` 中从 0 开始的下标。`steps` 中的整数表示写入，`expected` 的每一组下标表示一次读取应得到的完整批次。程序另外固定每次读取前的累计写入和清空次数，防止同时删除某次读取及预期后误判。修改对外判据时须复核试评和任务版本。用 `python -B judge/ht_c001/test_run.py -v` 复跑清单缺失、伪成功、报告保护等回归，Linux 下使用 `python3`。

## 学习者练习

只复制 [fixtures/frame_storage](fixtures/frame_storage/) 到工作树已忽略的 `build/` 下。保留原始占位工程不变。不要随题分发 `ht_c001/`。以下示例只在首次练习时复制，保留已有的个人修改。

```powershell
if (-not (Test-Path -LiteralPath 'build/practice')) {
    New-Item -ItemType Directory -Force -Path 'build' | Out-Null
    Copy-Item -LiteralPath 'judge/fixtures/frame_storage' -Destination 'build/practice' -Recurse
}
cmake -S build/practice -B build/public-win -G 'MinGW Makefiles'
cmake --build build/public-win
ctest --test-dir build/public-win --no-tests=error --output-on-failure
```

```sh
mkdir -p build
test -e build/practice || cp -R judge/fixtures/frame_storage build/practice
cmake -S build/practice -B build/public-linux -G Ninja
cmake --build build/public-linux
ctest --test-dir build/public-linux --no-tests=error --output-on-failure
```

首次构建应成功，公开测试应失败。只补全 `build/practice/src/FrameCache.cpp`，再重复构建和公开测试。公开用例用于调试，正式内容试评另有反例和完整流程检查。
