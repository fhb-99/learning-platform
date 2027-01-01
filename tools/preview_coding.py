"""在本机临时预览实战工作台。退出后销毁本次账号、草稿和评测记录。"""

import argparse
import getpass
import json
import os
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend/dist"
SCRATCH = ROOT / "build"
HOST = "127.0.0.1"
OWNER = "lp.preview.owner"
MAX_RESTARTS = 2
DOCKER = ["docker", "--host", "npipe:////./pipe/dockerDesktopLinuxEngine"]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "backend"))


class PreviewError(Exception):
    """仅输出固定提示，禁止打印异常中的连接串、凭据、输出和请求体。"""


def check(condition, message):
    if not condition:
        raise PreviewError(message)


def docker(*args, overlay=None):
    result = subprocess.run(
        [*DOCKER, *args],
        cwd=ROOT,
        input=(overlay or "").encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=135,
    )
    check(result.returncode == 0, "请核对 Docker Desktop Linux、Compose 与本机已缓存镜像。")
    return result.stdout.decode().strip()


def check_images():
    from app.coding.catalog import IMAGE

    docker("image", "inspect", "--format", "{{.Id}}", "mysql:8.0", IMAGE)
    # Windows 能看到镜像时，实际执行端的 WSL 发行版可能仍未启用集成。
    command = [
        Path(os.environ["SystemRoot"]) / "System32/wsl.exe",
        "--distribution",
        "Ubuntu-24.04",
        "--cd",
        ROOT,
        "--exec",
        "/usr/bin/docker",
        "--host",
        "unix:///var/run/docker.sock",
        "--config",
        "/proc/self/lp-m1-cli",
        "image",
        "inspect",
        "--format",
        "{{.Id}}",
        IMAGE,
    ]
    result = subprocess.run(command, capture_output=True, timeout=25)
    check(
        result.returncode == 0 and result.stdout.strip() == IMAGE.encode(),
        "请核对 Ubuntu-24.04 的 Docker Desktop 集成与固定评测镜像。",
    )


