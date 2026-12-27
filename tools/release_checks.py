"""核对首页发行信息、Windows 发行环境、同一批附件的校验清单和 ZIP 内容。"""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from contextlib import closing
from importlib import metadata
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ("NTE-RAG.exe", "NTE-RAG-onedir.zip")
MANIFEST = "SHA256SUMS.txt"


def check_homepage_metadata(html, kb):
    """仅检查首页向玩家展示的批次信息，避免图标版本、注释或其它区域的旧值误通过。"""
    from bs4 import BeautifulSoup
    from app import __version__

    blocks = BeautifulSoup(html, "html.parser").select(".hero-freshness")
    if len(blocks) != 1:
        raise ValueError("index.html 需要唯一的 .hero-freshness 资料区")
    block = blocks[0]
    text = block.get_text(" ", strip=True)
    edition = kb.get_meta("data_edition")
    if not edition:
        raise ValueError("发行资料缺少内置批次号")
    as_of = kb.get_meta("data_as_of")
    cutoff = kb.latest_notice_date()
    if not cutoff or cutoff != as_of:
        raise ValueError(f"内置批次 {edition} 的 as_of={as_of} 与最新有效公告 {cutoff} 不一致")
    stats = kb.stats()
    fields = {
        "版本": (f"v{__version__}", [tag.get_text(strip=True) for tag in block.select(".freshness-ver")]),
        "批次": (edition, [tag.get_text(strip=True) for tag in block.select("code")]),
        "公告截止日": (cutoff, re.findall(r"公告至\s*([^\s）)]+)", text)),
        "文档数": (str(stats["documents"]), re.findall(r"(\S+)\s*篇资料", text)),
        "事实数": (str(stats["facts"]), re.findall(r"(\S+)\s*条(?:有效)?事实", text)),
    }
    errors = [f"{label}应为 {expected}，实际为 {values}" for label, (expected, values) in fields.items()
              if values != [expected]]
    if errors:
        raise ValueError("index.html 首页资料与发行数据不一致\n" + "\n".join(errors))
    return " · ".join(f"{label} {expected}" for label, (expected, _) in fields.items())


def check_metadata():
    # 以发行包全新装库为准。归档中的暂停来源、重复和已撤回记录不能直接计数。
    from app.config import Config
    from app.core.ingest import load_seed
    from app.core.store import KnowledgeBase
    from tools.release_seed import write_release_seed

    with tempfile.TemporaryDirectory(prefix="nte-metadata-") as folder:
        work = Path(folder)
        seed = write_release_seed(ROOT / "seed" / "seed_kb.json", work / "release.json")
        with closing(KnowledgeBase(work / "knowledge.db")) as kb:
            report = load_seed(kb, Config(path=work / "config.json"), seed)
            if report["failed"] or report["skipped"]:
                raise ValueError("发行资料未完整载入，无法核对首页数据")
            return check_homepage_metadata((ROOT / "index.html").read_text(encoding="utf-8"), kb)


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
    commands.add_parser("metadata", help="在临时库核对首页版本、内置批次、公告截止日和有效资料数")
    commands.add_parser("environment")
    commands.add_parser("selftest", help="严格核对启动自检报告").add_argument("report", type=Path)
    commands.add_parser("manifest").add_argument("batch", type=Path)
    check = commands.add_parser("check")
    check.add_argument("batch", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("batch", type=Path)
    verify.add_argument("--port", type=int, required=True)
    verify.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    if args.action == "metadata":
        sys.path.insert(0, str(ROOT))
        print(check_metadata())
    elif args.action == "environment":
        check_environment()
    elif args.action == "selftest":
        sys.path.insert(0, str(ROOT))
        from app import __version__
        from app.main import selftest_passed

        report = json.loads(args.report.read_text(encoding="utf-8-sig"))
        if not selftest_passed(report) or report.get("version") != __version__:
            raise ValueError("自检报告版本不符、检查项缺失或失败，或问答流未正常结束")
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
