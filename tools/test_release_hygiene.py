"""发布门禁使用临时合成样本，不访问开发者的环境文件。"""

import hashlib
import io
import runpy
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tools import secret_scan, spec_common


class SecretScanTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.key = "sk-" + "S" * 30
        self.secret = "synthetic-" + "v" * 24
        self.env_name = "PRIVATE_FIXTURE_KEY"
        (self.root / ".env").write_text(f"{self.env_name}={self.secret}", encoding="utf-8")

    @staticmethod
    def fingerprint(value):
        return hashlib.sha256(value.encode()).hexdigest()[:12]

    def scan(self, *options):
        output = io.StringIO()
        args = ["secret_scan.py", "--root", str(self.root), *map(str, options)]
        with patch.object(sys, "argv", args), redirect_stdout(output):
            code = secret_scan.main()
        text = output.getvalue()
        for private in (self.key[:12], self.secret[:12], self.env_name, str(self.root), "private_flag"):
            self.assertNotIn(private, text)
        return code, text

    def test_reports_rule_relative_path_first_line_count_and_digest_only(self):
        folder = self.root / "app"
        folder.mkdir()
        source = folder / "fixture.py"
        source.write_text(f"# 示例\nprivate_flag = '{self.key}'\n# {self.key}\n# {self.secret}\n", encoding="utf-8")
        code, report = self.scan()
        self.assertEqual(code, 1)
        self.assertIn("app/fixture.py:2", report)
        self.assertIn("次数=2", report)
        self.assertIn("app/fixture.py:4", report)
        for value in (self.key, self.secret):
            self.assertIn("指纹=" + self.fingerprint(value), report)
        source.write_text(f"v = '{self.key}'  # {secret_scan.ALLOW_MARKER}\n", encoding="utf-8")
        self.assertEqual(self.scan()[0], 0)
        source.write_text(f"v = '{self.secret}'  # {secret_scan.ALLOW_MARKER}\n", encoding="utf-8")
        self.assertEqual(self.scan()[0], 1)

    def test_packaging_check_ignores_docs_and_comments_and_masks_shared_config(self):
        folder = self.root / "tools"
        folder.mkdir()
        source = folder / "spec_common.py"
        docs = '"""仅文档\n不打包 .env"""\n# .env\n'
        source.write_text(docs, encoding="utf-8")
        self.assertEqual(self.scan()[0], 0)
        source.write_text(docs + 'datas = [("private_flag/.env", ".")]\n', encoding="utf-8")
        code, report = self.scan()
        self.assertEqual(code, 1)
        self.assertIn("tools/spec_common.py:4", report)
        self.assertIn("打包资源包含环境文件", report)
        self.assertNotIn("datas =", report)
        self.assertNotIn(".env", report)
        source.write_text("private_flag = [", encoding="utf-8")
        self.assertEqual(self.scan()[0], 1)

    def test_nested_dist_cross_chunk_matches_are_counted_once_with_bounded_reads(self):
        dist = self.root / "dist"
        internal = dist / "_internal" / "data"
        internal.mkdir(parents=True)
        (dist / "app.exe").write_bytes(b"clean")
        payload = internal / "resource.bin"
        payload.write_bytes(b"\n" + b"\0" * 118 + self.key.encode() + b"\n" + b"\0" * 87
                            + self.secret.encode() + b"\0" * 50 + b"\n" + self.key.encode())
        reads = []

        class CheckedReader(io.BufferedReader):
            def read(self, size=-1):
                reads.append(size)
                return super().read(size)

        original = Path.open

        def limited(path, *args, **kwargs):
            if path == payload:
                return CheckedReader(io.FileIO(path, "rb"))
            return original(path, *args, **kwargs)

        with patch.object(secret_scan, "CHUNK_SIZE", 128), patch.object(secret_scan, "OVERLAP", 48), \
                patch.object(Path, "open", limited):
            code, report = self.scan("--dist", dist)
        self.assertEqual(code, 1)
        self.assertTrue(reads and all(0 < n <= 128 for n in reads))
        self.assertIn("dist/_internal/data/resource.bin:2", report)
        self.assertIn("dist/_internal/data/resource.bin:3", report)
        self.assertIn("次数=2  指纹=" + self.fingerprint(self.key), report)
        self.assertIn("次数=1  指纹=" + self.fingerprint(self.secret), report)
        self.assertEqual(self.scan("--dist", dist / "app.exe")[0], 0)

    def test_embedded_identifier_suffixes_do_not_hide_real_or_exact_matches(self):
        path = self.root / "dist" / "library.pyd"
        path.parent.mkdir()
        with patch.object(secret_scan, "CHUNK_SIZE", 128), patch.object(secret_scan, "OVERLAP", 48):
            # 'sk-' 恰位于窗口边界，前一个字符仍然是标识符的一部分。
            prefix = b"z" * 78 + b"ma"
            path.write_bytes(prefix + self.key.encode() + b"\0")
            self.assertEqual(self.scan("--dist", path)[0], 0)
            path.write_bytes(prefix + self.key.encode() + b"\0" + self.key.encode() + b"\0")
            code, report = self.scan("--dist", path)
            self.assertEqual(code, 1)
            self.assertIn("次数=1", report)
            path.write_bytes(prefix + self.secret.encode())
            self.assertEqual(self.scan("--dist", path)[0], 1)

    def test_source_examples_and_packaged_text_use_all_rules(self):
        package = self.root / "dist" / "_internal"
        package.mkdir(parents=True)
        text = "abcd0123" * 4
        for filename in ("secrets.py", ".env.example"):
            path = self.root / filename
            path.write_text(text, encoding="utf-8")
            self.assertEqual(self.scan()[0], 1)
            path.write_text("", encoding="utf-8")
        (package / "data.js").write_text(text + " // " + secret_scan.ALLOW_MARKER, encoding="utf-8")
        code, report = self.scan("--dist", package)
        self.assertEqual(code, 1)
        self.assertNotIn(text[:12], report)
        self.assertIn(self.fingerprint(text), report)

    def test_unreadable_file_and_missing_or_empty_artifacts_fail_closed(self):
        target = self.root / "broken.bin"
        with patch.object(Path, "open", side_effect=PermissionError("private_flag")):
            result = secret_scan.scan_binary(target, {}, self.root)
        self.assertIn("文件无法读取", result[0])
        self.assertNotIn("private_flag", result[0])
        self.assertEqual(self.scan("--dist", target)[0], 1)
        target.mkdir()
        self.assertEqual(self.scan("--dist", target)[0], 1)