class Database:
    def __init__(self):
        self.tag = secrets.token_hex(10)
        self.project = f"lp-preview-{self.tag}"
        self.schema = f"lp_preview_{self.tag}_test"
        self.user = "preview_" + self.tag
        self.password = secrets.token_hex(24)
        self.cid = None
        self.net = None
        # 覆盖两个服务的 env_file。只从匿名管道提供本次 MySQL 随机凭据。
        self.overlay = f"""
services:
  mysql-dev:
    profiles: [disabled]
    env_file: !override []
  mysql-test:
    env_file: !override []
    ports: !override ["127.0.0.1::3306"]
    labels: {{{OWNER}: "{self.tag}"}}
    environment:
      MYSQL_DATABASE: {self.schema}
      MYSQL_USER: {self.user}
      MYSQL_PASSWORD: "{self.password}"
      MYSQL_ROOT_PASSWORD: "{secrets.token_hex(24)}"
networks:
  default:
    labels: {{{OWNER}: "{self.tag}"}}
"""

    def compose(self, *args):
        return docker(
            "compose",
            "-p",
            self.project,
            "-f",
            "compose.yaml",
            "-f",
            "-",
            *args,
            overlay=self.overlay,
        )

    def find(self, kind, *filters):
        command = ["container", "ls", "-aq"] if kind == "container" else ["network", "ls", "-q"]
        return docker(
            *command,
            "--no-trunc",
            "--filter",
            f"label=com.docker.compose.project={self.project}",
            *filters,
        )

    def owned(self, kind):
        # 即便启动中断，也只按随机项目和本次附加的独占标签找回单个资源。
        ids = self.find(kind, "--filter", f"label={OWNER}={self.tag}")
        if not ids:
            return None
        check(re.fullmatch("[0-9a-f]{64}", ids), "临时资源归属不唯一，拒绝清理。")
        obj = json.loads(docker(kind, "inspect", ids))[0]
        labels = (obj["Config"] if kind == "container" else obj)["Labels"]
        previous = self.cid if kind == "container" else self.net
        check(
            obj["Id"] == ids
            and previous in (None, ids)
            and labels[OWNER] == self.tag
            and labels["com.docker.compose.project"] == self.project
            and (
                labels.get("com.docker.compose.service") == "mysql-test"
                if kind == "container"
                else labels.get("com.docker.compose.network") == "default"
            ),
            "临时资源标识已改变，拒绝操作。",
        )
        return obj

    def start(self):
        services = json.loads(self.compose("config", "--format", "json"))["services"]
        db = services["mysql-test"]
        check(
            list(services) == ["mysql-test"]
            and db["image"] == "mysql:8.0"
            and not db.get("volumes")
            and db["tmpfs"] == ["/var/lib/mysql"]
            and len(db["ports"]) == 1
            and db["ports"][0]["host_ip"] == HOST
            and not db["ports"][0].get("published")
            and db["environment"]["MYSQL_DATABASE"] == self.schema,
            "Compose 配置与预期的临时测试库不符。",
        )
        self.compose(
            "up",
            "--detach",
            "--wait",
            "--wait-timeout",
            "95",
            "--no-deps",
            "--pull",
            "never",
            "--no-build",
            "mysql-test",
        )
        obj = self.owned("container")
        self.cid = obj["Id"]
        self.net = self.owned("network")["Id"]
        ports = obj["NetworkSettings"]["Ports"]["3306/tcp"]
        check(
            obj["State"]["Health"]["Status"] == "healthy"
            and obj["Config"]["Image"] == "mysql:8.0"
            and not obj["HostConfig"]["Binds"]
            and "/var/lib/mysql" in obj["HostConfig"]["Tmpfs"]
            and all(m["Type"] == "tmpfs" for m in obj["Mounts"])
            and len(ports) == 1
            and ports[0]["HostIp"] == HOST
            and int(ports[0]["HostPort"]) > 1024
            and int(ports[0]["HostPort"]) not in (3306, 3307, 3308),
            "临时数据库的端口、存储或状态不符。",
        )
        return (
            f"mysql+pymysql://{self.user}:{self.password}@{HOST}:"
            f"{ports[0]['HostPort']}/{self.schema}?charset=utf8mb4"
        )

    def close(self):
        for kind in ("container", "network"):
            obj = self.owned(kind)
            if obj:
                if kind == "container":
                    docker("container", "stop", "--time", "15", obj["Id"])
                docker(kind, "rm", obj["Id"])
                check(self.owned(kind) is None, "临时资源未成功移除。")


@contextmanager
def database(username, password):
    from alembic import command
    from alembic.config import Config

    from app.coding.bootstrap import bootstrap_editor, editor_binding
    from app.config import Settings
    from app.database import create_db_engine
    from app.seed import seed_samples

    # Alembic 的 env.py 创建 Settings()，在本进程停用它的默认 dotenv 数据源。
    Settings.model_config["env_file"] = None
    db = Database()
    check(not db.find("container") and not db.find("network"), "项目名冲突，请重新启动。")
    print(f"启动独立临时库 {db.project}，退出后销毁所有草稿和记录。", flush=True)
    try:
        url = db.start()
        os.environ.update(
            DATABASE_URL=url,
            TEST_DATABASE_URL=url,
            LP_CODING_ENABLED="1",
            LP_CODING_EDITOR_USER=username,
        )
        engine = create_db_engine(url)
        try:
            with engine.connect() as connection:
                name, account, version, server, count = connection.exec_driver_sql(
                    "SELECT DATABASE(), CURRENT_USER(), VERSION(), @@server_uuid, "
                    "(SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE())"
                ).one()
                check(
                    name == db.schema
                    and account.startswith(db.user + "@")
                    and server
                    and version.startswith("8.0.")
                    and count == 0,
                    "本次测试库未通过空库校验。",
                )
            command.upgrade(Config(str(ROOT / "backend/alembic.ini")), "head")
            seed_samples(engine)
            bootstrap_editor(engine, username, password)
            os.environ["LP_CODING_EDITOR_BINDING"] = editor_binding(engine, username)
            yield engine
        finally:
            engine.dispose()
            for key in ("DATABASE_URL", "TEST_DATABASE_URL", "LP_CODING_EDITOR_BINDING"):
                os.environ.pop(key, None)
    finally:
        try:
            db.close()
        except Exception:
            raise PreviewError(f"未确认清理成功，请核对本次独立项目 {db.project}。") from None
        print("本次临时库与网络已回收。", flush=True)


