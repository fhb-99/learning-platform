"""M1 本机受控试评。只接收已校验的教学材料，未开放外部代码执行。"""

import io
import json
import math
import os
import re
import selectors
import subprocess
import tarfile
import time
import uuid
from dataclasses import asdict, dataclass, field

# 固定本地引擎。使用 Linux procfs 下不存在的配置目录，不加载个人代理和凭据。
_DOCKER = (
    "/usr/bin/docker",
    "--host",
    "unix:///var/run/docker.sock",
    "--config",
    "/proc/self/lp-m1-cli",
)
_ENV = {"PATH": "/usr/bin:/bin", "HOME": "/proc/self", "LC_ALL": "C"}
_CONTAINER_ENV = {
    "PATH": "/usr/bin:/bin",
    "HOME": "/tmp",
    "TMPDIR": "/tmp",
    "LANG": "C",
    "LC_ALL": "C",
}
_FILE = re.compile(r"(?:(?:include|src|tests)/)?[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\.(?:h|hpp|cpp)")
_ID = re.compile(r"[0-9a-f]{64}")
_MAX_FILE = 1024 * 1024


@dataclass(frozen=True)
class Limits:
    wall_s: float = 5
    cpu_s: int = 2
    cpus: float = 1.0
    memory_mb: int = 128
    pids: int = 16
    tmp_mb: int = 16
    output_bytes: int = 65536

    def __post_init__(self):
        for value, lower, upper in (
            (self.cpu_s, 1, 60),
            (self.memory_mb, 8, 1024),
            (self.pids, 1, 128),
            (self.tmp_mb, 1, 256),
            (self.output_bytes, 1, 4 * _MAX_FILE),
        ):
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError("资源限额超出范围")
        for value, lower, upper in ((self.wall_s, 0.05, 120), (self.cpus, 0.01, 2)):
            if type(value) not in (int, float) or not lower <= value <= upper:
                raise ValueError("运行时间或 CPU 配额超出范围")


COMPILE_LIMITS = Limits(20, 12, 1.0, 512, 32, 64, _MAX_FILE)
RUN_LIMITS = Limits()


@dataclass
class Result:
    stage: str
    job: str
    image: str
    limits: Limits
    status: str = "infra_error"
    exit_code: int | None = None
    stdout: bytes = field(default=b"", repr=False)
    stderr: bytes = field(default=b"", repr=False)
    cleanup: bool = False
    elapsed_ms: int = 0
    execution_ms: int = 0
    preparation_ms: int = 0

    @property
    def ok(self):
        return self.status == "ok" and self.cleanup and self.exit_code == 0

    def meta(self):
        # 报告只留元数据，源文件、编译产物及诊断字节不落日志。
        return {
            "stage": self.stage,
            "job": self.job,
            "image": self.image,
            "limits": asdict(self.limits),
            "status": self.status,
            "exit_code": self.exit_code,
            "stdout_bytes": len(self.stdout),
            "stderr_bytes": len(self.stderr),
            "elapsed_ms": self.elapsed_ms,
            "execution_ms": self.execution_ms,
            "preparation_ms": self.preparation_ms,
            "cleanup": self.cleanup,
            "ok": self.ok,
        }


class EngineError(RuntimeError):
    """不向调用方转发引擎命令行、环境变量或诊断。"""


def _docker(*args):
    try:
        p = subprocess.run(
            [*_DOCKER, *args],
            env=_ENV,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=True,
        )
        return p.stdout.decode("utf-8").strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise EngineError("本地评测引擎未能确认操作") from None


def _check_job(job):
    if type(job) is not str or not re.fullmatch("[0-9a-f]{32}", job):
        raise ValueError("作业编号应为 32 个小写十六进制字符")


def _elf(value, *, relocatable=False):
    # 本轮工具链为 Linux x86-64，小端，区分可重定位目标与程序。
    return (
        type(value) is bytes
        and 64 <= len(value) <= _MAX_FILE
        and value.startswith(b"\x7fELF\x02\x01\x01")
        and value[18:20] == b"\x3e\x00"
        and int.from_bytes(value[16:18], "little") in ((1,) if relocatable else (2, 3))
    )


def _packet(files, executable=False):
    # 由节点逐项生成普通文件，绝不接收用户提供的 tar、链接或主机路径。
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for path, content in files.items():
            member = tarfile.TarInfo(path)
            member.size = len(content)
            member.mode = 0o700 if executable and path == "program" else 0o600
            archive.addfile(member, io.BytesIO(content))
    return stream.getvalue()