class SpecTests(unittest.TestCase):
    def test_both_specs_keep_exe_resources_and_collect_only_portable_dependencies(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        version = root / "assets" / "version_info.txt"
        version.parent.mkdir()
        version.touch()
        for spec, variant in (("NTE-RAG.spec", "onefile"), ("NTE-RAG-onedir.spec", "onedir")):
            with self.subTest(spec=spec), patch.object(sys, "path", sys.path.copy()), \
                    patch.object(spec_common, "analysis_options", return_value={"pathex": [str(root)]}) as options:
                inputs = SimpleNamespace(pure="pure", scripts="scripts", binaries="libs", datas="resources")
                exe, collect = Mock(return_value="exe"), Mock()
                analysis = Mock(return_value=inputs)
                runpy.run_path(str(Path(__file__).resolve().parents[1] / spec), init_globals={
                    "SPECPATH": str(root), "Analysis": analysis, "PYZ": Mock(return_value="pyz"),
                    "EXE": exe, "COLLECT": collect,
                })
                options.assert_called_once_with(root.resolve(), variant)
                analysis.assert_called_once_with([str(root / "run.py")], pathex=[str(root)])
                self.assertEqual(exe.call_args.kwargs["version"], str(version))
                self.assertEqual(exe.call_args.kwargs["name"], "NTE-RAG")
                self.assertFalse(exe.call_args.kwargs["console"])
                if variant == "onefile":
                    self.assertEqual(exe.call_args.args[2:4], ("libs", "resources"))
                    collect.assert_not_called()
                else:
                    self.assertTrue(exe.call_args.kwargs["exclude_binaries"])
                    self.assertEqual(collect.call_args.args, ("exe", "libs", "resources"))
                    self.assertEqual(collect.call_args.kwargs["name"], "NTE-RAG")
                    self.assertNotIn("version", collect.call_args.kwargs)
