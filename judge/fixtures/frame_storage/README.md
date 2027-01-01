# HT-C001　实现限长帧缓存

**代码实现 · L2 · D52 · 预计 10 至 25 分钟**

录像模块需要最近 N 帧。从业务入口读取单路相机的帧，`FrameCache` 缓存数据，`VideoRecorder` 记录每次查询收到的帧。仅修改 [src/FrameCache.cpp](src/FrameCache.cpp)，使用 [已给的接口和双端队列](include/FrameCache.h)。保留其他文件和函数签名。

| 要求 | 如何判断 |
| --- | --- |
| C1　有序限长 | 容量 3 时，前三帧 101、102、103 都应保留。写入 104 后依次保留 102、103、104。编号可以重复或变小，不能用于排序 |
| C2　查询不改变内容 | 新建时返回空。连续两次查询结果相同，位置号、帧号、毫秒时间戳和关键帧标记都不变 |
| C3　清空后可复用 | 连续清空两次后仍为空。再写 105 时仅有 105，继续写入仍按原容量淘汰 |
| C4　容量为一 | 先写帧 9，再写帧 2，缓存和录像端都只能看到 2 |

## 运行公开测试

在练习副本目录执行。需要支持 C++17 的编译器和 CMake 3.20 及以上。Windows MinGW 把 `-G Ninja` 改为 `-G 'MinGW Makefiles'`。

```sh
cmake -S . -B build -G Ninja
cmake --build build
ctest --test-dir build --no-tests=error --output-on-failure
```

起点能编译，公开测试会报告失败。根据 `expected` 和 `got` 的差异修改实现，重复最后两步。

## 手动运行

运行 `./build/frame_storage`（Windows 为 `.\build\frame_storage.exe`）。输入第一行正整数容量，随后每行使用下表中的一条指令。

| 指令 | 操作 |
| --- | --- |
| `push 位置号 帧号 毫秒时间戳 关键帧标记` | 写入一帧。位置号为有符号整数，允许 −2，时间戳为 64 位，关键帧填 1，普通帧填 0 |
| `read` | 读取快照并交给录像端，输出一行 JSON |
| `clear` | 清空缓存，保留容量 |

例如输入

```text
1
push 1 9 1000 1
push 1 2 1040 0
read
```

正确实现会输出

```json
{"cache":[[1,2,1040,0]],"recorder":[[1,2,1040,0]],"calls":1}
```

`cache` 是读取时的快照，`recorder` 是本次实际收取的帧，`calls` 是当前进程累计调用录像端的次数。用文件结束符退出，Linux 按 Ctrl+D，Windows 控制台按 Ctrl+Z 再回车。

本题只处理单线程合成帧元数据，不连接相机，也不进行音视频编解码。
