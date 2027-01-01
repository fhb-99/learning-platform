"""默认只测参数与异常路径。设置 LP_M1_IMAGE 为已核验镜像 ID 时另跑真实容器。"""

import os
import tempfile
import unittest
import uuid
from dataclasses import replace
from unittest.mock import patch

import prepare_image
from runtime import COMPILE_LIMITS, RUN_LIMITS, EngineError, Runtime

IMAGE = os.environ.get("LP_M1_IMAGE")


class RuntimeChecks(unittest.TestCase):
    def setUp(self):
        self.rt = Runtime("sha256:" + "1" * 64, "unit")

    def test_invalid_parameters_before_docker(self):
        with patch("runtime._docker") as engine:
            for path in ("../a.cpp", "/a.cpp", "src/-v.cpp", "a.cpp\n", "a.cc", "a.o"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    self.rt.compile({path: b"int main(){}"}, [path])
            for units in ([], ["other.cpp"], ["a.cpp", "a.cpp"]):
                with self.subTest(units=units), self.assertRaises(ValueError):
                    self.rt.compile({"a.cpp": b"int main(){}"}, units)
            with self.assertRaises(ValueError):
                self.rt.compile({"a.cpp": b" " * 1048577}, ["a.cpp"])
            with self.assertRaises(ValueError):
                self.rt.run(b"int main(){}")
            with self.assertRaises(ValueError):
                self.rt.recover("*")
            engine.assert_not_called()

    def test_require_immutable_image_and_explicit_limits(self):
        with self.assertRaises(ValueError):
            Runtime("gcc:latest", "unit")
        for change in ({"wall_s": float("nan")}, {"output_bytes": False}, {"pids": 0}):
            with self.assertRaises(ValueError):
                replace(RUN_LIMITS, **change)

    def test_engine_error_and_failed_cleanup_do_not_pass(self):
        with (
            patch.object(self.rt, "_create", side_effect=EngineError()),
            patch.object(self.rt, "recover", return_value=True),
        ):
            result = self.rt.compile({"a.cpp": b"int main(){}"}, ["a.cpp"])
            self.assertEqual(result.status, "infra_error")
            self.assertTrue(result.cleanup)
        with (
            patch.object(self.rt, "_create", return_value="id"),
            patch("runtime._exchange", return_value="timeout"),
            patch.object(self.rt, "recover", return_value=False),
        ):
            result = self.rt.compile({"a.cpp": b"int main(){}"}, ["a.cpp"])
            self.assertFalse(result.ok)
            self.assertEqual(result.status, "cleanup_error")

    def test_other_attempt_is_not_removed(self):
        job = uuid.uuid4().hex
        other = {"Config": {"Labels": {"lp.m1.attempt": "different"}}}
        with (
            patch.object(self.rt, "pending", return_value=["id"]),
            patch.object(self.rt, "_inspect", return_value=other),
            patch("runtime._docker") as engine,
        ):
            self.assertFalse(self.rt.recover(job, _attempt="mine"))
            engine.assert_not_called()

    def test_package_change_stops_before_import(self):
        # 模拟打包途中安装包发生更新。没有真实 Docker 写操作。
        base = prepare_image.EVIDENCE / "runtime-dev"
        base.mkdir(parents=True, exist_ok=True)
        with (
            tempfile.TemporaryDirectory(dir=base) as directory,
            patch("sys.argv", ["prepare_image.py", "--output-dir", directory]),
            patch("prepare_image.command", return_value="13.3.0"),
            patch("prepare_image.snapshot", side_effect=[({}, ["old"], {}), ({}, ["new"], {})]),
            patch("prepare_image.get_image") as load,
        ):
            with self.assertRaisesRegex(RuntimeError, "取消镜像导入"):
                prepare_image.main()
            load.assert_not_called()


@unittest.skipUnless(IMAGE, "设置 LP_M1_IMAGE 后测试本机 Docker")
class DockerChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = Runtime(IMAGE, "runtime-test-" + uuid.uuid4().hex[:12])
        # 所有对照均自行限制负载，即使限额失效也只运行数秒。
        source = """
#include <cstdio>
#include <ctime>
#include <cerrno>
#include <fcntl.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>
int main() {
    switch (getchar()) {
        case 'w': sleep(2); break;
        case 'c': while (clock() < 2 * CLOCKS_PER_SEC) {} break;
        case 'm': return std::vector<char>(24 * 1024 * 1024, 'x').at(0) == 'x' ? 0 : 2;
        case 'p': {
            // 只尝试创建一个子进程，若意外成功就让它立即结束并回收。
            pid_t pid = fork();
            if (pid == 0) _exit(0);
            if (pid > 0) { waitpid(pid, nullptr, 0); return 80; }
            return errno == EAGAIN ? 81 : 82;
        }
        case 't': {
            int fd = open("scratch", O_CREAT | O_WRONLY, 0600);
            if (fd < 0) return 83;
            char data[8192] = {};
            for (int i=0; i<256; ++i) {
                if (write(fd,data,sizeof(data)) < 0) return errno == ENOSPC ? 84 : 85;
            }
            return 86;
        }
        case 'x': return 7;
        case 'b': fwrite("abc", 1, 3, stdout); fwrite("def", 1, 3, stderr); break;
        default: printf("%d", getuid());
    }
}""".encode("utf-8")
        result = cls.rt.compile({"src/main.cpp": source}, ["src/main.cpp"])
        if not result.ok:
            raise AssertionError(result.meta())
        cls.binary = result.stdout

    def test_object_and_link(self):
        obj = self.rt.object({"tests/test.cpp": b"int answer(){return 42;}"}, ["tests/test.cpp"])
        self.assertTrue(obj.ok, obj.meta())
        files = {
            "main.cpp": b"int answer();int main(){return answer()!=42;}",
            "learner.o": obj.stdout,
        }
        exe = self.rt.compile(files, ["main.cpp", "learner.o"])
        self.assertTrue(exe.ok, exe.meta())
        self.assertTrue(self.rt.run(exe.stdout).ok)

    def test_compiler_rejections(self):
        bad = self.rt.compile({"bad.cpp": b"#error controlled"}, ["bad.cpp"])
        self.assertEqual(bad.status, "nonzero")
        self.assertTrue(bad.cleanup and bad.stderr)
        self.assertNotIn("controlled", str(bad.meta()))
        short = self.rt.compile(
            {"a.cpp": b"int main(){}"}, ["a.cpp"], replace(COMPILE_LIMITS, output_bytes=100)
        )
        self.assertEqual(short.status, "output_limit")
        self.assertEqual(len(short.stdout) + len(short.stderr), 100)
        self.assertTrue(short.cleanup)

    def test_raw_output_is_a_combined_budget(self):
        exact = self.rt.run(self.binary, b"b", replace(RUN_LIMITS, output_bytes=6))
        self.assertTrue(exact.ok, exact.meta())
        self.assertEqual((exact.stdout, exact.stderr), (b"abc", b"def"))
        short = self.rt.run(self.binary, b"b", replace(RUN_LIMITS, output_bytes=5))
        self.assertEqual(short.status, "output_limit")
        self.assertEqual(len(short.stdout) + len(short.stderr), 5)
        self.assertTrue(short.cleanup)

    def test_compiler_limits(self):
        # 只对固定合成样例和本镜像核对诊断，不从任意程序的文本推断原因。
        regex = (
            b'#include <regex>\nint main(){std::regex rx("a(b|d)*c");'
            b'return std::regex_match("ac",rx)?0:1;}'
        )
        blob = b"unsigned char blob[1153434] = {7}; int main(){return blob[0]!=7;}"
        for source, change, expected, diagnostic in [
            (regex, {"wall_s": 0.1}, "timeout", b""),
            (regex, {"memory_mb": 24}, "memory_limit", b""),
            (regex, {"cpu_s": 1}, "nonzero", b"cpu time limit"),
            (b"int main(){}", {"pids": 2}, "nonzero", b"cannot fork"),
            (blob, {"tmp_mb": 1}, "nonzero", b"no space left"),
        ]:
            with self.subTest(change=change):
                result = self.rt.compile(
                    {"main.cpp": source}, ["main.cpp"], replace(COMPILE_LIMITS, **change)
                )
                self.assertEqual(result.status, expected, result.meta())
                self.assertIn(diagnostic, result.stderr.lower())
                self.assertTrue(result.cleanup)

    def test_bounded_process_and_space(self):
        for key, change, code in [(b"p", {"pids": 2}, 81), (b"t", {"tmp_mb": 1}, 84)]:
            with self.subTest(change=change):
                result = self.rt.run(self.binary, key, replace(RUN_LIMITS, **change))
                self.assertEqual(result.status, "nonzero", result.meta())
                self.assertEqual(result.exit_code, code)
                self.assertTrue(result.cleanup)

    def test_resource_limits_and_recovery(self):
        for key, limits, expected in [
            (b"x", RUN_LIMITS, "nonzero"),
            (b"w", replace(RUN_LIMITS, wall_s=0.25), "timeout"),
            (b"c", replace(RUN_LIMITS, cpu_s=1), "cpu_limit"),
            (b"m", replace(RUN_LIMITS, memory_mb=12), "memory_limit"),
        ]:
            with self.subTest(expected=expected):
                result = self.rt.run(self.binary, key, limits)
                self.assertEqual(result.status, expected, result.meta())
                self.assertTrue(result.cleanup)
        normal = self.rt.run(self.binary)
        self.assertTrue(normal.ok, normal.meta())
        self.assertEqual(normal.stdout, b"65534")
        self.assertEqual(self.rt.discover(), [])


if __name__ == "__main__":
    unittest.main()
