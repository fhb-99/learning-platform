# HT-B001　排查多路录像时的历史帧丢失

**缺陷修复 · L3 · D52、D54 · 预计 20 至 60 分钟**

单独开启通道 1 时录像正常。启动第二台相机后，通道 1 没收到新帧，已有的历史帧却变少了。请从随题反馈开始复现，修复问题并补充可执行的回归测试。可以直接从本工程开始，不需要先完成其他练习。

## 先重放反馈

在独立练习副本里运行自己信任的本地代码。本工程没有执行沙箱。需要 C++17 编译器和 CMake 3.20 及以上版本。Linux 使用 Ninja，Windows MinGW 将第一行的 `-G Ninja` 换成 `-G 'MinGW Makefiles'`。

```sh
cmake -S . -B build -G Ninja
cmake --build build
ctest --test-dir build --no-tests=error --output-on-failure
```

起点可编译。[旧调用示例](tests/legacy_example.cpp)应通过。[公开测试](tests/public_tests.cpp)会报告 B2 失败、B3 通过。[学习者测试](tests/learner_tests.cpp)尚未填写，驱动会报告没有执行断言。首次 CTest 因此只有一项通过。每次修改后重新构建并复跑。

使用 [replay.txt](replay.txt) 从[业务入口](src/main.cpp)重放，以下两条命令任选与环境对应的一条。

```sh
./build/frame_storage < replay.txt
```

```powershell
Get-Content -LiteralPath replay.txt | .\build\frame_storage.exe
```

反馈记录使用一个新对象，每路容量为 3。下表按输入顺序列出[录像端](src/VideoRecorder.cpp)观察到的帧号。

| 之前的操作 | 查询通道 | 实际 | 期望 |
| --- | --- | --- | --- |
| 通道 1 写入 101、102、103 | 1 | 101、102、103 | 101、102、103 |
| 通道 −2 写入 201、202 | 1 | 103 | 101、102、103 |
| 接着查询，不写新帧 | −2 | 201、202 | 201、202 |

输入首行是每路正整数容量，后续每行一条 `push 位置号 帧号 毫秒时间戳 关键帧标记`、`read [位置号]` 或 `clear [位置号]`。关键帧为 1，普通帧为 0。省略位置号时调用原有无参接口。每次读取输出一行 JSON，`location` 和 `cache` 记录请求通道与缓存快照，`recorder_location` 和 `recorder` 是消费端实际收到的通道与帧，`calls` 是累计消费次数。空批次也应传递一次。

## 修复边界

只允许修改 [include/FrameCache.h](include/FrameCache.h)、[src/FrameCache.cpp](src/FrameCache.cpp) 和 [tests/learner_tests.cpp](tests/learner_tests.cpp)。保持公开函数签名、[帧字段](include/Frame.h)、业务入口、消费者及官方测试不变。

- 每路按到达顺序独立保留最近 N 帧，位置号可以是负数或 0。帧号可重复、可变小，其他字段也须原样保留。
- 查询不改变状态。按位置清空只影响指定通道。查询未知位置返回空，清空未知位置不报错。
- 无参查询和清空只作用于通道 1。单路限长、清空后复用和旧程序应保持正常。
- 本题使用单线程合成帧元数据，不含真实相机、音视频编解码和网络传输。

## 补一条能发现故障的测试

在 `learnerTests()` 中使用 [LearnerTest.h](tests/LearnerTest.h) 提供的操作。`begin` 创建新对象，`push` 写入一帧，`expectIds` 按顺序比对某路的帧号。下面的接口示例只验证单帧写入。

```cpp
begin(1);
push({7, 21, 5000, true});
expectIds(7, {21});
```

由[只读驱动](tests/learner_driver.cpp)调用缓存、收集实际值并输出报告。正常完成后，退出码 0 表示已执行断言且全部符合预期，1 表示断言出现差异，2 表示没有断言或测试设置有误。[课堂自检](tests/check_learner.cmake)同时核对退出码和报告，单次补测运行限时 5 秒。请在修复前后分别运行你的测试，保证故障能通过断言复现。编译失败、未发现测试、提前退出、超时或只打印成功都不能作为抓到故障的证据。

## 交付检查

| 要求 | 应保留的证据 |
| --- | --- |
| B1 复现 | 记录触发顺序、首次差异在哪次查询出现、实际与期望分别是什么 |
| B2 修复 | 重放反馈并更换容量和输入顺序，核对各路快照与录像端实收结果 |
| B3 回归 | 保留旧调用、单路限长、默认通道、未知位置和按路清空的验证结果 |
| B4 补测 | 同一份测试在故障版因目标断言失败，在参考版和修复版上通过。练习副本只能检验当前实现，三版比较由制题方另行完成 |
| B5 说明 | 另在答题说明中写明根因、影响范围、修改内容、验证依据和未覆盖环境，供人工复盘 |
