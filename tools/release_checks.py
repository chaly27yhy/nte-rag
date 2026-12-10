"""核对 Windows 发行环境、同一批附件的校验清单和 ZIP 内容。"""

import argparse
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from importlib import metadata
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ("NTE-RAG.exe", "NTE-RAG-onedir.zip")
MANIFEST = "SHA256SUMS.txt"


def check_environment():
    if sys.prefix == sys.base_prefix or sys.version_info[:2] != (3, 12) or sys.platform != "win32" or sys.maxsize <= 2**32:
        raise ValueError("发行打包需要独立的 Windows 64 位 Python 3.12 虚拟环境")

    def name(value):
        return re.sub(r"[-_.]+", "-", value).lower()

    locked = {}
    for line in (ROOT / "requirements.lock.txt").read_text(encoding="utf-8").splitlines():
        entry = line.partition("#")[0].strip()
        if entry:
            package, version = entry.split("==")
            locked[name(package)] = version
    actual = {name(d.metadata["Name"]): d.version for d in metadata.distributions()}
    actual.pop("pip", None)
    differences = [
        f"{package}: installed {actual.get(package, '-')}, locked {locked.get(package, '-')}"
        for package in sorted(actual.keys() | locked.keys())
        if actual.get(package) != locked.get(package)
    ]
    if differences:
        raise ValueError("打包依赖与锁文件有差异\n" + "\n".join(differences))


def manifest_text(batch):
    entries = []
    for filename in ASSETS:
        with (batch / filename).open("rb") as f:
            entries.append(f"{hashlib.file_digest(f, 'sha256').hexdigest()}  {filename}")
    return "\n".join(entries) + "\n"


def _check_zip_members(archive):
    """解压或执行前检查整个目录树，避免 Windows 将不同条目写到同一个文件。"""
    seen = set()
    files = set()
    for member in archive.infolist():
        # Compress-Archive 使用反斜杠。检查原始名称，避免 zipfile 截断空字符后隐藏异常。
        name = member.orig_filename.replace("\\", "/")
        path = name.removesuffix("/")
        parts = path.split("/")
        if parts[0] != "NTE-RAG" or any(
            not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
            or re.search(r'[<>:"|?*\x00-\x1f]', part)
            for part in parts
        ):
            raise ValueError(f"异常 ZIP 路径 {name!r}")

        is_dir = name.endswith("/")
        kind = stat.S_IFMT(member.external_attr >> 16)
        if (
            kind not in (0, stat.S_IFDIR if is_dir else stat.S_IFREG)
            or (member.external_attr & stat.FILE_ATTRIBUTE_DIRECTORY and not is_dir)
            or member.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (is_dir and member.file_size)
        ):
            raise ValueError(f"异常 ZIP 文件类型 {name!r}")
        key = path.casefold()
        if key in seen:
            raise ValueError(f"Windows 下的重复 ZIP 路径 {name!r}")
        seen.add(key)

        # 仅程序同级的 data 是用户目录，依赖库也可能自带合法的 data 子目录。
        lower = key.split("/")
        leaf = lower[-1]
        if (
            lower[1:2] == ["data"] or "logs" in lower
            or leaf in {"portable.flag", "selftest_report.json", ".env"}
            or leaf.startswith(("config.json.", ".env."))
            or leaf == "config.json" or leaf.endswith((".key", ".bak", ".broken", ".tmp"))
            or re.search(r"\.(?:log|db|sqlite3?)(?:[.-]|$)", leaf)
        ):
            raise ValueError(f"便携 ZIP 含运行数据或私密文件 {name!r}")
        if not is_dir:
            files.add(path)

    # 同一路径不能既是普通文件又是其它条目的父目录，检查结果不依赖打包顺序。
    file_keys = {path.casefold() for path in files}
    for key in seen:
        parent = key.rpartition("/")[0]
        while parent:
            if parent in file_keys:
                raise ValueError(f"ZIP 文件与目录冲突 {parent!r}")
            parent = parent.rpartition("/")[0]
    required = {"NTE-RAG/" + n for n in ("NTE-RAG.exe", "LICENSE", "DATA_LICENSE.md", "THIRD_PARTY_NOTICES.md")}
    if not required <= files or not any(p.startswith("NTE-RAG/_internal/") for p in files):
        raise ValueError("便携 ZIP 缺少程序、依赖目录或随附的许可文件")


def check_batch(batch, extract_to=None):
    expected = manifest_text(batch)
    if (batch / MANIFEST).read_text(encoding="utf-8").splitlines() != expected.splitlines():
        raise ValueError("SHA256SUMS.txt 与本批次的两个附件不一致")
    with zipfile.ZipFile(batch / ASSETS[1]) as archive:
        _check_zip_members(archive)
        if extract_to:
            if any(extract_to.iterdir()):
                raise ValueError("请指定空目录解压验证")
            archive.extractall(extract_to)
        elif (bad := archive.testzip()) is not None:
            raise ValueError(f"ZIP 文件损坏 {bad}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("environment")
    commands.add_parser("manifest").add_argument("batch", type=Path)
    check = commands.add_parser("check")
    check.add_argument("batch", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("batch", type=Path)
    verify.add_argument("--port", type=int, required=True)
    verify.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    if args.action == "environment":
        check_environment()
    elif args.action == "manifest":
        (args.batch / MANIFEST).write_text(manifest_text(args.batch), encoding="ascii", newline="\n")
    elif args.action == "check":
        check_batch(args.batch)
    else:
        sys.path.insert(0, str(ROOT))
        from app import __version__

        with tempfile.TemporaryDirectory(prefix="nte-verify-zip-") as folder:
            unpacked = Path(folder)
            check_batch(args.batch, unpacked)
            # 从 PowerShell 7 经 Python 启动 Windows PowerShell 时，让 5.1 自行定位
            # 内置模块。继承 7 的模块目录可能导致 Get-FileHash 等命令无法加载。
            verify_env = {key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"}
            for exe in (args.batch / ASSETS[0], unpacked / "NTE-RAG" / ASSETS[0]):
                command = [
                    "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    str(ROOT / "tools" / "verify_exe.ps1"), "-Exe", str(exe.resolve()),
                    "-PythonExe", sys.executable, "-Port", str(args.port), "-ExpectedVersion", __version__,
                ]
                if args.keep:
                    command.append("-KeepWorkspace")
                subprocess.run(command, check=True, env=verify_env)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        sys.exit(str(exc))