def _build_args(files, units, as_object):
    if type(files) is not dict or not 1 <= len(files) <= 64:
        raise ValueError("源文件数量错误")
    if type(units) is not list or not 1 <= len(units) <= len(files):
        raise ValueError("编译单元清单错误")
    for path, data in files.items():
        if type(path) is not str or type(data) is not bytes or len(data) > _MAX_FILE:
            raise ValueError("只允许有限大小的普通文件字节")
        if path == "learner.o" and not as_object and _elf(data, relocatable=True):
            continue
        if not _FILE.fullmatch(path) or ".." in path or b"\0" in data:
            raise ValueError("源码路径、扩展名或内容不符合约定")
    if sum(map(len, files.values())) > 2 * _MAX_FILE:
        raise ValueError("材料总量超限")
    if any(type(u) is not str or u not in files or not u.endswith((".cpp", ".o")) for u in units):
        raise ValueError("存在未声明或不适用的编译单元")
    if len(set(units)) != len(units) or (as_object and len(units) != 1):
        raise ValueError("编译单元重复或数量错误")
    # 选项全部由节点设置。文件名作为独立 argv 传入，不拼接 shell 文本。
    flags = ["-std=c++17", "-O0", "-Iinclude", "-Itests"]
    if as_object:
        flags.append("-c")
    return flags + ["./" + u for u in units]


