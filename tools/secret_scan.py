"""扫描源码、打包配置和分发文件中的明文密钥。命中时只报告位置、规则、次数和短指纹。

对产物逐文件分块扫描可见字节，无法检查压缩流内的内容，因此打包前也必须扫描源文件。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import os
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

# Windows 控制台默认是 GBK：`✓`/`✗` 这类符号编码不了，会让 print 抛
# UnicodeEncodeError。之前它就发生在「成功」那一行上——脚本其实通过了，
# 却因为打印成功提示而崩溃退出，构建脚本据此误报成「发现密钥泄漏」。
# 这里只放宽错误处理（保留 GBK，不改变中文显示），编码不了的字符退化成 ?。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CHUNK_SIZE = 1024 * 1024
# 为跨块匹配保留尾部。已知密钥比此窗口长时，窗口随精确匹配长度扩大。
OVERLAP = 4096
MAX_FINDINGS = 60

# 通用密钥形态。报告仅使用固定规则名，不能含实际样本或用户自定义的变量名。
_BARE_HEX = "博查/其它 32 位十六进制令牌"
_PATTERN_RULES: List[Tuple[str, str]] = [
    # 不能把 mask-、task- 等标识符末尾的字母识别成密钥前缀。精确匹配不受边界限制。
    ("OpenAI/DeepSeek 密钥", r"(?<![A-Za-z0-9_])sk-[A-Za-z0-9_\-]{20,}"),
    ("Anthropic 密钥", r"(?<![A-Za-z0-9_])sk-ant-[A-Za-z0-9_\-]{20,}"),
    ("Google API 密钥", r"AIza[0-9A-Za-z_\-]{33,}"),
    ("Tavily 密钥", r"tvly-[A-Za-z0-9_\-]{16,}"),
    (_BARE_HEX, r"\b[0-9a-f]{32}\b"),
    ("形如 Bearer 的真实令牌", r"Bearer\s+[A-Za-z0-9_\-\.]{24,}"),
    # Serper 的 Key 是 40 位十六进制且没有前缀，只能结合头部名判断，
    # 单独按形状匹配会把正常的哈希值一起判成泄漏
    ("Serper X-API-KEY", r"(?i)x-api-key[\"'\s:=]+[0-9a-f]{32,64}"),
]

# 文本用 str 版、二进制用 bytes 版：两者规则必须一字不差，否则「源码干净、
# exe 里却带着密钥」这种最危险的情况会漏掉。之前文本分支误用了 bytes 版，
# 直接 TypeError 崩在扫描途中——门禁自己坏掉比误报更糟。
GENERIC_PATTERNS: List[Tuple[str, re.Pattern]] = [
    (label, re.compile(rule)) for label, rule in _PATTERN_RULES
]
GENERIC_BYTES_PATTERNS: List[Tuple[str, re.Pattern]] = [
    (label, re.compile(rule.encode("utf-8"))) for label, rule in _PATTERN_RULES
]

# 源码遍历排除依赖、运行数据和构建产物；显式传入的分发目录不适用这些排除。
SCAN_SKIP_DIRS = {
    ".venv", "venv", "dist", "build", "__pycache__", ".git", "data",
    "piptmp", ".sdist_tmp", ".seed_build", ".seed_check", ".selftest_data",
    ".probe", "node_modules", ".verify", ".build_selftest", ".field_report",
}

# 行内放行标记：自检脚本必须准备看起来像真密钥的合成串来验证脱敏逻辑，
# 于是这些合成样本会命中通用特征，把构建门禁卡死（2026-09-23 真的卡住过一次：
# quality_check.py 里的 sk- 样例让 tools/build_exe.ps1 在第 3 步中止）。
# 放宽特征会放过真密钥，所以合成样本必须在同一行注释里声明：
# 标记只对本行生效，且必须写在 # 或 // 注释里，改一行只放行一行。
ALLOW_MARKER = "secret-scan: allow"
_COMMENT_TOKENS = ("#", "//")


def _line_start(content: str, position: int) -> int:
    newline = content.rfind("\n", 0, position)
    return 0 if newline < 0 else newline + 1


def _line_allowed(content: str, position: int) -> bool:
    """命中位置所在行是否带有效放行标记（标记必须在注释里）。"""
    start = _line_start(content, position)
    end = content.find("\n", start)
    line = content[start:] if end < 0 else content[start:end]
    marker = line.find(ALLOW_MARKER)
    if marker < 0:
        return False
    return any(0 <= line.find(token) < marker for token in _COMMENT_TOKENS)

TEXT_SUFFIXES = {".py", ".spec", ".js", ".cjs", ".html", ".css", ".json", ".md", ".txt", ".ps1", ".cfg", ".ini", ".toml", ".yaml", ".yml"}


def _walk_error(error: OSError):
    raise error


def iter_files(root: Path, *, dist=False) -> Iterable[Path]:
    # 独立打包环境的依赖带有 PE / SPDX 常量。只排除实际虚拟环境的第三方包目录，
    # 其余源码、配置、打包脚本和 --dist 的成品扫描仍按原规则执行。
    packages = set() if dist else {
        env / "Lib" / "site-packages" for env in (root / ".venv-release", root / ".venv-2.0")
        if (env / "pyvenv.cfg").is_file()
    }
    for current, directories, files in os.walk(root, onerror=_walk_error):
        folder = Path(current)
        if not dist:
            directories[:] = [name for name in directories
                              if name not in SCAN_SKIP_DIRS and folder / name not in packages]
        for name in directories + files:
            path = folder / name
            if path.is_symlink() or path.is_junction():
                raise OSError("扫描范围包含链接")
        for name in files:
            yield folder / name


def load_real_secrets(env_path: Path) -> Dict[str, str]:
    """从 .env 提取真实的密钥值，作为精确指纹。"""
    secrets_found: Dict[str, str] = {}
    if env_path.is_symlink():
        raise OSError("环境文件不能是符号链接")
    if not env_path.exists():
        return secrets_found
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        if not value or len(value) < 12:
            continue
        if not any(token in name.upper() for token in ("KEY", "TOKEN", "SECRET", "PASSWORD")):
            continue
        secrets_found[name] = value
    return secrets_found


class _Findings:
    """按规则和指纹聚合，位置为首次命中的行号。原文永不进入报告。"""

    def __init__(self, path: Path, root: Path):
        try:
            self.name = path.absolute().relative_to(root.absolute()).as_posix()
        except ValueError:
            self.name = path.name
        self.groups = {}

    def add(self, rule: str, line: int, value: str | bytes):
        if isinstance(value, str):
            value = value.encode("utf-8")
        key = (rule, hashlib.sha256(value).hexdigest()[:12])
        first, count = self.groups.get(key, (line, 0))
        if count or len(self.groups) < MAX_FINDINGS:
            self.groups[key] = (first, count + 1)

    def report(self):
        return [f"{self.name}:{line}  {rule}  次数={count}  指纹={fingerprint}"
                for (rule, fingerprint), (line, count) in self.groups.items()]


def _windows(stream, overlap: int, newline):
    """只统计起点在本段内的匹配，保留后续字节供跨块匹配，避免重叠区重复计数。"""
    tail = newline[:0]
    line = 1
    start = 0
    while True:
        block = stream.read(CHUNK_SIZE)
        data = tail + block
        end = len(data) - overlap if block else len(data)
        if end > start:
            # 尽量在行首切分，保留源码的同一行放行注释和单词边界。
            boundary = data.rfind(newline, 0, end) if block else -1
            if boundary >= 0:
                end = boundary + 1
            yield data, line, start, end
            line += data.count(newline, start, end)
            # 在无换行的长段内切分时保留前一个字符，供正则判断词边界。
            start = int(boundary < 0)
            tail = data[end - start:]
        else:
            tail = data
        if not block:
            break


def _scan(path, needles, root, *, binary):
    findings = _Findings(path, root)
    newline = b"\n" if binary else "\n"
    exact = dict.fromkeys(value.encode("utf-8") if binary else value for value in needles.values() if value)
    overlap = max(OVERLAP, max(map(len, exact), default=0))
    rules = [("环境密钥精确匹配", re.compile(re.escape(value)), False) for value in exact]
    patterns = GENERIC_BYTES_PATTERNS if binary else GENERIC_PATTERNS
    for label, pattern in patterns:
        # PE 内的无前缀十六进制常量容易误报。分发包中的文本资源仍使用全部规则。
        if binary and label == _BARE_HEX and path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        rules.append((label, pattern, not binary))
    try:
        with (path.open("rb") if binary else path.open(encoding="utf-8", errors="replace")) as stream:
            for data, start_line, start, end in _windows(stream, overlap, newline):
                for label, pattern, allow_comment in rules:
                    line = start_line
                    previous = start
                    for match in pattern.finditer(data, start):
                        pos = match.start()
                        if pos >= end:
                            break
                        if allow_comment and _line_allowed(data, pos):
                            continue
                        line += data.count(newline, previous, pos)
                        previous = pos
                        findings.add(label, line, match.group())
    except OSError:
        findings.add("文件无法读取", 0, path.name)
    return findings.report()


def scan_text_file(path: Path, needles: Dict[str, str], root=PROJECT_ROOT) -> List[str]:
    if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {".gitignore", ".env.example"}:
        return []
    return _scan(path, needles, root, binary=False)


def scan_binary(path: Path, needles: Dict[str, str], root=PROJECT_ROOT) -> List[str]:
    return _scan(path, needles, root, binary=True)


def check_env_excluded(spec_path: Path, root=PROJECT_ROOT) -> List[str]:
    """只检查实际字符串常量，忽略注释和文档字符串，保留原始行号。"""
    if not spec_path.exists():
        return []
    findings = _Findings(spec_path, root)
    try:
        tree = ast.parse(spec_path.read_text(encoding="utf-8-sig"))
    except (OSError, SyntaxError, UnicodeError) as error:
        findings.add("打包配置解析失败", getattr(error, "lineno", 0) or 0, spec_path.name)
        return findings.report()
    docs = {node.body[0].value for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and ast.get_docstring(node, clean=False) is not None}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in docs:
            if ".env" in node.value.lower():
                findings.add("打包资源包含环境文件", node.lineno, node.value)
    return findings.report()


def main() -> int:
    parser = argparse.ArgumentParser(description="开发期密钥泄漏扫描（发布门禁）")
    parser.add_argument("--root", default=str(PROJECT_ROOT), help="项目根目录")
    parser.add_argument("--dist", default="", help="额外的二进制产物路径（exe）或目录")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    env_path = root / ".env"
    if not root.is_dir():
        print("无法扫描项目根目录")
        return 1
    try:
        needles = load_real_secrets(env_path)
    except OSError:
        print("无法读取本机环境文件")
        return 1

    def say(message: str) -> None:
        if not args.quiet:
            print(message)

    say(f"已载入 {len(needles)} 个本机密钥指纹")

    findings: List[str] = []
    scanned = 0
    try:
        for path in iter_files(root):
            scanned += 1
            findings.extend(scan_text_file(path, needles, root))
    except OSError:
        print("无法完整遍历源码目录")
        return 1

    for spec_name in ("NTE-RAG.spec", "NTE-RAG-onedir.spec", "tools/spec_common.py"):
        findings.extend(check_env_excluded(root / spec_name, root))

    if args.dist:
        dist_path = Path(args.dist).resolve()
        base = root if dist_path.is_relative_to(root) else dist_path.parent
        targets = iter_files(dist_path, dist=True) if dist_path.is_dir() else [dist_path]
        count = 0
        try:
            for target in targets:
                findings.extend(scan_binary(target, needles, base))
                count += 1
        except OSError:
            print("无法完整遍历分发目录")
            return 1
        if not count:
            print("未找到可扫描的分发文件")
            return 1
        say(f"检查产物 {count} 个文件")

    say(f"共扫描 {scanned} 个源码文件")

    if findings:
        print("\n发现潜在密钥泄漏（构建已中止）：")
        for item in findings[:MAX_FINDINGS]:
            print(f"  ✗ {item}")
        if len(findings) >= MAX_FINDINGS:
            print(f"仅显示前 {MAX_FINDINGS} 项")
        return 1

    say("\n✓ 未发现匹配的明文密钥。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
