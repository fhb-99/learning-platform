"""在 Ubuntu 24.04 x86-64 离线打包本机 GNU 13 工具链，仅用于 M1 受控验证。"""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path

from runtime import _CONTAINER_ENV, _DOCKER, _ENV, Runtime

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "build/verification/coding"
ARCH = "x86_64-linux-gnu"
GCC = f"/usr/lib/gcc/{ARCH}/13"
EXEC = f"/usr/libexec/gcc/{ARCH}/13"
LIB = f"/usr/lib/{ARCH}"
HEADERS = ("libc6-dev", "linux-libc-dev", "libstdc++-13-dev", "libgcc-13-dev")
TOOLS = "sh g++ gcc as ld tar head cat dd mkdir rm chmod id sleep timeout"
PRODUCER = "lp-m1-local-gnu13-v1"


def command(*args, stdin=subprocess.DEVNULL):
    # 不继承用户 PATH、代理、编译选项或 Docker 连接配置。
    return subprocess.check_output(
        args, env=_ENV, cwd="/", stdin=stdin, text=True, timeout=100
    ).strip()


def toolchain_files() -> dict[str, Path]:
    if command("g++", "-dumpmachine") != ARCH or command("g++", "-dumpversion") != "13":
        raise RuntimeError("需要本机 x86-64 GNU C++ 13 工具链")
    files = {}

    def pick(name):
        source = Path(name).resolve(strict=True)
        if not source.is_file() or not str(source).startswith(
            ("/usr/include/", "/usr/lib/", "/usr/libexec/", "/usr/lib64/", "/usr/bin/")
        ):
            raise RuntimeError("工具链文件超出允许的系统目录")
        target = re.sub(r"^/(lib64|lib)/", r"/usr/\1/", name)
        files[target.lstrip("/")] = source

    # 仅选系统开发包声明的头文件，不遍历用户目录，也不读取项目源码。
    for path in command("dpkg-query", "-L", *HEADERS).splitlines():
        if path.startswith(("/usr/include/", GCC + "/include/")) and Path(path).is_file():
            pick(path)
    binaries = ["/usr/bin/" + name for name in TOOLS.split()]
    binaries.extend(
        EXEC + "/" + name for name in ("cc1plus", "collect2", "lto-wrapper", "liblto_plugin.so")
    )
    for path in binaries:
        pick(path)
        for dependency in re.findall(r"(?:=>\s+|^\s+)(/[^\s]+)\s+\(", command("ldd", path), re.M):
            pick(dependency)
    for name in (
        "crtbegin.o crtbeginS.o crtend.o crtendS.o libgcc.a libgcc_s.so "
        "libgcc_eh.a libstdc++.so liblto_plugin.so"
    ).split():
        pick(GCC + "/" + name)
    for name in (
        "libc.so libc.so.6 libc_nonshared.a libm.so libm.so.6 libmvec.so.1 "
        "libgcc_s.so.1 libstdc++.so.6 Scrt1.o crt1.o crti.o crtn.o libpthread.a libdl.a"
    ).split():
        pick(LIB + "/" + name)
    pick("/lib64/ld-linux-x86-64.so.2")
    return files


def snapshot():
    files = toolchain_files()
    # 头文件来自已选开发包。对实际链接到的工具及库再反查安装包，
    # 避免只比较 g++ 版本号而漏掉 libc、binutils 等依赖的一次升级。
    libraries = sorted(
        {
            str(src)
            for name, src in files.items()
            if not name.startswith("usr/include/") and "/13/include/" not in name
        }
    )
    owners = {
        line.split(": ", 1)[0] for line in command("dpkg-query", "-S", *libraries).splitlines()
    }
    packages = sorted(owners | set(HEADERS) | {"g++-13", "binutils"})
    fields = "-f=${binary:Package}\\t${Version}\\t${db:Status-Status}\\t${db:Status-Eflag}\\n"
    versions = sorted(set(command("dpkg-query", "-W", fields, *packages).splitlines()))
    if not versions or any(not row.endswith("\tinstalled\tok") for row in versions):
        raise RuntimeError("工具链依赖没有完成安装，稍后再试")
    metadata = {}
    for name, src in files.items():
        stat = src.stat()
        metadata[name] = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    return files, versions, metadata