def _exchange(cid, packet, result):
    """同一截止时间内发送材料、并发读取两路输出，按原始字节合计限流。"""
    start = None
    deadline = time.monotonic() + 10
    marker = b"LP-M1\n"
    remaining = result.limits.output_bytes
    pending = memoryview(packet)
    with (
        subprocess.Popen(
            [*_DOCKER, "start", "-a", "-i", cid],
            env=_ENV,
            bufsize=0,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process,
        selectors.DefaultSelector() as pipes,
    ):
        out, err = bytearray(), bytearray()
        try:
            pipes.register(process.stdin, selectors.EVENT_WRITE)
            pipes.register(process.stdout, selectors.EVENT_READ, out)
            pipes.register(process.stderr, selectors.EVENT_READ, err)
            while pipes.get_map():
                wait = deadline - time.monotonic()
                if wait <= 0 or not (ready := pipes.select(wait)):
                    return "timeout" if start is not None else "infra_error"
                for key, _ in ready:
                    if key.fileobj is process.stdin:
                        try:
                            pending = pending[os.write(key.fd, pending[:4096]) :]
                        except BrokenPipeError:
                            pending = pending[:0]
                        if not pending:
                            pipes.unregister(key.fileobj)
                            key.fileobj.close()
                    else:
                        data = os.read(key.fd, min(65536, remaining + 1))
                        if not data:
                            pipes.unregister(key.fileobj)
                            continue
                        if key.data is err and marker:
                            consumed = min(len(data), len(marker))
                            if data[:consumed] != marker[:consumed]:
                                return "infra_error"
                            marker = marker[consumed:]
                            data = data[consumed:]
                            if not marker:
                                start = time.monotonic()
                                deadline = start + result.limits.wall_s
                        key.data.extend(data[:remaining])
                        remaining -= len(data)
                        if remaining < 0:
                            return "output_limit"
            result.exit_code = process.wait(timeout=max(0, deadline - time.monotonic()))
            return "finished" if start is not None else "infra_error"
        except subprocess.TimeoutExpired:
            return "infra_error"
        finally:
            if process.poll() is None:
                process.kill()
            result.stdout, result.stderr = bytes(out), bytes(err)
            if start is not None:
                result.execution_ms = round((time.monotonic() - start) * 1000)


class Runtime:
    def __init__(self, image: str, owner: str):
        if type(image) is not str or not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise ValueError("只接受本地镜像的完整不可变 ID")
        if type(owner) is not str or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", owner):
            raise ValueError("评测节点标识不合法")
        self.image = image
        self.owner = owner

    def compile(
        self, files: dict[str, bytes], units: list[str], limits=COMPILE_LIMITS, *, job=None
    ):
        args = _build_args(files, units, False)
        return self._execute("compile", job, limits, _packet(files), args)

    def object(self, files: dict[str, bytes], units: list[str], limits=COMPILE_LIMITS, *, job=None):
        args = _build_args(files, units, True)
        return self._execute("object", job, limits, _packet(files), args)

    def link_learner(self, learner: bytes, driver: bytes, *, job=None):
        """只链接本轮独立编译出的两个对象。通用编译入口仍拒绝其他 .o。"""
        if not _elf(learner, relocatable=True) or not _elf(driver, relocatable=True):
            raise ValueError("学习者补测和参考驱动均须为有效的 ELF 目标文件")
        packet = _packet({"learner.o": learner, "driver.o": driver})
        return self._execute("compile", job, COMPILE_LIMITS, packet, ["./learner.o", "./driver.o"])

    def run(self, binary: bytes, stdin: bytes = b"", limits=RUN_LIMITS, *, job=None):
        if not _elf(binary) or type(stdin) is not bytes or len(stdin) > _MAX_FILE:
            raise ValueError("需要本轮编译成功的 ELF 程序及有限大小的输入字节")
        packet = _packet({"program": binary, "input": stdin}, executable=True)
        return self._execute("run", job, limits, packet, [])

    def _name(self, job):
        return f"lp-m1-{self.owner}-{job}"

    def _inspect(self, cid, job):
        data = json.loads(_docker("container", "inspect", cid))[0]
        labels = data["Config"]["Labels"] or {}
        if (
            data["Id"] != cid
            or data["Image"] != self.image
            or data["Name"] != "/" + self._name(job)
            or labels.get("lp.m1.stage") not in ("compile", "object", "run")
            or not re.fullmatch("[0-9a-f]{32}", labels.get("lp.m1.attempt", ""))
            or labels.get("lp.m1.owner") != self.owner
            or labels.get("lp.m1.job") != job
        ):
            raise EngineError("容器归属不符")
        return data

    def discover(self) -> list[dict]:
        """重建评测节点后，只读列出该节点专属 owner 及镜像下的作业。"""
        rows = _docker(
            "container",
            "ls",
            "-a",
            "--no-trunc",
            "--format",
            "{{.ID}} {{.Names}}",
            "--filter",
            "label=lp.m1.owner=" + self.owner,
            "--filter",
            "ancestor=" + self.image,
            "--filter",
            "name=^/" + self._name("") + "[0-9a-f]{32}$",
        )
        jobs = []
        for entry in rows.splitlines():
            cid, _, name = entry.partition(" ")
            job = name.removeprefix(self._name(""))
            if not _ID.fullmatch(cid) or not re.fullmatch("[0-9a-f]{32}", job):
                raise EngineError("发现作业时容器编号或名称异常")
            data = self._inspect(cid, job)
            jobs.append(
                {
                    "job": job,
                    "stage": data["Config"]["Labels"]["lp.m1.stage"],
                    "state": data["State"]["Status"],
                }
            )
        return jobs

    def pending(self, job: str) -> list[str]:
        _check_job(job)
        ids = _docker(
            "container",
            "ls",
            "-aq",
            "--no-trunc",
            "--filter",
            "name=^/" + self._name(job) + "$",
            "--filter",
            "label=lp.m1.owner=" + self.owner,
            "--filter",
            "label=lp.m1.job=" + job,
        ).splitlines()
        if any(not _ID.fullmatch(cid) for cid in ids):
            raise EngineError("容器查询结果异常")
        return ids

    def recover(self, job: str, *, _attempt=None) -> bool:
        """仅按明确的 owner、job 和镜像回收。管理方应先确认原执行节点已经中断。"""
        _check_job(job)
        try:
            for cid in self.pending(job):
                info = self._inspect(cid, job)
                # 同一作业并发重试时，创建失败的一方不得删除另一方的容器。
                if _attempt and info["Config"]["Labels"].get("lp.m1.attempt") != _attempt:
                    return False
                _docker("container", "rm", "--force", cid)
            return not self.pending(job)
        except (EngineError, ValueError, LookupError, TypeError):
            return False

    def _create(self, result, attempt, args):
        job, stage, limits = result.job, result.stage, result.limits
        mode = "exec" if stage == "run" else "noexec"
        tmpfs = f"/tmp:rw,nosuid,nodev,{mode},size={limits.tmp_mb}m,uid=65534,gid=65534,mode=0700"
        env = [
            item for key, value in _CONTAINER_ENV.items() for item in ("--env", f"{key}={value}")
        ]
        # tar 正常结束才发出计时标记。节点中断时容器内 timeout 提供后备墙钟上限。
        command = (
            "exec ./program < ./input"
            if stage == "run"
            else 'g++ "$@" -o ./program && cat ./program'
        )
        setup = "umask 077; tar -xf -; printf 'LP-M1\\n' >&2; exec /usr/bin/timeout -k 1 \"$@\""
        # --cpus 控制整容器 CPU 份额，ulimit cpu 针对单个进程，不是累计作业用时。
        cid = _docker(
            "create",
            "--interactive",
            "--pull=never",
            "--name",
            self._name(job),
            "--hostname=lp-m1",
            "--label",
            f"lp.m1.owner={self.owner}",
            "--label",
            f"lp.m1.job={job}",
            "--label",
            f"lp.m1.stage={stage}",
            "--label",
            f"lp.m1.attempt={attempt}",
            "--network=none",
            "--ipc=none",
            "--read-only",
            "--tmpfs",
            tmpfs,
            "--user=65534:65534",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--log-driver=none",
            "--no-healthcheck",
            "--workdir=/tmp",
            "--cpus",
            str(limits.cpus),
            "--pids-limit",
            str(limits.pids),
            "--memory",
            f"{limits.memory_mb}m",
            "--memory-swap",
            f"{limits.memory_mb}m",
            "--ulimit",
            f"cpu={limits.cpu_s}:{limits.cpu_s + 1}",
            "--ulimit",
            "core=0:0",
            "--ulimit",
            "nofile=64:64",
            *env,
            "--entrypoint=/bin/sh",
            self.image,
            "-ec",
            setup,
            "stage",
            str(math.ceil(limits.wall_s) + 1),
            "/bin/sh",
            "-ec",
            command,
            "program",
            *args,
        )
        if not _ID.fullmatch(cid):
            raise EngineError("未收到完整的容器编号")
        data = self._inspect(cid, job)
        config, host = data["Config"], data["HostConfig"]
        if not (
            config["User"] == "65534:65534"
            and config["Labels"].get("lp.m1.attempt") == attempt
            and sorted(config["Env"]) == sorted(f"{k}={v}" for k, v in _CONTAINER_ENV.items())
            and host["NetworkMode"] == host["IpcMode"] == "none"
            and host["ReadonlyRootfs"]
            and set(host["Tmpfs"]) == {"/tmp"}
            and not host["Privileged"]
            and not host["Devices"]
            and not host["Binds"]
            and not any(m["Type"] != "tmpfs" for m in data["Mounts"])
            and host["LogConfig"]["Type"] == "none"
            and "ALL" in host["CapDrop"]
            and "no-new-privileges" in host["SecurityOpt"]
            and host["Memory"] == host["MemorySwap"] == limits.memory_mb * 1048576
            and host["PidsLimit"] == limits.pids
            and host["NanoCpus"] == round(limits.cpus * 1e9)
        ):
            raise EngineError("容器配置与声明不符")
        return cid

    def _execute(self, stage, job, limits, packet, args):
        if job is None:
            job = uuid.uuid4().hex
        _check_job(job)
        if type(limits) is not Limits:
            raise ValueError("需要有效的资源限额")
        result = Result(stage, job, self.image, limits)
        attempt = uuid.uuid4().hex
        start = time.monotonic()
        try:
            cid = self._create(result, attempt, args)
            stop = _exchange(cid, packet, result)
            result.preparation_ms = round((time.monotonic() - start) * 1000) - result.execution_ms
            if stop == "finished":
                state = self._inspect(cid, job)["State"]
                if state["Status"] != "exited" or state["ExitCode"] != result.exit_code:
                    raise EngineError("容器未正常结算")
                if state["OOMKilled"]:
                    result.status = "memory_limit"
                elif result.exit_code == 152 and result.execution_ms >= limits.cpu_s * 1000 - 100:
                    result.status = "cpu_limit"
                elif result.exit_code != 0:
                    result.status = "nonzero"
                elif stage != "run" and not _elf(result.stdout, relocatable=stage == "object"):
                    result.status = "infra_error"
                else:
                    result.status = "ok"
            else:
                result.status = stop
        except (
            EngineError,
            OSError,
            subprocess.SubprocessError,
            ValueError,
            LookupError,
            TypeError,
        ):
            result.status = "infra_error"
        finally:
            result.cleanup = self.recover(job, _attempt=attempt)
            result.elapsed_ms = round((time.monotonic() - start) * 1000)
            if not result.cleanup:
                result.status = "cleanup_error"
            if result.status in ("infra_error", "cleanup_error"):
                result.stdout = result.stderr = b""
        return result
