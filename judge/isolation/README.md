# M1 项目实战隔离试评

本目录供制题者在本机复现 HT-C001、HT-F001、HT-B001 的受控样例。只运行已审核的固定材料。Docker 与宿主共享内核，当前入口不接收陌生代码，不连接学习平台、数据库或评测服务。

## 从工作树根目录复跑

在 WSL 的 Ubuntu 24.04 x86-64 下使用 Python 3.11 以上版本、本机 GNU C++ 13 及其开发包。Docker Desktop 需已启用该发行版的 Linux 容器集成，能用 `/usr/bin/docker` 访问 `/var/run/docker.sock`。以下命令均在同一 Bash 会话执行。

```bash
python3 -B judge/isolation/prepare_image.py --output-dir build/verification/coding/prepared-image
export LP_M1_IMAGE="$(python3 -B -c 'import json; print(json.load(open("build/verification/coding/prepared-image/image.json"))["image"])')"
export LP_M1_OWNER="local-$(python3 -B -c 'import uuid; print(uuid.uuid4().hex[:12])')"
printf 'owner=%s\nimage=%s\n' "$LP_M1_OWNER" "$LP_M1_IMAGE"

python3 -B judge/isolation/test_runtime.py -v
python3 -B judge/isolation/test_trial.py -v
python3 -B judge/isolation/trial.py --image "$LP_M1_IMAGE" --owner "$LP_M1_OWNER"
```

第一条命令离线打包系统工具链并做编译和运行自检。工具链变更时请选新输出目录，同步替换读取 `image.json` 的路径。复验已有镜像可用 `prepare_image.py --reuse-image` 和 `--rootfs-sha256`，分别传入已核准记录中的 `image` 和 `rootfs_sha256`。保留本轮原始镜像 ID 和独占的 `owner`，便于中断后定位。两组测试在未设置 `LP_M1_IMAGE` 时跳过 Docker 部分。设置后，第二组已包含完整试评，最后一条命令可单独运行以查看 JSON。

## 结果怎么读

- `ok` 表示本轮所有对照都符合判据。正确实现应通过，指定反例应精确重现缺陷。单路补测漏掉跨路问题时公开摘要会显示 B4 未通过。跨路补测须只在故障版的目标断言失败，参考版和示范修复版均通过。
- `public` 只含题号、观察结果与未满足的要求编号。异常中止时返回空列表。整份报告供制题者使用，`audit` 仅记录材料摘要、镜像与预算、作业阶段和耗时、观察数量及差异字段等，不返回源码、用例、原始输出或诊断。该报告不替代三题完整验收与人工复核。
- 可信侧逐项检查作业编号、阶段、镜像、限额、退出状态、清理结果和完整输出。只打印 PASS、退出成功却没有记录、重复字段、跨批次回执或缺少必要阶段都不能通过。B4 两份测试各自先只和公开接口编译，再用同一目标文件分别链接故障、参考和示范修复实现。

## 材料和资源边界

`approved.json` 及列出的文件按原始字节校验 SHA-256，换行转换也会触发拒绝。换版须重新审核材料和对照结果。仅读取清单中的普通文件，拒绝链接与路径别名。下表是模拟编辑的上限，实际入口只选择固定样例。

| 题目 | 允许编辑的逻辑路径 |
| --- | --- |
| HT-C001 | `src/FrameCache.cpp` |
| HT-F001 | 上述实现及 `include/FrameCache.h` |
| HT-B001 | 上述实现、头文件及 `tests/learner_tests.cpp` |

编辑内容须为非空 UTF-8，单文件至多 16 KiB，每组编辑合计至多 32 KiB。可信侧指定编译单元和 GNU C++17 参数。构建阶段只收到当前版本所需文件，运行阶段只收到本轮程序与当前输入。完整判据保留在可信侧。

| 默认预算 | 墙钟 | 每进程 CPU 软限 | 容器 CPU | 内存 | 进程数 | 临时目录 | 两路输出合计 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 编译或生成目标文件 | 20 秒 | 12 秒 | 1 核 | 512 MiB | 32 | 64 MiB | 1 MiB |
| 运行 | 5 秒 | 2 秒 | 1 核 | 128 MiB | 16 | 16 MiB | 64 KiB |

容器逐阶段创建，禁网、只读根目录、非特权用户，无宿主目录挂载。编译输出预算含二进制产物。墙钟从准备完成标记开始计，`elapsed_ms` 包含创建和清理。部分资源问题只表现为非零退出，不能仅凭退出码断言具体原因。

S04 限制在同一 Python 进程共享的 `Admission` 实例内生效。默认同时执行 1 轮，最多另有 2 轮按先进先出等待，等待上限 5 秒。每个合成主体在滚动 60 秒内最多受理 4 轮，入队后超时仍计一次。拒绝或超时不会启动评测。分别记录排队和执行毫秒数。独立命令进程之间不共享额度，此处不覆盖线上鉴权与分布式限流。

## S06 中断后回收

正常结束自动清理。若控制进程被中断，先核实原工作进程已终止且该节点没有活跃重试。在同一工作树根目录启动 `python3 -B`，使用本轮记录的原始镜像和专用节点标识，只读核对归属。

```python
import os
from judge.isolation.runtime import Runtime
rt = Runtime(os.environ["LP_M1_IMAGE"], os.environ["LP_M1_OWNER"])
print(rt.discover())
```

只有确认某个 `job` 对应已中断作业后，才用其完整编号调用 `rt.recover(job)`。应返回 `True`，并用 `rt.pending(job) == []` 复核。若归属不符或仍有活动进程，保留现场。不要按时间猜测作业归属或批量删除容器。
