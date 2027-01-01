# HT-F001　让单路录像缓存支持多相机

**需求开发 · L3 · D52 · 预计 30 至 90 分钟**

一个录像程序新接入了第二台相机。通道 1 已缓存三帧，通道 −2 又传来两帧。此时通道 1 仍应保留原来的三帧。请在同一个 `FrameCache` 对象中实现按位置独立的缓存，保证旧程序照常工作。

只修改 [include/FrameCache.h](include/FrameCache.h) 和 [src/FrameCache.cpp](src/FrameCache.cpp)。你可以调整私有结构。保持公开方法签名、[帧字段](include/Frame.h)、[业务入口](src/main.cpp)、[录像端](src/VideoRecorder.cpp)和测试不变。仅在本地运行本人信任的代码。

## 先看旧程序，再跑新需求

在练习副本目录使用 C++17 编译器和 CMake 3.20 及以上版本。Linux 使用 Ninja，Windows MinGW 把第一行的 `-G Ninja` 换成 `-G 'MinGW Makefiles'`。

```sh
cmake -S . -B build -G Ninja
cmake --build build
ctest --test-dir build --no-tests=error --output-on-failure
```

起点可编译。[旧程序](tests/legacy_example.cpp)只写通道 1，用无参接口查询和清空，测试应通过。[公开测试](tests/public_tests.cpp)会报告 F1 至 F5 失败。查看 `expected` 和 `got` 的字段差异，修改后重跑最后两行，两项测试都要通过。

| 检查 | 应满足的行为 |
| --- | --- |
| F1 独立路由 | `push(const Frame&)` 按帧的 `location` 写入。位置为有符号整数，−2、0 均合法。不同通道可复用帧号，按到达顺序保存完整字段 |
| F2 独立限长 | 构造参数为每路独立的正整数容量 N。某路写入第 N+1 帧时，只淘汰该路最早的一帧 |
| F3 指定清空 | `getFrames(int location) const` 返回该路快照。查询未知通道返回空。`clear(int location)` 只清指定通道，未知通道不报错 |
| F4 旧接口兼容 | 无参 `getFrames() const` 与 `clear()` 始终只操作通道 1 |
| F5 完整流程 | 录像端实际收到请求的通道和该路完整批次，每次查询恰好传递一次，包括空批次 |

## 手动重放

运行 `./build/frame_storage`，Windows 使用 `.\build\frame_storage.exe`。首行输入每路容量，以后每行一条指令。输入 `push 位置号 帧号 毫秒时间戳 关键帧标记` 写入一帧，关键帧填 1，其余填 0。输入 `read` 或 `clear` 可在命令后加位置号，省略时使用无参接口。

```text
3
push 1 101 1000 1
push 1 102 1040 0
push 1 103 1080 0
push -2 201 2000 1
push -2 202 2040 0
read 1
read -2
```

正确实现输出两行 JSON。Linux 按 Ctrl+D 结束输入，Windows 控制台按 Ctrl+Z 再回车。

```json
{"location":1,"cache":[[1,101,1000,1],[1,102,1040,0],[1,103,1080,0]],"recorder_location":1,"recorder":[[1,101,1000,1],[1,102,1040,0],[1,103,1080,0]],"calls":1}
{"location":-2,"cache":[[-2,201,2000,1],[-2,202,2040,0]],"recorder_location":-2,"recorder":[[-2,201,2000,1],[-2,202,2040,0]],"calls":2}
```

`location` 与 `cache` 是请求位置和缓存返回值，`recorder_location` 与 `recorder` 是录像端实际收到的位置和帧，`calls` 是本次运行累计消费次数。可接着输入下表后续操作，在每步后用 `read 1` 和 `read -2` 核对。

| 连续操作 | 通道 1 的帧号 | 通道 −2 的帧号 |
| --- | --- | --- |
| 上例输入完毕 | 101、102、103 | 201、202 |
| `push 1 104 1120 0` | 102、103、104 | 201、202 |
| `clear -2` | 102、103、104 | 空 |
| `push -2 203 2080 1` 后执行 `clear` | 空 | 203 |

本题只按单线程顺序处理合成帧元数据，不连接相机或执行音视频编解码。