def pack(archive, files):
    # 固定归档顺序、权限、属主与时间。只保留三个由本脚本定义的系统链接。
    def entry(path, mode, kind):
        info = tarfile.TarInfo(path)
        info.mode, info.type = mode, kind
        return info

    with tarfile.open(fileobj=archive, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for root in ("bin", "lib", "lib64"):
            link = entry(root, 0o777, tarfile.SYMTYPE)
            link.linkname = "usr/" + root
            tar.addfile(link)
        for path in "usr usr/bin usr/lib usr/lib64 tmp work etc home run dev proc sys".split():
            tar.addfile(entry(path, 0o755, tarfile.DIRTYPE))
        for path, source in sorted(files.items()):
            info = entry(path, 0o755 if os.access(source, os.X_OK) else 0o644, tarfile.REGTYPE)
            info.size = source.stat().st_size
            with source.open("rb") as handle:
                tar.addfile(info, handle)
        for path, content in (
            ("etc/passwd", b"runner:x:65534:65534:Runner:/tmp:/bin/sh\n"),
            ("etc/group", b"runner:x:65534:\n"),
        ):
            info = entry(path, 0o644, tarfile.REGTYPE)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    archive.seek(0)
    digest = hashlib.file_digest(archive, "sha256").hexdigest()
    archive.seek(0)
    return digest


def get_image(archive, digest, tag):
    ids = command(
        *_DOCKER, "image", "ls", "-q", "--no-trunc", "--filter", "reference=" + tag
    ).splitlines()
    if len(ids) > 1:
        raise RuntimeError("本地工具链标签不唯一")
    if ids:
        image = ids[0]
    else:
        image = command(
            *_DOCKER,
            "image",
            "import",
            "--platform",
            "linux/amd64",
            "--change",
            "USER 65534:65534",
            "--change",
            "ENV PATH=/usr/bin:/bin LANG=C LC_ALL=C HOME=/tmp TMPDIR=/tmp",
            "--change",
            "WORKDIR /work",
            "--change",
            "LABEL lp.m1.toolchain=" + digest,
            "-",
            tag,
            stdin=archive,
        )
    return verify_image(image, digest)


def verify_image(image, digest):
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise RuntimeError("需要完整的镜像编号及根层 SHA-256")
    info = json.loads(command(*_DOCKER, "image", "inspect", image))[0]
    config = info["Config"]
    if not (
        info["Id"] == image
        and ("lp-m1-gcc13:" + digest[:16]) in (info.get("RepoTags") or [])
        and info["Architecture"] == "amd64"
        and info["Os"] == "linux"
        and info["RootFS"]["Layers"] == ["sha256:" + digest]
        and config["Labels"] == {"lp.m1.toolchain": digest}
        and config["User"] == "65534:65534"
        and config["WorkingDir"] == "/work"
        and sorted(config["Env"]) == sorted(f"{k}={v}" for k, v in _CONTAINER_ENV.items())
        and not config.get("Volumes")
        and not config.get("Entrypoint")
    ):
        raise RuntimeError("已有镜像与工具链归档或配置不符，不覆盖该标签")
    return image


def smoke(image):
    # 只在独立容器内编译这份内置短例，不在宿主机上构建或运行提交程序。
    source = b"""
#include <iostream>
#include <vector>
#include <unistd.h>
int main() {
    std::cout << getuid() << " " << getgid() << " " << __VERSION__ << " "
              << std::vector<int>{101,102,103}.size() << "\\n";
}"""
    rt = Runtime(image, "prepare-toolchain")
    build = rt.compile({"smoke.cpp": source}, ["smoke.cpp"])
    if not build.ok:
        raise RuntimeError(f"镜像编译自检失败 {build.status}")
    run = rt.run(build.stdout)
    if not run.ok or not re.fullmatch(rb"65534 65534 13\.\d+\.\d+ 3\n", run.stdout):
        raise RuntimeError(f"镜像运行自检失败 {run.status}")
    return run.stdout.decode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--reuse-image", help="仅校验已核准的本地镜像完整 ID")
    parser.add_argument("--rootfs-sha256", help="与镜像配对的受信根层完整摘要")
    args = parser.parse_args()
    if args.reuse_image is not None or args.rootfs_sha256 is not None:
        if not args.reuse_image or not args.rootfs_sha256 or args.output_dir is not None:
            parser.error("只读复验需要同时给出 --reuse-image 和 --rootfs-sha256，不指定目录")
        image = verify_image(args.reuse_image, args.rootfs_sha256)
        print(f"Image {image}\nRootFS sha256:{args.rootfs_sha256}\nSmoke {smoke(image).strip()}")
        return
    out = (args.output_dir or EVIDENCE / "prepared-image").resolve()
    if EVIDENCE.resolve() != EVIDENCE or EVIDENCE not in out.parents:
        parser.error("请选择当前工作树 build/verification/coding/ 下的专用子目录")
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / "image.json"
    existing = None
    targets = (manifest, out / "paths.txt", out / "smoke.txt")
    if any(path.is_symlink() or (path.exists() and not path.is_file()) for path in targets):
        parser.error("输出位置有链接或其他类型的文件")
    if manifest.exists():
        existing = json.loads(manifest.read_text("utf-8"))
        if not isinstance(existing, dict) or existing.get("producer") != PRODUCER:
            parser.error("已有其他来源的镜像记录，请另选目录")
    elif any(path.exists() for path in targets):
        parser.error("已有其他输出文件，请另选目录")

    before = snapshot()
    files, versions, _ = before
    gcc_version = command("g++", "-dumpfullversion")
    with tempfile.TemporaryFile(dir=out) as archive:
        digest = pack(archive, files)
        if snapshot() != before:
            raise RuntimeError("打包过程中工具链文件或软件包状态发生变化，已取消镜像导入")
        tag = "lp-m1-gcc13:" + digest[:16]
        if existing and existing.get("rootfs_sha256") != digest:
            parser.error("本机工具链内容已变化，请使用新目录保留原证据")
        # 已有证据必须指向原不可变镜像。丢失时不在同一目录导入新镜像。
        if existing:
            image = verify_image(existing.get("image", ""), digest)
        else:
            image = get_image(archive, digest, tag)
        size = os.fstat(archive.fileno()).st_size
    verification = smoke(image)
    metadata = {
        "producer": PRODUCER,
        "image": image,
        "tag": tag,
        "rootfs_sha256": digest,
        "size": size,
        "file_count": len(files),
        "gcc": gcc_version,
        "packages": versions,
    }
    manifest.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    (out / "paths.txt").write_text("\n".join(sorted(files)) + "\n", encoding="utf-8")
    (out / "smoke.txt").write_text(verification, encoding="utf-8")
    print(f"Image {image}\nRootFS sha256:{digest}\nSmoke {verification.strip()}\nOutput {out}")


if __name__ == "__main__":
    main()