def watch_input(stop):
    # 仅等管道关闭或停止字节，不向工作进程传递学习者密码。
    try:
        os.read(sys.stdin.fileno(), 1)
    except OSError:
        pass
    finally:
        stop.set()


def consume():
    """独立进程，启动器关闭管道后完成当前批次，再正常收口。"""
    from app.coding.worker import recover, run_one
    from app.database import create_db_engine

    stop = threading.Event()
    threading.Thread(target=watch_input, args=(stop,), daemon=True).start()
    engine = create_db_engine(os.environ["DATABASE_URL"])
    try:
        recover(engine)
        print("OK", flush=True)
        while not stop.is_set():
            if run_one(engine, audit_dir=Path(os.environ["TEMP"]) / "audit") is None:
                stop.wait(0.5)
        recover(engine)
    finally:
        engine.dispose()


def run_worker(stop, online):
    with subprocess.Popen(
        [sys.executable, "-B", "-c", "from preview_coding import consume; consume()"],
        cwd=ROOT / "tools",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        # 后台工作进程只响应专有管道关闭，不让控制台事件打断在途评测。
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as worker:
        try:
            if worker.stdout.readline().strip() == b"OK":
                online.set()
                print("评测进程已就绪。", flush=True)
                while not stop.wait(0.1) and worker.poll() is None:
                    pass
        finally:
            online.clear()
            worker.stdin.close()
            worker.wait()
            # Windows 虚拟环境的转发进程可能先于实际解释器退出。等管道确认关闭。
            worker.stdout.read()


def recover_stopped(engine):
    """只在本预览的唯一消费者已完全退出且不再补启时，终止无人持有的批次。"""
    from sqlalchemy import select

    from app.coding import jobs
    from app.coding.models import CodingJudgeJob
    from app.coding.worker import recover

    with engine.connect() as db:
        abandoned = db.execute(
            select(CodingJudgeJob.id, CodingJudgeJob.lease_token).where(
                CodingJudgeJob.status == "running"
            )
        ).all()
    for job_id, token in abandoned:
        jobs.interrupt(engine, job_id, token)
    recover(engine)


def supervise(engine, stop, online):
    for attempt in range(MAX_RESTARTS + 1):
        if attempt:
            print(f"评测进程意外退出，准备重启 {attempt}/{MAX_RESTARTS}。", flush=True)
            if stop.wait(0.5):
                break
        try:
            run_worker(stop, online)
        except OSError:
            online.clear()
        if stop.is_set():
            return
    if not stop.is_set():
        print("评测重启次数已用尽，仍可浏览和保存草稿。退出前请另存需要的代码。", flush=True)
        try:
            recover_stopped(engine)
        except Exception:
            print("上次中断的评测尚未确认回收，退出时将再检查。", flush=True)


def serve(engine, listener, username, stop):
    import msvcrt

    import uvicorn
    from fastapi.responses import JSONResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    from app import auth
    from app.main import create_app

    port = listener.getsockname()[1]
    # 同一主机的不同端口会共享 Cookie，避免登录预览覆盖本机开发平台的会话。
    auth.COOKIE_NAME = f"lp_preview_{port}"
    app = create_app(engine)
    online = threading.Event()

    @app.middleware("http")
    async def check_worker(request, call_next):
        if (
            not online.is_set()
            and request.method == "POST"
            and re.fullmatch(
                r"/api/v1/coding/(assignments/\d+/(runs|submissions)|submissions/\d+/retry)/?",
                request.url.path,
            )
        ):
            return JSONResponse(
                {"detail": "评测进程暂不可用，请稍后重试。"},
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST])
    app.mount("/", StaticFiles(directory=DIST, html=True))
    server = uvicorn.Server(
        uvicorn.Config(
            app, host=HOST, port=port, proxy_headers=False, access_log=False, log_level="critical"
        )
    )
    consumer = threading.Thread(target=supervise, args=(engine, stop, online))

    def monitor():
        announced = False
        interactive = sys.stdin.isatty()
        while not stop.wait(0.1):
            if server.started and not announced and (online.is_set() or not consumer.is_alive()):
                print(
                    f"READY http://{HOST}:{port}/  登录名 {username}  Ctrl+C 或回车退出", flush=True
                )
                announced = True
            if interactive and msvcrt.kbhit() and msvcrt.getwch() in ("\r", "\x03"):
                break
        server.should_exit = True

    consumer.start()
    try:
        threading.Thread(target=monitor, daemon=True).start()
        server.run(sockets=[listener])
    finally:
        stop.set()
        print("正在等待当前评测批次结束，请勿强制关闭。", flush=True)
        consumer.join()
        recover_stopped(engine)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        allow_abbrev=False,
        epilog=(
            "使用后端虚拟环境运行。需要已构建的 frontend/dist、运行中的 Docker Desktop Linux、"
            "Ubuntu-24.04 WSL、已缓存的 mysql:8.0 和本项目固定评测镜像。不会拉取镜像或读取 .env。"
        ),
    )
    parser.add_argument(
        "--username", default="coding_preview", help="临时普通账号，默认 coding_preview"
    )
    parser.add_argument("--port", default=16560, type=int, help="仅监听 127.0.0.1，默认 16560")
    parser.add_argument(
        "--pipe", action="store_true", help="仅自动验收。匿名管道首行密码，关闭管道退出"
    )
    args = parser.parse_args()
    check(
        sys.platform == "win32" and sys.prefix != sys.base_prefix, "请使用 Windows 后端虚拟环境。"
    )
    check((DIST / "index.html").is_file(), "请先在 frontend 目录完成 npm run build。")
    check(re.fullmatch("[a-z][a-z0-9_]{2,31}", args.username), "登录名格式无效。")
    check(1024 < args.port <= 65535, "请提供有效的非特权端口。")
    for key in list(os.environ):
        if key.startswith(("COMPOSE_", "MYSQL_", "DOCKER_", "LP_CODING_")) or key in (
            "DATABASE_URL",
            "TEST_DATABASE_URL",
            "COOKIE_SECURE",
            "PYTHONPATH",
        ):
            os.environ.pop(key)
    os.environ["COMPOSE_DISABLE_ENV_FILE"] = "1"
    SCRATCH.mkdir(parents=True, exist_ok=True)
    with (
        socket.socket() as listener,
        tempfile.TemporaryDirectory(dir=SCRATCH, prefix="preview-") as temp,
    ):
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind((HOST, args.port))
        except OSError:
            raise PreviewError("端口不可用，请用 --port 选择空闲端口。") from None
        os.environ.update(TEMP=temp, TMP=temp, TMPDIR=temp)
        if args.pipe:
            check(stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode), "自动模式只接受匿名管道。")
            line = sys.stdin.buffer.readline(514)
            check(line.endswith(b"\n"), "管道首行需以换行结束。")
            password = line.decode().rstrip("\r\n")
        else:
            check(sys.stdin.isatty(), "请在本机交互终端设置密码。")
            password = getpass.getpass("请设置本次临时登录密码（10 至 128 个字符） ")
        check(10 <= len(password) <= 128, "临时密码长度应为 10 至 128 个字符。")
        stop = threading.Event()
        # 某些 Windows 终端用独立进程组启动 Python，会继承“忽略 Ctrl+C”的属性。
        import ctypes

        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
        for sig in (signal.SIGINT, signal.SIGBREAK, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        if args.pipe:
            threading.Thread(target=watch_input, args=(stop,), daemon=True).start()
        check_images()
        with database(args.username, password) as engine:
            if not stop.is_set():
                serve(engine, listener, args.username, stop)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except PreviewError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit("预览未成功，请核对 --help 所列环境与前端构建。") from None
